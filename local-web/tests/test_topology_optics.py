"""Offline power evidence and comparison coverage on synthetic switch output."""

import json
import unittest
from io import BytesIO
from threading import Event
from unittest.mock import Mock

from localweb.topology_collect import _bulk_optics, _detail, _optic, _read_optic
from localweb.topology_export import _export
from localweb.topology_graph import build_graph
from openpyxl import load_workbook
from test_topology_graph import iface, neighbor, switch


def detail(status, port="49"):
    return f"Transceiver in {port}\nType : 10GbE-SR\nStatus\n{status}\n"


def optic(status):
    return _optic(_detail(detail(status), "49"))


def edge(a, b, *, reverse=True):
    other = [neighbor(1, "49")] if reverse else []
    graph = build_graph(
        [switch(1, iface("49", neighbor(2, "25"), **a)), switch(2, iface("25", *other, **b))]
    )
    return graph["edges"][0]


class OpticsTests(unittest.TestCase):
    def test_zero_measurement_and_zero_limit_are_real_values(self):
        a = optic("TX Power : 1.00mW, 0dBm\nTX Power High Warning : -1.5 dBm")
        b = optic("RX Power : -2.30dBm\nRX Power Low Alarm Threshold : 0 dBm")
        self.assertEqual(b["limits"]["rx"]["low_alarm"], 0)
        link = edge({"optic": a}, {"optic": b})
        self.assertEqual(link["state"], "both")
        tx, rx = link["findings"]
        self.assertEqual((tx["side"], tx["code"], tx["level"]), ("a", "tx", "warning"))
        self.assertIn("0 dBm", tx["message"])
        self.assertIn("-1.5 dBm", tx["message"])
        self.assertEqual((rx["side"], rx["code"], rx["level"]), ("b", "rx", "alarm"))
        self.assertIn("-2.30 dBm", rx["message"])
        self.assertFalse(rx.get("recent"))

    def test_ambiguous_power_is_unknown_in_graph_and_workbook_but_zero_stays_numeric(self):
        a = optic("RX Power : > -8dBm\nRX Power Low Warning : -7 dBm\nTX Power : 1.0mW, 0dBm")
        b = optic("RX Power : -8dBm, -3dBm\nRX Power Low Alarm : -5dBm\nTX Power : 0mW")
        graph = build_graph(
            [
                switch(1, iface("49", neighbor(2, "25"), optic=a)),
                switch(2, iface("25", neighbor(1, "49"), optic=b)),
            ]
        )
        graph["observedAt"] = "2026-12-30T00:00:00Z"
        link = graph["edges"][0]
        self.assertFalse(link["findings"])
        for side in ("a", "b"):
            self.assertEqual(link[side]["optic"]["rx"], "미확인")
            self.assertNotIn("limits", link[side]["optic"])
        book = load_workbook(BytesIO(_export(graph, graph["edges"])))
        self.addCleanup(book.close)
        sheet = book["포트"]
        titles = [cell.value for cell in sheet[1]]
        for row, unit in ((sheet[2], "dBm"), (sheet[3], "mW")):
            rx, tx = row[titles.index("수신 RX")], row[titles.index("송신 TX")]
            self.assertEqual((rx.value, rx.data_type), ("미확인", "s"))
            self.assertEqual((tx.value, tx.data_type), (0, "n"))
            self.assertIn(unit, tx.number_format)

    def test_no_guessing_from_missing_ambiguous_or_non_dbm_values(self):
        for sample in (
            "RX Power : -55 dBm",
            "RX Power Low Alarm : -5 dBm",
            "RX Power : 0.04mW\nRX Power Low Alarm : -5 dBm",
            "RX Power : -8dBm\nRX Power Low Warning : -7",
            "RX Power : > -8dBm\nRX Power Low Warning : -7 dBm",
            "RX Power : -8dBm, -3dBm\nRX Power Low Warning : -7 dBm",
            "RX Power : -8dBm\nRX Power Low Warning : -8 dBm",
            "RX Power : -8dBm\nRX Power Low Warning : -3 dBm\nRX Power Low Warning : -6 dBm",
            "RX Power : -8dBm\nRX Power Low Warning : -3 dBm\nRX Power Low Alarm : -2 dBm",
            "TX Power : 1dBm\nTX Power High Warning : 0 dBm\nTX Power Low Alarm : 3 dBm",
            "TX Power : -inf\nTX Power Low Warning : -12 dBm",
        ):
            with self.subTest(sample=sample):
                self.assertFalse(edge({"optic": optic(sample)}, {}).get("findings"))

    def test_alarm_precedes_warning_and_other_direction_stays_independent(self):
        module = optic(
            "TX Power : +1.2 dBm\nTX Power High Alarm : +1dBm\nTX Power High Warning : 0 dBm\n"
            "RX Power : -12 dBm\nRX Power Low Warning : -10 dBm\nRX Power Low Alarm : -15 dBm"
        )
        findings = edge({"optic": module}, {}, reverse=False)["findings"]
        self.assertCountEqual(
            [(f["code"], f["level"]) for f in findings], [("tx", "alarm"), ("rx", "warning")]
        )

    def test_recent_history_is_never_reported_as_current_and_stops_at_section_end(self):
        module = optic(
            "RX Power : -2dBm\nRecent Alarms:\n Rx power low alarm\n RX power low warning\n"
            " Tx bias high alarm\nRecent errors:\n Tx power high alarm\nPrivate field : hide-me"
        )
        self.assertNotIn("limits", module)
        report = build_graph([switch(1, iface("49", optic=module, lldp_status="error"))])
        self.assertNotIn("hide-me", json.dumps(report))
        findings = report["issues"][0]["findings"]
        self.assertEqual([f["level"] for f in findings], ["alarm"])
        for finding in findings:
            self.assertEqual(finding["code"], "rx")
            self.assertTrue(finding["recent"])
            self.assertIn("이력", finding["message"])

    def test_bulk_and_fallback_bind_limits_and_history_to_one_physical_port(self):
        first = detail(
            "RX Power : -9 dBm\nRX Power Low Warning : -8 dBm\nRecent Alarms:\nRx power low warning"
        )
        second = detail("RX Power : -15 dBm", "50")
        ports = dict.fromkeys(("49", "50"), ("Up", "10G", "SFP+"))
        result, pending = _bulk_optics(first + second, ports, {"49": {}, "50": {}})
        self.assertFalse(pending)
        session = Mock()
        session.read_topology.return_value = first
        cancel = Event()
        single, error = _read_optic(session, "49", {}, cancel)
        session.read_topology.assert_called_once_with("detail", cancel, port="49")
        self.assertFalse(error)
        self.assertEqual(result["49"], single)
        findings = edge({"optic": single}, {"optic": result["50"]})["findings"]
        self.assertEqual({f["side"] for f in findings}, {"a"})
        self.assertEqual({bool(f.get("recent")) for f in findings}, {False, True})

    def test_invalid_rx_limit_keeps_tx_and_historical_errors_do_not_supply_limits(self):
        module = optic(
            "TX Power : 1.1 dBm\nTX Power High Warning : 0.8 dBm\n"
            "RX Power : -4 dBm\nRX Power Low Warning : -5 dBm\nRX Power Low Alarm : -3 dBm"
        )
        self.assertEqual(set(module["limits"]), {"tx"})
        self.assertEqual([f["code"] for f in edge({"optic": module}, {})["findings"]], ["tx"])
        past = optic("RX Power : -6 dBm\nRecent errors:\nRX Power Low Warning : -5 dBm")
        self.assertNotIn("limits", past)

    def test_only_confirmed_known_speed_and_type_differences(self):
        a = {"speed": "10GFDx", "optic": {"type": "10G-SR"}}
        b = {"speed": "1000FDx", "optic": {"type": "1G-SX"}}
        link = edge(a, b)
        self.assertEqual(link["state"], "both")
        self.assertEqual({f["code"] for f in link["findings"]}, {"speed", "optic"})
        self.assertFalse(edge(a, b, reverse=False).get("findings"))
        self.assertFalse(
            edge(a, {"speed": "10000FDx", "optic": {"type": "unknown"}}).get("findings")
        )
        self.assertFalse(edge(a, {"speed": "1000FDx", "link": "Down"}).get("findings"))
        self.assertFalse(edge(a, {"speed": "auto"}).get("findings"))
        up = {"speed": "1G", "optic": {"type": "1G-BX-U"}}
        down = {"speed": "1000M", "optic": {"type": "1G-BX-D"}}
        self.assertFalse(edge(up, down).get("findings"))

    def test_disputed_link_preserves_lldp_conflict_without_cross_port_inference(self):
        graph = build_graph(
            [
                switch(1, iface("1", neighbor(2, "3"), speed="1G"), iface("2")),
                switch(2, iface("3", neighbor(1, "2"), speed="10G")),
            ]
        )
        link = graph["edges"][0]
        self.assertEqual(link["state"], "conflict")
        self.assertEqual([f["code"] for f in link["findings"]], ["lldp"])
        self.assertIn(link["reason"], link["findings"][0]["message"])

    def test_observation_coverage_rejects_missing_failed_and_ambiguous_metadata(self):
        missing = iface("9")
        del missing["lldp_status"]
        graph = build_graph(
            [
                switch(
                    1,
                    iface("1", neighbor(2, "3")),
                    iface("2", link="Down"),
                    iface("3", lldp_status="error"),
                    iface("4", neighbor(2, ""), lldp_status="ok"),
                    iface("5", neighbor(2, "9"), neighbor(2, "7"), lldp_status="multiple"),
                    iface("6", lldp_status="ok"),
                    iface("7", neighbor(2, "unmapped")),
                    iface("8", lldp_error="LLDP 이웃 조회 실패"),
                    missing,
                ),
                switch(2, iface("3", neighbor(1, "1"))),
                switch(3, iface("1"), error="SSH 접속 실패"),
            ]
        )
        self.assertEqual([n["lldp_observed"] for n in graph["nodes"]], [["1", "2"], ["3"], []])


if __name__ == "__main__":
    unittest.main()
