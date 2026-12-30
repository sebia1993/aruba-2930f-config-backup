"""Exercise the repository contract without putting desktop code on the web import path."""

import runpy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from localweb.backup_destination import copy_backup_files
from localweb.backup_history import backup_history
from openpyxl import Workbook

from aruba2930f_backup import reporting

WEB = Path(__file__).resolve().parents[1]
CONTRACT = WEB.parent / "tests" / "test_cell_contract.py"


class TestWebCellContract(runpy.run_path(str(CONTRACT))["TestCellContract"]):
    source = WEB / "core"

    def test_failed_copy_does_not_change_download_or_history(self) -> None:
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            run = root / "web" / "2026-03-06" / "120000"
            source = reporting.write_result_workbook(
                run,
                [
                    {
                        "ip": "192.0.2.2",
                        "hostname": "0003",
                        "status": "failed",
                        "error_message": "synthetic-private-note",
                    }
                ],
            )
            original = source.read_bytes()
            previous = root / "old" / "2019-01-02" / "180000" / "result.xlsx"
            previous.parent.mkdir(parents=True)
            # Keep this older layout independent of today's writer.
            legacy = Workbook()
            legacy.active.title = "Devices"
            legacy.active.append(("IP", "Hostname", "Status", "Error Message"))
            legacy.active.append(("192.0.2.1", "0002", "failed", "synthetic-private-note"))
            legacy.save(previous)
            legacy.close()

            with patch(
                "localweb.backup_destination.copyfileobj", side_effect=OSError("copy")
            ) as fault:
                directory, warnings = copy_backup_files(root / "selected", run, [source.name])
            fault.assert_called_once()
            self.assertEqual(directory, run)
            self.assertIn(source.name, "".join(warnings))
            self.assertFalse(list((root / "selected").rglob(source.name)))
            self.assertEqual(source.read_bytes(), original)
            rows = backup_history(root / "old", root / "web")
            self.assertEqual(
                [(row["source"], row["hostname"]) for row in rows],
                [("web", "0003"), ("desktop", "0002")],
            )
            self.assertNotIn("synthetic-private-note", str(rows))

    def test_backup_history_skips_corrupted_workbook_zlib_and_invalid_file_errors(self) -> None:
        import zlib

        from openpyxl.utils.exceptions import InvalidFileException

        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            good = root / "web" / "2026-03-06" / "120000"
            reporting.write_result_workbook(
                good,
                [{"ip": "192.0.2.10", "hostname": "edge-ok", "status": "success"}],
            )
            bad_zlib = root / "web" / "2026-03-06" / "130000" / "result.xlsx"
            bad_zlib.parent.mkdir(parents=True)
            bad_zlib.write_bytes(b"placeholder")
            bad_fmt = root / "web" / "2026-03-06" / "140000" / "result.xlsx"
            bad_fmt.parent.mkdir(parents=True)
            bad_fmt.write_bytes(b"placeholder")

            from localweb import backup_history as history_mod

            real_device_rows = history_mod._device_rows

            def flaky_rows(path: Path):
                if path == bad_zlib:
                    raise zlib.error("corrupted deflate stream")
                if path == bad_fmt:
                    raise InvalidFileException("unsupported file")
                return real_device_rows(path)

            with patch.object(history_mod, "_device_rows", side_effect=flaky_rows):
                rows = backup_history(root / "old", root / "web")
            self.assertEqual(
                [(row["ip"], row["hostname"]) for row in rows], [("192.0.2.10", "edge-ok")]
            )
