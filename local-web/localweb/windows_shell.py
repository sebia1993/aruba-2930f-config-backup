"""Optional installed Windows shell; portable operation needs none of these APIs.

The browser profile belongs to this product and data root. Window restoration
requires both that profile's Edge process tree and the exact application title.
No device requests, account values, or authenticated URLs enter persistent logs.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import ntpath
import os
import re
import subprocess
import threading
import time
import webbrowser
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


class ShellError(RuntimeError):
    def __init__(self, code: str, message: str, *, stage: str | None = None):
        super().__init__(message)
        self.code = code
        self.stage = stage


@dataclass(frozen=True)
class InstalledProduct:
    product_id: str
    product_name: str
    public_exe: str
    data_subdir: str
    app_mutex: str
    window_title: str
    download_mutex_prefix: str


def load_product(root: Path) -> InstalledProduct | None:
    file = root / "product.json"
    if not file.is_file():
        return None
    try:
        if file.stat().st_size > 16_384:
            raise ValueError
        value = json.loads(file.read_text(encoding="utf-8-sig"))
        product = InstalledProduct(
            *(
                value[key]
                for key in (
                    "productId",
                    "productName",
                    "publicExe",
                    "dataSubdir",
                    "appMutex",
                    "windowTitle",
                    "downloadMutexPrefix",
                )
            )
        )
        if any(
            not isinstance(v, str) or not v or len(v) > 160 or any(ord(c) < 32 for c in v)
            for v in vars(product).values()
        ):
            raise ValueError
        component = r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}"
        if not re.fullmatch(component, product.product_id) or not re.fullmatch(
            component, product.data_subdir
        ):
            raise ValueError
        if not re.fullmatch(component + r"\.exe", product.public_exe, re.I):
            raise ValueError
        if not re.fullmatch(r"Local\\[A-Za-z0-9_.-]+", product.app_mutex):
            raise ValueError
        if not re.fullmatch(r"Local\\[A-Za-z0-9_.-]+", product.download_mutex_prefix):
            raise ValueError
        return product
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise ShellError(
            "installed_manifest_invalid",
            "설치 정보를 읽을 수 없습니다. 설치 파일로 복구를 실행하세요.",
        ) from exc


def browser_profile(product: InstalledProduct, directory: Path) -> Path:
    base = Path(os.environ["LOCALAPPDATA"]) / product.data_subdir
    profile = base / "browser-profile"
    if directory.resolve() != (base / "data").resolve():
        # Explicit --data-dir instances must never restore another instance's UI.
        key = hashlib.sha256(str(directory.resolve()).casefold().encode("utf-8")).hexdigest()[:20]
        profile /= "instances/" + key
    return profile


def find_edge() -> Path:
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        value = os.environ.get(variable)
        if value:
            candidate = Path(value) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if candidate.is_file():
                return candidate.resolve()
    raise ShellError(
        "edge_missing",
        "Microsoft Edge를 찾을 수 없습니다. Windows의 Microsoft Edge 설치를 복구한 뒤 다시 실행하세요.",
    )


def _kernel():
    from ctypes import wintypes

    library = ctypes.WinDLL("kernel32", use_last_error=True)
    library.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    library.CreateMutexW.restype = wintypes.HANDLE
    library.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    library.WaitForSingleObject.restype = wintypes.DWORD
    library.ReleaseMutex.argtypes = (wintypes.HANDLE,)
    library.ReleaseMutex.restype = wintypes.BOOL
    library.CloseHandle.argtypes = (wintypes.HANDLE,)
    library.CloseHandle.restype = wintypes.BOOL
    library.GetCurrentProcess.restype = wintypes.HANDLE
    library.LocalFree.argtypes = (ctypes.c_void_p,)
    library.LocalFree.restype = ctypes.c_void_p
    library.OpenEventW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    library.OpenEventW.restype = wintypes.HANDLE
    library.SetEvent.argtypes = (wintypes.HANDLE,)
    library.SetEvent.restype = wintypes.BOOL
    return library


def _current_user_sid():
    from ctypes import wintypes

    kernel = _kernel()
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    security.OpenProcessToken.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    )
    security.GetTokenInformation.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )
    security.ConvertSidToStringSidW.argtypes = (
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.LPWSTR),
    )
    token = wintypes.HANDLE()
    if not security.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        needed = wintypes.DWORD()
        security.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))
        if not 0 < needed.value <= 65536:
            raise OSError("Current token identity is unavailable")
        value = ctypes.create_string_buffer(needed.value)
        if not security.GetTokenInformation(token, 1, value, needed, ctypes.byref(needed)):
            raise ctypes.WinError(ctypes.get_last_error())
        sid_pointer = ctypes.cast(value, ctypes.POINTER(ctypes.c_void_p))[0]
        text = wintypes.LPWSTR()
        if not security.ConvertSidToStringSidW(sid_pointer, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            kernel.LocalFree(text)
    finally:
        kernel.CloseHandle(token)


def _open_ready_event(name):
    # The public EXE creates this event; the runtime never creates a substitute.
    handle = _kernel().OpenEventW(2, False, name)  # EVENT_MODIFY_STATE only.
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _set_ready_event(handle):
    if not _kernel().SetEvent(handle):
        raise ctypes.WinError(ctypes.get_last_error())


@contextmanager
def startup_handoff(product):
    if product is None:
        yield None
        return
    name = os.environ.pop(product.product_id + "_LAUNCH_READY_EVENT", None)
    if name is None:
        yield None
        return
    try:
        sid = _current_user_sid()
        if not isinstance(sid, str) or not re.fullmatch(r"S-1(?:-[0-9]+)+", sid):
            raise ValueError("Invalid current token SID")
        prefix = product.download_mutex_prefix + sid + ".Ready."
        if not isinstance(name, str) or not re.fullmatch(
            re.escape(prefix) + r"[0-9a-fA-F]{32}", name
        ):
            raise ValueError("Invalid startup event name")
        handle = _open_ready_event(name)
    except (OSError, ValueError) as error:
        raise ShellError(
            "startup_handoff_failed", "앱 시작 확인을 연결할 수 없습니다. 다시 실행하세요."
        ) from error
    guard = threading.Lock()

    def take_handle():
        nonlocal handle
        with guard:
            current, handle = handle, None
            return current

    def ready():
        current = take_handle()
        if current is not None:
            try:
                _set_ready_event(current)
            finally:
                _close_handle(current)

    try:
        yield ready
    finally:
        remaining = take_handle()
        if remaining is not None:
            _close_handle(remaining)


def _create_mutex(name):
    # The C# application host can already hold this named object. Its existence,
    # not initial ownership, is the installer signal; instance.lock owns the server.
    handle = _kernel().CreateMutexW(None, False, name)
    if not handle:
        raise ShellError(
            "application_lock_failed", "앱 실행 잠금을 만들 수 없습니다. 다시 실행하세요."
        )
    return handle


def _close_handle(handle):
    _kernel().CloseHandle(handle)


def _wait_mutex(handle):
    status = _kernel().WaitForSingleObject(handle, 10_000)
    if status == 0xFFFFFFFF:
        raise ShellError("window_lock_failed", "앱 창 실행 잠금을 확인할 수 없습니다.")
    return status in (0, 0x80)  # Acquired, or abandoned by a terminated launcher.


def _release_mutex(handle):
    _kernel().ReleaseMutex(handle)


@contextmanager
def application_mutex(product):
    if product is None:
        yield
        return
    handle = _create_mutex(product.app_mutex)
    try:
        yield
    finally:
        _close_handle(handle)


@contextmanager
def _window_mutex(product):
    handle = _create_mutex(product.app_mutex + ".Window")
    acquired = False
    try:
        acquired = _wait_mutex(handle)
        if not acquired:
            raise ShellError("window_starting", "앱 창을 여는 중입니다. 잠시 후 다시 실행하세요.")
        yield
    finally:
        if acquired:
            _release_mutex(handle)
        _close_handle(handle)


@dataclass(frozen=True)
class EdgeProcess:
    pid: int
    parent: int
    executable: str
    arguments: tuple[str, ...]


@dataclass(frozen=True)
class AppWindow:
    handle: int
    pid: int
    title: str
    visible: bool
    class_name: str


def _windows_path(value):
    return ntpath.normcase(ntpath.normpath(str(value)))


def owned_edge_processes(processes, executable, profile):
    executable, profile = _windows_path(executable), _windows_path(profile)
    matching = [p for p in processes if _windows_path(p.executable) == executable]
    owned = set()
    for process in matching:
        values = []
        for index, argument in enumerate(process.arguments):
            if argument == "--user-data-dir" and index + 1 < len(process.arguments):
                values.append(process.arguments[index + 1])
            elif argument.startswith("--user-data-dir="):
                values.append(argument.partition("=")[2])
        if len(values) == 1 and _windows_path(values[0]) == profile:
            owned.add(process.pid)
    while True:
        descendants = {p.pid for p in matching if p.parent in owned}
        if descendants <= owned:
            return owned
        owned.update(descendants)


def app_windows(windows, process_ids, title):
    # App-mode Edge normally has no suffix; allow its native branded suffix too.
    titles = {title, title + " - Microsoft Edge"}
    return [
        w
        for w in windows
        if w.pid in process_ids
        and w.visible
        and w.class_name == "Chrome_WidgetWin_1"
        and w.title in titles
    ]


def _command_line_arguments(command):
    from ctypes import wintypes

    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.CommandLineToArgvW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int))
    shell.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel = _kernel()
    kernel.LocalFree.argtypes = (ctypes.c_void_p,)
    kernel.LocalFree.restype = ctypes.c_void_p
    count = ctypes.c_int()
    arguments = shell.CommandLineToArgvW(command, ctypes.byref(count))
    if not arguments:
        raise OSError("Windows command line unavailable")
    try:
        return tuple(arguments[index] for index in range(count.value))
    finally:
        kernel.LocalFree(ctypes.cast(arguments, ctypes.c_void_p))


def _edge_processes():
    # CIM is the documented Windows source of a process's executable, parent and
    # command line. No user-provided string enters this fixed PowerShell program.
    powershell = Path(os.environ["SYSTEMROOT"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    command = (
        "$ErrorActionPreference='Stop';"
        "try {$rows=@(Get-CimInstance Win32_Process -Filter \"Name = 'msedge.exe'\" | "
        "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine)} catch {exit 31};"
        "try {$json=ConvertTo-Json -InputObject $rows -Compress;"
        "$bytes=[Text.UTF8Encoding]::new($false).GetBytes($json)} catch {exit 32};"
        "try {$stream=[Console]::OpenStandardOutput();"
        "$stream.Write($bytes,0,$bytes.Length);$stream.Flush()} catch {exit 33}"
    )
    encoded = base64.b64encode(command.encode("utf-16-le")).decode("ascii")
    stage = "process_start"
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=15,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stage = "process_decode"
        if len(result.stdout) > 2_000_000:
            raise ValueError
        rows = json.loads(result.stdout.decode("utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError
        stage = "process_rows"
        processes = []
        for row in rows:
            executable, command_line = row.get("ExecutablePath"), row.get("CommandLine")
            if isinstance(executable, str) and isinstance(command_line, str) and command_line:
                processes.append(
                    EdgeProcess(
                        int(row["ProcessId"]),
                        int(row["ParentProcessId"]),
                        executable,
                        _command_line_arguments(command_line),
                    )
                )
        return processes
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        subprocess.SubprocessError,
    ) as exc:
        if isinstance(exc, subprocess.TimeoutExpired):
            stage = "process_timeout"
        elif isinstance(exc, subprocess.CalledProcessError):
            stage = {31: "process_query", 32: "serialize", 33: "pipe_write"}.get(
                exc.returncode, "powershell_exit"
            )
        raise ShellError(
            "window_query_failed",
            "기존 앱 창의 소유 프로세스를 확인할 수 없습니다. 잠시 후 다시 실행하세요.",
            stage=stage,
        ) from exc


def _user32():
    from ctypes import wintypes

    library = ctypes.WinDLL("user32", use_last_error=True)
    for name, args, result in (
        ("GetWindowTextLengthW", (wintypes.HWND,), ctypes.c_int),
        ("GetWindowTextW", (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
        ("GetClassNameW", (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int), ctypes.c_int),
        (
            "GetWindowThreadProcessId",
            (wintypes.HWND, ctypes.POINTER(wintypes.DWORD)),
            wintypes.DWORD,
        ),
        ("IsWindowVisible", (wintypes.HWND,), wintypes.BOOL),
        ("IsWindow", (wintypes.HWND,), wintypes.BOOL),
        ("IsIconic", (wintypes.HWND,), wintypes.BOOL),
        ("ShowWindow", (wintypes.HWND, ctypes.c_int), wintypes.BOOL),
        ("BringWindowToTop", (wintypes.HWND,), wintypes.BOOL),
        ("SetForegroundWindow", (wintypes.HWND,), wintypes.BOOL),
        ("FlashWindow", (wintypes.HWND, wintypes.BOOL), wintypes.BOOL),
    ):
        function = getattr(library, name)
        function.argtypes, function.restype = args, result
    return library


def _windows():
    from ctypes import wintypes

    user = _user32()
    windows = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(handle, _):
        if not user.IsWindowVisible(handle):
            return True
        class_name = ctypes.create_unicode_buffer(256)
        user.GetClassNameW(handle, class_name, len(class_name))
        if class_name.value != "Chrome_WidgetWin_1":
            return True
        length = min(user.GetWindowTextLengthW(handle), 4096)
        title = ctypes.create_unicode_buffer(length + 1)
        user.GetWindowTextW(handle, title, len(title))
        pid = wintypes.DWORD()
        user.GetWindowThreadProcessId(handle, ctypes.byref(pid))
        windows.append(AppWindow(int(handle), pid.value, title.value, True, class_name.value))
        return True

    user.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    user.EnumWindows.restype = wintypes.BOOL
    if not user.EnumWindows(visit, 0):
        raise ShellError("window_query_failed", "앱 창 목록을 확인할 수 없습니다.")
    return windows


def _restore_window(handle):
    user = _user32()
    if not user.IsWindow(handle):
        return False
    user.ShowWindow(handle, 9 if user.IsIconic(handle) else 5)  # SW_RESTORE / SW_SHOW
    user.BringWindowToTop(handle)
    if not user.SetForegroundWindow(handle):
        # Windows may deny foreground transfer. Restore the same window and flash
        # its taskbar entry instead of creating an unrelated window or tab.
        user.FlashWindow(handle, True)
    return bool(user.IsWindowVisible(handle) and not user.IsIconic(handle))


def _spawn_edge(arguments):
    try:
        subprocess.Popen(
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    except OSError as exc:
        raise ShellError(
            "edge_start_failed", "Microsoft Edge 앱 창을 열 수 없습니다. Edge 설치를 확인하세요."
        ) from exc


def _read_launch_marker(path, launch_id):
    try:
        if path.stat().st_size > 16_384:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("launchId") == launch_id:
            if not isinstance(value.get("started"), (int, float)):
                return {}
            if not isinstance(value.get("previousWindows"), list):
                return {}
            return value
    except OSError, ValueError, AttributeError:
        pass
    return {}


def open_application(url, product, directory, *, reuse=False):
    if product is None:
        if not webbrowser.open(url):
            raise ShellError(
                "browser_start_failed", "기본 브라우저를 열 수 없습니다. 기본 앱 설정을 확인하세요."
            )
        return "browser"

    edge = find_edge()
    profile = browser_profile(product, directory)
    profile.mkdir(parents=True, exist_ok=True)
    marker_path = directory / "browser-launch.json"
    launch_id = hashlib.sha256(url.encode("utf-8")).hexdigest()
    with _window_mutex(product):
        marker = _read_launch_marker(marker_path, launch_id) if reuse else {}
        previous = marker.get("previousWindows", [])
        recent = 0 <= time.time() - marker.get("started", 0) < 20
        deadline = time.monotonic() + 6
        while True:
            windows = [
                window
                for window in _windows()
                if window.visible and window.class_name == "Chrome_WidgetWin_1"
            ]
            if windows:
                pids = owned_edge_processes(_edge_processes(), str(edge), str(profile))
                # CIM can be slow. A window may have closed and its HWND may
                # have been reused while process ownership was being queried.
                windows = [
                    window
                    for window in _windows()
                    if window.visible and window.class_name == "Chrome_WidgetWin_1"
                ]
            else:
                pids = set()
            scoped = [w for w in windows if w.pid in pids and w.visible]
            if reuse:
                matches = [
                    w
                    for w in app_windows(windows, pids, product.window_title)
                    if w.handle not in previous
                ]
                if matches:
                    if not _restore_window(matches[0].handle):
                        raise ShellError(
                            "window_restore_failed",
                            "기존 앱 창을 복원할 수 없습니다. 작업 표시줄에서 앱 창을 확인하세요.",
                        )
                    return "restored"
                if recent:
                    if time.monotonic() >= deadline:
                        raise ShellError(
                            "window_starting",
                            "앱 창이 아직 준비되지 않았습니다. 잠시 후 다시 실행하세요.",
                        )
                    time.sleep(0.25)
                    continue
                if any(w.handle not in previous for w in scoped):
                    raise ShellError(
                        "window_unrecognized",
                        "기존 앱 창을 확인할 수 없습니다. 이 앱의 Edge 창을 확인한 뒤 다시 실행하세요.",
                    )
            break

        # A newly owned server may have old disconnected Edge windows. Remember
        # their handles so duplicate launch cannot restore a previous server's UI.
        marker = {
            "launchId": launch_id,
            "started": time.time(),
            "previousWindows": [w.handle for w in scoped],
        }
        temporary = marker_path.with_suffix(".tmp")
        temporary.write_text(json.dumps(marker), encoding="utf-8")
        temporary.replace(marker_path)
        try:
            _spawn_edge(
                [
                    str(edge),
                    "--app=" + url,
                    "--user-data-dir=" + str(profile),
                    "--no-first-run",
                    "--no-default-browser-check",
                ]
            )
        except BaseException:
            marker_path.unlink(missing_ok=True)
            raise
        return "opened"


_DIAGNOSTIC_LOG_LOCK = threading.Lock()
_DIAGNOSTIC_LOG_LIMIT = 512 * 1024
_LIFECYCLE_EVENTS = frozenset(
    {
        "serving",
        "authenticated_document",
        "launch_redirect",
        "document_body_written",
        "document_body_failed",
        "static_response",
        "bootstrap_response",
        "presence_attached",
        "presence_detached",
        "automatic_shutdown",
        "manual_shutdown",
        "stopped",
    }
)
_LIFECYCLE_STRINGS = {
    "route": frozenset(
        {
            "index",
            "matrix",
            "unauthenticated_index",
            "script",
            "style",
            "presence_script",
            "bootstrap",
            "other",
        }
    ),
    "reason": frozenset({"attachment_timeout", "last_presence_closed"}),
}
_LIFECYCLE_STATUSES = frozenset({200, 201, 202, 204, 303, 400, 403, 404, 405, 409, 413, 500, 503})


def _append_diagnostic_row(directory, filename, row):
    try:
        line = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
        if len(line) > _DIAGNOSTIC_LOG_LIMIT:
            return False
        with _DIAGNOSTIC_LOG_LOCK:
            folder = directory / "logs"
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / filename
            if path.exists() and path.stat().st_size + len(line) > _DIAGNOSTIC_LOG_LIMIT:
                path.replace(path.with_suffix(".jsonl.1"))
            with path.open("ab") as stream:
                stream.write(line)
        return True
    except OSError, ValueError, TypeError:
        return False


def write_lifecycle_event(directory, event, **fields):
    """Append bounded fixed enums only; rejected values and I/O failures are inert."""
    if type(event) is not str or event not in _LIFECYCLE_EVENTS:
        return False
    for key, value in fields.items():
        if key in _LIFECYCLE_STRINGS:
            valid = type(value) is str and value in _LIFECYCLE_STRINGS[key]
        elif key == "status":
            valid = type(value) is int and value in _LIFECYCLE_STATUSES
        elif key == "active_browsers":
            valid = type(value) is int and 0 <= value <= 4096
        else:
            return False
        if not valid:
            return False
    row = {
        "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "pid": os.getpid(),
        "event": event,
        **fields,
    }
    return _append_diagnostic_row(directory, "lifecycle.jsonl", row)


def write_startup_failure(directory, diagnostic, error):
    """Best effort bounded diagnostic codes only; never stringify an exception."""

    def safe(value):
        value = str(value)
        return value if re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", value) else "unavailable"

    row = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "diagnostic": safe(diagnostic),
        "exception": safe(type(error).__name__),
        "code": safe(error.code) if isinstance(error, ShellError) else "startup_failed",
    }
    if isinstance(error, ShellError) and error.stage is not None:
        row["stage"] = safe(error.stage)
    cause = error.__cause__
    if cause is not None:
        row["cause_class"] = safe(type(cause).__name__)
        for key in ("errno", "winerror", "returncode"):
            value = getattr(cause, key, None)
            if type(value) is int:
                row[key] = value
        timeout = getattr(cause, "timeout", None)
        if type(timeout) in (int, float) and 0 <= timeout <= 3600:
            row["timeout"] = timeout
    _append_diagnostic_row(directory, "startup.jsonl", row)
