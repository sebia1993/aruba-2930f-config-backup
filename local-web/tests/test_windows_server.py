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
from contextlib import nullcontext
from dataclasses import replace
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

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
            "Local\\Aruba2930FLocalWeb.Download.",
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

    def test_startup_ack_waits_for_browser_open_and_serving_loop(self):
        runtime = self.server
        events = []

        def serve(host, **_):
            self.assertEqual(events, ["browser"])
            events.append("serving")
            with patch.object(host.jobs, "tick_monitor"):
                host.service_actions()
                host.service_actions()
            self.assertEqual(events, ["browser", "serving", "ready"])

        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime.msvcrt, "locking"),
            patch.object(shell, "_create_mutex", return_value=42),
            patch.object(shell, "_close_handle"),
            patch.object(
                runtime, "open_application", side_effect=lambda *_: events.append("browser")
            ),
            patch.object(runtime.LocalServer, "serve_forever", serve),
        ):
            runtime.start(self.data, 0, False, startup_ready=lambda: events.append("ready"))
        self.assertFalse((self.data / "server-info.json").exists())

    def test_browser_failure_cannot_acknowledge_startup(self):
        runtime = self.server
        events = []
        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime.msvcrt, "locking"),
            patch.object(shell, "_create_mutex", return_value=42),
            patch.object(shell, "_close_handle"),
            patch.object(
                runtime,
                "open_application",
                side_effect=shell.ShellError("window_query_failed", "query failed"),
            ),
            self.assertRaises(shell.ShellError),
        ):
            runtime.start(self.data, 0, False, startup_ready=lambda: events.append("ready"))
        self.assertEqual(events, [])
        self.assertFalse((self.data / "server-info.json").exists())

    def test_shutdown_claim_prevents_pending_startup_ack(self):
        runtime = self.server
        with runtime.LocalServer(("127.0.0.1", 0), runtime.Handler) as host:
            notify = Mock()
            host._startup_ready = notify
            with host._browser_lock:
                host._stopping = True
            host.service_actions()
            notify.assert_not_called()

    def test_duplicate_ack_follows_successful_existing_window_activation(self):
        runtime = self.server
        events = []
        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime.msvcrt, "locking", side_effect=OSError("already locked")),
            patch.object(shell, "_create_mutex", return_value=42),
            patch.object(shell, "_close_handle"),
            patch.object(
                runtime, "open_existing", side_effect=lambda *_: events.append("restored")
            ),
        ):
            runtime.start(self.data, 0, False, startup_ready=lambda: events.append("ready"))
        self.assertEqual(events, ["restored", "ready"])

    def test_validated_download_handoff_owns_failure_dialog(self):
        runtime = self.server
        notify = Mock()
        native = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=Mock()))
        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime, "startup_handoff", return_value=nullcontext(notify), create=True),
            patch.object(runtime, "start", side_effect=RuntimeError("private-token")) as start,
            patch.object(sys, "stderr", None),
            patch("ctypes.windll", native, create=True),
        ):
            status = runtime.main(["--data-dir", str(self.data), "--no-browser"])
        self.assertEqual(status, 1)
        self.assertEqual(start.call_args.args, (self.data, 18765, True))
        self.assertTrue(callable(start.call_args.kwargs["startup_ready"]))
        native.user32.MessageBoxW.assert_not_called()
        notify.assert_not_called()
        self.assertNotIn("private-token", (self.data / "logs" / "startup.jsonl").read_text())

    def test_runtime_failure_after_ready_keeps_application_error_dialog(self):
        runtime = self.server
        notify = Mock()
        native = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=Mock()))

        def failed_after_ready(*_, startup_ready):
            startup_ready()
            raise RuntimeError("later runtime failure")

        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime, "startup_handoff", return_value=nullcontext(notify), create=True),
            patch.object(runtime, "start", side_effect=failed_after_ready),
            patch.object(sys, "stderr", None),
            patch("ctypes.windll", native, create=True),
        ):
            self.assertEqual(runtime.main(["--data-dir", str(self.data)]), 1)
        notify.assert_called_once_with()
        native.user32.MessageBoxW.assert_called_once()

    def test_direct_shortcut_keeps_its_failure_dialog(self):
        runtime = self.server
        native = types.SimpleNamespace(user32=types.SimpleNamespace(MessageBoxW=Mock()))
        with (
            patch.object(runtime, "load_product", return_value=self.product),
            patch.object(runtime, "startup_handoff", return_value=nullcontext(None), create=True),
            patch.object(runtime, "start", side_effect=RuntimeError("failure")),
            patch.object(sys, "stderr", None),
            patch("ctypes.windll", native, create=True),
        ):
            self.assertEqual(runtime.main(["--data-dir", str(self.data)]), 1)
        native.user32.MessageBoxW.assert_called_once()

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
