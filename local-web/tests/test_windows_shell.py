"""Installed launch behavior without Edge, Windows APIs, or device connections."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from localweb import windows_shell as shell

PRODUCT = {
    "productId": "Aruba2930FLocalWeb",
    "productName": "Aruba 2930F 네트워크 통합 관리",
    "publicExe": "Aruba2930F.exe",
    "dataSubdir": "Aruba2930FLocalWeb",
    "appMutex": "Local\\Aruba2930FLocalWeb.App",
    "windowTitle": "Aruba 2930F 로컬 웹",
    "downloadMutexPrefix": "Local\\Aruba2930FLocalWeb.Download.",
}
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
PROFILE = r"C:\Users\Operator\AppData\Local\Aruba2930FLocalWeb\browser-profile"


class InstalledShellTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root / "local")}))
        (self.root / "product.json").write_text(json.dumps(PRODUCT), encoding="utf-8")
        self.product = shell.load_product(self.root)
        self.data = self.root / "local" / "Aruba2930FLocalWeb" / "data"
        self.data.mkdir(parents=True)

    def test_absent_manifest_preserves_portable_mode(self):
        (self.root / "product.json").unlink()
        self.assertIsNone(shell.load_product(self.root))
        launches = []
        with patch.object(
            shell.webbrowser, "open", side_effect=lambda url: launches.append(url) or True
        ):
            result = shell.open_application("http://127.0.0.1:18765/start/example", None, self.data)
        self.assertEqual(result, "browser")
        self.assertEqual(launches, ["http://127.0.0.1:18765/start/example"])

    def test_invalid_manifest_does_not_silently_become_portable(self):
        for field, value in (
            ("publicExe", "../other.exe"),
            ("dataSubdir", ".."),
            ("appMutex", "Global\\Other"),
            ("downloadMutexPrefix", "Global\\Other"),
            ("windowTitle", ""),
        ):
            with self.subTest(field=field):
                (self.root / "product.json").write_text(json.dumps({**PRODUCT, field: value}))
                with self.assertRaises(shell.ShellError) as error:
                    shell.load_product(self.root)
                self.assertEqual(error.exception.code, "installed_manifest_invalid")

    def test_default_and_custom_data_roots_do_not_share_browser_ownership(self):
        standard = shell.browser_profile(self.product, self.data)
        alternate = shell.browser_profile(self.product, self.root / "alternate")
        self.assertEqual(standard, self.root / "local" / "Aruba2930FLocalWeb" / "browser-profile")
        self.assertTrue(alternate.is_relative_to(standard))
        self.assertNotEqual(standard, alternate)
        self.assertEqual(alternate, shell.browser_profile(self.product, self.root / "alternate"))

    def test_product_can_configure_an_independent_local_mutex(self):
        (self.root / "product.json").write_text(
            json.dumps({**PRODUCT, "appMutex": "Local\\IndependentProduct.Instance"})
        )
        product = shell.load_product(self.root)
        self.assertEqual(product.app_mutex, "Local\\IndependentProduct.Instance")

    def test_product_accepts_configured_download_prefix_without_trailing_dot(self):
        (self.root / "product.json").write_text(
            json.dumps({**PRODUCT, "downloadMutexPrefix": "Local\\IndependentProduct.Download"})
        )
        product = shell.load_product(self.root)
        self.assertEqual(product.download_mutex_prefix, "Local\\IndependentProduct.Download")

    def test_process_ownership_requires_exact_executable_and_profile_argument(self):
        processes = [
            shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + PROFILE)),
            shell.EdgeProcess(11, 10, EDGE, (EDGE, "--type=renderer")),
            shell.EdgeProcess(12, 11, EDGE, (EDGE, "--type=utility")),
            shell.EdgeProcess(20, 1, EDGE, (EDGE, "--user-data-dir=" + PROFILE + "-other")),
            shell.EdgeProcess(
                30, 1, r"C:\Unrelated\msedge.exe", (EDGE, "--user-data-dir=" + PROFILE)
            ),
            shell.EdgeProcess(40, 1, EDGE, (EDGE, "--comment=" + PROFILE)),
            shell.EdgeProcess(50, 1, EDGE.upper(), (EDGE, "--user-data-dir", PROFILE.upper())),
            shell.EdgeProcess(
                60, 1, EDGE, (EDGE, "--user-data-dir=" + PROFILE, "--user-data-dir=C:\\Other")
            ),
        ]
        self.assertEqual(shell.owned_edge_processes(processes, EDGE, PROFILE), {10, 11, 12, 50})

    def test_window_matching_excludes_other_users_tabs_and_hidden_windows(self):
        windows = [
            shell.AppWindow(1, 10, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1"),
            shell.AppWindow(2, 20, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1"),
            shell.AppWindow(3, 10, "Other application", True, "Chrome_WidgetWin_1"),
            shell.AppWindow(4, 10, PRODUCT["windowTitle"], False, "Chrome_WidgetWin_1"),
            shell.AppWindow(5, 10, PRODUCT["windowTitle"], True, "OtherWindow"),
        ]
        self.assertEqual(
            [w.handle for w in shell.app_windows(windows, {10}, PRODUCT["windowTitle"])], [1]
        )

    def native_environment(self, processes=(), windows=()):
        closed, restored, spawned = [], [], []
        self.enterContext(patch.object(shell, "_create_mutex", return_value=99))
        self.enterContext(patch.object(shell, "_wait_mutex", return_value=True))
        self.enterContext(patch.object(shell, "_release_mutex"))
        self.enterContext(patch.object(shell, "_close_handle", side_effect=closed.append))
        self.enterContext(patch.object(shell, "find_edge", return_value=Path(EDGE)))
        self.enterContext(patch.object(shell, "_edge_processes", return_value=list(processes)))
        self.enterContext(patch.object(shell, "_windows", return_value=list(windows)))
        self.enterContext(
            patch.object(
                shell, "_restore_window", side_effect=lambda handle: restored.append(handle) or True
            )
        )
        self.enterContext(
            patch.object(shell, "_spawn_edge", side_effect=lambda args: spawned.append(args))
        )
        return closed, restored, spawned

    def test_duplicate_restores_owned_window_without_starting_another_edge_app(self):
        profile = shell.browser_profile(self.product, self.data)
        process = shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + str(profile)))
        window = shell.AppWindow(123, 10, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1")
        closed, restored, spawned = self.native_environment([process], [window])
        result = shell.open_application(
            "http://127.0.0.1:18765/start/example", self.product, self.data, reuse=True
        )
        self.assertEqual(result, "restored")
        self.assertEqual(restored, [123])
        self.assertEqual(spawned, [])
        self.assertEqual(closed, [99])

    def test_first_launch_uses_dedicated_profile_and_marker_excludes_old_windows(self):
        profile = shell.browser_profile(self.product, self.data)
        process = shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + str(profile)))
        stale = shell.AppWindow(555, 10, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1")
        _, restored, spawned = self.native_environment([process], [stale])
        url = "http://127.0.0.1:18765/start/secret-launch-token"
        self.assertEqual(shell.open_application(url, self.product, self.data), "opened")
        self.assertEqual(restored, [])
        self.assertEqual(len(spawned), 1)
        self.assertIn("--app=" + url, spawned[0])
        self.assertIn("--user-data-dir=" + str(profile), spawned[0])
        marker = json.loads((self.data / "browser-launch.json").read_text())
        self.assertEqual(marker["previousWindows"], [555])
        self.assertEqual(marker["launchId"], hashlib.sha256(url.encode()).hexdigest())
        self.assertNotIn("secret-launch-token", json.dumps(marker))

    def test_duplicate_during_startup_waits_without_spawning_a_second_window(self):
        _, restored, spawned = self.native_environment()
        url = "http://127.0.0.1:18765/start/example"
        shell.open_application(url, self.product, self.data)
        with (
            patch.object(shell.time, "monotonic", side_effect=[0.0, 8.0]),
            self.assertRaises(shell.ShellError) as error,
        ):
            shell.open_application(url, self.product, self.data, reuse=True)
        self.assertEqual(error.exception.code, "window_starting")
        self.assertEqual(restored, [])
        self.assertEqual(len(spawned), 1)

    def test_unrestorable_owned_window_fails_without_creating_duplicate(self):
        profile = shell.browser_profile(self.product, self.data)
        process = shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + str(profile)))
        window = shell.AppWindow(123, 10, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1")
        _, _, spawned = self.native_environment([process], [window])
        with (
            patch.object(shell, "_restore_window", return_value=False),
            self.assertRaises(shell.ShellError) as error,
        ):
            shell.open_application(
                "http://127.0.0.1:18765/start/example", self.product, self.data, reuse=True
            )
        self.assertEqual(error.exception.code, "window_restore_failed")
        self.assertEqual(spawned, [])

    def test_named_application_mutex_closes_once_even_when_startup_fails(self):
        closed = []
        with (
            patch.object(shell, "_create_mutex", return_value=42),
            patch.object(shell, "_close_handle", side_effect=closed.append),
            self.assertRaisesRegex(RuntimeError, "failure"),
            shell.application_mutex(self.product),
        ):
            raise RuntimeError("failure")
        self.assertEqual(closed, [42])

    def test_missing_edge_reports_clear_failure_without_default_browser_fallback(self):
        self.native_environment()
        with (
            patch.object(
                shell,
                "find_edge",
                side_effect=shell.ShellError("edge_missing", "Microsoft Edge를 찾을 수 없습니다."),
            ),
            self.assertRaises(shell.ShellError) as error,
        ):
            shell.open_application("http://127.0.0.1:18765/start/example", self.product, self.data)
        self.assertEqual(error.exception.code, "edge_missing")

    def test_startup_log_does_not_persist_exception_text_paths_or_arguments(self):
        error = RuntimeError(
            "password=test-secret http://127.0.0.1/start/private-token C:\\Private"
        )
        shell.write_startup_failure(self.data, "A2930-TEST", error)
        path = self.data / "logs" / "startup.jsonl"
        row = json.loads(path.read_text())
        self.assertEqual(row["exception"], "RuntimeError")
        self.assertEqual(row["diagnostic"], "A2930-TEST")
        self.assertNotIn("test-secret", path.read_text())
        self.assertNotIn("private-token", path.read_text())
        self.assertNotIn("Private", path.read_text())

    def test_lifecycle_log_records_only_fixed_events_and_fields(self):
        events = (
            ("serving", {}),
            ("authenticated_document", {"route": "index"}),
            ("launch_redirect", {}),
            ("document_body_written", {"route": "unauthenticated_index"}),
            ("document_body_failed", {"route": "matrix"}),
            ("static_response", {"route": "presence_script", "status": 200}),
            ("bootstrap_response", {"route": "bootstrap", "status": 200}),
            ("presence_attached", {"active_browsers": 1}),
            ("presence_detached", {"active_browsers": 0}),
            ("automatic_shutdown", {"reason": "attachment_timeout"}),
            ("manual_shutdown", {}),
            ("stopped", {}),
        )
        for event, fields in events:
            self.assertTrue(shell.write_lifecycle_event(self.data, event, **fields))
        path = self.data / "logs" / "lifecycle.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(len(rows), len(events))
        for row, (event, fields) in zip(rows, events, strict=True):
            self.assertEqual(row["event"], event)
            self.assertEqual(row["pid"], os.getpid())
            self.assertRegex(row["time"], r"^\d{4}-\d{2}-\d{2}T.*\+00:00$")
            self.assertEqual(set(row), {"time", "pid", "event", *fields})
            for field, value in fields.items():
                self.assertEqual(row[field], value)
        self.assertFalse((self.data / "logs" / "startup.jsonl").exists())

    def test_lifecycle_log_rejects_arbitrary_events_keys_and_values(self):
        class PrivateValue:
            def __str__(self):
                raise AssertionError("Private values must not be stringified")

        invalid = [
            ("http://127.0.0.1/start/private-token", {}),
            (["serving"], {}),
            (PrivateValue(), {}),
            ("serving", {"url": "private-token"}),
            ("serving", {"title": "private-title"}),
            ("serving", {"pid": 123}),
            ("static_response", {"route": "/static/private.js"}),
            ("document_body_failed", {"route": "private-token"}),
            ("document_body_written", {"url": "private-token"}),
            ("static_response", {"route": PrivateValue()}),
            ("static_response", {"status": "200"}),
            ("static_response", {"status": True}),
            ("static_response", {"status": 999}),
            ("presence_attached", {"active_browsers": -1}),
            ("presence_attached", {"active_browsers": 4097}),
            ("presence_attached", {"active_browsers": True}),
            ("presence_attached", {"active_browsers": 1.5}),
            ("automatic_shutdown", {"reason": "private data"}),
        ]
        for event, fields in invalid:
            with self.subTest(event_type=type(event).__name__, keys=tuple(fields)):
                self.assertFalse(shell.write_lifecycle_event(self.data, event, **fields))
        self.assertFalse((self.data / "logs" / "lifecycle.jsonl").exists())

    def test_lifecycle_log_write_failures_do_not_interrupt_the_caller(self):
        for operation in ("mkdir", "open", "replace"):
            with self.subTest(operation=operation):
                path = self.data / "logs" / "lifecycle.jsonl"
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"x" * (512 * 1024) if operation == "replace" else b"")
                with patch.object(Path, operation, side_effect=OSError("private disk failure")):
                    self.assertFalse(shell.write_lifecycle_event(self.data, "serving"))

    def test_lifecycle_log_rotation_keeps_only_one_bounded_backup(self):
        path = self.data / "logs" / "lifecycle.jsonl"
        path.parent.mkdir()
        original = b"x" * (512 * 1024 - 1)
        path.write_bytes(original)
        self.assertTrue(shell.write_lifecycle_event(self.data, "serving"))
        backup = path.with_suffix(".jsonl.1")
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(json.loads(path.read_text())["event"], "serving")
        replacement = b"y" * (512 * 1024)
        path.write_bytes(replacement)
        self.assertTrue(shell.write_lifecycle_event(self.data, "stopped"))
        self.assertEqual(backup.read_bytes(), replacement)
        self.assertLessEqual(path.stat().st_size, 512 * 1024)
        self.assertEqual({file.name for file in path.parent.iterdir()}, {path.name, backup.name})

    def test_concurrent_lifecycle_events_survive_rotation_as_complete_rows(self):
        path = self.data / "logs" / "lifecycle.jsonl"
        path.parent.mkdir()
        original = b"x" * (512 * 1024)
        path.write_bytes(original)
        with ThreadPoolExecutor(max_workers=4) as executor:
            results = list(
                executor.map(
                    lambda count: shell.write_lifecycle_event(
                        self.data, "presence_attached", active_browsers=count
                    ),
                    range(16),
                )
            )
        self.assertTrue(all(results))
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        self.assertEqual(sorted(row["active_browsers"] for row in rows), list(range(16)))
        self.assertEqual(path.with_suffix(".jsonl.1").read_bytes(), original)

    def test_no_visible_chrome_window_does_not_require_a_process_query(self):
        _, _, spawned = self.native_environment()
        with patch.object(shell, "_edge_processes", side_effect=AssertionError("unexpected query")):
            self.assertEqual(
                shell.open_application("http://127.0.0.1/start/example", self.product, self.data),
                "opened",
            )
        self.assertEqual(len(spawned), 1)

    def test_visible_owned_window_with_wrong_title_still_blocks_duplicate(self):
        profile = shell.browser_profile(self.product, self.data)
        process = shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + str(profile)))
        window = shell.AppWindow(123, 10, "Loading", True, "Chrome_WidgetWin_1")
        _, _, spawned = self.native_environment([process], [window])
        with self.assertRaises(shell.ShellError) as error:
            shell.open_application(
                "http://127.0.0.1/start/example", self.product, self.data, reuse=True
            )
        self.assertEqual(error.exception.code, "window_unrecognized")
        self.assertEqual(spawned, [])

    def test_window_reused_during_process_query_is_not_restored(self):
        profile = shell.browser_profile(self.product, self.data)
        process = shell.EdgeProcess(10, 1, EDGE, (EDGE, "--user-data-dir=" + str(profile)))
        old = shell.AppWindow(123, 10, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1")
        reused = shell.AppWindow(123, 20, PRODUCT["windowTitle"], True, "Chrome_WidgetWin_1")
        _, restored, spawned = self.native_environment([process], [old])
        with patch.object(shell, "_windows", side_effect=[[old], [reused]]):
            self.assertEqual(
                shell.open_application(
                    "http://127.0.0.1/start/example", self.product, self.data, reuse=True
                ),
                "opened",
            )
        self.assertEqual(restored, [])
        self.assertEqual(len(spawned), 1)

    def test_headless_query_decodes_utf8_rows_and_uses_explicit_child_io(self):
        command_line = '"C:\\한글\\msedge.exe" --user-data-dir="C:\\한글\\profile"'
        payload = json.dumps(
            [
                {
                    "ProcessId": 12,
                    "ParentProcessId": 4,
                    "ExecutablePath": "C:\\한글\\msedge.exe",
                    "CommandLine": command_line,
                }
            ],
            ensure_ascii=False,
        ).encode("utf-8")
        calls = []

        def execute(arguments, **options):
            calls.append((arguments, options))
            return subprocess.CompletedProcess(arguments, 0, stdout=payload, stderr=b"")

        with (
            patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}),
            patch.object(shell.subprocess, "run", side_effect=execute),
            patch.object(shell, "_command_line_arguments", return_value=("fixture",)) as parse,
        ):
            processes = shell._edge_processes()
        self.assertEqual(processes[0].executable, "C:\\한글\\msedge.exe")
        self.assertEqual(parse.call_args.args, (command_line,))
        arguments, options = calls[0]
        self.assertIn("-EncodedCommand", arguments)
        base64.b64decode(arguments[-1], validate=True).decode("utf-16-le")
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertEqual(options["timeout"], 15)

    def test_query_timeout_records_safe_cause_without_private_streams(self):
        cause = subprocess.TimeoutExpired(
            ["private-command-secret"],
            15,
            output=b"private-output-secret",
            stderr=b"private-error-secret",
        )
        with (
            patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}),
            patch.object(shell.subprocess, "run", side_effect=cause),
            self.assertRaises(shell.ShellError) as failure,
        ):
            shell._edge_processes()
        shell.write_startup_failure(self.data, "A2930-TEST", failure.exception)
        text = (self.data / "logs" / "startup.jsonl").read_text()
        row = json.loads(text)
        self.assertEqual(row.get("stage"), "process_timeout")
        self.assertEqual(row.get("cause_class"), "TimeoutExpired")
        self.assertEqual(row.get("timeout"), 15)
        self.assertNotIn("secret", text)

    def test_query_failure_exit_identifies_safe_stage(self):
        for status, stage in ((31, "process_query"), (32, "serialize"), (33, "pipe_write")):
            with self.subTest(status=status):
                cause = subprocess.CalledProcessError(status, ["private-command"], stderr=b"secret")
                with (
                    patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows"}),
                    patch.object(shell.subprocess, "run", side_effect=cause),
                    self.assertRaises(shell.ShellError) as failure,
                ):
                    shell._edge_processes()
                shell.write_startup_failure(self.data, "A2930-TEST", failure.exception)
                row = json.loads(
                    (self.data / "logs" / "startup.jsonl").read_text().splitlines()[-1]
                )
                self.assertEqual(row.get("stage"), stage)
                self.assertEqual(row.get("returncode"), status)
                self.assertNotIn("secret", json.dumps(row))

    def handoff_environment(self, name):
        self.assertTrue(callable(getattr(shell, "startup_handoff", None)))
        variable = PRODUCT["productId"] + "_LAUNCH_READY_EVENT"
        self.enterContext(patch.dict(os.environ, {variable: name}))
        self.enterContext(patch.object(shell, "_current_user_sid", return_value="S-1-5-21-1001"))
        opened, signaled, closed = [], [], []
        self.enterContext(
            patch.object(
                shell, "_open_ready_event", side_effect=lambda value: opened.append(value) or 42
            )
        )
        self.enterContext(patch.object(shell, "_set_ready_event", side_effect=signaled.append))
        self.enterContext(patch.object(shell, "_close_handle", side_effect=closed.append))
        return variable, opened, signaled, closed

    def test_valid_handoff_consumes_environment_signals_once_and_closes(self):
        name = "Local\\Aruba2930FLocalWeb.Download.S-1-5-21-1001.Ready." + "a" * 32
        variable, opened, signaled, closed = self.handoff_environment(name)
        with shell.startup_handoff(self.product) as ready:
            self.assertNotIn(variable, os.environ)
            self.assertEqual(signaled, [])
            ready()
            ready()
            self.assertEqual(closed, [42])
        self.assertEqual(opened, [name])
        self.assertEqual(signaled, [42])
        self.assertEqual(closed, [42])

    def test_unconsumed_handoff_closes_without_signaling_on_startup_error(self):
        name = "Local\\Aruba2930FLocalWeb.Download.S-1-5-21-1001.Ready." + "a" * 32
        _, _, signaled, closed = self.handoff_environment(name)
        with (
            self.assertRaisesRegex(RuntimeError, "startup failed"),
            shell.startup_handoff(self.product),
        ):
            raise RuntimeError("startup failed")
        self.assertEqual(signaled, [])
        self.assertEqual(closed, [42])

    def test_handoff_signal_error_closes_handle_without_retry(self):
        name = "Local\\Aruba2930FLocalWeb.Download.S-1-5-21-1001.Ready." + "a" * 32
        _, _, _, closed = self.handoff_environment(name)
        with (
            patch.object(shell, "_set_ready_event", side_effect=OSError("signal failed")),
            shell.startup_handoff(self.product) as ready,
        ):
            with self.assertRaises(OSError):
                ready()
            ready()
        self.assertEqual(closed, [42])

    def test_handoff_rejects_other_users_products_global_names_and_bad_guids(self):
        prefix = "Local\\Aruba2930FLocalWeb.Download.S-1-5-21-1001.Ready."
        for name in (
            "",
            prefix + "a" * 31,
            prefix + "a" * 32 + ".extra",
            prefix.replace("1001", "1002") + "a" * 32,
            prefix.replace("Local\\", "Global\\", 1) + "a" * 32,
            prefix.replace("Aruba2930F", "Other") + "a" * 32,
        ):
            with self.subTest(name=name):
                variable, opened, signaled, closed = self.handoff_environment(name)
                with self.assertRaises(shell.ShellError), shell.startup_handoff(self.product):
                    self.fail("invalid handoff accepted")
                self.assertNotIn(variable, os.environ)
                self.assertEqual((opened, signaled, closed), ([], [], []))

    def test_missing_handoff_does_not_query_token_or_open_native_event(self):
        self.assertTrue(callable(getattr(shell, "startup_handoff", None)))
        variable = PRODUCT["productId"] + "_LAUNCH_READY_EVENT"
        with (
            patch.dict(os.environ, {}),
            patch.object(
                shell, "_current_user_sid", side_effect=AssertionError("unexpected token query")
            ),
        ):
            os.environ.pop(variable, None)
            with shell.startup_handoff(self.product) as ready:
                self.assertIsNone(ready)

    @unittest.skipUnless(os.name == "nt", "Requires Windows pythonw and Windows PowerShell")
    def test_pythonw_headless_query_emits_utf8_without_console_encoding(self):
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        if not pythonw.is_file():
            self.skipTest("Windows pythonw is unavailable")
        receipt = self.root / "headless-query.json"
        # Stub only CIM in the child PowerShell session. The product's actual
        # encoded command, headless pipe writing, decoding and argv parser run.
        script = textwrap.dedent(f"""
            import base64, json, subprocess, sys
            from pathlib import Path
            sys.path.insert(0, {str(Path(shell.__file__).parent.parent)!r})
            from localweb import windows_shell as shell
            run = subprocess.run
            def execute(arguments, **options):
                command = base64.b64decode(arguments[-1]).decode('utf-16-le')
                stub = \"function Get-CimInstance {{ param($ClassName,$Filter); [pscustomobject]@{{ ProcessId=12; ParentProcessId=4; ExecutablePath='C:\\\\한글\\\\msedge.exe'; CommandLine='fixture' }} }};\"
                arguments = list(arguments)
                arguments[-1] = base64.b64encode((stub + command).encode('utf-16-le')).decode('ascii')
                return run(arguments, **options)
            shell.subprocess.run = execute
            try:
                rows = shell._edge_processes()
                result = {{'ok': True, 'path': rows[0].executable}}
            except Exception as error:
                result = {{'ok': False, 'type': type(error).__name__, 'cause': type(error.__cause__).__name__}}
            Path({str(receipt)!r}).write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')
        """)
        completed = subprocess.run(
            [str(pythonw), "-c", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=35,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.assertEqual(completed.returncode, 0)
        result = json.loads(receipt.read_text(encoding="utf-8"))
        self.assertTrue(result["ok"], result)
        self.assertIn("한글", result["path"])


if __name__ == "__main__":
    unittest.main()
