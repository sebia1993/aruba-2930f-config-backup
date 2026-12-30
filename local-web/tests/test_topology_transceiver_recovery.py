"""Exercise inventory conflicts and optical evidence boundaries on the simulated SSH channel."""

import unittest

import test_topology_collect as cli
from localweb.topology_collect import _detail, _optic
from localweb.topology_optics import findings


class InventoryRecovery(unittest.TestCase):
    def setUp(self):
        self.channel = cli.TopologyCollectionTests()
        self.addCleanup(self.channel.doCleanups)
        self.channel.setUp()
        self.channel.bulk()
        self.answers = self.channel.answers

    def test_detail_placeholders_and_product_case_preserve_inventory(self):
        for model in ("j9150d", "N/A", "---", "unknown", "Unsupported", "?", "none", "0000"):
            for batch in (True, False):
                with self.subTest(model=model, batch=batch):
                    detail = cli.DETAIL.replace("J9150D", model).replace("TEST-OPTIC", "---")
                    self.answers[cli.BULK_OPTIC] = detail if batch else "Invalid input: detail"
                    self.answers[cli.OPTIC] = detail
                    device = self.channel.read()
                    port = device["ports"][1]
                    self.assertEqual(device["detail_retries"]["optic"], 0 if batch else 1)
                    self.assertFalse(port["optic_error"])
                    self.assertEqual(port["optic"]["model"], "J9150D")
                    self.assertEqual(port["optic"]["serial"], "TEST-OPTIC")
                    self.assertEqual(port["optic"]["rx"], "-4.93 dBm")

    def test_missing_type_uses_inventory_and_real_conflicts_are_rejected(self):
        self.answers[cli.SUMMARY] = cli.TABLE.replace("J9150D", "j9150d")
        detail = cli.DETAIL.replace("10GbE-SR", "N/A")
        self.answers[cli.BULK_OPTIC] = detail
        port = self.channel.read()["ports"][1]
        self.assertEqual(port["optic"]["type"], "10G-SR")
        self.assertEqual(port["optic"]["model"], "J9150D")
        for mismatch in (
            detail.replace("J9150D", "J9151E"),
            detail.replace("TEST-OPTIC", "TEST-optic"),
        ):
            self.answers[cli.BULK_OPTIC] = self.answers[cli.OPTIC] = mismatch
            port = self.channel.read()["ports"][1]
            self.assertIsNone(port["optic"])
            self.assertIn("서로 다릅니다", port["optic_error"])

    def test_missing_inventory_and_all_placeholders_leave_count_unknown(self):
        self.answers[cli.SUMMARY] = "Invalid input: transceiver"
        self.answers[cli.BULK_OPTIC] = self.answers[cli.OPTIC] = (
            "Transceiver in 1/A1\n Type : N/A\n Model : N/A\n Serial number : N/A"
        )
        port = self.channel.read()["ports"][1]
        self.assertIsNone(port["optic"])
        self.assertTrue(port["optic_error"])
        self.assertEqual(self.channel.written.count(cli.OPTIC), 1)

    def test_empty_inventory_rechecks_only_an_active_optical_port(self):
        self.answers[cli.SUMMARY] = "No transceivers found"
        status = "show interfaces status"
        self.answers[status] = self.answers[status].replace("SFP+     ", "10GbE-SR ")
        for retry in (cli.DETAIL, "No Transceiver found on interface 1/A1"):
            with self.subTest(retry=retry):
                self.channel.written.clear()
                self.answers[cli.OPTIC] = retry
                device = self.channel.read()
                self.assertEqual(device["detail_retries"], {"optic": 1, "lldp": 0})
                self.assertEqual(self.channel.written.count(cli.OPTIC), 1)
                self.assertTrue(any("지빅 목록" in w for w in device["warnings"]))
                port = device["ports"][1]
                if retry == cli.DETAIL:
                    self.assertEqual(port["optic"]["model"], "J9150D")
                else:
                    self.assertIsNone(port["optic"])
                    self.assertTrue(port["optic_error"])


def parsed(fields):
    return _optic(_detail("Transceiver in 49\nType : 10GbE-SR\nModel : J9150D\n" + fields, "49"))


class OpticalEvidence(unittest.TestCase):
    def test_history_never_supplies_current_power_or_alarms(self):
        for boundary in ("Recent errors:", "Recent Alarms:", "Time Stamp:", "Timestamp"):
            with self.subTest(boundary=boundary):
                optic = parsed(
                    f"RX Power Low Alarm : -15 dBm\n {boundary}\n RX Power : -20 dBm\n"
                    " TX Power : -18 dBm"
                )
                self.assertEqual((optic["tx"], optic["rx"]), ("", ""))
                self.assertFalse(findings({"optic": optic}))

    def test_keep_current_zero_and_separate_recent_alarm_from_historical_value(self):
        optic = parsed(
            "RX Power : 0 dBm\nRecent alarms:\n RX Power low alarm\nRecent errors:\n"
            "RX Power : -20 dBm\n Model : OTHER"
        )
        self.assertEqual((optic["rx"], optic["model"]), ("0 dBm", "J9150D"))
        (event,) = findings({"optic": optic})
        self.assertTrue(event["recent"])

    def test_core_cladding_notation_takes_precedence_over_type_inference(self):
        for marking, expected in (
            ("9/125 µm", "SMF"),
            ("9 / 125um", "SMF"),
            ("50/125μm", "MMF"),
            ("62.5/125 um", "MMF"),
        ):
            with self.subTest(marking=marking):
                optic = parsed(f"Transfer distance : 10000m ({marking})")
                self.assertEqual(optic["media_source"], "device")
                self.assertIn(expected, optic["media"])
                self.assertEqual(bool(findings({"optic": optic})), expected == "SMF")

    def test_wrapped_distance_stops_at_unrelated_text(self):
        raw = (
            "Transceiver in 49\nType : 1000LX\nModel : J4859D\n"
            "Transfer distance : 550m (MM),\n  10000m (SM),\n  unrelated text\n"
            "  20000m (SM)\nRX Power : -4 dBm"
        )
        optic = _optic(_detail(raw, "49"))
        self.assertEqual(optic["distance"], "550m (MM), 10000m (SM)")
        self.assertEqual(optic["media"], "멀티모드 (MMF) / 싱글모드 (SMF)")
        self.assertEqual(optic["rx"], "-4 dBm")
