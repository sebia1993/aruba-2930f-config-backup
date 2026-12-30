"""Manual, per-direction receive history with strict physical link identity."""

import json
import tempfile
import time
import unittest
from copy import deepcopy
from unittest.mock import patch

from localweb.jobs import Jobs
from localweb.topology_rx import attach_rx_history
from test_topology_changes import snapshot
from test_topology_graph import iface, neighbor, switch


def fiber(n, port, peer, rx):
    optic = {"model": "J9150D", "serial": f"LAB-{n}-{port}", "type": "10G-SR", "rx": rx}
    return iface(port, neighbor(3 - n, peer), medium="fiber", optic=optic)


def devices(rx="0 dBm"):
    return (
        switch(1, fiber(1, "49", "25", rx), fiber(1, "50", "26", "-8 dBm")),
        switch(2, fiber(2, "25", "49", "-3.5 dBm"), fiber(2, "26", "50", "-4 dBm")),
    )


def read(previous=None, rx="0 dBm", *, reverse=False):
    a, b = devices(rx)
    current = snapshot(b, a) if reverse else snapshot(a, b)
    attach_rx_history(previous, current)
    return current


def values(graph, side="a", index=0):
    return [v for _, v in graph["edges"][index][side]["rx_history"]]


class RxHistory(unittest.TestCase):
    def test_progressive_weakening_orientation_parallel_ports_and_bounded_samples(self):
        previous = None
        for i in range(11):
            current = snapshot(*devices(f"-{i}.25 dBm"))
            current["observedAt"] = f"2026-12-30T05:{i:02}:00Z"
            unchanged = deepcopy(previous)
            attach_rx_history(previous, current)
            self.assertEqual(previous, unchanged)
            self.assertEqual(len(values(current)), min(i + 1, 8))
            previous = current
        self.assertEqual(values(previous), [-i - 0.25 for i in range(3, 11)])
        reversed_graph = read(previous, reverse=True)
        self.assertEqual(values(reversed_graph, "b")[-2:], [-10.25, 0])
        self.assertEqual(values(reversed_graph, "a"), [-3.5] * 8)
        self.assertEqual(values(reversed_graph, "b", 1), [-8] * 8)
        first = reversed_graph["edges"][0]["a"]["rx_history"][0]
        self.assertEqual(first, ["2026-12-30T05:04:00Z", -3.5])
        json.dumps(reversed_graph, allow_nan=False)

    def test_device_times_follow_the_receiver_after_reordering_with_per_sample_fallback(self):
        first = snapshot(*devices())
        first["nodes"][0]["observed_at"] = "2026-12-30T04:48:00Z"
        first["observedAt"] = "2026-12-30T05:00:00Z"
        # No history on the previous snapshot. Seed each direction from its receiver.
        a, b = devices("-2 dBm")
        b["observed_at"] = "2026-12-30T06:01:00Z"
        current = snapshot(b, a)
        current["observedAt"] = "2026-12-30T06:10:00Z"
        attach_rx_history(first, current)
        edge = current["edges"][0]
        self.assertEqual(
            edge["b"]["rx_history"],
            [["2026-12-30T04:48:00Z", 0], ["2026-12-30T06:10:00Z", -2]],
        )
        self.assertEqual(edge["b"]["rx_history_fallback"], [False, True])
        self.assertEqual(
            edge["a"]["rx_history"],
            [["2026-12-30T05:00:00Z", -3.5], ["2026-12-30T06:01:00Z", -3.5]],
        )
        self.assertEqual(edge["a"]["rx_history_fallback"], [True, False])

        # Removing old measurements must remove their corresponding time labels as well.
        for i in range(8):
            following = snapshot(*devices())
            for node in following["nodes"]:
                node["observed_at"] = f"2026-12-30T07:0{i}:00Z"
            attach_rx_history(current, following)
            current = following
            if i == 6:
                end = current["edges"][0]["a"]
                self.assertEqual(end["rx_history_fallback"], [True] + [False] * 7)
        for side in ("a", "b"):
            end = current["edges"][0][side]
            self.assertEqual(len(end["rx_history"]), 8)
            self.assertNotIn("rx_history_fallback", end)

    def test_missing_or_ambiguous_reading_breaks_only_its_direction(self):
        for raw in ("", "미확인", "1 mW", "-3 to -1 dBm", "-1 dBm, -2 dBm", "NaN dBm"):
            with self.subTest(raw=raw):
                gap = read(read(), raw)
                self.assertNotIn("rx_history", gap["edges"][0]["a"])
                restored = read(gap, "+0.0 dBm")
                self.assertEqual(values(restored), [0])
                self.assertEqual(values(restored, "b"), [-3.5] * 3)

    def test_normalized_rate_and_mac_match_but_speed_transition_restarts(self):
        before = snapshot(*devices())
        before["edges"][0]["a"]["speed"] = "10GFDx"
        after = snapshot(*devices("-3 dBm"))
        after["nodes"][0]["chassis_id"] = "02:00:00:00:00:01"
        after["edges"][0]["a"]["speed"] = "10000FDx"
        attach_rx_history(before, after)
        self.assertEqual(values(after), [0, -3])
        slow = snapshot(*devices("-1 dBm"))
        slow["edges"][0]["a"]["speed"] = "1000FDx"
        attach_rx_history(after, slow)
        self.assertEqual(values(slow), [-1])

    def test_duplicate_chassis_is_never_a_baseline(self):
        graph = snapshot(*devices())
        graph["nodes"][1]["chassis_id"] = "02:00:00:00:00:01"
        attach_rx_history(read(), graph)
        self.assertNotIn("rx_history", graph["edges"][0]["a"])
        self.assertEqual(values(read(graph)), [0])

    def test_replacement_and_scope_change_reset_both_directions(self):
        for change in ("serial", "model", "type", "chassis", "port", "target"):
            with self.subTest(change=change):
                current = snapshot(*devices("-9 dBm"))
                peer = current["edges"][0]["b"]
                if change in ("serial", "model", "type"):
                    peer["optic"][change] = "NEW"
                elif change == "chassis":
                    current["nodes"][1]["chassis_id"] = "020000-000010"
                elif change == "port":
                    peer["port"] = "27"
                    current["nodes"][1]["lldp_observed"].append("27")
                else:
                    current["targets"] += ":2222"
                attach_rx_history(read(), current)
                self.assertEqual(values(current), [-9])
                self.assertEqual(values(current, "b"), [-3.5])

    def test_unmatched_down_failed_or_unidentified_ports_do_not_bridge_a_gap(self):
        for reason in ("one", "conflict", "down", "unit", "serial", "module", "lldp", "error"):
            with self.subTest(reason=reason):
                graph = snapshot(*devices())
                edge = graph["edges"][0]
                end = edge["b"]
                if reason in {"one", "conflict"}:
                    edge["state"] = reason
                elif reason == "down":
                    end["link"] = "Down"
                elif reason == "unit":
                    graph["nodes"][1]["chassis_id"] = ""
                elif reason == "serial":
                    end["optic"]["serial"] = "unknown"
                elif reason == "module":
                    end["optic_error"] = "지빅 상세 조회 실패"
                elif reason == "lldp":
                    graph["nodes"][1]["lldp_observed"].remove("25")
                else:
                    graph["nodes"][1]["error"] = "timeout"
                attach_rx_history(read(), graph)
                self.assertNotIn("rx_history", edge["a"])
                self.assertNotIn("rx_history", edge["b"])
                self.assertEqual(values(read(graph)), [0])


