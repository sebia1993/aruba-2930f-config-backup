"""Integration of manual topology snapshots with the shared device slot."""

import json
import tempfile
import time
import unittest
from threading import Event
from unittest.mock import patch

from localweb.jobs import Busy, Jobs

from aruba2930f_backup.models import CollectionFailure, ErrorCode


class TopologyJobsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.jobs = Jobs(temp.name)
        self.account = {"username": "test-operator", "password": "fixture-secret"}
        self.targets = {"targets": "192.0.2.1\n192.0.2.2"}

    def wait(self, key):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            job = self.jobs.get(key)
            if job["state"] not in {"running", "queued"}:
                return job
            time.sleep(0.01)
        self.fail("Job did not finish")

    def login(self):
        self.assertEqual(self.wait(self.jobs.submit("session.open", self.account))["state"], "done")

    def test_no_ssh_before_validation(self):
        job = self.wait(self.jobs.submit("topology.query", self.targets))
        self.assertEqual(job["state"], "failed")
        self.assertIn("SSH", job["error"])
        self.login()
        with patch("localweb.topology_collect.collect_switch") as read:
            for text in [
                "",
                "bad",
                "192.0.2.1\n192.0.2.1:2222",
                "192.0.2.1 1-3",
                "\n".join(f"10.0.{n // 250}.{1 + n % 250}" for n in range(301)),
            ]:
                result = self.wait(self.jobs.submit("topology.query", {"targets": text}))
                self.assertEqual(result["state"], "failed")
            read.assert_not_called()

    def test_manual_only_and_session_bound(self):
        self.login()
        self.jobs.port_view = old_view = {"rows": []}
        calls = []

        def fake(operations, target, credentials, cancel, *, on_progress):
            calls.append(target.ip)
            on_progress("LLDP")
            if len(calls) == 4:
                raise CollectionFailure(ErrorCode.TCP_TIMEOUT, "timer")
            return dict(
                ip=target.ip,
                hostname="SW-" + target.ip[-1],
                ports=[],
                error="",
                model="2930F",
                chassis_id="aabbccdde0" + target.ip[-1].zfill(2),
            )

        with patch("localweb.topology_collect.collect_switch", fake):
            for failed in (0, 1):
                job = self.wait(self.jobs.submit("topology.query", self.targets))
                self.assertEqual(job["state"], "done", job["error"])
                data = job["result"]
                self.assertEqual(len(data["nodes"]), 2)
                self.assertEqual(sum(bool(n["error"]) for n in data["nodes"]), failed)
                self.assertTrue(data["observedAt"])
                self.assertEqual(data["jobId"], self.jobs.monitor_status()["topologyJobId"])
                self.assertEqual(self.jobs.topology_snapshot(), data)
                self.assertNotIn(self.account["password"], json.dumps(data))
                self.jobs.tick_monitor()
                self.assertIs(self.jobs.port_view, old_view)
            self.assertEqual(calls, self.targets["targets"].splitlines() * 2)
            self.assertFalse(self.jobs.history())
            self.wait(self.jobs.submit("session.close", {}))
            self.assertIsNone(self.jobs.topology_snapshot())
            self.assertIsNone(self.jobs.get(job["id"])["result"])

    def test_switch_layout_identity_survives_timeout_but_not_replacement_or_session_change(self):
        self.login()

        def query(chassis):
            response = dict(ip="192.0.2.1", ports=[], error="", chassis_id=chassis, model="2930F")
            with patch("localweb.topology_collect.collect_switch", return_value=response) as read:
                if chassis is None:
                    read.side_effect = CollectionFailure(ErrorCode.TCP_TIMEOUT, "timer")
                job = self.wait(self.jobs.submit("topology.query", {"targets": "192.0.2.1"}))
            self.assertEqual(job["state"], "done", job["error"])
            return job["result"]["nodes"][0]

        original = "020000-000001"
        key = query(original)["layout_key"]
        for chassis in (None, None, "", "unknown", "000000-000000"):
            failed = query(chassis)
            self.assertNotIn("layout_key", failed)
            self.assertEqual(failed["pending_layout_key"], key)
            self.assertNotIn(original, json.dumps(failed))
        self.assertEqual(query("02:00:00:00:00:01")["layout_key"], key)
        query(None)
        replacement = query("020000-000002")
        self.assertNotIn("pending_layout_key", replacement)
        self.assertNotEqual(replacement["layout_key"], key)
        self.login()
        self.assertNotIn("pending_layout_key", query(None))
        self.assertNotEqual(query(original)["layout_key"], key)

    def test_late_cancel_cannot_restore_previous_account_snapshot(self):
        self.login()
        with patch(
            "localweb.topology_collect.collect_switch",
            side_effect=CollectionFailure(ErrorCode.TCP_TIMEOUT, "timeout"),
        ):
            key = self.jobs.submit("topology.query", self.targets)
            self.assertEqual(self.wait(key)["state"], "done")
        dispatch = self.jobs.operations.dispatch

        def late_cancel(action, body, cancel):
            result = dispatch(action, body, cancel)
            cancel.set()
            return result

        with patch.object(self.jobs.operations, "dispatch", late_cancel):
            self.login()
        self.assertIsNone(self.jobs.monitor_status()["topologyJobId"])
        self.assertIsNone(self.jobs.topology_snapshot())
        self.assertIsNone(self.jobs.get(key)["result"])

    def test_cancel_does_not_make_a_second_connection_or_publish_partial_results(self):
        self.login()
        reached, release = Event(), Event()

        def fake(operations, target, credentials, cancel, **kwargs):
            reached.set()
            release.wait(5)
            raise CollectionFailure(ErrorCode.CANCELLED, "cancelled")

        with patch("localweb.topology_collect.collect_switch", side_effect=fake) as read:
            key = self.jobs.submit("topology.query", self.targets)
            try:
                self.assertTrue(reached.wait(3))
                with self.assertRaises(Busy):
                    self.jobs.submit("ports.query", self.targets)
                self.jobs.cancel(key)
            finally:
                release.set()
            self.assertEqual(self.wait(key)["state"], "cancelled")
            self.assertIsNone(self.jobs.topology_snapshot())
            self.assertEqual(read.call_count, 1)
