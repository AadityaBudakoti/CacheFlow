"""Folder presets, the native folder picker, and which folders Tidy refuses to work on."""

from __future__ import annotations

import ctypes
import os
import subprocess
import uuid
from pathlib import Path

from core.win_shell import get_fixed_drives
from tidy.walker import is_within, norm_key

# Windows Known Folder IDs (KNOWNFOLDERID).
_KNOWN = {
    "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
    "desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "documents": "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}",
}
_FALLBACK = {"downloads": "Downloads", "desktop": "Desktop", "documents": "Documents"}
LABELS = {"downloads": "Downloads", "desktop": "Desktop", "documents": "Documents"}


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _known_folder(key: str) -> Path | None:  # pragma: no cover - Windows only
    u = uuid.UUID(_KNOWN[key])
    g = _GUID(u.fields[0], u.fields[1], u.fields[2], (ctypes.c_ubyte * 8)(*u.bytes[8:]))
    out = ctypes.c_wchar_p()
    shell32 = ctypes.WinDLL("shell32")
    ole32 = ctypes.WinDLL("ole32")
    if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) != 0:
        return None
    try:
        return Path(out.value) if out.value else None
    finally:
        ole32.CoTaskMemFree(out)


def preset_folders() -> list[dict[str, str]]:
    """Downloads, Desktop, Documents — wherever the user has moved them."""
    out = []
    for key in ("downloads", "desktop", "documents"):
        path: Path | None = None
        if os.name == "nt":
            try:
                path = _known_folder(key)
            except OSError:
                path = None
        if path is None:
            path = Path.home() / _FALLBACK[key]
        out.append({"id": key, "label": LABELS[key], "path": str(path), "exists": path.is_dir()})
    return out


def _protected_roots() -> list[Path]:
    env = os.environ
    roots = [
        env.get("SystemRoot") or env.get("WINDIR") or r"C:\Windows",
        env.get("ProgramFiles", r"C:\Program Files"),
        env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
        env.get("ProgramData", r"C:\ProgramData"),
        env.get("APPDATA", ""),
        env.get("LOCALAPPDATA", ""),
    ]
    home = Path.home()
    roots.append(str(home / "AppData"))
    return [Path(r) for r in roots if r]


def refusal_reason(folder: Path) -> str | None:
    """Why Tidy won't work on this folder, or None if it's fine."""
    try:
        if not folder.is_dir():
            return "That folder doesn't exist."
    except OSError:
        return "That folder can't be opened."
    resolved = Path(os.path.abspath(folder))
    if resolved.parent == resolved or str(resolved).rstrip("\\/").endswith(":"):
        return "Tidy won't sort a whole drive. Pick a folder like Downloads."
    if norm_key(resolved) == norm_key(Path.home()):
        return "Tidy won't sort your whole user folder. Pick a folder inside it, like Downloads."
    for root in _protected_roots():
        if is_within(resolved, root):
            return "That's a Windows or app folder. Tidy only works on your own folders."
    return None


def reference_roots() -> list[Path]:
    """Where to look for copies elsewhere: every fixed drive on Windows (exclusions apply while
    walking). Elsewhere (development only) just the home folder, so /proc and /sys are never walked."""
    if os.name != "nt":
        return [Path.home()]
    return get_fixed_drives()


def pick_folder_dialog(initial: str | None = None) -> str | None:  # pragma: no cover - Windows only
    """Open the standard Windows folder picker on the user's screen. None if cancelled."""
    if os.name != "nt":
        return None
    start = (initial or "").replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$o = New-Object System.Windows.Forms.Form -Property @{TopMost=$true; ShowInTaskbar=$false};"
        "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
        "$d.Description = 'Choose a folder for CacheFlow Tidy';"
        f"if ('{start}') {{ $d.SelectedPath = '{start}' }};"
        "if ($d.ShowDialog($o) -eq 'OK') { [Console]::OutputEncoding=[Text.Encoding]::UTF8; Write-Output $d.SelectedPath }"
    )
    try:
        res = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-STA", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=600,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (res.stdout or "").strip()
    return out or None
