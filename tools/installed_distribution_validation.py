"""Exercise actual public Windows EXEs in a disposable standard-user profile.

This is a packaging transition fixture, not historical release qualification.
It never calls a device API, kills an application, or removes application data.
The PowerShell companion creates the isolated account and collects this receipt.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import ntpath
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
import uuid
from contextlib import closing
from ctypes import wintypes
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from threading import Event
from urllib.error import URLError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def version_tuple(value: str) -> tuple[int, int, int]:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value):
        raise RuntimeError("Expected a three-component numeric product version")
    return tuple(map(int, value.split(".")))


def wait_for(description, probe, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.2)
    raise TimeoutError(description)


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(path.suffix + ".tmp")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    pending.replace(path)


def edge_log_summary(path: Path):
    """Return bounded, fixed diagnostic categories, never browser log text."""
    sources = (
        "sandbox_win",
        "broker_services",
        "target_process",
        "child_process_launcher_helper",
        "child_process_launcher_helper_win",
        "render_process_host_impl",
        "render_process_host",
        "gpu_process_host",
    )
    result = {"available": False, "truncated": False, "counts": {}, "codes": []}
    try:
        with path.open("rb") as stream:
            size = stream.seek(0, 2)
            start = max(0, size - 65536)
            stream.seek(start)
            data = stream.read(65536)
    except OSError as exc:
        result["read_error"] = type(exc).__name__
        return result
    result["available"] = True
    result["truncated"] = bool(start)
    lines = data.splitlines()
    if start:
        lines = lines[1:]
    if data and not data.endswith((b"\n", b"\r")):
        lines = lines[:-1]
    header = re.compile(
        r"^\[[^\]\r\n]{1,100}:(?:ERROR|WARNING|FATAL):"
        r"(?:[A-Za-z0-9_./\\-]*[/\\])?(?P<source>\w+)\.cc"
        r"(?:\(\d+\)|:\d+)\]\s*(?P<message>.*)$",
        re.ASCII,
    )
    for raw in lines:
        match = header.fullmatch(raw.decode("utf-8", errors="replace"))
        if not match or match["source"] not in sources:
            continue
        source, message = match["source"], match["message"]
        result["counts"][source] = min(65535, result["counts"].get(source, 0) + 1)
        # Only fixed numeric fields of recognized process-launch messages.
        code = re.fullmatch(r"Failed to launch process\. Error: ([0-9]{1,10})", message)
        if not code:
            code = re.fullmatch(
                r"(?:GPU|Renderer) process launch failed: error_code=([0-9]{1,10})", message
            )
        if code:
            value = int(code[1])
            item = {"source": source, "kind": "launch_result", "value": value}
            if value <= 0xFFFFFFFF and item not in result["codes"] and len(result["codes"]) < 16:
                result["codes"].append(item)
        elif re.search(r"\b(?:Access is denied|ERROR_ACCESS_DENIED)\b", message, re.I):
            item = {"source": source, "kind": "access_denied"}
            if item not in result["codes"] and len(result["codes"]) < 16:
                result["codes"].append(item)
    return result


def edge_render_probe(edge, profile, observe, timeout=20):
    """Independent, synthetic, same-token browser test; never a product pass."""
    page = "/" + uuid.uuid4().hex
    callback = page + "/rendered"
    document_written, script_received = Event(), Event()
    body = (
        '<!doctype html><meta charset="utf-8"><title>Aruba fixture render probe</title>'
        f'<p>Synthetic fixture</p><script>fetch("{callback}")</script>'
    ).encode("ascii")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == page:
                status, content, event = 200, body, document_written
            elif self.path == callback:
                status, content, event = 204, b"", script_received
            else:
                status, content, event = 404, b"", None
            try:
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(content)
                self.wfile.flush()
                if event is not None:
                    event.set()
            except OSError:
                return

    log_path = profile / "chrome_debug.log"
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 0.2
        url = f"http://127.0.0.1:{server.server_port}{page}"
        child = subprocess.Popen(
            [
                str(edge),
                "--app=" + url,
                "--user-data-dir=" + str(profile),
                "--no-first-run",
                "--no-default-browser-check",
                "--enable-logging",
                "--log-file=" + str(log_path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not (
            document_written.is_set() and script_received.is_set()
        ):
            server.handle_request()
        result = {
            "document_written": document_written.is_set(),
            "script_callback_received": script_received.is_set(),
            "launcher_exit_code": child.poll(),
        }
        # Inspect and close only the synthetic profile. Neither its URL nor
        # browser-controlled strings are retained in the receipt.
        try:
            result["observation"] = observe(profile, url)
        except Exception as exc:
            result["observation_error"] = type(exc).__name__
        result["browser_log_summary"] = edge_log_summary(log_path)
    return result


def diagnostic_text(value, limit=8192):
    """Keep bounded installer evidence without copying URLs or secret-bearing lines."""
    result = []
    for line in str(value).splitlines():
        if re.search(
            r"(?i)command\s*line|arguments|password|passwd|credential|authorization|"
            r"cookie|csrf|\btoken\b|\bsecret\b|/start/|--app=|--user-data-dir|"
            r"비밀번호|자격.?증명",
            line,
        ):
            result.append("[sensitive diagnostic line omitted]")
        else:
            result.append(re.sub(r"(?i)https?://[^\s\"<>]+", "[URL omitted]", line))
    text = "\n".join(result)
    return text[:limit] + ("\n[truncated]" if len(text) > limit else "")


def diagnostic_error(error):
    return {
        "type": type(error).__name__,
        "errno": getattr(error, "errno", None),
        "winerror": getattr(error, "winerror", None),
        "message": diagnostic_text(str(error), 2048),
    }


def browser_title_class(title, expected):
    """Classify a title without returning any browser-controlled text."""
    if not title:
        return "empty"
    if title == expected:
        return "exact"
    if title == expected + " - Microsoft Edge":
        return "branded"
    return "product_prefix" if title.startswith(expected) else "other"


def edge_argument_evidence(arguments, executable, expected_executable, profile, app_url):
    """Only enums/booleans leave this comparison of transient process arguments."""

    def values(name):
        found = []
        for index, argument in enumerate(arguments or ()):
            if argument.startswith(name + "="):
                found.append(argument[len(name) + 1 :])
            elif argument == name:
                found.append(arguments[index + 1] if index + 1 < len(arguments) else "")
        return found

    def same_path(left, right):
        return bool(left and right) and ntpath.normcase(ntpath.normpath(str(left))) == (
            ntpath.normcase(ntpath.normpath(str(right)))
        )

    kinds, profiles, apps = values("--type"), values("--user-data-dir"), values("--app")
    kind = "browser" if not kinds else kinds[0] if len(kinds) == 1 else "other"
    if kind not in {"browser", "renderer", "gpu-process", "utility", "crashpad-handler", "zygote"}:
        kind = "other"
    return {
        "kind": kind if arguments else "unavailable",
        "expected_executable_matches": same_path(executable, expected_executable),
        "profile_argument_present": bool(profiles),
        "profile_argument_matches": len(profiles) == 1 and same_path(profiles[0], profile),
        "app_argument_present": bool(apps),
        "app_comparison_available": bool(app_url),
        "app_argument_matches": len(apps) == 1 and bool(app_url) and apps[0] == app_url,
    }


def validated_restricted_probe(value, session):
    """Reject malformed helper output before it can become persistent evidence."""
    flags = {
        "standard_token_and_session_verified",
        "started_without_thread_token",
        "logon_only_restriction_verified",
        "reverted_and_no_thread_token",
    }
    if (
        not isinstance(value, dict)
        or set(value) != flags | {"scope", "expected_session", "flags", "baseline", "restricted"}
        or value["scope"] != "synthetic_logon_sid_only_not_edge_policy"
        or type(value["expected_session"]) is not int
        or value["expected_session"] != session
        or type(value["flags"]) is not int
        or value["flags"] != 0
        or any(value[name] is not True for name in flags)
    ):
        raise ValueError("Malformed restricted namespace helper evidence")
    for name in ("baseline", "restricted"):
        row = value[name]
        if (
            not isinstance(row, dict)
            or set(row)
            != {"path", "access_mask", "ntstatus", "ntstatus_hex", "winerror", "opened", "closed"}
            or row["path"] != f"\\Sessions\\{session}\\BaseNamedObjects"
            or row["access_mask"] != "0x0000000F"
            or type(row["ntstatus"]) is not int
            or not 0 <= row["ntstatus"] <= 0xFFFFFFFF
            or row["ntstatus_hex"] != f"0x{row['ntstatus']:08X}"
            or type(row["winerror"]) is not int
            or not 0 <= row["winerror"] <= 0xFFFFFFFF
            or row["opened"] is not (row["ntstatus"] == 0)
            or row["closed"] is not row["opened"]
            or (row["winerror"] == 0) != row["opened"]
        ):
            raise ValueError("Malformed restricted directory access evidence")
    if not value["baseline"]["opened"]:
        raise ValueError("Helper baseline directory access did not succeed")
    return value


def single_ok_button_id(controls):
    """Accept only a fully inspected, readable sole OK control in this product UI."""
    if not controls or any(item.get("class") not in {"Static", "Button"} for item in controls):
        return None
    buttons = [item for item in controls if item["class"] == "Button"]
    if len(buttons) != 1:
        return None
    button = buttons[0]
    label = button.get("text")
    if (
        type(button.get("id")) is not int
        or button["id"] not in {1, 2}
        or button.get("text_read_timed_out_or_failed") is not False
        or not isinstance(label, str)
        or label.replace("&", "").strip().casefold() not in {"ok", "확인"}
    ):
        return None
    # Native control IDs are observed independently of MessageBox's return enum.
    return button["id"]


def observed_file(path, root):
    """Read metadata only within a known fixture directory; never follow an escape."""
    value = {"path": diagnostic_text(str(path), 1024)}
    try:
        if not path.resolve().is_relative_to(root.resolve()):
            return {**value, "outside_fixture_root": True}
        info = path.stat()
        value.update(exists=True, bytes=info.st_size, modified_ns=info.st_mtime_ns)
        if path.is_file() and info.st_size <= 32 * 1024 * 1024:
            value["sha256"] = digest(path)
    except FileNotFoundError:
        value["exists"] = False
    except OSError as error:
        value["error"] = diagnostic_error(error)
    return value


def powershell(script: str):
    import base64

    executable = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    result = subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        # Do not copy commands or browser launch tokens into the evidence.
        raise RuntimeError("Windows read-only process/shortcut inspection failed")
    return json.loads(result.stdout.lstrip("\ufeff").strip())


class Windows:
    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self.userenv = ctypes.WinDLL("userenv", use_last_error=True)
        self.shell = ctypes.WinDLL("shell32", use_last_error=True)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel.GetCurrentProcess.restype = wintypes.HANDLE
        self.kernel.GetCurrentThreadId.restype = wintypes.DWORD
        self.kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel.LocalFree.argtypes = [ctypes.c_void_p]
        self.kernel.LocalFree.restype = ctypes.c_void_p
        self.kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel.OpenProcess.restype = wintypes.HANDLE
        self.kernel.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.OpenMutexW.restype = wintypes.HANDLE
        self.kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        self.kernel.CreateMutexW.restype = wintypes.HANDLE
        self.kernel.ProcessIdToSessionId.argtypes = [
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        self.kernel.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.advapi.OpenProcessToken.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.HANDLE),
        ]
        self.advapi.GetTokenInformation.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.advapi.GetUserNameW.argtypes = [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        self.advapi.ConvertSidToStringSidW.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.LPWSTR),
        ]
        self.userenv.GetUserProfileDirectoryW.argtypes = [
            wintypes.HANDLE,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.shell.SHGetFolderPathW.argtypes = [
            wintypes.HWND,
            ctypes.c_int,
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
        ]
        self.shell.SHGetFolderPathW.restype = ctypes.c_long
        self.shell.CommandLineToArgvW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
        self.shell.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
        self.user.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.user.GetProcessWindowStation.restype = wintypes.HANDLE
        self.user.GetThreadDesktop.argtypes = [wintypes.DWORD]
        self.user.GetThreadDesktop.restype = wintypes.HANDLE
        self.user.GetUserObjectInformationW.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        self.user.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.GetDlgItem.restype = wintypes.HWND
        self.user.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        self.user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.IsWindowVisible.argtypes = [wintypes.HWND]
        self.user.IsWindowEnabled.argtypes = [wintypes.HWND]
        self.user.IsIconic.argtypes = [wintypes.HWND]
        self.user.IsWindow.argtypes = [wintypes.HWND]
        self.user.IsHungAppWindow.argtypes = [wintypes.HWND]
        self.user.GetDlgCtrlID.argtypes = [wintypes.HWND]
        self.user.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        self.user.SendMessageTimeoutW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            ctypes.c_void_p,
            wintypes.UINT,
            wintypes.UINT,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        self.user.SendMessageTimeoutW.restype = ctypes.c_ssize_t
        self.user.PostMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        self.user.EnumWindows.argtypes = [self.callback_type, wintypes.LPARAM]
        self.user.EnumChildWindows.argtypes = [
            wintypes.HWND,
            self.callback_type,
            wintypes.LPARAM,
        ]
        self._profiles = {}
        self.application_title = None

    def desktop_identity(self, expected):
        def object_name(handle):
            needed = wintypes.DWORD()
            self.user.GetUserObjectInformationW(handle, 2, None, 0, ctypes.byref(needed))
            if not 2 <= needed.value <= 65536:
                raise RuntimeError("Windows GUI object name is unavailable")
            value = ctypes.create_string_buffer(needed.value)
            if not self.user.GetUserObjectInformationW(
                handle, 2, value, len(value), ctypes.byref(needed)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return ctypes.wstring_at(ctypes.addressof(value))

        station = self.user.GetProcessWindowStation()
        desktop = self.user.GetThreadDesktop(self.kernel.GetCurrentThreadId())
        actual = object_name(station) + "\\" + object_name(desktop)
        if actual.casefold() != expected.casefold():
            raise RuntimeError("Secondary-logon process is not on the explicitly granted desktop")
        flags = (wintypes.DWORD * 3)()  # USEROBJECTFLAGS: BOOL, BOOL, DWORD.
        needed = wintypes.DWORD()
        if not self.user.GetUserObjectInformationW(
            station, 1, flags, ctypes.sizeof(flags), ctypes.byref(needed)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return {
            "desktop": actual,
            "expected_desktop_matches": True,
            "window_station_visible": bool(flags[2] & 1),
        }

    def folder(self, identifier):
        value = ctypes.create_unicode_buffer(32768)
        result = self.shell.SHGetFolderPathW(None, identifier | 0x8000, None, 0, value)
        if result < 0:
            # Fresh secondary-logon profiles can need explicit known-folder
            # initialization before the legacy shell-folder call succeeds.
            identifiers = {
                0x1C: "F1B32785-6FBA-4FCF-9D55-7B8E7F157091",
                0x1A: "3EB685DB-65F9-4CF6-A03A-E3EF65729F3D",
                0x02: "A77F5D77-2E2B-44C3-A6A2-ABA601054A51",
            }
            guid = ctypes.create_string_buffer(uuid.UUID(identifiers[identifier]).bytes_le)
            known = wintypes.LPWSTR()
            self.shell.SHGetKnownFolderPath.argtypes = [
                ctypes.c_void_p,
                wintypes.DWORD,
                wintypes.HANDLE,
                ctypes.POINTER(wintypes.LPWSTR),
            ]
            self.shell.SHGetKnownFolderPath.restype = ctypes.c_long
            status = self.shell.SHGetKnownFolderPath(
                guid, 0x8000 | 0x0800, None, ctypes.byref(known)
            )
            try:
                if status < 0 or not known.value:
                    raise RuntimeError(
                        f"Cannot initialize shell folder {identifier:#x}: {status:#x}"
                    )
                return Path(known.value).resolve(strict=True)
            finally:
                if known:
                    ole = ctypes.WinDLL("ole32")
                    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
                    ole.CoTaskMemFree(known)
        return Path(value.value).resolve(strict=True)

    def identity(self, expected_user, expected_session):
        size = wintypes.DWORD(257)
        name = ctypes.create_unicode_buffer(size.value)
        if not self.advapi.GetUserNameW(name, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if name.value.casefold() != expected_user.casefold() or not re.fullmatch(
            r"A2930Fixture[0-9a-f]{8}", name.value
        ):
            raise RuntimeError("This trial requires the newly created disposable fixture account")
        token = wintypes.HANDLE()
        if not self.advapi.OpenProcessToken(
            self.kernel.GetCurrentProcess(), 8, ctypes.byref(token)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            returned = wintypes.DWORD()
            elevated = wintypes.DWORD()
            if not self.advapi.GetTokenInformation(
                token, 20, ctypes.byref(elevated), ctypes.sizeof(elevated), ctypes.byref(returned)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            if elevated.value or self.shell.IsUserAnAdmin():
                raise RuntimeError(
                    "Lifecycle trial must run with an unelevated standard-user token"
                )
            token_session, process_session = wintypes.DWORD(), wintypes.DWORD()
            if not self.advapi.GetTokenInformation(
                token,
                12,  # TokenSessionId, queried independently from the process session.
                ctypes.byref(token_session),
                ctypes.sizeof(token_session),
                ctypes.byref(returned),
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            if not self.kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(process_session)):
                raise ctypes.WinError(ctypes.get_last_error())
            if (
                expected_session <= 0
                or token_session.value != expected_session
                or process_session.value != expected_session
            ):
                raise RuntimeError(
                    "Fixture token and process must match the granted nonzero session "
                    f"(expected={expected_session}, token={token_session.value}, "
                    f"process={process_session.value})"
                )
            profile_value = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(profile_value))
            if not self.userenv.GetUserProfileDirectoryW(token, profile_value, ctypes.byref(size)):
                raise ctypes.WinError(ctypes.get_last_error())
            profile = Path(profile_value.value).resolve(strict=True)
            sid_size = wintypes.DWORD()
            self.advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(sid_size))
            sid_data = ctypes.create_string_buffer(sid_size.value)
            if not self.advapi.GetTokenInformation(
                token, 1, sid_data, sid_size, ctypes.byref(sid_size)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            sid = wintypes.LPWSTR()
            sid_pointer = ctypes.cast(sid_data, ctypes.POINTER(ctypes.c_void_p))[0]
            if not self.advapi.ConvertSidToStringSidW(sid_pointer, ctypes.byref(sid)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                sid_text = sid.value
            finally:
                self.kernel.LocalFree(sid)
        finally:
            self.kernel.CloseHandle(token)
        folders = {
            "LOCALAPPDATA": self.folder(0x1C),
            "APPDATA": self.folder(0x1A),
            "USERPROFILE": profile,
        }
        for variable, folder in folders.items():
            supplied = os.environ.get(variable)
            if not supplied or not folder.samefile(supplied) or not folder.is_relative_to(profile):
                raise RuntimeError(
                    "Process environment does not match the real token profile: " + variable
                )
        programs = self.folder(0x02)
        if not programs.is_relative_to(profile):
            raise RuntimeError("Start menu is outside the fixture user's profile")
        return (
            {
                "username": name.value,
                "sid": sid_text,
                "token_elevated": False,
                "profile_matches_token": True,
                "shell_folders_match_environment": True,
                "profile": str(profile),
                "token_session_id": token_session.value,
                "process_session_id": process_session.value,
                "expected_session_matches": True,
            },
            folders["LOCALAPPDATA"],
            programs,
        )

    def file_version(self, path):
        version = ctypes.WinDLL("version", use_last_error=True)
        version.GetFileVersionInfoSizeW.argtypes = [
            wintypes.LPCWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        version.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        version.GetFileVersionInfoW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.c_void_p,
        ]
        version.VerQueryValueW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(wintypes.UINT),
        ]
        ignored = wintypes.DWORD()
        length = version.GetFileVersionInfoSizeW(str(path), ctypes.byref(ignored))
        if not length:
            raise RuntimeError("Public EXE has no file-version resource")
        data = ctypes.create_string_buffer(length)
        if not version.GetFileVersionInfoW(str(path), 0, length, data):
            raise ctypes.WinError(ctypes.get_last_error())
        fixed = ctypes.c_void_p()
        size = wintypes.UINT()
        if (
            not version.VerQueryValueW(data, "\\", ctypes.byref(fixed), ctypes.byref(size))
            or size.value < 52
        ):
            raise RuntimeError("Invalid public EXE file-version resource")
        values = ctypes.cast(fixed, ctypes.POINTER(wintypes.DWORD))
        if values[0] != 0xFEEF04BD or (values[3] & 65535) != 0:
            raise RuntimeError("Unexpected public EXE version format")
        return f"{values[2] >> 16}.{values[2] & 65535}.{values[3] >> 16}"

    def image(self, pid):
        process = self.kernel.OpenProcess(0x1000, False, pid)
        if not process:
            return None
        try:
            size = wintypes.DWORD(32768)
            value = ctypes.create_unicode_buffer(size.value)
            if not self.kernel.QueryFullProcessImageNameW(process, 0, value, ctypes.byref(size)):
                return None
            return Path(value.value).resolve(strict=True)
        finally:
            self.kernel.CloseHandle(process)

    def wait_process(self, pid):
        process = self.kernel.OpenProcess(0x00100000, False, pid)
        if not process:
            if ctypes.get_last_error() != 87:  # ERROR_INVALID_PARAMETER: PID already exited.
                raise ctypes.WinError(ctypes.get_last_error())
            return
        try:
            if self.kernel.WaitForSingleObject(process, 20000) != 0:
                raise TimeoutError("Application server did not exit after authenticated shutdown")
        finally:
            self.kernel.CloseHandle(process)

    def mutex_exists(self, name):
        handle = self.kernel.OpenMutexW(0x00100000, False, name)
        if handle:
            self.kernel.CloseHandle(handle)
            return True
        if ctypes.get_last_error() == 2:
            return False
        raise ctypes.WinError(ctypes.get_last_error())

    def directory_access_probe(self, session):
        if not 0 < session < 0xFFFFFFFF:
            raise RuntimeError("Native namespace probe requires the expected nonzero session")

        class UnicodeString(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint16),
                ("maximum_length", ctypes.c_uint16),
                ("buffer", ctypes.c_void_p),
            ]

        class ObjectAttributes(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_uint32),
                ("root_directory", wintypes.HANDLE),
                ("object_name", ctypes.POINTER(UnicodeString)),
                ("attributes", ctypes.c_uint32),
                ("security_descriptor", ctypes.c_void_p),
                ("security_quality_of_service", ctypes.c_void_p),
            ]

        native = ctypes.WinDLL("ntdll", use_last_error=True)
        native.NtOpenDirectoryObject.argtypes = [
            ctypes.POINTER(wintypes.HANDLE),
            ctypes.c_uint32,
            ctypes.POINTER(ObjectAttributes),
        ]
        native.NtOpenDirectoryObject.restype = ctypes.c_int32
        native.RtlNtStatusToDosError.argtypes = [ctypes.c_int32]
        native.RtlNtStatusToDosError.restype = ctypes.c_uint32
        path = f"\\Sessions\\{session}\\BaseNamedObjects"
        text = ctypes.create_unicode_buffer(path)
        length = len(path.encode("utf-16-le"))
        name = UnicodeString(length, length + 2, ctypes.cast(text, ctypes.c_void_p))
        attributes = ObjectAttributes()
        attributes.length = ctypes.sizeof(attributes)
        attributes.object_name = ctypes.pointer(name)
        # Open only this existing exact directory. No case-insensitive lookup,
        # creation, alternate namespace, ACL modification or inherited handle.
        buffers = (text, name, attributes)  # Keep native pointers alive through each call.

        def probe(mask):
            if mask not in (0x00000007, 0x0000000F):
                raise RuntimeError("Unexpected namespace probe access mask")
            handle = wintypes.HANDLE()
            result = {
                "path": path,
                "access_mask": f"0x{mask:08X}",
                "opened": False,
                "closed": False,
            }
            try:
                status = native.NtOpenDirectoryObject(
                    ctypes.byref(handle), mask, ctypes.byref(buffers[2])
                )
                result.update(
                    ntstatus=status & 0xFFFFFFFF,
                    ntstatus_hex=f"0x{status & 0xFFFFFFFF:08X}",
                    winerror=int(native.RtlNtStatusToDosError(status)),
                    opened=status == 0 and bool(handle),
                )
            finally:
                if handle:
                    result["closed"] = bool(self.kernel.CloseHandle(handle))
                    if not result["closed"]:
                        result["close_winerror"] = ctypes.get_last_error()
            return result

        return probe

    def probe_directory_access(self, session, record_result):
        probe = self.directory_access_probe(session)
        for mask in (0x00000007, 0x0000000F):
            record_result(probe(mask))

    def restricted_namespace_probe(self, session):
        """Helper-process-only synthetic access check, not an Edge token emulator."""
        probe = self.directory_access_probe(session)

        class SidAttributes(ctypes.Structure):
            _fields_ = [("sid", ctypes.c_void_p), ("attributes", wintypes.DWORD)]

        class TokenGroups(ctypes.Structure):
            _fields_ = [("count", wintypes.DWORD), ("groups", SidAttributes * 1)]

        self.kernel.GetCurrentThread.restype = wintypes.HANDLE
        for name, arguments in (
            (
                "OpenThreadToken",
                [wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL, ctypes.POINTER(wintypes.HANDLE)],
            ),
            (
                "CreateRestrictedToken",
                [
                    wintypes.HANDLE,
                    wintypes.DWORD,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.POINTER(SidAttributes),
                    ctypes.POINTER(wintypes.HANDLE),
                ],
            ),
            ("ImpersonateLoggedOnUser", [wintypes.HANDLE]),
            ("RevertToSelf", []),
            ("IsValidSid", [ctypes.c_void_p]),
            ("EqualSid", [ctypes.c_void_p, ctypes.c_void_p]),
        ):
            function = getattr(self.advapi, name)
            function.argtypes, function.restype = arguments, wintypes.BOOL

        def no_thread_token():
            handle = wintypes.HANDLE()
            if self.advapi.OpenThreadToken(
                self.kernel.GetCurrentThread(), 8, True, ctypes.byref(handle)
            ):
                self.kernel.CloseHandle(handle)
                return False
            error = ctypes.get_last_error()
            if error != 1008:  # ERROR_NO_TOKEN is the only acceptable absence proof.
                raise ctypes.WinError(error)
            return True

        def token_data(token, kind):
            needed = wintypes.DWORD()
            self.advapi.GetTokenInformation(token, kind, None, 0, ctypes.byref(needed))
            if not 4 <= needed.value <= 16384:
                raise RuntimeError("Unexpected token information size")
            buffer = ctypes.create_string_buffer(needed.value)
            if not self.advapi.GetTokenInformation(
                token, kind, buffer, len(buffer), ctypes.byref(needed)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            return buffer

        if not no_thread_token():
            raise RuntimeError("Namespace probe helper already has an impersonation token")
        token, restricted = wintypes.HANDLE(), wintypes.HANDLE()
        if not self.advapi.OpenProcessToken(
            self.kernel.GetCurrentProcess(),
            0x000A,
            ctypes.byref(token),  # QUERY | DUPLICATE.
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            process_session = wintypes.DWORD()
            if not self.kernel.ProcessIdToSessionId(os.getpid(), ctypes.byref(process_session)):
                raise ctypes.WinError(ctypes.get_last_error())
            if (
                wintypes.DWORD.from_buffer(token_data(token, 20)).value != 0
                or wintypes.DWORD.from_buffer(token_data(token, 12)).value != session
                or process_session.value != session
            ):
                raise RuntimeError("Probe must retain the standard fixture token and session")
            logon_buffer = token_data(token, 28)  # TokenLogonSid, a pointer-aligned TOKEN_GROUPS.
            if len(logon_buffer) < ctypes.sizeof(TokenGroups):
                raise RuntimeError("Invalid logon SID information")
            groups = TokenGroups.from_buffer(logon_buffer)
            logon = groups.groups[0]
            if (
                groups.count != 1
                or logon.attributes & 0xC0000000 != 0xC0000000
                or not self.advapi.IsValidSid(logon.sid)
            ):
                raise RuntimeError("Expected exactly one current logon SID")
            sid_text = wintypes.LPWSTR()
            if not self.advapi.ConvertSidToStringSidW(logon.sid, ctypes.byref(sid_text)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if not re.fullmatch(r"S-1-5-5-[0-9]+-[0-9]+", sid_text.value):
                    raise RuntimeError("Unexpected current logon SID shape")
            finally:
                self.kernel.LocalFree(sid_text)
            only_logon = SidAttributes(logon.sid, 0)
            if not self.advapi.CreateRestrictedToken(
                token, 0, 0, None, 0, None, 1, ctypes.byref(only_logon), ctypes.byref(restricted)
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            restricted_buffer = token_data(restricted, 11)  # TokenRestrictedSids.
            if len(restricted_buffer) < ctypes.sizeof(TokenGroups):
                raise RuntimeError("Invalid restricted SID information")
            restricted_groups = TokenGroups.from_buffer(restricted_buffer)
            if restricted_groups.count != 1 or not self.advapi.EqualSid(
                restricted_groups.groups[0].sid, logon.sid
            ):
                raise RuntimeError(
                    "Probe token does not have exactly the current logon SID restriction"
                )
            result = {
                "scope": "synthetic_logon_sid_only_not_edge_policy",
                "expected_session": session,
                "standard_token_and_session_verified": True,
                "started_without_thread_token": True,
                "logon_only_restriction_verified": True,
                "flags": 0,
                "baseline": probe(0x0000000F),
            }
            if not self.advapi.ImpersonateLoggedOnUser(restricted):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                # Only an existing exact BNO directory is opened. No persistence,
                # object creation, security changes, or callbacks run impersonated.
                result["restricted"] = probe(0x0000000F)
            finally:
                if not self.advapi.RevertToSelf():
                    os._exit(93)  # Isolated helper: never continue under an unknown token.
                try:
                    restored = no_thread_token()
                except Exception:
                    os._exit(93)
                if not restored:
                    os._exit(93)
            result["reverted_and_no_thread_token"] = True
            return result
        finally:
            if restricted:
                self.kernel.CloseHandle(restricted)
            self.kernel.CloseHandle(token)

    def probe_local_mutex(self, name, record_step):
        if not re.fullmatch(r"Local\\Aruba2930F\.FixtureProbe\.[0-9a-f]{32}", name):
            raise RuntimeError("Namespace probe requires a fresh fixture-only Local mutex name")
        created = opened = None
        try:
            if self.mutex_exists(name):
                raise RuntimeError("Fresh namespace probe mutex unexpectedly already exists")
            record_step("absent")
            ctypes.set_last_error(0)
            created = self.kernel.CreateMutexW(None, False, name)
            error = ctypes.get_last_error()
            if not created:
                raise ctypes.WinError(error)
            if error == 183:  # ERROR_ALREADY_EXISTS: never adopt somebody else's object.
                raise RuntimeError("Namespace probe mutex collided during creation")
            record_step("created")
            opened = self.kernel.OpenMutexW(0x00100001, False, name)
            if not opened:
                raise ctypes.WinError(ctypes.get_last_error())
            record_step("opened")
            if not self.kernel.CloseHandle(opened):
                raise ctypes.WinError(ctypes.get_last_error())
            opened = None
            if not self.kernel.CloseHandle(created):
                raise ctypes.WinError(ctypes.get_last_error())
            created = None
            record_step("closed")
            if self.mutex_exists(name):
                raise RuntimeError("Namespace probe mutex remained after both handles closed")
            record_step("absent")
        finally:
            if opened:
                self.kernel.CloseHandle(opened)
            if created:
                self.kernel.CloseHandle(created)

    def profile_for_process(self, pid, ancestors=()):
        if pid in ancestors or len(ancestors) > 8:
            return None
        if pid in self._profiles:
            return self._profiles[pid]
        result = powershell(
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            f"$p = Get-CimInstance Win32_Process -Filter 'ProcessId = {int(pid)}'; "
            "@{ commandLine = $p.CommandLine; parent = $p.ParentProcessId } | ConvertTo-Json -Compress"
        )
        command = result.get("commandLine")
        profile = None
        if command:
            count = ctypes.c_int()
            parsed = self.shell.CommandLineToArgvW(command, ctypes.byref(count))
            if parsed:
                try:
                    args = [parsed[index] for index in range(count.value)]
                    for index, arg in enumerate(args):
                        if arg.startswith("--user-data-dir="):
                            profile = Path(arg.split("=", 1)[1]).resolve()
                        elif arg == "--user-data-dir" and index + 1 < len(args):
                            profile = Path(args[index + 1]).resolve()
                finally:
                    self.kernel.LocalFree(parsed)
        if profile is None and result.get("parent"):
            parent = int(result["parent"])
            image = self.image(parent)
            if image and image.name.casefold() == "msedge.exe":
                profile = self.profile_for_process(parent, (*ancestors, pid))
        if profile is not None:
            self._profiles[pid] = profile
        return profile

    def windows(self, expected_profile):
        candidates = []

        @self.callback_type
        def collect(hwnd, unused):
            if self.user.IsWindowVisible(hwnd):
                title = ctypes.create_unicode_buffer(self.user.GetWindowTextLengthW(hwnd) + 1)
                kind = ctypes.create_unicode_buffer(256)
                self.user.GetWindowTextW(hwnd, title, len(title))
                self.user.GetClassNameW(hwnd, kind, len(kind))
                if kind.value != "Chrome_WidgetWin_1" or title.value not in {
                    self.application_title,
                    self.application_title + " - Microsoft Edge",
                }:
                    return True
                pid = wintypes.DWORD()
                self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                candidates.append((int(hwnd), pid.value))
            return True

        if not self.user.EnumWindows(collect, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        result = []
        for hwnd, pid in candidates:
            image = self.image(pid)
            if (
                image
                and image.name.casefold() == "msedge.exe"
                and self.profile_for_process(pid) == expected_profile
            ):
                # Match the actual dedicated profile, never an unrelated page title.
                result.append(hwnd)
        return result

    def application_dialog(self, executable, title):
        candidates = []

        @self.callback_type
        def collect(hwnd, unused):
            if not self.user.IsWindowVisible(hwnd):
                return True
            kind = ctypes.create_unicode_buffer(256)
            self.user.GetClassNameW(hwnd, kind, len(kind))
            if kind.value != "#32770":
                return True
            text = ctypes.create_unicode_buffer(len(title) + 2)
            self.user.GetWindowTextW(hwnd, text, len(text))
            if text.value == title:
                pid = wintypes.DWORD()
                self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                candidates.append((int(hwnd), pid.value))
            return True

        if not self.user.EnumWindows(collect, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        owned = [(hwnd, pid) for hwnd, pid in candidates if self.image(pid) == executable]
        if len(owned) > 1:
            raise RuntimeError("More than one installed-application guard dialog appeared")
        return owned[0] if owned else None

    def dialog_controls(self, hwnd, deadline=None):
        controls = []
        deadline = deadline if deadline is not None else time.monotonic() + 3
        completed = True

        @self.callback_type
        def collect(child, unused):
            nonlocal completed
            if len(controls) >= 24 or time.monotonic() >= deadline:
                completed = False
                return False
            if not self.user.IsWindowVisible(child):
                return True
            kind = ctypes.create_unicode_buffer(256)
            self.user.GetClassNameW(child, kind, len(kind))
            item = {"class": kind.value, "id": self.user.GetDlgCtrlID(child)}
            # Read text labels and buttons only, never Edit controls or browser
            # contents. WM_GETTEXT has a deadline even for an unresponsive UI.
            style = self.user.GetWindowLongW(child, -16) & 0x1F
            if kind.value == "Button" or (kind.value == "Static" and style in {0, 1, 2, 11, 12}):
                value = ctypes.create_unicode_buffer(4096)
                length = ctypes.c_size_t()
                readable = self.user.SendMessageTimeoutW(
                    child, 0x000D, len(value), value, 0x0022, 150, ctypes.byref(length)
                )
                item["text"] = diagnostic_text(value.value, 4096) if readable else None
                item["text_read_timed_out_or_failed"] = not bool(readable)
            controls.append(item)
            return True

        # EnumChildWindows documents its native return value as unused. Our
        # callback records deliberate early exit; a destroyed parent is invalid.
        self.user.EnumChildWindows(hwnd, collect, 0)
        if not completed or not self.user.IsWindow(hwnd):
            # Fail closed for acknowledgement: a partial list cannot establish
            # that IDOK is the only button. Keep the partial evidence visible.
            controls.append(
                {
                    "class": "[incomplete child enumeration]",
                    "id": None,
                }
            )
        return controls

    def command_arguments(self, command):
        if not command:
            return None
        count = ctypes.c_int()
        parsed = self.shell.CommandLineToArgvW(command, ctypes.byref(count))
        if not parsed:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return tuple(parsed[index] for index in range(count.value))
        finally:
            self.kernel.LocalFree(parsed)

    def owned_processes(self, expected_sid, expected_profile=None, expected_app=None):
        if not re.fullmatch(r"S-1(?:-[0-9]+)+", expected_sid):
            raise RuntimeError("Invalid fixture SID for diagnostic inspection")
        result = powershell(
            "$mine = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
            f"if ($mine -cne '{expected_sid}') {{ throw 'Unexpected diagnostic identity' }}; "
            "$rows = @(foreach ($p in Get-CimInstance Win32_Process) { "
            "if ($p.ProcessId -eq $PID) { continue }; "
            "try { $owner = Invoke-CimMethod -InputObject $p -MethodName GetOwnerSid -ErrorAction Stop } "
            "catch { continue }; "
            "if ($owner.ReturnValue -eq 0 -and $owner.Sid -ceq $mine) { "
            "@{ pid=[int]$p.ProcessId; parent_pid=[int]$p.ParentProcessId; "
            "name=$p.Name; executable=$p.ExecutablePath; session_id=[int]$p.SessionId; "
            "created_utc=$(if ($p.CreationDate) { $p.CreationDate.ToUniversalTime().ToString('o') }); "
            "_command_line=$(if ($p.Name -ieq 'msedge.exe') { $p.CommandLine }); "
            "thread_count=[int]$p.ThreadCount; handle_count=[int]$p.HandleCount; "
            "working_set_bytes=[long]$p.WorkingSetSize } } }); "
            "$json=@{ ownership='exact fixture token SID'; processes=$rows } | "
            "ConvertTo-Json -Depth 5 -Compress; "
            "$bytes=[Text.UTF8Encoding]::new($false).GetBytes($json); "
            "$stream=[Console]::OpenStandardOutput(); $stream.Write($bytes,0,$bytes.Length); "
            "$stream.Flush()"
        )
        expected_executable = next(
            (
                path
                for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
                if os.environ.get(variable)
                and (
                    path := Path(os.environ[variable]) / "Microsoft/Edge/Application/msedge.exe"
                ).is_file()
            ),
            None,
        )
        rows = result["processes"]
        result["truncated"] = len(rows) > 100
        result["processes"] = rows[:100]
        for row in result["processes"]:
            # The raw CIM value never enters a receipt or an exception message.
            command = row.pop("_command_line", None)
            if str(row.get("name", "")).casefold() == "msedge.exe":
                row["edge"] = edge_argument_evidence(
                    self.command_arguments(command),
                    row.get("executable"),
                    expected_executable,
                    expected_profile,
                    expected_app,
                )
        return result

    def owned_windows(self, processes):
        owned = {int(item["pid"]): item for item in processes}
        result = []
        deadline = time.monotonic() + 5

        @self.callback_type
        def collect(hwnd, unused):
            if len(result) >= 100:
                return False
            pid = wintypes.DWORD()
            self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in owned:
                return True
            kind, title = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(1024)
            self.user.GetClassNameW(hwnd, kind, len(kind))
            self.user.GetWindowTextW(hwnd, title, len(title))
            browser = str(owned[pid.value].get("name", "")).casefold() == "msedge.exe"
            safe_title = (
                "[browser title omitted]" if browser else diagnostic_text(title.value, 1024)
            )
            item = {
                "hwnd": int(hwnd),
                "pid": pid.value,
                "class": kind.value,
                "title": safe_title,
                "visible": bool(self.user.IsWindowVisible(hwnd)),
                "minimized": bool(self.user.IsIconic(hwnd)),
                "unresponsive": bool(self.user.IsHungAppWindow(hwnd)),
            }
            if browser:
                item["title_class"] = browser_title_class(title.value, self.application_title)
                item["edge"] = owned[pid.value].get("edge", {})
            if not browser and kind.value == "#32770" and item["visible"]:
                item["controls"] = self.dialog_controls(hwnd, deadline)
            result.append(item)
            return True

        # EnumWindows returns zero if our deliberate size bound stops enumeration.
        if not self.user.EnumWindows(collect, 0) and len(result) < 100:
            raise ctypes.WinError(ctypes.get_last_error())
        return result

    def dismiss_application_dialog(self, dialog, executable, title):
        hwnd, pid = dialog
        process = self.kernel.OpenProcess(0x00101000, False, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            # A snapshot can take time. Revalidate the window immediately before
            # acknowledging it so a recycled HWND cannot target another process.
            current_pid = wintypes.DWORD()
            self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(current_pid))
            kind = ctypes.create_unicode_buffer(256)
            text = ctypes.create_unicode_buffer(len(title) + 2)
            self.user.GetClassNameW(hwnd, kind, len(kind))
            self.user.GetWindowTextW(hwnd, text, len(text))
            controls = self.dialog_controls(hwnd)
            button_id = single_ok_button_id(controls)
            if (
                current_pid.value != pid
                or not self.user.IsWindowVisible(hwnd)
                or kind.value != "#32770"
                or text.value != title
                or self.image(pid) != executable
                or button_id is None
            ):
                raise RuntimeError("Product error dialog ownership or single-OK layout changed")
            button = self.user.GetDlgItem(hwnd, button_id)
            button_pid = wintypes.DWORD()
            self.user.GetWindowThreadProcessId(button, ctypes.byref(button_pid))
            self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(current_pid))
            if (
                not button
                or current_pid.value != pid
                or button_pid.value != pid
                or not self.user.IsWindowVisible(button)
                or not self.user.IsWindowEnabled(button)
                or self.user.GetDlgCtrlID(button) != button_id
                or not self.user.PostMessageW(hwnd, 0x0111, button_id, button)
            ):
                raise RuntimeError(
                    "Could not acknowledge the installed application's own guard dialog"
                )
            if self.kernel.WaitForSingleObject(process, 20000) != 0:
                raise TimeoutError(
                    "Guarded application did not exit after its error dialog was acknowledged"
                )
            code = wintypes.DWORD()
            if not self.kernel.GetExitCodeProcess(process, ctypes.byref(code)):
                raise ctypes.WinError(ctypes.get_last_error())
            return code.value, button_id
        finally:
            self.kernel.CloseHandle(process)


def validate_fixture_windows(build, product_type, process_bits, machine, *, comparison=False):
    """Only the explicitly separate Server 2022 diagnostic may use build 20348."""
    if comparison:
        if (build, product_type, process_bits, machine.upper()) != (20348, 3, 64, "AMD64"):
            raise RuntimeError("Server 2022 comparison requires the x64 Server 2022 host")
    elif process_bits != 64 or build < 22000:
        raise RuntimeError("The fixture requires a 64-bit Windows 11-compatible build")


class Trial:
    def __init__(self, args):
        self.args = args
        self.record = {
            "ok": False,
            "passed": False,
            "scope": "actual final EXE packaging lifecycle",
            "fixture_kind": "synthetic version transitions; not historical release binaries",
            "started_utc": datetime.now(UTC).isoformat(),
            "checks": {},
            "executions": [],
        }
        if getattr(args, "server_2022_comparison", False):
            self.record["scope"] = "Server 2022 comparison only; not release qualification"
            self.record["server_2022_comparison"] = True
            self.record["comparison_passed"] = False
        self.phase = "preflight"
        self.win = None
        self.ready_for_cleanup = False
        self.sentinels = None
        self.children = []

    def progress(self, phase):
        self.phase = phase
        self.record["phase"] = phase
        atomic_json(self.args.output, self.record)
        print("Windows distribution validation: " + phase, flush=True)

    def passed(self, name, **details):
        self.record["checks"][name] = {"passed": True, **details}
        atomic_json(self.args.output, self.record)

    def capture_diagnostics(self, reason):
        """Best effort, read-only evidence captured before any graceful cleanup."""
        snapshot = {
            "reason": reason,
            "phase": self.phase,
            "captured_utc": datetime.now(UTC).isoformat(),
            "orchestrator_pid": os.getpid(),
            "public_child_pids": [child.pid for child in self.children],
            "redaction": "no command lines, browser contents, authentication URLs or data contents",
        }
        self.record.setdefault("diagnostics", []).append(snapshot)
        atomic_json(self.args.output, self.record)

        def section(name, probe):
            try:
                snapshot[name] = probe()
            except Exception as error:
                snapshot[name] = {"inspection_error": diagnostic_error(error)}
            atomic_json(self.args.output, self.record)

        if not self.win or not hasattr(self, "install"):
            snapshot["unavailable"] = "Fixture token and product paths were not initialized"
            atomic_json(self.args.output, self.record)
            return
        section("installation", self.installation_diagnostics)
        section("safe_log_tails", self.log_diagnostics)
        section("extracted_setup_candidates", self.setup_diagnostics)
        section("mutexes", self.mutex_diagnostics)
        section(
            "owned_processes",
            lambda: self.win.owned_processes(self.record["identity"]["sid"], self.browser_profile),
        )
        processes = snapshot["owned_processes"].get("processes", [])
        section("owned_windows", lambda: self.win.owned_windows(processes))

    def mutex_diagnostics(self):
        result = {}
        names = {
            "app": self.product["appMutex"],
            "maintenance": self.product["appMutex"] + ".Maintenance",
            "download": self.product["downloadMutexPrefix"] + self.record["identity"]["sid"],
        }
        for key, name in names.items():
            try:
                result[key] = {"exists": self.win.mutex_exists(name)}
            except OSError as error:
                result[key] = {"inspection_error": diagnostic_error(error)}
        return result

    def namespace_preflight(self):
        self.progress("namespace_preflight")
        name = "Local\\Aruba2930F.FixtureProbe." + uuid.uuid4().hex
        probe = {
            "passed": False,
            "expected_session_id": self.args.expected_session,
            "token_session_id": self.record["identity"]["token_session_id"],
            "process_session_id": self.record["identity"]["process_session_id"],
            "local_mutex_name": name,
            "directory_access": [],
            "local_mutex_cycle": [],
            "product_mutexes_absent": {},
        }
        self.record["namespace_probe"] = probe
        atomic_json(self.args.output, self.record)
        started = time.monotonic()

        def record_step(step):
            probe["local_mutex_cycle"].append(step)
            atomic_json(self.args.output, self.record)

        def record_directory(result):
            probe["directory_access"].append(result)
            atomic_json(self.args.output, self.record)

        try:
            self.win.probe_directory_access(self.args.expected_session, record_directory)
            if len(probe["directory_access"]) != 2 or any(
                item["ntstatus"] != 0
                or item["winerror"] != 0
                or not item["opened"]
                or not item["closed"]
                for item in probe["directory_access"]
            ):
                raise RuntimeError("Native session namespace access preflight did not pass")
            self.win.probe_local_mutex(name, record_step)
            names = {
                "app": self.product["appMutex"],
                "maintenance": self.product["appMutex"] + ".Maintenance",
                "download": self.product["downloadMutexPrefix"] + self.record["identity"]["sid"],
            }
            for key, mutex in names.items():
                probe["checking_product_mutex"] = key
                atomic_json(self.args.output, self.record)
                absent = not self.win.mutex_exists(mutex)
                probe["product_mutexes_absent"][key] = absent
                if not absent:
                    raise RuntimeError(
                        "Pre-existing product mutex detected; fixture refused: " + key
                    )
            probe.pop("checking_product_mutex")
            probe["passed"] = True
        finally:
            probe["elapsed_seconds"] = round(time.monotonic() - started, 6)
            atomic_json(self.args.output, self.record)

    def restricted_namespace_diagnostics(self):
        self.progress("restricted_namespace_diagnosis")
        observation = {"diagnosis_complete": False}
        self.record["restricted_namespace_probe"] = observation
        atomic_json(self.args.output, self.record)
        try:
            child = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(Path(__file__).resolve()),
                    "--restricted-namespace-helper",
                    str(self.args.expected_session),
                ],
                capture_output=True,
                encoding="utf-8",
                timeout=20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            observation["helper_exit_code"] = child.returncode
            observation["helper_exited"] = True
            if child.returncode != 0:
                observation["failure"] = (
                    "restoration_not_proven" if child.returncode == 93 else "helper_failed"
                )
                raise RuntimeError("Synthetic restricted namespace helper failed")
            if len(child.stdout) > 8192 or child.stderr:
                raise ValueError("Unexpected restricted namespace helper output")
            observation.update(
                validated_restricted_probe(json.loads(child.stdout), self.args.expected_session)
            )
            observation["diagnosis_complete"] = True
            # Denial is the observation, not a reason to skip the actual EXE trial.
            observation["access_allowed"] = observation["restricted"]["opened"]
        except Exception as error:
            observation.setdefault("failure", "diagnosis_failed")
            observation["error_type"] = type(error).__name__
            if isinstance(error, subprocess.TimeoutExpired):
                # subprocess.run kills and waits for this isolated helper only.
                observation["helper_stopped_on_timeout"] = True
            # This optional helper never impersonates the parent. A failed
            # diagnosis must not suppress the unchanged actual EXE trial.
        finally:
            atomic_json(self.args.output, self.record)

    def installation_diagnostics(self):
        names = (
            "VERSION.txt",
            "INSTALLING.txt",
            "install-manifest.json",
            "product.json",
            self.product["applicationExe"],
            "unins000.exe",
            "unins000.dat",
            "server.py",
            "runtime/python.exe",
            "runtime/pythonw.exe",
            "runtime/python314.dll",
        )
        state = {"files": [observed_file(self.install / name, self.install) for name in names]}
        state["shortcut"] = observed_file(self.shortcut, self.shortcut.parent)
        state["data_lock"] = observed_file(self.data / "instance.lock", self.state_root)
        for name in ("VERSION.txt", "INSTALLING.txt"):
            path = self.install / name
            if path.is_file() and path.stat().st_size < 256:
                value = path.read_text(encoding="utf-8-sig").strip()
                state[name] = value if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value) else "invalid"
        registered = self.registration()
        state["registration"] = (
            {
                "present": True,
                "display_version": diagnostic_text(registered.get("DisplayVersion"), 128),
                "install_location_matches": Path(registered["InstallLocation"]).resolve()
                == self.install,
                "uninstall_command_present": bool(registered.get("UninstallString")),
            }
            if registered
            else {"present": False}
        )
        info = self.data / "server-info.json"
        state["server_info"] = observed_file(info, self.state_root)
        if info.is_file() and info.stat().st_size < 65536:
            value = json.loads(info.read_text(encoding="utf-8-sig"))
            # Never copy launch, authentication material or arbitrary JSON fields.
            state["server_info"]["fields"] = {
                key: value[key] for key in ("pid", "port") if isinstance(value.get(key), int)
            }
            if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(value.get("version", ""))):
                state["server_info"]["fields"]["version"] = value["version"]
            if isinstance(value.get("instance"), str):
                state["server_info"]["fields"]["instance_sha256"] = hashlib.sha256(
                    value["instance"].encode()
                ).hexdigest()
        return state

    def log_diagnostics(self):
        folder = self.data / "logs"
        if not folder.resolve().is_relative_to(self.state_root):
            return {"outside_fixture_root": True}
        candidates = []
        for pattern in (
            "download-launcher-*.log",
            "download-setup-*.log",
            "startup.jsonl*",
            "lifecycle.jsonl",
            "lifecycle.jsonl.1",
        ):
            candidates.extend(
                sorted(folder.glob(pattern), key=lambda path: path.stat().st_mtime)[-2:]
            )
        result = []
        for path in candidates:
            item = observed_file(path, self.state_root)
            if item.get("exists"):
                try:
                    with path.open("rb") as stream:
                        first = stream.read(4)
                        stream.seek(max(0, item["bytes"] - 65536))
                        tail = stream.read(65536)
                    encoding = "utf-16-le" if first.startswith(b"\xff\xfe") else "utf-8-sig"
                    lines = tail.decode(encoding, errors="replace").splitlines()[-120:]
                    item["tail"] = diagnostic_text("\n".join(lines), 24000)
                    item["tail_only"] = True
                except OSError as error:
                    item["read_error"] = diagnostic_error(error)
            result.append(item)
        return result

    def setup_diagnostics(self):
        temporary = Path(os.environ["TEMP"]).resolve()
        if not temporary.is_relative_to(Path(self.record["identity"]["profile"])):
            return {"outside_fixture_profile": True}
        directories = sorted(temporary.glob(self.product["productId"] + "-setup-*"))[-8:]
        return [
            observed_file(directory / "Product-Setup.exe", temporary) for directory in directories
        ]

    def invoke(self, executable, *args, expected=0, timeout=150):
        event = {
            "phase": self.phase,
            "executable": executable.name,
            "sha256": digest(executable),
            "artifact_bytes": executable.stat().st_size,
            "arguments": list(args),
            "expected_exit_code": expected,
            "started_utc": datetime.now(UTC).isoformat(),
        }
        started = time.monotonic()
        self.record["executions"].append(event)
        atomic_json(self.args.output, self.record)
        try:
            process = subprocess.Popen([str(executable), *args], cwd=str(executable.parent))
            self.children.append(process)
            event["pid"] = process.pid
            atomic_json(self.args.output, self.record)
            deadline = started + timeout
            while process.poll() is None:
                if time.monotonic() >= deadline:
                    event["timed_out"] = True
                    self.capture_diagnostics("public_executable_timeout")
                    # Do not kill an installer or application to make a test pass.
                    raise TimeoutError(
                        "Lifecycle EXE did not finish; fixture process remains " + str(process.pid)
                    )
                dialog = self.win.application_dialog(executable, self.product["productName"])
                if dialog and dialog[1] == process.pid:
                    controls = self.win.dialog_controls(dialog[0])
                    event["unexpected_product_dialog"] = {"hwnd": dialog[0], "controls": controls}
                    self.capture_diagnostics("unexpected_product_error_dialog")
                    if single_ok_button_id(controls) is not None:
                        event["exit_code"], event["acknowledged_button_id"] = (
                            self.win.dismiss_application_dialog(
                                dialog, executable, self.product["productName"]
                            )
                        )
                        event["dialog_acknowledged"] = True
                    raise RuntimeError(
                        "The lifecycle executable displayed a product error dialog; "
                        f"exit code {event.get('exit_code', 'not observed')}"
                    )
                time.sleep(0.2)
            actual = process.returncode
            event["exit_code"] = actual
        finally:
            event["elapsed_seconds"] = round(time.monotonic() - started, 6)
            atomic_json(self.args.output, self.record)
        if actual != expected:
            raise RuntimeError(f"Lifecycle EXE exit code was {actual}; expected {expected}")
        return actual

    def registration(self):
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                self.registry_key,
                0,
                winreg.KEY_READ | winreg.KEY_WOW64_64KEY,
            ) as key:
                return {
                    name: winreg.QueryValueEx(key, name)[0]
                    for name in ("InstallLocation", "DisplayVersion", "UninstallString")
                }
        except FileNotFoundError:
            return None

    def registered_uninstaller(self):
        registered = self.registration()
        if not registered or not self.install.samefile(registered["InstallLocation"]):
            raise RuntimeError("Cannot verify the registered uninstaller's installation directory")
        command = registered["UninstallString"]
        if not isinstance(command, str):
            raise RuntimeError("Invalid registered uninstaller command")
        count = ctypes.c_int()
        parsed = self.win.shell.CommandLineToArgvW(command, ctypes.byref(count))
        if not parsed:
            raise RuntimeError("Cannot parse the registered uninstaller command")
        try:
            if count.value != 1:
                raise RuntimeError("Registered uninstaller command contains unexpected arguments")
            path = Path(parsed[0]).resolve(strict=True)
        finally:
            self.win.kernel.LocalFree(parsed)
        if not path.parent.samefile(self.install) or not re.fullmatch(
            r"unins[0-9]{3}\.exe", path.name, re.IGNORECASE
        ):
            raise RuntimeError("Registered uninstaller escapes the fixture installation")
        return path

    def manifest(self):
        value = json.loads((self.install / "install-manifest.json").read_text(encoding="utf-8-sig"))
        if value.get("productId") != self.product["productId"] or not isinstance(
            value.get("files"), list
        ):
            raise RuntimeError("Unexpected installed payload inventory")
        return value

    def inventory(self):
        files = {}
        for entry in self.manifest()["files"]:
            relative = PurePosixPath(entry["path"].replace("\\", "/"))
            if relative.is_absolute() or ".." in relative.parts or ":" in str(relative):
                raise RuntimeError("Unsafe payload inventory path")
            path = self.install.joinpath(*relative.parts)
            if not path.resolve().is_relative_to(self.install):
                raise RuntimeError("Payload inventory escapes the fixture installation")
            if not re.fullmatch(r"[a-fA-F0-9]{64}", entry["sha256"]):
                raise RuntimeError("Invalid inventory digest")
            files[str(relative)] = (path, entry["sha256"].lower())
        if self.product["applicationExe"] not in files or "product.json" not in files:
            raise RuntimeError("Application or product metadata is absent from inventory")
        return files

    def fingerprint(self):
        files = {key: value[0] for key, value in self.inventory().items()}
        for name in ("VERSION.txt", "install-manifest.json", "product.json", "INSTALLING.txt"):
            files[name] = self.install / name
        result = {}
        for name, path in files.items():
            result[name] = (
                (path.stat().st_mtime_ns, path.stat().st_size, digest(path))
                if path.is_file()
                else None
            )
        return result

    def verify_install(self, version):
        if (self.install / "VERSION.txt").read_text(encoding="utf-8-sig").strip() != version:
            raise RuntimeError("Installed version marker differs from expected version")
        if self.manifest().get("version") != version or (self.install / "INSTALLING.txt").exists():
            raise RuntimeError("Installation has no consistent completed state")
        for path, expected in self.inventory().values():
            if not path.is_file() or digest(path) != expected:
                raise RuntimeError("Installed payload inventory verification failed: " + path.name)
        registered = self.registration()
        if (
            not registered
            or registered["DisplayVersion"] != version
            or not self.install.samefile(registered["InstallLocation"])
        ):
            raise RuntimeError("Current-user uninstall registration is missing or inconsistent")
        if not self.shortcut.is_file():
            raise RuntimeError("Current-user Start menu shortcut is missing")
        shortcut_path = str(self.shortcut).replace("'", "''")
        link = powershell(
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            f"$l = (New-Object -ComObject WScript.Shell).CreateShortcut('{shortcut_path}'); "
            "@{ target=$l.TargetPath; arguments=$l.Arguments; workingDirectory=$l.WorkingDirectory } | ConvertTo-Json -Compress"
        )
        if (
            not self.application.samefile(link["target"])
            or link["arguments"]
            or not self.install.samefile(link["workingDirectory"])
        ):
            raise RuntimeError(
                "Start menu shortcut does not target the installed application directly"
            )

    def server(self):
        try:
            info = json.loads((self.data / "server-info.json").read_text(encoding="utf-8"))
            if (
                not isinstance(info.get("port"), int)
                or not 1 <= info["port"] <= 65535
                or not isinstance(info.get("pid"), int)
                or info["pid"] <= 0
                or not re.fullmatch(r"[0-9a-f]{32}", info.get("instance", ""))
                or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", info.get("launch", ""))
            ):
                return None
            image = self.win.image(info["pid"])
            if image is None or not image.is_relative_to(self.install):
                raise RuntimeError("The server is not owned by the installed private runtime")
            with build_opener(ProxyHandler({})).open(
                f"http://127.0.0.1:{info['port']}/health", timeout=1
            ) as response:
                health = json.load(response)
            if (
                health.get("service") != "aruba2930f-local"
                or health.get("instance") != info["instance"]
            ):
                return None
            if health.get("version") != info.get("version"):
                raise RuntimeError("Server health and instance metadata versions disagree")
            return info
        except FileNotFoundError, json.JSONDecodeError, URLError, TimeoutError, ConnectionError:
            return None

    def window_wait_diagnostics(self, info, started, include_processes):
        sample = {
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "captured_utc": datetime.now(UTC).isoformat(),
            "server_info_present": (self.data / "server-info.json").is_file(),
        }
        try:
            live = self.server()  # /health only: never authenticates or attaches presence.
            sample["healthy"] = live is not None
            sample["same_instance"] = bool(live and live["instance"] == info["instance"])
        except Exception as error:
            sample["health_inspection_error"] = diagnostic_error(error)
        if include_processes:
            try:
                processes = self.win.owned_processes(
                    self.record["identity"]["sid"],
                    self.browser_profile,
                    f"http://127.0.0.1:{info['port']}/start/{info['launch']}",
                )
                edges = [
                    row
                    for row in processes["processes"]
                    if str(row.get("name", "")).casefold() == "msedge.exe"
                ]
                sample["edge_processes"] = edges
                sample["processes_truncated"] = processes["truncated"]
                sample["windows"] = self.win.owned_windows(edges)
            except Exception as error:
                sample["window_inspection_error"] = diagnostic_error(error)
        return sample

    def running(self, version):
        info = wait_for(
            "Installed local web server did not become healthy", self.server, timeout=60
        )
        if info["version"] != version:
            raise RuntimeError("The actual private runtime is not the expected product version")
        observation = {"phase": self.phase, "samples": []}
        self.record.setdefault("window_waits", []).append(observation)
        started, next_sample = time.monotonic(), 0.0
        snapshot_times = iter((0, 5, 15, 30, 55))
        next_snapshot = next(snapshot_times)

        def ready_windows():
            nonlocal next_sample, next_snapshot
            windows = self.win.windows(self.browser_profile)  # Existing acceptance gates.
            elapsed = time.monotonic() - started
            if not windows and elapsed >= next_sample and len(observation["samples"]) < 31:
                full = elapsed >= next_snapshot
                observation["samples"].append(self.window_wait_diagnostics(info, started, full))
                if full:
                    next_snapshot = next(snapshot_times, float("inf"))
                next_sample = time.monotonic() - started + 2
                atomic_json(self.args.output, self.record)
            return windows

        windows = wait_for(
            "Dedicated installed application window did not appear",
            ready_windows,
            timeout=60,
        )
        if len(windows) != 1:
            raise RuntimeError("Expected exactly one owned application window")
        live = self.server()
        if (
            live is None
            or any(live[key] != info[key] for key in ("pid", "instance", "version"))
            or live["version"] != version
        ):
            raise RuntimeError("Application window appeared without the original healthy backend")
        return live, windows[0]

    def stop(self):
        def stage(name):
            self.record["shutdown_stage"] = name
            atomic_json(self.args.output, self.record)

        stage("inspect_server")
        info = self.server()
        if info:
            opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
            base = f"http://127.0.0.1:{info['port']}"
            stage("authenticate_local_shutdown")
            with opener.open(base + "/start/" + info["launch"], timeout=5) as response:
                if response.status != 200:
                    raise RuntimeError("Local application authentication did not complete")
            with opener.open(base + "/api/bootstrap", timeout=5) as response:
                token = json.load(response)["token"]
            request = Request(
                base + "/api/shutdown",
                method="POST",
                data=b"{}",
                headers={
                    "Origin": base,
                    "Content-Type": "application/json",
                    "X-Local-Token": token,
                },
            )
            stage("request_local_shutdown")
            with opener.open(request, timeout=10) as response:
                if not json.load(response).get("stopped"):
                    raise RuntimeError("Application did not accept authenticated shutdown")
            stage("wait_server_process_exit")
            self.win.wait_process(info["pid"])
        stage("wait_server_info_removal")
        wait_for(
            "Server instance metadata remained after graceful shutdown",
            lambda: not (self.data / "server-info.json").exists(),
            timeout=25,
        )
        stage("wait_app_mutex_release")
        wait_for(
            "Installed application host did not release its lifetime guard",
            lambda: not self.win.mutex_exists(self.product["appMutex"]),
            timeout=20,
        )
        stage("close_owned_browser_windows")
        for hwnd in self.win.windows(self.browser_profile):
            self.win.user.PostMessageW(
                hwnd, 0x0010, 0, 0
            )  # WM_CLOSE on this fixture's owned Edge app only.
        stage("wait_owned_browser_windows_closed")
        wait_for(
            "Owned application window did not close",
            lambda: not self.win.windows(self.browser_profile),
            timeout=25,
        )
        stage("complete")

    def seed_sentinels(self):
        root = self.data / "distribution-fixture"
        root.mkdir(exist_ok=False)
        self.sentinel_db = root / "preserved.sqlite3"
        with closing(sqlite3.connect(self.sentinel_db)) as db, db:
            db.execute(
                "CREATE TABLE fixture_sentinel (id INTEGER PRIMARY KEY, value TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT INTO fixture_sentinel VALUES (?,?)",
                [(1, "synthetic saved configuration"), (2, "한글 보존 확인")],
            )
        (root / "known-hosts.fixture").write_text(
            "192.0.2.10 synthetic-test-trust-pin\n", encoding="utf-8"
        )
        (root / "backup-output.fixture").write_text(
            "Synthetic backup preservation sentinel; no device data.\n", encoding="utf-8"
        )
        (root / "history.fixture.log").write_text(
            "Synthetic saved history preservation sentinel.\n", encoding="utf-8"
        )
        self.sentinels = {str(path.relative_to(self.data)): digest(path) for path in root.iterdir()}
        self.record["synthetic_state"] = {"files_sha256": self.sentinels, "sqlite_expected_rows": 2}

    def verify_sentinels(self):
        if self.sentinels is None:
            return
        for relative, expected in self.sentinels.items():
            path = self.data / relative
            if not path.is_file() or digest(path) != expected:
                raise RuntimeError("User-data sentinel changed or disappeared: " + relative)
        with closing(
            sqlite3.connect(self.sentinel_db.resolve().as_uri() + "?mode=ro", uri=True)
        ) as db:
            rows = db.execute("SELECT id, value FROM fixture_sentinel ORDER BY id").fetchall()
        if rows != [(1, "synthetic saved configuration"), (2, "한글 보존 확인")]:
            raise RuntimeError("Preserved SQLite sentinel rows changed")

    def repeat(self, executable, version):
        info, hwnd = self.running(version)
        before = self.fingerprint()
        self.win.user.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        wait_for("Application window could not be minimized", lambda: self.win.user.IsIconic(hwnd))
        started = time.monotonic()
        self.invoke(executable)
        wait_for(
            "Repeat launch did not restore the original application window",
            lambda: self.win.user.IsWindowVisible(hwnd) and not self.win.user.IsIconic(hwnd),
            timeout=25,
        )
        after, restored = self.running(version)
        if restored != hwnd or any(
            after[name] != info[name] for name in ("instance", "pid", "port")
        ):
            raise RuntimeError("Repeat launch started a second server or replaced the owned window")
        if self.fingerprint() != before:
            raise RuntimeError("Repeat launch rewrote installed payload or version timestamps")
        self.verify_sentinels()
        return {
            "same_window": True,
            "same_server_pid": True,
            "same_server_instance": True,
            "window_handle_before": hwnd,
            "window_handle_after": restored,
            "server_pid_before": info["pid"],
            "server_pid_after": after["pid"],
            "server_instance_sha256": hashlib.sha256(info["instance"].encode()).hexdigest(),
            "restore_elapsed_seconds": round(time.monotonic() - started, 6),
            "installed_hashes_and_timestamps_unchanged": True,
        }

    def partial(self):
        candidates = [
            (name, path) for name, (path, _) in self.inventory().items() if name.endswith(".css")
        ]
        if not candidates:
            raise RuntimeError(
                "No inventoried static asset is available for the partial-install fixture"
            )
        name, path = sorted(candidates)[0]
        path.unlink()  # A single required static asset, only in the proven disposable profile.
        return name

    def uninstall(self, executable=None, *, registered=False):
        if registered:
            self.invoke(
                self.registered_uninstaller(), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
            )
        else:
            self.invoke(executable, "--uninstall", "--silent")
        wait_for(
            "Uninstall did not remove application and Start menu entry",
            lambda: not self.application.exists() and not self.shortcut.exists(),
            timeout=30,
        )
        if self.registration() is not None:
            raise RuntimeError("Uninstall registration remains")
        # Inno's uninstaller deletes itself after its launching process exits.
        # Do not mistake that transient directory for a broken prior install.
        wait_for(
            "Uninstaller did not finish removing the program directory",
            lambda: not self.install.exists(),
            timeout=40,
        )
        self.verify_sentinels()

    def prepare_environment(self):
        self.progress("preflight")
        if sys.platform != "win32" or not self.args.fixture_account:
            raise RuntimeError(
                "Use the Windows companion harness with its disposable fixture account"
            )
        self.win = Windows()
        identity, local, programs = self.win.identity(
            self.args.expected_user, self.args.expected_session
        )
        self.record["identity"] = identity
        self.record["gui"] = self.win.desktop_identity(self.args.expected_desktop)
        os_version = sys.getwindowsversion()
        self.record["windows"] = {
            "major": os_version.major,
            "minor": os_version.minor,
            "build": os_version.build,
            "product_type": os_version.product_type,
            "process_bits": ctypes.sizeof(ctypes.c_void_p) * 8,
            "machine": platform.machine(),
            "is_windows_11_client": os_version.product_type == 1 and os_version.build >= 22000,
        }
        validate_fixture_windows(
            os_version.build,
            os_version.product_type,
            self.record["windows"]["process_bits"],
            self.record["windows"]["machine"],
            comparison=self.record.get("server_2022_comparison", False),
        )
        self.product = json.loads(self.args.product.read_text(encoding="utf-8-sig"))
        self.win.application_title = self.product["windowTitle"]
        for key in ("installSubdir", "dataSubdir", "applicationExe"):
            value = self.product[key]
            if (
                not isinstance(value, str)
                or not value
                or any(ch in value for ch in "/\\:")
                or value in (".", "..")
            ):
                raise RuntimeError("Unsafe product path component")
        self.install = (local / "Programs" / self.product["installSubdir"]).resolve()
        self.state_root = (local / self.product["dataSubdir"]).resolve()
        self.data = self.state_root / "data"
        self.browser_profile = self.state_root / "browser-profile"
        self.application = self.install / self.product["applicationExe"]
        self.shortcut = programs / (self.product["productName"] + ".lnk")
        self.registry_key = (
            "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\"
            + self.product["appId"]
            + "_is1"
        )

    def run(self):
        self.prepare_environment()
        if (
            self.install.exists()
            or self.state_root.exists()
            or self.shortcut.exists()
            or self.registration() is not None
        ):
            raise RuntimeError("Pre-existing installation or user data detected; fixture refused")
        artifacts = {}
        for label in ("installer", "previous", "newer"):
            path = getattr(self.args, label).resolve(strict=True)
            setattr(self.args, label, path)
            artifacts[label] = {
                "sha256": digest(path),
                "file_version": self.win.file_version(path),
                "bytes": path.stat().st_size,
            }
        current, older, newer = (
            artifacts[label]["file_version"] for label in ("installer", "previous", "newer")
        )
        if not version_tuple(older) < version_tuple(current) < version_tuple(newer):
            raise RuntimeError("Transition fixtures must satisfy previous < current < newer")
        self.record["artifacts"] = artifacts
        self.record["installer_sha256"] = artifacts["installer"]["sha256"]
        self.namespace_preflight()
        self.restricted_namespace_diagnostics()
        self.ready_for_cleanup = True

        self.progress("first_plain_install_and_automatic_launch")
        self.invoke(self.args.installer)
        info, _ = self.running(current)
        self.verify_install(current)
        self.seed_sentinels()
        self.passed(
            "first_install",
            automatic_window=True,
            private_runtime=True,
            version=info["version"],
            server_image=str(self.win.image(info["pid"]).relative_to(self.install)),
        )

        self.progress("repeat_download_restores_existing_window")
        self.passed("repeat_launch", **self.repeat(self.args.installer, current))

        self.progress("running_application_blocks_replacement_and_uninstall")
        before, instance = self.fingerprint(), self.server()
        self.invoke(self.args.newer, "--install", "--silent", "--no-launch", expected=5)
        self.invoke(self.args.installer, "--uninstall", "--silent", expected=5)
        if self.fingerprint() != before or self.server()["instance"] != instance["instance"]:
            raise RuntimeError("Blocked lifecycle operation altered the running application")
        self.verify_sentinels()
        self.passed("running_app_blocks_update_and_uninstall", update_exit=5, uninstall_exit=5)

        self.progress("installed_start_menu_relaunch")
        self.stop()
        os.startfile(self.shortcut)
        self.running(current)
        self.passed("start_menu_relaunch", direct_application_target=True)
        self.stop()

        self.progress("uninstall_preserves_user_state")
        self.uninstall(self.args.installer)
        self.passed("uninstall_preserves_user_state", sqlite_and_file_hashes_unchanged=True)

        self.progress("older_fixture_install")
        self.invoke(self.args.previous, "--install", "--silent", "--no-launch")
        self.verify_install(older)
        self.verify_sentinels()
        if (self.data / "server-info.json").exists():
            raise RuntimeError("--no-launch unexpectedly started the server")
        self.passed("older_fixture_install", version=older, no_launch=True)

        self.progress("upgrade_to_current_and_automatic_launch")
        self.invoke(self.args.installer)
        self.running(current)
        self.verify_install(current)
        self.verify_sentinels()
        self.passed(
            "upgrade_preserves_user_state",
            previous=older,
            current=current,
            sqlite_and_file_hashes_unchanged=True,
        )
        self.stop()

        self.progress("same_version_partial_install_repair")
        removed = self.partial()
        obsolete = self.install / "localweb" / "distribution_fixture_obsolete.py"
        if not obsolete.parent.is_dir() or obsolete.exists():
            raise RuntimeError("Unexpected installation layout for obsolete-module fixture")
        obsolete_bytes = b"# Synthetic obsolete module; never imported.\nfixture = 'preserve-me'\n"
        obsolete.write_bytes(obsolete_bytes)
        self.invoke(self.args.installer, "--repair", "--silent", "--no-launch")
        self.verify_install(current)
        self.verify_sentinels()
        backups = list(
            (self.data / "repair-backups").glob("*/localweb/distribution_fixture_obsolete.py")
        )
        if obsolete.exists() or len(backups) != 1 or backups[0].read_bytes() != obsolete_bytes:
            raise RuntimeError("Repair did not preserve and remove the obsolete program module")
        # This backup becomes user data too: later upgrades and uninstall must
        # preserve it byte-for-byte along with the SQLite, trust and output files.
        backup_relative = str(backups[0].relative_to(self.data))
        self.sentinels[backup_relative] = digest(backups[0])
        self.invoke(self.args.installer)
        self.running(current)
        self.passed(
            "same_version_partial_repair",
            removed_asset=removed,
            version=current,
            starts_after_repair=True,
            obsolete_module_removed=True,
            obsolete_module_backup=backup_relative,
            obsolete_module_sha256=self.sentinels[backup_relative],
        )
        self.stop()

        self.progress("corrupt_installed_executable_repair")
        expected_application = self.inventory()[self.product["applicationExe"]][1]
        self.application.write_bytes(
            b"MZ"
        )  # Invalid PE with valid independent version records intact.
        self.invoke(self.args.installer, "--repair", "--silent", "--no-launch")
        self.verify_install(current)
        self.verify_sentinels()
        if digest(self.application) != expected_application:
            raise RuntimeError("Matching EXE did not restore the corrupted application executable")
        self.invoke(self.args.installer)
        self.running(current)
        self.passed(
            "corrupt_application_executable_repair",
            marker_registry_manifest_preserved=True,
            restored_sha256=expected_application,
            starts_after_repair=True,
        )
        self.stop()

        self.progress("missing_uninstall_log_repair")
        uninstaller = self.registered_uninstaller()
        uninstall_log = uninstaller.with_suffix(".dat")
        if not uninstall_log.is_file():
            raise RuntimeError("Uninstall-log deletion fixture requires an existing registered log")
        uninstall_log.unlink()
        self.invoke(self.args.installer, "--repair", "--silent", "--no-launch")
        self.verify_install(current)
        repaired_uninstaller = self.registered_uninstaller()
        if not repaired_uninstaller.with_suffix(".dat").is_file():
            raise RuntimeError("Matching EXE did not rebuild the registered uninstall log")
        self.verify_sentinels()
        self.passed("missing_uninstall_log_repair", registered_basename=repaired_uninstaller.name)

        self.progress("registered_windows_settings_uninstall_and_reinstall")
        self.uninstall(registered=True)
        self.invoke(self.args.installer, "--install", "--silent", "--no-launch")
        self.verify_install(current)
        self.verify_sentinels()
        self.passed(
            "registered_uninstall_and_reinstall",
            direct_registered_executable=True,
            repaired_uninstall_log_usable=True,
            sqlite_and_file_hashes_unchanged=True,
        )

        self.progress("interrupted_installation_blocks_installed_shortcut")
        pending = self.install / "INSTALLING.txt"
        pending.write_text(current + "\n", encoding="ascii")
        before = self.fingerprint()
        os.startfile(self.shortcut)
        dialog = wait_for(
            "Interrupted installation did not show the installed shortcut's guard dialog",
            lambda: self.win.application_dialog(self.application, self.product["productName"]),
            timeout=30,
        )
        guard_exit, guard_button = self.win.dismiss_application_dialog(
            dialog, self.application, self.product["productName"]
        )
        if (
            guard_exit != 3
            or (self.data / "server-info.json").exists()
            or self.win.windows(self.browser_profile)
            or self.fingerprint() != before
        ):
            raise RuntimeError(
                "Installed shortcut did not refuse the interrupted installation cleanly"
            )
        self.verify_sentinels()
        self.passed(
            "interrupted_installation_blocks_shortcut",
            actual_shortcut_invoked=True,
            owned_guard_dialog_acknowledged=True,
            acknowledged_button_id=guard_button,
            exit_code=guard_exit,
            server_not_started=True,
        )
        self.invoke(self.args.installer, "--repair", "--silent", "--no-launch")
        self.verify_install(current)

        self.progress("newer_fixture_install")
        self.invoke(self.args.newer)
        self.running(newer)
        self.verify_install(newer)
        self.verify_sentinels()
        self.passed("newer_fixture_install", version=newer)

        self.progress("older_download_keeps_newer_installation")
        details = self.repeat(self.args.previous, newer)
        before = self.fingerprint()
        self.invoke(self.args.previous, "--install", "--silent", "--no-launch")
        if self.fingerprint() != before:
            raise RuntimeError("Explicit old installation downgraded the newer product")
        self.passed("older_download_preserves_newer", **details, explicit_install_noop=True)
        self.stop()

        self.progress("older_download_refuses_newer_partial_installation")
        removed = self.partial()
        before = self.fingerprint()
        for operation in ("--repair", "--install"):
            self.invoke(self.args.previous, operation, "--silent", "--no-launch", expected=4)
        if self.fingerprint() != before:
            raise RuntimeError("Old download changed an incomplete newer installation")
        self.verify_sentinels()
        self.passed(
            "older_download_refuses_newer_partial",
            removed_asset=removed,
            repair_exit=4,
            install_exit=4,
        )
        self.invoke(self.args.newer, "--repair", "--silent", "--no-launch")
        self.verify_install(newer)

        self.progress("final_uninstall_and_state_preservation")
        self.uninstall(self.args.newer)
        self.passed("final_uninstall_preserves_user_state", sqlite_and_file_hashes_unchanged=True)
        for label, expected in artifacts.items():
            if digest(getattr(self.args, label)) != expected["sha256"]:
                raise RuntimeError("A public EXE fixture changed during qualification")
        self.complete()

    def complete(self):
        if self.record.get("server_2022_comparison"):
            self.record["comparison_passed"] = True
        else:
            self.record["ok"] = True
            self.record["passed"] = True
        self.record["phase"] = "complete"

    def diagnose_edge_rendering(self):
        """Run only after the real first-launch failure and graceful server shutdown."""
        edge = next(
            (
                path
                for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")
                if os.environ.get(variable)
                and (
                    path := Path(os.environ[variable]) / "Microsoft/Edge/Application/msedge.exe"
                ).is_file()
            ),
            None,
        )
        if edge is None:
            raise RuntimeError("Edge executable not found for independent fixture probe")
        profile = self.args.output.parent / ("edge-render-probe-" + uuid.uuid4().hex)
        profile.mkdir()

        def observe(expected_profile, url):
            snapshot = self.win.owned_processes(
                self.record["identity"]["sid"], expected_profile, url
            )
            scoped = [
                row
                for row in snapshot["processes"]
                if row.get("edge", {}).get("expected_executable_matches")
                and row["edge"].get("profile_argument_matches")
            ]
            browsers = [
                row
                for row in scoped
                if row["edge"]["kind"] == "browser" and row["edge"].get("app_argument_matches")
            ]
            windows = [
                window
                for window in self.win.owned_windows(browsers)
                if window["class"] == "Chrome_WidgetWin_1" and window["visible"]
            ]
            closed = 0
            for window in windows:
                pid = wintypes.DWORD()
                self.win.user.GetWindowThreadProcessId(window["hwnd"], ctypes.byref(pid))
                image = self.win.image(pid.value)
                if (
                    pid.value == window["pid"]
                    and image is not None
                    and image.resolve() == edge.resolve()
                    and self.win.user.PostMessageW(window["hwnd"], 0x0010, 0, 0)
                ):
                    closed += 1
            return {
                "processes_truncated": snapshot["truncated"],
                "owned_browser_count": len(browsers),
                "observed_renderer_count": sum(row["edge"]["kind"] == "renderer" for row in scoped),
                "owned_visible_windows": len(windows),
                "close_messages_accepted": closed,
            }

        return edge_render_probe(edge, profile, observe)

    def execute(self):
        try:
            if self.args.diagnostics_only:
                self.record["scope"] = "read-only failure evidence; not lifecycle qualification"
                self.prepare_environment()
                self.progress("read_only_failure_diagnostics")
                self.capture_diagnostics("host_fallback")
                self.record["diagnostic_capture_complete"] = True
            else:
                self.run()
        except Exception as exc:
            self.record["failure"] = {
                "phase": self.phase,
                **diagnostic_error(exc),
            }
            atomic_json(self.args.output, self.record)
            if not any(item["phase"] == self.phase for item in self.record.get("diagnostics", [])):
                try:
                    self.capture_diagnostics("lifecycle_failure")
                except Exception as inspection:
                    self.record["diagnostic_capture_error"] = diagnostic_error(inspection)
            if self.ready_for_cleanup:
                try:
                    self.stop()
                except Exception as cleanup:
                    self.record["cleanup_error"] = (
                        type(cleanup).__name__ + ": graceful fixture shutdown incomplete"
                    )
                    self.record["cleanup_failure"] = {
                        "stage": self.record.get("shutdown_stage"),
                        **diagnostic_error(cleanup),
                    }
            if (
                self.phase == "first_plain_install_and_automatic_launch"
                and (
                    self.record.get("window_waits")
                    or (self.record.get("server_2022_comparison") and self.record["executions"])
                )
                and self.record.get("shutdown_stage") == "complete"
            ):
                try:
                    self.record["independent_edge_render_probe"] = self.diagnose_edge_rendering()
                except Exception as probe_error:
                    self.record["independent_edge_render_probe"] = {
                        "error_type": type(probe_error).__name__,
                        "winerror": getattr(probe_error, "winerror", None),
                    }
                atomic_json(self.args.output, self.record)
            print(
                "Windows distribution validation failed in "
                + self.phase
                + ": "
                + type(exc).__name__,
                file=sys.stderr,
            )
        finally:
            self.record["finished_utc"] = datetime.now(UTC).isoformat()
            self.record["unresolved_fixture_processes"] = [
                child.pid for child in self.children if child.poll() is None
            ]
            atomic_json(self.args.output, self.record)
        if self.args.diagnostics_only:
            return 0 if self.record.get("diagnostic_capture_complete") else 1
        if self.record.get("server_2022_comparison"):
            return 0 if self.record["comparison_passed"] else 1
        return 0 if self.record["passed"] else 1


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--restricted-namespace-helper":
        try:
            result = Windows().restricted_namespace_probe(int(sys.argv[2]))
        except Exception:
            return 92  # No raw exception, browser data or command enters helper output.
        print(json.dumps(result), flush=True)  # Reversion has already been proved.
        return 0
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("installer", "previous", "newer", "output", "product"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--expected-user", required=True)
    parser.add_argument("--expected-desktop", required=True)
    parser.add_argument("--expected-session", type=int, required=True)
    parser.add_argument("--fixture-account", action="store_true")
    parser.add_argument("--server-2022-comparison", action="store_true")
    parser.add_argument(
        "--diagnostics-only",
        action="store_true",
        help="Capture existing fixture state without launching, stopping or changing the product",
    )
    return Trial(parser.parse_args()).execute()


if __name__ == "__main__":
    raise SystemExit(main())
