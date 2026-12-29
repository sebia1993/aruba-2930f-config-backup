"""Exports must use only the current session's selected topology edges."""

import importlib
import json
import os
import sys
import unittest
from copy import deepcopy
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from localweb.topology_export import topology_excel
from openpyxl import Workbook, load_workbook


class TopologyExportTests(unittest.TestCase):
    def setUp(self):
        self.graph = {
            "jobId": "a" * 32,
            "observedAt": "2026-12-30T03:01:00+00:00",
            "targets": "must-never-be-included",
            "nodes": [
                {"id": "a", "ip": "192.0.2.1", "name": "=1+1"},
                {"id": "b", "ip": "192.0.2.2", "name": "SW-2"},
                {"id": "c", "ip": "192.0.2.3", "name": "excluded-device"},
            ],
            "edges": [
                {
                    "id": "link-1",
                    "a": {"node": "a", "port": "50"},
                    "b": {"node": "c", "port": "1"},
                    "state": "both",
                    "label": "excluded-link",
                    "reason": "양쪽 대조",
                },
                {
                    "id": "link-2",
                    "a": {
                        "node": "a",
                        "port": "49",
                        "optic": {"type": "10G-SR", "rx": 0, "tx": "-1.11 dBm"},
                    },
                    "b": {"node": "b", "port": "25", "speed": "10G"},
                    "state": "one",
                    "label": "10G-SR",
                    "reason": "한쪽 확인",
                    "findings": [{"level": "warning", "side": "a", "message": "송신 확인"}],
                },
            ],
        }
        self.jobs = MagicMock()
        self.jobs.topology_snapshot.return_value = self.graph
        self.selection = {"jobId": self.graph["jobId"], "edgeIds": ["link-2"]}

    def test_selection_and_cell_values(self):
        original = deepcopy(self.graph)
        report = topology_excel(self.jobs, self.selection)
        book = load_workbook(BytesIO(report))
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ["요약", "연결", "포트"])
        self.assertEqual(book["연결"].max_row, 2)
        self.assertEqual(book["포트"].max_row, 3)
        values = [cell.value for sheet in book for row in sheet for cell in row]
        for expected in (
            self.graph["observedAt"],
            "'=1+1",
            "SW-2",
            "한쪽 확인",
            "10G-SR",
            "49",
            "25",
            "미확인",
        ):
            self.assertIn(expected, values)
        self.assertIn("송신 확인", str(values))
        self.assertNotIn("excluded", str(values))
        self.assertNotIn("must-never-be-included", str(values))
        self.assertFalse(
            any(cell.data_type == "f" for sheet in book for row in sheet for cell in row)
        )
        ports = book["포트"]
        tx = [cell.value for cell in ports[1]].index("송신 TX")
        self.assertEqual(ports[2][tx].value, -1.11)
        self.assertEqual(ports[2][tx].number_format, '0.00" dBm"')
        rx = [cell.value for cell in ports[1]].index("수신 RX")
        self.assertEqual(ports[2][rx].value, 0)
        self.assertEqual(ports[3][rx].value, "미확인")
        self.assertEqual(self.graph, original)

    def test_failed_zip_write_drops_only_this_workbooks_temporary_xml(self):
        write = ZipFile.write

        def interrupt(archive, filename, arcname, *args, **kwargs):
            if arcname == "xl/worksheets/sheet3.xml":
                self.assertIn(b"192.0.2.1", Path(filename).read_bytes())
                raise OSError("interrupted port sheet")
            return write(archive, filename, arcname, *args, **kwargs)

        with TemporaryDirectory() as directory, patch("tempfile.tempdir", directory):
            other = Workbook(write_only=True)
            other.create_sheet().append(["unrelated"])
            try:
                files = set(Path(directory).iterdir())
                self.assertTrue(files)
                with (
                    patch.object(ZipFile, "write", interrupt),
                    self.assertRaisesRegex(OSError, "interrupted port sheet"),
                ):
                    topology_excel(self.jobs, self.selection)
                self.assertEqual(set(Path(directory).iterdir()), files)
            finally:
                other.save(BytesIO())
                other.close()

    def test_row_failure_before_save_releases_all_open_sheets(self):
        with TemporaryDirectory() as directory, patch("tempfile.tempdir", directory):
            with (
                patch("localweb.topology_export._power", side_effect=OSError("row failed")),
                self.assertRaisesRegex(OSError, "row failed"),
            ):
                topology_excel(self.jobs, self.selection)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_rejects_stale_empty_duplicated_and_unknown_selections(self):
        for overrides in (
            {"jobId": "z" * 32},
            {"edgeIds": []},
            {"edgeIds": "link-2"},
            {"edgeIds": ["link-2", "link-2"]},
            {"edgeIds": ["link-1", "unknown"]},
            {"edgeIds": [{"name": "SW-3"}]},
            {"path": "file.xlsx"},
            {"rows": [["untrusted"]]},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                topology_excel(self.jobs, self.selection | overrides)

    def test_rejects_closed_or_replaced_session(self):
        self.jobs.topology_snapshot.return_value = None
        with self.assertRaises(ValueError):
            topology_excel(self.jobs, self.selection)
        self.jobs.topology_snapshot.side_effect = [self.graph, self.graph | {"jobId": "b" * 32}]
        with self.assertRaises(ValueError):
            topology_excel(self.jobs, self.selection)

    def test_current_selection_order_survives_export(self):
        data = self.selection | {"edgeIds": ["link-2", "link-1"]}
        book = load_workbook(BytesIO(topology_excel(self.jobs, data)))
        self.addCleanup(book.close)
        self.assertEqual([row[2] for row in list(book["연결"].values)[1:]], ["49", "50"])

    def test_authenticated_post_only_returns_current_filtered_workbook(self):
        if os.name == "nt":
            server = importlib.import_module("server")
        else:
            # The Windows single-instance lock is not used by this loopback test.
            with patch.dict(sys.modules, {"msvcrt": SimpleNamespace()}):
                server = importlib.import_module("server")
        with server.LocalServer(("127.0.0.1", 0), server.Handler) as host:
            host.jobs = self.jobs
            host.cookie_name, host.cookie, host.token = "session", "example", "token"
            worker = Thread(target=host.serve_forever, args=(0.02,), daemon=True)
            worker.start()
            try:
                for token, body, status in (
                    ("", self.selection, 403),
                    ("token", self.selection | {"jobId": "stale"}, 400),
                    ("token", self.selection, 200),
                ):
                    with self.subTest(status=status):
                        client = HTTPConnection("127.0.0.1", host.server_port, timeout=5)
                        try:
                            client.request(
                                "POST",
                                "/api/topology/export",
                                json.dumps(body),
                                {
                                    "Content-Type": "application/json",
                                    "Cookie": "session=example",
                                    "X-Local-Token": token,
                                },
                            )
                            response = client.getresponse()
                            raw = response.read()
                            self.assertEqual(response.status, status)
                            if status == 200:
                                self.assertIn(
                                    "topology.xlsx", response.getheader("Content-Disposition")
                                )
                                self.assertTrue(raw.startswith(b"PK"))
                            else:
                                self.assertNotIn(b"192.0.2.1", raw)
                        finally:
                            client.close()
            finally:
                host.shutdown()
                worker.join(5)
