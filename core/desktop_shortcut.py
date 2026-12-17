"""'Add shortcut to desktop' from inside the installed CacheFlow.

The installer offers a desktop shortcut too; this is for anyone who unticked it. The shortcut
has the same name and place as the installer's (Desktop\\CacheFlow.lnk), and the uninstaller
removes it either way. Only the installed CacheFlow.exe offers this: running from source there
is no stable .exe for a shortcut to point at.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

SHORTCUT_NAME = "CacheFlow.lnk"
DESCRIPTION = "Offline storage cleaner"

# Path to New-Object WScript.Shell is passed in environment variables, never pasted into the
# command, so quotes or other characters in a folder name can't break it.
_PS_CREATE = (
    "$ErrorActionPreference='Stop';"
    "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:CF_LNK);"
    "$s.TargetPath=$env:CF_TARGET;"
    "$s.WorkingDirectory=$env:CF_DIR;"
    "$s.IconLocation=$env:CF_TARGET+',0';"
    "$s.Description=$env:CF_DESC;"
    "$s.Save()"
)


class ShortcutError(Exception):
    """Something the user should read: the shortcut couldn't be made."""


def installed_exe() -> Path | None:
    """The installed CacheFlow.exe, or None when running from source or off Windows."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return None
    return Path(sys.executable).resolve()


def desktop_dir() -> Path | None:
    """This user's Desktop folder, following OneDrive or other redirection."""
    if os.name != "nt":
        return None
    import ctypes
    import uuid
    from ctypes import wintypes

    folder_id = uuid.UUID("{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}")  # FOLDERID_Desktop
    guid = (ctypes.c_byte * 16).from_buffer_copy(folder_id.bytes_le)
    path_ptr = ctypes.c_wchar_p()
    shell32 = ctypes.windll.shell32
    shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    if shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(path_ptr)) != 0:
        return None
    try:
        return Path(path_ptr.value) if path_ptr.value else None
    finally:
        ctypes.windll.ole32.CoTaskMemFree(path_ptr)


def status(exe: Path | None, desktop: Path | None) -> dict[str, Any]:
    lnk = desktop / SHORTCUT_NAME if desktop else None
    return {
        "supported": exe is not None and desktop is not None,
        "exists": bool(lnk and lnk.exists()),
        "path": str(lnk) if lnk else None,
    }


def create(exe: Path | None, desktop: Path | None) -> dict[str, Any]:
    """Make Desktop\\CacheFlow.lnk pointing at the installed exe. An existing one is kept."""
    if exe is None:
        raise ShortcutError("Only the installed CacheFlow can add a desktop shortcut.")
    if desktop is None or not desktop.is_dir():
        raise ShortcutError("Couldn't find your desktop folder.")
    lnk = desktop / SHORTCUT_NAME
    if lnk.exists():
        return status(exe, desktop)
    env = dict(os.environ, CF_LNK=str(lnk), CF_TARGET=str(exe), CF_DIR=str(exe.parent), CF_DESC=DESCRIPTION)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _PS_CREATE],
            env=env, capture_output=True, text=True, timeout=30, creationflags=flags,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ShortcutError("Windows didn't make the shortcut. Try again, or drag CacheFlow from the Start menu to your desktop.") from exc
    if done.returncode != 0 or not lnk.exists():
        raise ShortcutError("Windows didn't make the shortcut. Try again, or drag CacheFlow from the Start menu to your desktop.")
    return status(exe, desktop)
