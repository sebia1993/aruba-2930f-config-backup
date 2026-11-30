"""Installer-facing runtime lifecycle with temporary storage and loopback HTTP."""

import importlib
import io
import json
import os
import subprocess  # noqa: F401 - Initialize the host backend before the Windows shim.
import sys
import tempfile
import types
import unittest
from dataclasses import replace
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from localweb import windows_shell as shell


@unittest.skipUnless(sys.version_info >= (3, 14), "The existing server requires Python 3.14")
class InstalledServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.name == "nt":
            cls.server = importlib.import_module("server")
        else:
            fake = types.SimpleNamespace(LK_NBLCK=1, locking=lambda *_: None)
            with patch.dict(sys.modules, {"msvcrt": fake}):
                cls.server = importlib.import_module("server")

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = self.root / "data"
        self.product = shell.InstalledProduct(
            "Aruba2930FLocalWeb",
            "Aruba 2930F 네트워크 통합 관리",
            "Aruba2930F.exe",
            "Aruba2930FLocalWeb",
            "Local\\Aruba2930FLocalWeb.App",
            "Aruba 2930F 로컬 웹",
        )
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}))

    def test_installed_unauthenticated_page_names_exe_and_keeps_api_locked(self):
        runtime = self.server
        with runtime.LocalServer(("127.0.0.1", 0), runtime.Handler) as host:
            host.product = self.product
            host.cookie_name, host.cookie, host.token = "session", "private", "secret"
            worker = Thread(target=lambda: [host.handle_request() for _ in range(2)], daemon=True)
            worker.start()
            connection = HTTPConnection("127.0.0.1", host.server_port, timeout=3)
            connection.request("GET", "/")
            page = connection.getresponse().read().decode()
            connection.close()
            connection = HTTPConnection("127.0.0.1", host.server_port, timeout=3)
            connection.request("GET", "/api/bootstrap")
            response = connection.getresponse()
            status, error = response.status, response.read().decode()
            connection.close()
            worker.join(5)
        self.assertIn("Aruba2930F.exe", page)
        self.assertNotIn("Start-Local-Web.cmd", page)
        self.assertEqual(status, 403)
        self.assertNotIn("secret", error)

    def test_primary_records_owner_pid_and_keeps_named_mutex_until_server_exits(self):
        runtime = self.server
        active, seen, closed = [], [], []

        def serve(host, **_):
            self.assertEqual(active, [42])
            seen.append(json.loads((self.data / "server-info.json").read_text()))

        with (
            patch.object(runtime, "load_product", return_value=self.product, create=True),
            patch.object(runtime.msvcrt, "locking"),
            patch.object(shell, "_create_mutex", side_effect=lambda _: active.append(42) or 42),
            patch.object(shell, "_close_handle", side_effect=lambda h: closed.append(active.pop())),
            patch.object(runtime.LocalServer, "serve_forever", serve),
        ):
            runtime.start(self.data, 0, True)
        self.assertEqual(seen[0]["pid"], os.getpid())
        self.assertEqual(seen[0]["browserMode"], "edge-app")
        self.assertEqual(closed, [42])
        self.assertFalse((self.data / "server-info.json").exists())

    def test_duplicate_validates_live_identity_then_requests_window_reuse(self):
        runtime = self.server
        self.data.mkdir()
        with runtime.LocalServer(("127.0.0.1", 0), runtime.Handler) as host:
            host.instance = "a" * 32
            (self.data / "server-info.json").write_text(
                json.dumps(
                    {
                        "port": host.server_port,
                        "instance": host.instance,
                        "launch": "private-launch",
                        "pid": 123,
                    }
                )
            )
            worker = Thread(target=host.handle_request, daemon=True)
            worker.start()
            opened = []
            with patch.object(
                runtime,
                "open_application",
                side_effect=lambda *args, **kwargs: opened.append((args, kwargs)),
                create=True,
            ):
                runtime.open_existing(self.data, False, self.product)
            worker.join(5)
        self.assertEqual(
            opened[0][0][0], f"http://127.0.0.1:{host.server_port}/start/private-launch"
        )
        self.assertEqual(opened[0][1], {"reuse": True})
        self.assertEqual(json.loads((self.data / "server-info.json").read_text())["pid"], 123)

    def test_failed_start_has_redacted_log_and_nonzero_exit_without_traceback(self):
        runtime = self.server
        self.assertTrue(
            callable(getattr(runtime, "main", None)),
            "Server entrypoint must report installed startup failures",
        )
        error = RuntimeError("password=never-log-this private-launch")
        stderr = io.StringIO()
        with patch.object(runtime, "start", side_effect=error), patch.object(sys, "stderr", stderr):
            status = runtime.main(["--data-dir", str(self.data), "--no-browser"])
        self.assertEqual(status, 1)
        log = (self.data / "logs" / "startup.jsonl").read_text()
        self.assertIn("RuntimeError", log)
        self.assertNotIn("never-log-this", log + stderr.getvalue())
        self.assertNotIn("private-launch", log + stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())

    def test_installed_default_data_directory_uses_configured_product(self):
        product = replace(self.product, data_subdir="IndependentProduct")
        with (
            patch.object(self.server, "load_product", return_value=product),
            patch.object(self.server, "start") as start,
        ):
            self.assertEqual(self.server.main(["--no-browser"]), 0)
        start.assert_called_once_with(self.root / "IndependentProduct" / "data", 18765, True)

    def test_portable_default_data_directory_stays_compatible(self):
        with (
            patch.object(self.server, "load_product", return_value=None),
            patch.object(self.server, "start") as start,
        ):
            self.assertEqual(self.server.main(["--no-browser"]), 0)
        start.assert_called_once_with(self.root / "Aruba2930FLocalWeb" / "data", 18765, True)

    def test_missing_runtime_dependency_logs_before_health_or_browser_start(self):
        runtime = self.server
        stderr = io.StringIO()
        with (
            patch.object(
                runtime,
                "_RUNTIME_IMPORT_ERROR",
                ModuleNotFoundError("private-library-path"),
                create=True,
            ),
            patch.object(sys, "stderr", stderr),
        ):
            status = runtime.main(["--data-dir", str(self.data), "--smoke-test"])
        self.assertEqual(status, 1)
        log = (self.data / "logs" / "startup.jsonl").read_text()
        self.assertIn("ModuleNotFoundError", log)
        self.assertNotIn("private-library-path", log + stderr.getvalue())
        self.assertFalse((self.data / "server-info.json").exists())


if __name__ == "__main__":
    unittest.main()
