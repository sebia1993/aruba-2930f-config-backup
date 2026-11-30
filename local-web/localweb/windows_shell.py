"""Optional installed Windows shell; portable operation needs none of these APIs.

The browser profile belongs to this product and data root. Window restoration
requires both that profile's Edge process tree and the exact application title.
No device requests, account values, or authenticated URLs enter persistent logs.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import ntpath
import os
import re
import subprocess
import time
import webbrowser
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


class ShellError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class InstalledProduct:
    product_id: str
    product_name: str
    public_exe: str
    data_subdir: str
    app_mutex: str
    window_title: str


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
    return library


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
        "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false);"
        "@(Get-CimInstance Win32_Process -Filter \"Name = 'msedge.exe'\" | "
        "Select-Object ProcessId,ParentProcessId,ExecutablePath,CommandLine) | "
        "ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            [str(powershell), "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            encoding="utf-8",
            timeout=6,
            check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if len(result.stdout) > 2_000_000:
            raise ValueError
        rows = json.loads(result.stdout) if result.stdout.strip() else []
        if isinstance(rows, dict):
            rows = [rows]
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
        raise ShellError(
            "window_query_failed",
            "기존 앱 창의 소유 프로세스를 확인할 수 없습니다. 잠시 후 다시 실행하세요.",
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
            pids = owned_edge_processes(_edge_processes(), str(edge), str(profile))
            windows = _windows()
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
    with suppress(OSError):
        folder = directory / "logs"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / "startup.jsonl"
        if path.exists() and path.stat().st_size >= 512 * 1024:
            path.replace(path.with_suffix(".jsonl.1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
