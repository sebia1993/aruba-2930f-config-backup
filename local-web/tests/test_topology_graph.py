"""Topology evidence must come from one set of read-only observations."""

import json
import unittest
from copy import deepcopy

from localweb.topology_graph import build_graph


def switch(n, *ports, **extra):
    return {
        "ip": f"192.0.2.{n}",
        "hostname": f"SW-{n}",
        "chassis_id": f"020000-0000{n:02x}",
        "model": "2930F",
        "ports": list(ports),
        "error": "",
        **extra,
    }


def neighbor(n, port, **extra):
    return {
        "chassis_id": f"02:00:00:00:00:{n:02X}",
        "chassis_type": "mac-address",
        "port_id": port,
        "port_type": "local",
        "system_name": f"SW-{n}",
        "system_capabilities_enabled": ["bridge"],
        **extra,
    }


def iface(name, *neighbors, **extra):
    return {
        "interface": name,
        "link": "Up",
        "medium": "unknown",
        "speed": "",
        "optic": None,
        "lldp_status": "ok" if neighbors else "empty",
        "neighbors": list(neighbors),
        **extra,
    }


class TopologyGraphTests(unittest.TestCase):
    def test_reciprocal_parallel_links_bind_their_own_optics_and_preserve_vsf(self):
        sr = {"type": "10G-SR", "model": "J9150D", "rx": "-0.2 dBm"}
        a = switch(
            1,
            iface("1/1", neighbor(2, "A1"), optic=sr, medium="fiber"),
            iface("2/1", neighbor(2, "A2"), medium="copper", speed="1G"),
        )
        b = switch(
            2,
            iface("A2", neighbor(1, "2/1"), medium="copper", speed="1G"),
            iface("A1", neighbor(1, "1/1"), optic={**sr, "rx": "-3 dBm"}, medium="fiber"),
        )
        before = deepcopy([a, b])
        graph = build_graph([a, b])
        self.assertEqual([a, b], before)
        self.assertEqual(len(graph["nodes"]), 2)
        self.assertFalse(graph["issues"])
        self.assertEqual(len({e["id"] for e in graph["edges"]}), 2)
        first, second = graph["edges"]
        self.assertEqual((first["state"], second["state"]), ("both", "both"))
        self.assertEqual((first["a"]["port"], first["b"]["port"]), ("1/1", "A1"))
        self.assertEqual((second["a"]["port"], second["b"]["port"]), ("2/1", "A2"))
        self.assertEqual(first["a"]["optic"]["rx"], "-0.2 dBm")
        self.assertEqual(first["b"]["optic"]["rx"], "-3 dBm")
        self.assertEqual((first["label"], second["label"]), ("10G-SR", "1G UTP"))
        self.assertEqual(graph, build_graph([a, b]))
        json.dumps(graph)

    def test_mac_port_ids_require_matching_local_ids_not_descriptions(self):
        a = switch(
            1,
            iface(
                "1/A1",
                neighbor(2, "02 00 00 01 00 04", port_type="mac-address", port_description="25"),
            ),
        )
        b = switch(
            2,
            iface("25", link="Down"),
            iface("2/4", neighbor(1, "1/a1"), port_id="0200.0001.0004", port_type="mac-address"),
        )
        (edge,) = build_graph([a, b])["edges"]
        self.assertEqual(edge["state"], "both")
        self.assertEqual(edge["b"]["port"], "2/4")
        b["ports"][1]["port_id"] = ""
        graph = build_graph([a, b])
        self.assertNotIn("both", {e["state"] for e in graph["edges"]})
        self.assertNotIn("25", [e["b"]["port"] for e in graph["edges"]])

    def test_failed_target_matches_management_address_without_reusing_old_optic(self):
        a = switch(
            1,
            iface(
                "49",
                neighbor(2, "25", management_addresses=["192.0.2.2"]),
                medium="fiber",
                optic={"type": "10G-LR"},
            ),
        )
        b = switch(
            2,
            iface("25", neighbor(1, "49"), optic={"model": "stale"}),
            chassis_id="",
            hostname="",
            error="SSH 접속 실패",
        )
        graph = build_graph([a, b])
        self.assertEqual(len(graph["nodes"]), 2)
        (edge,) = graph["edges"]
        self.assertEqual((edge["state"], edge["label"]), ("one", "10G-LR"))
        self.assertEqual((edge["b"]["node"], edge["b"]["port"]), (b["ip"], "25"))
        self.assertIsNone(edge["b"]["optic"])
        self.assertIn("SSH", edge["reason"])
        self.assertNotIn("stale", json.dumps(graph))

    def test_two_disagreeing_observations_show_one_warning_with_both_claims(self):
        a = switch(1, iface("24", neighbor(2, "24")), iface("23"))
        b = switch(2, iface("24", neighbor(1, "23")))
        for order in ([a, b], [b, a]):
            with self.subTest(order=order):
                (edge,) = build_graph(order)["edges"]
                self.assertEqual(edge["state"], "conflict")
                self.assertIn("23", edge["reason"])
                self.assertIn("24", edge["reason"])
                self.assertIn("SW-1", edge["reason"])
                self.assertIn("SW-2", edge["reason"])

    def test_separate_claims_on_different_port_pairs_are_not_merged(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "3")), iface("2")),
                switch(2, iface("3"), iface("4", neighbor(1, "2"))),
            ]
        )
        self.assertEqual([e["state"] for e in graph["edges"]], ["one", "one"])

    def test_disputed_destination_never_confirms_any_claim(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(3, "3"))),
                switch(2, iface("2", neighbor(3, "3"))),
                switch(3, iface("3", neighbor(1, "1"))),
            ]
        )
        self.assertEqual([e["state"] for e in graph["edges"]], ["conflict", "conflict"])

    def test_multiple_neighbors_are_issues_and_never_duplicate_confirmed_links(self):
        a = switch(1, iface("49", neighbor(2, "25"), neighbor(3, "1"), lldp_status="multiple"))
        b = switch(2, iface("25", neighbor(1, "49")))
        graph = build_graph([a, b])
        (issue,) = graph["issues"]
        self.assertEqual(issue["interface"], "49")
        self.assertEqual({n["name"] for n in issue["neighbors"]}, {"SW-2", "SW-3"})
        self.assertEqual([e["state"] for e in graph["edges"]], ["one"])

    def test_unknown_media_and_distinct_empty_and_failed_lldp(self):
        a = switch(
            1,
            iface("1", neighbor(2, "3")),
            iface("2"),
            iface("3", neighbor(3, "1"), lldp_status="error"),
            iface("4", link="Down", optic={"type": "1G-SX"}),
            iface("5", link="Down"),
        )
        graph = build_graph([a])
        (edge,) = graph["edges"]
        self.assertEqual(edge["label"], "매체 미확인")
        issues = {i["interface"]: i for i in graph["issues"]}
        self.assertIn("없", issues["2"]["reason"])
        self.assertIn("실패", issues["3"]["reason"])
        self.assertEqual(issues["4"]["endpoint"]["optic"]["type"], "1G-SX")
        self.assertNotIn("5", issues)

    def test_access_points_endpoints_and_external_switches_keep_their_roles(self):
        ap = neighbor(
            2,
            "eth0",
            system_name="회의실",
            system_capabilities_enabled=["bridge", "wlan-access-point"],
        )
        phone = neighbor(3, "eth1", system_capabilities_enabled=["bridge", "telephone"])
        bridge = neighbor(4, "1", system_name="AP-535", system_description="Aruba 2930F Switch")
        other = neighbor(5, "1", system_name="AP-1", system_capabilities_enabled=[])
        model = neighbor(6, "eth0", model="AP-535")
        a = switch(
            1, *(iface(str(i), peer) for i, peer in enumerate([ap, phone, bridge, other, model], 1))
        )
        graph = build_graph([a])
        self.assertEqual(
            [n["kind"] for n in graph["nodes"]],
            ["switch", "ap", "endpoint", "switch", "endpoint", "ap"],
        )
        self.assertTrue(all(n["external"] for n in graph["nodes"][1:]))
        for e in graph["edges"]:
            self.assertEqual((e["state"], e["a"]["node"]), ("one", a["ip"]))
            self.assertIsNone(e["b"]["optic"])

    def test_chassis_collision_and_name_only_evidence_are_not_authoritative(self):
        a = switch(1, iface("1", neighbor(2, "2")))
        b = switch(2, iface("2"))
        c = switch(3, iface("3"), chassis_id=b["chassis_id"])
        graph = build_graph([a, b, c])
        self.assertFalse(graph["edges"])
        self.assertIn("중복", graph["issues"][0]["reason"])
        a["ports"][0]["neighbors"][0]["chassis_id"] = ""
        graph = build_graph([a, b])
        self.assertFalse(graph["edges"])
        self.assertTrue(graph["issues"])

    def test_unresolved_identity_conflicts_are_actionable_without_guessing_links(self):
        for peer, other in (
            (neighbor(3, "25", management_addresses=["192.0.2.2"]), [switch(2)]),
            (neighbor(2, "25"), [switch(2), switch(3, chassis_id=switch(2)["chassis_id"])]),
            (neighbor(2, "25"), [switch(2, iface("1", port_id="25"), iface("2", port_id="25"))]),
            (neighbor(1, "49"), []),
            (
                neighbor(2, "25", management_addresses=["192.0.2.2", "192.0.2.3"]),
                [switch(2), switch(3)],
            ),
        ):
            with self.subTest(peer=peer, other=other):
                graph = build_graph([switch(1, iface("49", peer)), *other])
                self.assertEqual(graph["edges"], [])
                issue = graph["issues"][0]
                (finding,) = issue["findings"]
                self.assertEqual(finding["code"], "lldp")
                self.assertEqual(finding["message"], issue["reason"])
                self.assertEqual(issue["endpoint"]["port"], "49")
                json.dumps(graph)

    def test_incomplete_lldp_is_not_an_identity_conflict(self):
        device = switch(
            1,
            iface("1"),
            iface("2", neighbor(2, "")),
            iface("3", neighbor(2, "1", chassis_id="")),
            iface("4", lldp_status="error", lldp_error="LLDP 조회 실패"),
        )
        graph = build_graph([device])
        self.assertEqual(len(graph["issues"]), 4)
        self.assertFalse(any(i["findings"] for i in graph["issues"]))

    def test_unknown_management_address_does_not_steal_a_known_switch(self):
        a = switch(1, iface("49", neighbor(3, "25", management_addresses=["192.0.2.2"])))
        b = switch(2, iface("25", optic={"type": "10G-LR"}))
        graph = build_graph([a, b])
        self.assertFalse(graph["edges"])
        self.assertIn("불일치", graph["issues"][0]["reason"])

    def test_unsupported_reverse_port_id_conflicts_with_explicit_local_advertisement(self):
        graph = build_graph(
            [
                switch(1, iface("1/A1", neighbor(2, "49"), port_id="25", port_type="local")),
                switch(2, iface("49", neighbor(1, "77"), port_id="49", port_type="local")),
            ]
        )
        self.assertEqual({edge["state"] for edge in graph["edges"]}, {"conflict"})
        self.assertIn("77", graph["edges"][0]["reason"])

    def test_alias_is_not_a_physical_port_without_a_matching_advertisement(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "2", port_type="interface-alias"))),
                switch(2, iface("2", neighbor(1, "1"), optic={"type": "10G-SR"})),
            ]
        )
        self.assertNotIn("both", {edge["state"] for edge in graph["edges"]})
        self.assertIsNone(graph["edges"][0]["b"]["optic"])

    def test_empty_inventory_and_unreachable_targets(self):
        graph = build_graph([])
        self.assertEqual((graph["nodes"], graph["edges"], graph["issues"]), ([], [], []))
        graph = build_graph([switch(1, error="SSH 오류")])
        self.assertEqual(graph["nodes"][0]["error"], "SSH 오류")
        self.assertEqual(graph["edges"], [])

    def test_distinct_vsf_port_id_and_physical_port_on_the_same_device(self):
        graph = build_graph(
            [
                switch(
                    1,
                    iface("1/A1", neighbor(2, "49"), port_id="25", port_type="local"),
                    iface("25", port_id="123", port_type="local", link="Down"),
                ),
                switch(2, iface("49", neighbor(1, "25"), port_id="49", port_type="local")),
            ]
        )
        (edge,) = graph["edges"]
        self.assertEqual(
            (edge["state"], edge["a"]["port"], edge["a"]["port_id"]), ("both", "1/A1", "25")
        )

    def test_speed_is_presented_in_short_form_without_losing_duplex(self):
        (edge,) = build_graph(
            [switch(1, iface("2", neighbor(2, "2"), speed="1000FDx", medium="copper"))]
        )["edges"]
        self.assertEqual(edge["label"], "1G UTP")
        self.assertEqual(edge["a"]["speed"], "1000FDx")

    def test_different_peer_on_an_observed_remote_port_is_a_conflict(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "2"))),
                switch(2, iface("2", neighbor(3, "3"))),
            ]
        )
        self.assertEqual([e["state"] for e in graph["edges"]], ["conflict", "conflict"])

    def test_ambiguous_port_id_cannot_supply_neighbor_optic(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "25"))),
                switch(2, iface("A1", port_id="25"), iface("A2", port_id="25")),
            ]
        )
        self.assertFalse(graph["edges"])
        self.assertIn("중복", graph["issues"][0]["reason"])

    def test_managed_address_alone_does_not_confirm_chassis_identity(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "2", management_addresses=["192.0.2.2"]))),
                switch(2, iface("2", neighbor(1, "1")), chassis_id=""),
            ]
        )
        (edge,) = graph["edges"]
        self.assertEqual(edge["state"], "one")
        self.assertIn("관리 주소", edge["reason"])

    def test_local_chassis_that_looks_like_a_mac_retains_its_subtype(self):
        device = switch(1, chassis_id="020000000001", chassis_type="local")
        (node,) = build_graph([device])["nodes"]
        self.assertEqual(node["chassis_type"], "local")

    def test_duplicate_names_are_disambiguated_by_id_and_click_target(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(3, "1", system_name="동일 이름"))),
                switch(2, iface("1", link="Down"), hostname="동일 이름"),
                switch(3, iface("1", neighbor(1, "1")), hostname="동일 이름"),
            ]
        )
        (edge,) = graph["edges"]
        self.assertEqual((edge["state"], edge["b"]["node"]), ("both", "192.0.2.3"))

    def test_unmatched_self_claim_is_reported_as_conflict_issue_not_self_edge(self):
        graph = build_graph(
            [switch(1, iface("1", neighbor(1, "1", port_type="interface-alias"), port_id="1"))]
        )
        self.assertEqual(graph["edges"], [])
        self.assertEqual(len(graph["issues"]), 1)

    def test_two_ports_targeting_same_port_on_failed_switch_conflict(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "49")), iface("2", neighbor(2, "49"))),
                switch(2, error="SSH 연결 실패"),
            ]
        )
        self.assertEqual({edge["state"] for edge in graph["edges"]}, {"conflict"})


if __name__ == "__main__":
    unittest.main()