class RxJobHistory(unittest.TestCase):
    def setUp(self):
        self.jobs = Jobs(self.enterContext(tempfile.TemporaryDirectory()))
        self.targets = "192.0.2.1\n192.0.2.2"
        self.account = {"username": "operator", "password": "fixture-secret"}
        self._run("session.open", **self.account)
        self.addCleanup(self._run, "session.close")

    def _run(self, action, expected="done", **body):
        key = self.jobs.submit(action, body)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.jobs.get(key)
            if job["state"] not in ("running", "queued"):
                self.assertEqual(job["state"], expected, job["error"])
                return job["result"]
            time.sleep(0.01)
        self.fail("Job did not finish")

    def _query(self, expected="done"):
        return self._run("topology.query", expected, targets=self.targets)

    def test_job_reuses_only_last_completed_session_snapshot(self):
        reads = [*devices(), *devices("-1 dBm"), *devices("-2 dBm")]
        with patch("localweb.topology_collect.collect_switch", side_effect=reads) as collect:
            self.assertEqual(values(self._query()), [0])
            self.assertEqual(values(self._query()), [0, -1])
            self.assertEqual(values(self.jobs.topology_snapshot()), [0, -1])
            self._run("session.open", **self.account)
            self.assertIsNone(self.jobs.topology_snapshot())
            self.assertEqual(values(self._query()), [-2])
            self.assertEqual(collect.call_count, 6)
            self.assertFalse(self.jobs.history())

    def test_failed_read_breaks_trend_but_preserves_last_view_and_layout(self):
        reads = [
            *devices("-2 dBm"),
            *devices("-4 dBm"),
            devices("-3 dBm")[0],
            ValueError("collection stopped"),
            *devices("-6 dBm"),
            *devices("-7 dBm"),
        ]
        with patch("localweb.topology_collect.collect_switch", side_effect=reads):
            self._query()
            # A rejected form was never a measurement attempt.
            self._run("topology.query", expected="failed", targets="bad")
            last = deepcopy(self._query())
            self.assertEqual(values(last), [-2, -4])
            self._query("failed")
            self.assertEqual(self.jobs.topology_snapshot(), last)
            self.assertEqual(self.jobs.get(last["jobId"])["result"], last)
            restored = self._query()
            self.assertEqual(values(restored), [-6])
            self.assertEqual(values(restored, "b"), [-3.5])
            self.assertEqual(restored["changes"]["at"], last["observedAt"])
            self.assertEqual(restored["nodes"][0]["layout_key"], last["nodes"][0]["layout_key"])
            self.assertEqual(values(self._query()), [-6, -7])

    def test_cancelled_collection_does_not_bridge_the_gap(self):
        def stop(operations, target, credentials, cancel, **kwargs):
            cancel.set()
            return devices("-4 dBm")[0]

        with patch("localweb.topology_collect.collect_switch", side_effect=devices("-2 dBm")):
            last = deepcopy(self._query())
        with patch("localweb.topology_collect.collect_switch", side_effect=stop) as collect:
            self._query("cancelled")
            self.assertEqual(collect.call_count, 1)
            self.assertEqual(self.jobs.topology_snapshot(), last)
        with patch("localweb.topology_collect.collect_switch", side_effect=devices("-6 dBm")):
            self.assertEqual(values(self._query()), [-6])
