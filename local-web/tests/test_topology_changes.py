"""Compare only comparable port observations in the current SSH session."""

import unittest
from copy import deepcopy

from localweb.topology_changes import compare
from localweb.topology_graph import build_graph
from test_topology_graph import iface, neighbor, switch


def snapshot(*devices):
    return {
        **build_graph(devices),
        "targets": "\n".join(d["ip"] for d in devices),
        "observedAt": "2026-12-30T05:00:00Z",
    }


def pair():
    return snapshot(
        switch(1, iface("1", neighbor(2, "2"), speed="10G", optic={"model": "SR", "rx": "0 dBm"})),
        switch(2, iface("2", neighbor(1, "1"))),
    )


class Changes(unittest.TestCase):
    def test_no_baseline_and_scope_change(self):
        graph = pair()
        self.assertEqual(compare(None, graph)["state"], "first")
        self.assertEqual(compare(graph, snapshot(switch(1)))["state"], "scope")

    def test_orientation_port_identity_and_noise(self):
        before = pair()
        after = deepcopy(before)
        after["targets"] = "\n".join(reversed(after["targets"].splitlines()))
        edge = after["edges"][0]
        edge["a"]["optic"]["rx"] = "-1 dBm"
        edge["a"], edge["b"] = edge["b"], edge["a"]
        edge["id"] = "link-9"
        self.assertFalse(compare(before, after)["items"])
        edge["b"]["optic"]["model"] = "LR"
        result = compare(before, after)["items"]
        self.assertEqual([("changed", "link-9")], [(r["kind"], r["edge"]) for r in result])
        self.assertIn("SR → LR", result[0]["message"])

    def test_loss_of_an_observation_is_not_deletion(self):
        for second in (
            switch(2, error="timeout"),
            switch(2),
            switch(2, iface("2", lldp_status="error")),
            switch(2, iface("2", lldp_status="multiple")),
        ):
            after = snapshot(switch(1, iface("1")), second)
            self.assertEqual(compare(pair(), after)["items"][0]["kind"], "unknown")
            self.assertEqual(compare(after, pair())["items"][0]["kind"], "unknown")
        after = snapshot(switch(1, iface("1")), switch(2, iface("2")))
        self.assertEqual(compare(pair(), after)["items"][0]["kind"], "removed")
        self.assertEqual(compare(after, pair())["items"][0]["kind"], "added")

    def test_failed_target_discovered_again_by_chassis_is_not_a_new_external_link(self):
        source = switch(1, iface("1", neighbor(2, "2")))
        before = snapshot(source, switch(2, iface("2", neighbor(1, "1"))))
        after = snapshot(source, switch(2, error="timeout", chassis_id=""))
        for older, newer in ((before, after), (after, before)):
            self.assertEqual([r["kind"] for r in compare(older, newer)["items"]], ["unknown"])

    def test_port_failure_is_not_a_change_in_lldp_confidence(self):
        current = snapshot(
            switch(1, iface("1", neighbor(2, "2"))), switch(2, iface("2", lldp_status="error"))
        )
        self.assertEqual(compare(pair(), current)["items"][0]["kind"], "unknown")

    def test_external_neighbor_order_and_parallel_links(self):
        first = iface("1", neighbor(2, "A"))
        second = iface("2", neighbor(2, "B"))
        third = iface("3", neighbor(3, "A"))
        before = snapshot(switch(1, first, second, third))
        after = snapshot(switch(1, third, first, second))
        self.assertFalse(compare(before, after)["items"])
        later = snapshot(switch(1, third, first, iface("2")))
        items = compare(before, later)["items"]
        self.assertEqual(["removed"], [r["kind"] for r in items])
        self.assertIn("SW-1 · 2", items[0]["name"])

    def test_reduced_confidence_and_loss_of_signal_data(self):
        before = pair()
        after = deepcopy(before)
        after["edges"][0]["a"]["optic"] = None
        self.assertEqual(compare(before, after)["items"][0]["kind"], "unknown")
        after = deepcopy(before)
        after["edges"][0]["state"] = "conflict"
        self.assertIn("정보 불일치", compare(before, after)["items"][0]["message"])
        after["nodes"][0]["error"] = "timeout"
        self.assertEqual(compare(before, after)["items"][0]["kind"], "unknown")

    def test_failed_lldp_is_not_an_observed_empty_network(self):
        empty = snapshot(switch(1, iface("1"), iface("2")))
        failed = snapshot(
            switch(1, iface("1", lldp_status="error"), iface("2", lldp_status="error"))
        )
        mixed = snapshot(switch(1, iface("1"), iface("2", lldp_status="error")))
        self.assertEqual(compare(empty, empty)["state"], "ok")
        for graph, count in ((failed, 0), (mixed, 1)):
            self.assertEqual(graph["nodes"][0]["lldp_read"], count)
            self.assertEqual(graph["nodes"][0]["lldp_total"], 2)
            for older, newer in ((empty, graph), (graph, empty), (graph, graph)):
                self.assertEqual(compare(older, newer)["state"], "partial")
                self.assertFalse(compare(older, newer)["items"])

    def test_mac_port_and_rate_formats_without_conflating_opaque_ids_or_duplex(self):
        def graph(port, speed, kind="mac-address"):
            return snapshot(switch(1, iface("1", neighbor(2, port, port_type=kind), speed=speed)))

        spaced, colon = "02 00 00 00 11 22", "02:00:00:00:11:22"
        before = graph(spaced, "10GFDx")
        for rate in ("10000FDx", "10000MFDx", "10gfdx"):
            self.assertFalse(compare(before, graph(colon, rate))["items"])
        for rate in ("10000HDx", "1000FDx"):
            self.assertIn("속도", compare(before, graph(colon, rate))["items"][0]["message"])
        opaque = compare(graph(spaced, "10G", "local"), graph(colon, "10G", "local"))
        self.assertCountEqual([r["kind"] for r in opaque["items"]], ["added", "removed"])

    def test_one_sided_reporter_change_and_failure(self):
        old = snapshot(switch(1, iface("49", neighbor(2, "25"))), switch(2, iface("25")))
        new = snapshot(switch(1, iface("49")), switch(2, iface("25", neighbor(1, "49"))))
        (change,) = compare(old, new)["items"]
        self.assertEqual(change["kind"], "changed")
        self.assertIn("SW-1 · 49 → SW-2 · 25", change["message"])
        failed = snapshot(
            switch(1, iface("49", lldp_status="error")), switch(2, iface("25", neighbor(1, "49")))
        )
        self.assertEqual(compare(old, failed)["items"][0]["kind"], "unknown")

    def test_inventory_warning_does_not_hide_copper_lldp_changes(self):
        old = snapshot(switch(1, iface("1", neighbor(2, "5"), medium="copper")))
        new = snapshot(switch(1, iface("1", medium="copper"), warnings=["지빅 목록 조회 실패"]))
        self.assertEqual(compare(old, new)["items"][0]["kind"], "removed")
        self.assertEqual(compare(new, old)["items"][0]["kind"], "added")
        new["nodes"][0]["lldp_observed"] = []
        self.assertEqual(compare(old, new)["items"][0]["kind"], "unknown")

    def test_same_external_mac_with_mixed_separators_remains_a_dispute(self):
        def snapshot_with(second):
            return snapshot(
                switch(
                    1,
                    iface("1", neighbor(2, "02 00 00 00 11 22", port_type="mac-address")),
                    iface("2", neighbor(2, second, port_type="mac-address")),
                )
            )

        before = snapshot_with("02 00 00 00 11 22")
        after = snapshot_with("02:00:00:00:11:22")
        self.assertEqual([e["state"] for e in after["edges"]], ["conflict", "conflict"])
        self.assertEqual(after["edges"][1]["b"]["port"], "02:00:00:00:11:22")
        self.assertFalse(compare(before, after)["items"])
