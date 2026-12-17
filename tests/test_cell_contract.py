"""Run the same report contract against each application in its own interpreter."""

from __future__ import annotations

import hashlib
import json
import unittest
from contextlib import closing
from datetime import UTC, datetime, timedelta
from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from openpyxl import load_workbook

from aruba2930f_backup import reporting

ROOT = Path(__file__).resolve().parents[1]
START = datetime(2026, 3, 6, 7, 12, tzinfo=UTC)
FINISH = START + timedelta(seconds=2)
MESSAGE = "  \x03=2+2\noperator 192.0.2.99"


class State(Enum):
    OK = "success"
    CODE = "-1"


class TestCellContract(unittest.TestCase):
    source = ROOT / "src"

    def test_public_entry_point_uses_the_shared_implementation(self) -> None:
        from aruba2930f_shared import excel

        self.assertEqual(
            Path(reporting.__file__).resolve(), self.source / "aruba2930f_backup/reporting.py"
        )
        self.assertEqual(
            Path(excel.__file__).resolve(), ROOT / "shared/src/aruba2930f_shared/excel.py"
        )
        self.assertIs(reporting.neutralize_excel_text, excel.neutralize_excel_text)

    def test_cell_types_and_control_characters(self) -> None:
        cases = [
            ("한글", "한글"),
            ("  ", "  "),
            ("0003", "0003"),
            ("", ""),
            (None, None),
            (False, False),
            (0, 0),
            (-1, -1),
            (-0.5, -0.5),
            ("-1", "'-1"),
            (Path("output.txt"), "output.txt"),
            (State.CODE, "'-1"),
            (State.OK, "success"),
            (START, START.astimezone().replace(tzinfo=None)),
            (START.replace(tzinfo=None), START.replace(tzinfo=None)),
            (MESSAGE, "'  =2+2\noperator 192.0.2.99"),
        ]
        cases.extend((f" \t\x00{prefix}1\x7f", f"' \t{prefix}1") for prefix in "=+-@")
        for value, expected in cases:
            with self.subTest(value=value):
                actual = reporting.neutralize_excel_text(value)
                self.assertEqual(actual, expected)
                self.assertIs(type(actual), type(expected))

    def test_workbook_and_log_have_distinct_text_rules(self) -> None:
        results = [
            {
                "ip": "192.0.2.1",
                "hostname": "0003",
                "status": State.OK,
                "config_path": Path("ok.txt"),
                "started_at": START,
                "finished_at": FINISH,
            },
            {"ip": "192.0.2.2", "status": "failed", "error_message": MESSAGE},
        ]
        summary = reporting.ReportSummary(START, FINISH, warnings=("  @x",))
        with TemporaryDirectory() as folder:
            for count in (1, 2):
                with self.subTest(devices=count):
                    path = reporting.write_result_workbook(folder, results[:count], summary=summary)
                    with closing(load_workbook(path, data_only=False)) as book:
                        self.assertEqual(book.sheetnames, ["Summary", "Devices"])
                        totals, devices = book.worksheets
                        self.assertEqual(totals.auto_filter.ref, "A1:B12")
                        self.assertEqual(devices.auto_filter.ref, f"A1:O{count + 1}")
                        self.assertEqual(
                            [totals[f"B{i}"].value for i in (5, 6, 7)], [count, 1, count - 1]
                        )
                        self.assertEqual(totals["B12"].value, "'  @x")
                        self.assertEqual(devices["B2"].value, "0003")
                        self.assertEqual(devices["B2"].data_type, "s")
                        self.assertEqual(devices["D2"].value, "success")
                        self.assertEqual(devices["K2"].value, "ok.txt")
                        for col, stamp in (("H2", START), ("I2", FINISH)):
                            cell = devices[col]
                            self.assertEqual(cell.value, stamp.astimezone().replace(tzinfo=None))
                            self.assertEqual(cell.number_format, "yyyy-mm-dd hh:mm:ss")
                        if count == 2:
                            self.assertEqual(devices["O3"].value, "'  =2+2\noperator 192.0.2.99")
                        for sheet in book:
                            self.assertEqual(sheet.freeze_panes, "A2")
                            self.assertFalse(any(c.data_type == "f" for row in sheet for c in row))

            log_path = Path(folder) / "operation.jsonl"
            logger = reporting.SanitizedJsonlLogger(log_path, sensitive_values=("operator",))
            with patch.object(reporting, "datetime") as clock:
                clock.now.return_value = START
                logger.log(
                    message=MESSAGE,
                    phase=Path("ok.txt"),
                    status=State.CODE,
                    stage="0003",
                    username="operator",
                    raw_output="not logged",
                )
            lines = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 1)
            self.assertEqual(
                json.loads(lines[0]),
                {
                    "timestamp": START.astimezone().isoformat(timespec="seconds"),
                    "phase": "ok.txt",
                    "stage": "0003",
                    "status": "-1",
                    "message": "  =2+2 <redacted> <redacted-ip>",
                },
            )

    def test_failed_publication_preserves_both_existing_files(self) -> None:
        with TemporaryDirectory() as folder:
            path = reporting.write_result_workbook(folder, [{"status": "success"}])
            digest = hashlib.sha256(path.read_bytes()).digest()
            other = Path(folder) / ".result.xlsx.other.part"
            other.write_bytes(b"other writer")
            for operation in ("fsync", "replace"):
                with self.subTest(operation=operation):
                    with (
                        patch.object(
                            reporting.os, operation, side_effect=OSError(operation)
                        ) as fault,
                        self.assertRaisesRegex(OSError, operation),
                    ):
                        reporting.write_result_workbook(folder, [])
                    fault.assert_called_once()
                    self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), digest)
                    self.assertEqual(other.read_bytes(), b"other writer")
                    self.assertEqual(set(Path(folder).iterdir()), {path, other})
