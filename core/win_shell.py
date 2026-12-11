"""Win32 Shell, privilege, drive, process, and UAC helper bindings via ctypes."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
from pathlib import Path

from core.fs_utils import to_display_path

DRIVE_FIXED = 3
SHERB_NOCONFIRMATION = 0x00000001
SHERB_NOPROGRESSUI = 0x00000002
SHERB_NOSOUND = 0x00000004
E_UNEXPECTED = -2147418113  # 0x8000FFFF: returned when Recycle Bin is already empty
SEE_MASK_NOCLOSEPROCESS = 0x00000040
SW_HIDE = 0
SW_SHOWNORMAL = 1
INFINITE = 0xFFFFFFFF
WAIT_TIMEOUT = 0x00000102
TH32CS_SNAPPROCESS = 0x00000002

if os.name == "nt":
    from ctypes import wintypes

    class SHQUERYRBINFO(ctypes.Structure):
        """Win32 SHQUERYRBINFO structure with natural x64 alignment (24 bytes on 64-bit)."""

        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("i64Size", ctypes.c_longlong),
            ("i64NumItems", ctypes.c_longlong),
        ]

    class SHELLEXECUTEINFOW(ctypes.Structure):
        """Win32 SHELLEXECUTEINFOW structure for ShellExecuteExW."""

        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("fMask", wintypes.ULONG),
            ("hwnd", wintypes.HWND),
            ("lpVerb", wintypes.LPCWSTR),
            ("lpFile", wintypes.LPCWSTR),
            ("lpParameters", wintypes.LPCWSTR),
            ("lpDirectory", wintypes.LPCWSTR),
            ("nShow", ctypes.c_int),
            ("hInstApp", wintypes.HINSTANCE),
            ("lpIDList", ctypes.c_void_p),
            ("lpClass", wintypes.LPCWSTR),
            ("hkeyClass", wintypes.HKEY),
            ("dwHotKey", wintypes.DWORD),
            ("hIconOrMonitor", wintypes.HANDLE),
            ("hProcess", wintypes.HANDLE),
        ]

    class PROCESSENTRY32W(ctypes.Structure):
        """Win32 PROCESSENTRY32W structure for CreateToolhelp32Snapshot."""

        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _shell32.SHQueryRecycleBinW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(SHQUERYRBINFO)]
    _shell32.SHQueryRecycleBinW.restype = ctypes.HRESULT

    _shell32.SHEmptyRecycleBinW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD]
    _shell32.SHEmptyRecycleBinW.restype = ctypes.HRESULT

    _shell32.IsUserAnAdmin.argtypes = []
    _shell32.IsUserAnAdmin.restype = wintypes.BOOL

    _shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
    _shell32.ShellExecuteExW.restype = wintypes.BOOL


def is_user_admin() -> bool:
    """Return True if the current process has elevated Administrator privileges."""
    if os.name != "nt":
        return False
    try:
        return bool(_shell32.IsUserAnAdmin())
    except OSError:
        return False


def query_recycle_bin(root_path: str | None = None) -> tuple[int, int]:
    """Query total (size_bytes, item_count) in the Windows Recycle Bin."""
    if os.name != "nt":
        return (0, 0)
    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(SHQUERYRBINFO)
    hr = _shell32.SHQueryRecycleBinW(root_path, ctypes.byref(info))
    if hr != 0:
        return (0, 0)
    return (max(0, int(info.i64Size)), max(0, int(info.i64NumItems)))


def empty_recycle_bin() -> tuple[bool, str | None]:
    """Empty the Windows Recycle Bin cleanly via SHEmptyRecycleBinW."""
    if os.name != "nt":
        return (False, "Recycle Bin API is Windows-only.")
    size_bytes, item_count = query_recycle_bin()
    if size_bytes == 0 and item_count == 0:
        return (True, None)
    flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
    try:
        hr = _shell32.SHEmptyRecycleBinW(None, None, flags)
    except ctypes.ArgumentError as exc:
        return (False, str(exc))
    if hr == 0 or hr == E_UNEXPECTED:
        return (True, None)
    return (False, f"SHEmptyRecycleBinW failed with HRESULT 0x{hr & 0xFFFFFFFF:08X}")


def get_fixed_drives() -> list[Path]:
    """Return root paths for all fixed local drives on Windows."""
    if os.name != "nt":
        return [Path("/")]
    bitmask = _kernel32.GetLogicalDrives()
    drives: list[Path] = []
    for idx in range(26):
        if bitmask & (1 << idx):
            root = f"{chr(65 + idx)}:\\"
            if _kernel32.GetDriveTypeW(root) == DRIVE_FIXED:
                drives.append(Path(root))
    return drives


def get_running_process_names() -> set[str]:
    """Return lowercase executable names of currently running Windows processes."""
    if os.name != "nt":
        return set()
    snapshot = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    invalid_handle = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid_handle:
        return set()
    names: set[str] = set()
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if _kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                if entry.szExeFile:
                    names.add(entry.szExeFile.lower())
                if not _kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        _kernel32.CloseHandle(snapshot)
    return names


def is_pid_alive(pid: int) -> bool:
    """Check whether a Windows process ID is currently running."""
    if pid <= 0 or os.name != "nt":
        return False
    SYNCHRONIZE = 0x00100000
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    handle = _kernel32.OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        exit_code = wintypes.DWORD()
        if _kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
            STILL_ACTIVE = 259
            return exit_code.value == STILL_ACTIVE
        return False
    finally:
        _kernel32.CloseHandle(handle)


def launch_elevated_worker(
    python_exe: str,
    script_path: str,
    plan_path: str,
    result_path: str,
    timeout_ms: int = 120_000,
) -> tuple[bool, str | None]:
    """Invoke a short-lived elevated worker via UAC and wait for completion."""
    if os.name != "nt":
        return (False, "Elevation is only supported on Windows.")
    # In the installed app the .exe is both interpreter and script: pass only the arguments.
    frozen = os.path.normcase(os.path.abspath(str(script_path))) == os.path.normcase(os.path.abspath(str(python_exe)))
    params = subprocess.list2cmdline(
        ([] if frozen else [str(script_path)]) + ["--exec-plan", str(plan_path), "--result-out", str(result_path)]
    )
    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.hwnd = None
    sei.lpVerb = "runas"
    sei.lpFile = str(python_exe)
    sei.lpParameters = params
    sei.lpDirectory = str(Path(script_path).parent)
    sei.nShow = SW_HIDE

    ok = _shell32.ShellExecuteExW(ctypes.byref(sei))
    if not ok:
        err = ctypes.get_last_error()
        if err == 1223:  # ERROR_CANCELLED
            return (False, "UAC elevation prompt was cancelled by the user.")
        return (False, f"ShellExecuteExW failed with Win32 error {err}.")

    if sei.hProcess:
        try:
            wait_res = _kernel32.WaitForSingleObject(sei.hProcess, timeout_ms)
            if wait_res == WAIT_TIMEOUT:
                return (False, "Elevated worker timed out.")
            exit_code = wintypes.DWORD()
            _kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(exit_code))
            if exit_code.value != 0 and not Path(result_path).exists():
                return (False, f"Elevated worker exited with code {exit_code.value}.")
        finally:
            _kernel32.CloseHandle(sei.hProcess)
    return (True, None)


def reveal_in_explorer(path: str | Path) -> tuple[bool, str | None]:
    """Highlight a file or folder in Windows File Explorer."""
    clean = to_display_path(path)
    target = Path(clean)
    if not target.exists():
        return (False, f"Path does not exist: {clean}")
    if os.name != "nt":
        return (False, "File Explorer reveal is Windows-only.")
    try:
        subprocess.Popen(["explorer.exe", f"/select,{clean}"])
        return (True, None)
    except OSError as exc:
        return (False, str(exc))


def read_json_handoff(path: Path) -> dict | None:
    """Safely read a handoff JSON file returned by an elevated worker."""
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def run_elevated(
    exe: str,
    params: str,
    cwd: str | None = None,
    timeout_ms: int = 30 * 60_000,
) -> tuple[bool, str | None, int | None]:
    """Run one program with a UAC prompt and wait for it. Returns (ok, error, exit code).

    Only for fixed, CacheFlow-built command lines (diskpart with a script CacheFlow wrote).
    """
    if os.name != "nt":
        return (False, "This needs Windows.", None)
    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.hwnd = None
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = params
    sei.lpDirectory = cwd
    sei.nShow = SW_HIDE
    if not _shell32.ShellExecuteExW(ctypes.byref(sei)):
        err = ctypes.get_last_error()
        if err == 1223:  # ERROR_CANCELLED
            return (False, "The Windows admin prompt was cancelled, so nothing was changed.", None)
        return (False, f"Windows couldn't start it (error {err}).", None)
    if not sei.hProcess:
        return (True, None, None)
    try:
        if _kernel32.WaitForSingleObject(sei.hProcess, timeout_ms) == WAIT_TIMEOUT:
            return (False, "It took too long and is still running in the background.", None)
        code = wintypes.DWORD()
        _kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
        return (True, None, int(code.value))
    finally:
        _kernel32.CloseHandle(sei.hProcess)
