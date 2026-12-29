"""Replay anonymized switch captures without an SSH server or network."""

import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from replay_topology import main
from test_topology_collect import (
    BULK_OPTIC,
    DETAIL,
    HEADER,
    LLDP_SUMMARY,
    LLDP_TABLE,
    LOCAL,
    NEIGHBOR,
    OPTIC,
    OWN,
    PEER,
    SUMMARY,
    TABLE,
)
from verify_http_ssh import interface_status_table

ALL = PEER + ",2/48"


def capture(n=1, *, omit=(), override=None):
    remote = 3 - n
    status = interface_status_table([("1/A1", "upstream", "Up"), ("2/48", "", "Down")])
    local = LOCAL.replace("00 01", f"00 0{n}").replace("25 ", "49 " if n == 2 else "25 ")
    neighbor = NEIGHBOR.replace("00 02", f"00 0{remote}").replace("192.0.2.2", "198.51.100.91")
    if n == 2:
        neighbor = neighbor.replace("49", "25")
    answers = {
        "show version": "Aruba 2930F JL255A",
        "show modules": "Chassis: Aruba 2930F JL255A",
        "show system information": "System Name : private-switch",
        "show interfaces status": "\n".join(status),
        OWN: local,
        SUMMARY: TABLE,
        BULK_OPTIC: DETAIL.replace("Recent alarms:", "RX Power Low Alarm : -4 dBm\nRecent alarms:"),
        LLDP_SUMMARY: LLDP_TABLE,
        ALL: HEADER + neighbor,
        **(override or {}),
    }
    return (
        "".join(f"SW{n}# {cmd}\r\n{body}\r\n" for cmd, body in answers.items() if cmd not in omit)
        + f"SW{n}#\r\n"
    )


class ReplayTests(unittest.TestCase):
    def run_files(self, *traces):
        with tempfile.TemporaryDirectory() as root:
            files = []
            for i, trace in enumerate(traces):
                path = Path(root) / f"hidden-name-{i}.txt"
                path.write_text(trace, encoding="utf-8-sig")
                files.append(path)
            output = StringIO()
            with (
                patch("socket.socket", side_effect=AssertionError("network")),
                redirect_stdout(output),
            ):
                result = main(files)
            self.assertCountEqual(Path(root).iterdir(), files)
            for secret in (
                "private-switch",
                "hidden-name",
                "TEST-OPTIC",
                "198.51.100.91",
                "192.0.2.",
                "02 00 00",
                "private-id",
            ):
                self.assertNotIn(secret, output.getvalue())
            return result, output.getvalue()

    def test_two_switches_and_coverage(self):
        status, report = self.run_files(capture(), capture(2))
        self.assertEqual(status, 0, report)
        self.assertIn("양쪽 확인 · SW1/1/A1 ↔ SW2/1/A1", report)
        self.assertIn("규격 10G-SR / 10G-SR", report)
        self.assertIn("확인 필요 2 · 최근 이력 2", report)
        self.assertIn("TX/RX(dBm) 1/1", report)
        self.assertIn("기준 TX/RX 0/1", report)
        self.assertIn("개별 지빅 0 · LLDP 0", report)

    def test_fallback_reads_only_recorded_individual_output(self):
        status, report = self.run_files(
            capture(
                override={
                    BULK_OPTIC: "Invalid input: detail",
                    OPTIC: DETAIL,
                    ALL: "Invalid input: range",
                    PEER: HEADER + NEIGHBOR,
                    LLDP_SUMMARY + " 2/48": HEADER + "No neighbors found.",
                }
            )
        )
        self.assertEqual(status, 0, report)
        self.assertIn("개별 지빅 1 · LLDP 2", report)
        self.assertIn("한쪽 확인", report)
        self.assertIn("기준 TX/RX 0/0", report)

    def test_lldp_line_limit_requires_recorded_port_replies(self):
        large = HEADER + NEIGHBOR + " observation\n" * 10_000
        status, report = self.run_files(capture(override={ALL: large}))
        self.assertEqual(status, 1, report)
        self.assertIn("개별 지빅 0 · LLDP 2", report)
        self.assertIn("응답 누락 · " + PEER, report)
        self.assertIn("응답 누락 · " + LLDP_SUMMARY + " 2/48", report)

    def test_bulk_optic_byte_limit_uses_utf8_and_recovers_from_individual_reply(self):
        large = DETAIL + "가" * 350_000
        status, report = self.run_files(capture(override={BULK_OPTIC: large, OPTIC: DETAIL}))
        self.assertEqual(status, 0, report)
        self.assertIn("개별 지빅 1 · LLDP 0", report)
        self.assertIn("TX/RX(dBm) 1/1", report)

    def test_second_overlong_command_aborts_after_one_recovery(self):
        extra = " observation\n" * 10_000
        trace = capture(override={BULK_OPTIC: DETAIL + extra, ALL: HEADER + NEIGHBOR + extra})
        self.assertEqual(self.run_files(trace)[0], 2)

    def test_missing_and_unmapped_ports_do_not_appear_confirmed(self):
        status, report = self.run_files(
            capture(
                omit=[BULK_OPTIC],
                override={ALL: HEADER + NEIGHBOR.replace("PortId : 49", "PortId : private-id")},
            )
        )
        self.assertEqual(status, 1, report)
        self.assertIn(OPTIC, report)
        self.assertIn("외부/?", report)
        self.assertNotIn("양쪽 확인", report)

    def test_rejects_unusable_mixed_or_duplicate_inputs(self):
        for trace in (
            capture(omit=["show version"]),
            capture() + capture(),
            capture() + "SW2# show stacking",
            "SW1# delete private-id",
            "SW1# show running-config",
            "",
        ):
            with self.subTest(length=len(trace)):
                self.assertEqual(self.run_files(trace)[0], 2)

    def test_failure_does_not_print_path(self):
        with redirect_stdout(output := StringIO()):
            self.assertEqual(main(["hidden-name-missing.txt"]), 2)
        self.assertNotIn("hidden-name", output.getvalue())

    def test_untrusted_module_label_is_not_echoed(self):
        trace = capture().replace("10GbE-SR", "private-id")
        status, report = self.run_files(trace)
        self.assertEqual(status, 0, report)
        self.assertIn("규격 ? / ?", report)


if __name__ == "__main__":
    unittest.main()
