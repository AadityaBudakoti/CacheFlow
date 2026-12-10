"""Sending files to the Windows Recycle Bin and getting them back.

Recycling uses SHFileOperationW with FOF_ALLOWUNDO. FOF_WANTNUKEWARNING makes Windows ask
the user rather than silently deleting when an item can't be recycled, and `preflight`
skips the known cases first (drive without a bin, bin set to delete immediately, file
larger than the bin, path too long for the Shell).

Restoring reads the bin's own index: each recycled file `X` becomes a pair in
`<drive>:\\$Recycle.Bin\\<SID>\\` — `$Ixxxxxx.ext` (original path, size, deletion time)
and `$Rxxxxxx.ext` (the data). Undo moves `$R…` back to the original path with a
no-overwrite rename and then removes the matching `$I…` so the bin stays consistent.

`FolderRecycleBin` writes the same `$I`/`$R` format into an ordinary folder. Tests use it
so the restore path that runs on Windows is the one being tested.
"""

from __future__ import annotations

import ctypes
import os
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from core.fs_utils import to_display_path, to_long_path
from tidy.fsops import move_no_replace

FILETIME_EPOCH = 116_444_736_000_000_000
SHELL_MAX_PATH = 259


@dataclass
class BinEntry:
    index_path: Path   # $I…
    data_path: Path    # $R…
    original_path: str
    size: int
    deleted_at: float  # unix seconds


def filetime_to_unix(ft: int) -> float:
    return (ft - FILETIME_EPOCH) / 10_000_000


def unix_to_filetime(ts: float) -> int:
    return int(ts * 10_000_000) + FILETIME_EPOCH


def parse_index(raw: bytes) -> tuple[str, int, float] | None:
    """Decode a `$I` file (Vista–8 format 1, Windows 10+ format 2)."""
    if len(raw) < 24:
        return None
    version, size, ft = struct.unpack_from("<qqq", raw, 0)
    if version == 1:
        name_raw = raw[24 : 24 + 520]
    elif version == 2:
        if len(raw) < 28:
            return None
        (nchars,) = struct.unpack_from("<i", raw, 24)
        name_raw = raw[28 : 28 + max(0, nchars) * 2]
    else:
        return None
    try:
        name = name_raw.decode("utf-16-le").split("\x00", 1)[0]
    except UnicodeDecodeError:
        return None
    if not name:
        return None
    return name, int(size), filetime_to_unix(ft)


def build_index(original: str, size: int, deleted_at: float) -> bytes:
    name = original + "\x00"
    return struct.pack("<qqqi", 2, size, unix_to_filetime(deleted_at), len(name)) + name.encode("utf-16-le")


def _same_path(a: str, b: str) -> bool:
    return os.path.normcase(os.path.abspath(to_display_path(a))) == os.path.normcase(os.path.abspath(to_display_path(b)))


def _scan_bin_dir(
    folder: Path, original: str, size: int | None, deleted_after: float, want_dir: bool = False
) -> BinEntry | None:
    """Find the newest bin entry for `original` deleted after `deleted_after`.

    Files match on size too. Folders (`want_dir`) don't: the size Windows records for a
    folder needn't equal the one CacheFlow measured, and path plus time is specific enough.
    """
    best: BinEntry | None = None
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in names:
        if not name.startswith("$I"):
            continue
        ipath = folder / name
        try:
            raw = ipath.read_bytes()
        except OSError:
            continue
        parsed = parse_index(raw)
        if not parsed:
            continue
        orig, isize, when = parsed
        if (size is not None and isize != size) or when < deleted_after or not _same_path(orig, original):
            continue
        rpath = folder / ("$R" + name[2:])
        if not (rpath.is_dir() if want_dir else rpath.is_file()):
            continue
        entry = BinEntry(ipath, rpath, orig, isize, when)
        if best is None or entry.deleted_at > best.deleted_at:
            best = entry  # the most recent deletion of this path
    return best


def forget_index_file(entry: BinEntry) -> None:
    """Remove the `$I` record of an entry Tidy just restored. Refuses anything else."""
    p = entry.index_path
    if not p.name.startswith("$I") or os.path.lexists(entry.data_path):
        raise ValueError(f"Refusing to remove {p}: not a spent Recycle Bin index file")
    try:
        os.remove(to_long_path(p))
    except FileNotFoundError:
        pass


class RecycleBin(Protocol):
    label: str

    def preflight(self, path: str, size: int) -> str | None: ...
    def recycle(self, path: str) -> None: ...
    def find(self, original: str, size: int, deleted_after: float) -> BinEntry | None: ...
    def find_dir(self, original: str, deleted_after: float) -> BinEntry | None: ...
    def restore(self, entry: BinEntry, dest: Path) -> None: ...


class FolderRecycleBin:
    """Recycle Bin stand-in that writes real `$I`/`$R` pairs into one folder."""

    label = "test recycle bin"

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def preflight(self, path: str, size: int) -> str | None:
        return None

    def recycle(self, path: str) -> None:
        st = os.stat(path)
        token = os.urandom(3).hex().upper()
        ext = "" if os.path.isdir(path) else os.path.splitext(path)[1]
        rpath = self.folder / f"$R{token}{ext}"
        move_no_replace(path, rpath)
        (self.folder / f"$I{token}{ext}").write_bytes(build_index(os.path.abspath(path), st.st_size, time.time()))

    def find(self, original: str, size: int, deleted_after: float) -> BinEntry | None:
        return _scan_bin_dir(self.folder, original, size, deleted_after)

    def find_dir(self, original: str, deleted_after: float) -> BinEntry | None:
        return _scan_bin_dir(self.folder, original, None, deleted_after, want_dir=True)

    def restore(self, entry: BinEntry, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        move_no_replace(entry.data_path, dest)
        forget_index_file(entry)


class WindowsRecycleBin:  # pragma: no cover - exercised on Windows CI only
    label = "Recycle Bin"

    FO_DELETE = 3
    FOF_SILENT = 0x0004
    FOF_NOCONFIRMATION = 0x0010
    FOF_ALLOWUNDO = 0x0040
    FOF_NOERRORUI = 0x0400
    FOF_WANTNUKEWARNING = 0x4000

    def __init__(self) -> None:
        from ctypes import wintypes

        class SHFILEOPSTRUCTW(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("wFunc", wintypes.UINT),
                ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR),
                ("fFlags", ctypes.c_ushort),
                ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p),
                ("lpszProgressTitle", wintypes.LPCWSTR),
            ]

        self._struct = SHFILEOPSTRUCTW
        self._shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        self._shell32.SHFileOperationW.argtypes = [ctypes.POINTER(SHFILEOPSTRUCTW)]
        self._shell32.SHFileOperationW.restype = ctypes.c_int
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._capacity_cache: dict[str, tuple[bool, int | None]] = {}

    # -- preflight -----------------------------------------------------------
    def _volume_policy(self, drive: str) -> tuple[bool, int | None]:
        """(delete_immediately, max_capacity_bytes) from the user's bin settings for a drive."""
        if drive in self._capacity_cache:
            return self._capacity_cache[drive]
        import winreg

        nuke, cap = False, None
        buf = ctypes.create_unicode_buffer(64)
        if self._kernel32.GetVolumeNameForVolumeMountPointW(drive, buf, 64):
            guid = buf.value[buf.value.find("{") : buf.value.find("}") + 1]
            key = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume\{guid}"
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                    try:
                        nuke = bool(winreg.QueryValueEx(k, "NukeOnDelete")[0])
                    except OSError:
                        pass
                    try:
                        cap = int(winreg.QueryValueEx(k, "MaxCapacity")[0]) * 1024 * 1024
                    except OSError:
                        pass
            except OSError:
                pass
        self._capacity_cache[drive] = (nuke, cap)
        return nuke, cap

    def preflight(self, path: str, size: int) -> str | None:
        clean = to_display_path(path)
        if len(clean) > SHELL_MAX_PATH:
            return "path is too long for the Recycle Bin"
        drive = os.path.splitdrive(clean)[0]
        if not drive or drive.startswith("\\\\"):
            return "network locations have no Recycle Bin"
        root = drive + "\\"
        if self._kernel32.GetDriveTypeW(root) != 3:  # DRIVE_FIXED
            return "this drive has no Recycle Bin (removable or network)"
        nuke, cap = self._volume_policy(root)
        if nuke:
            return "this drive's Recycle Bin is set to delete files immediately"
        if cap is not None and size > cap:
            return "larger than this drive's Recycle Bin can hold"
        return None

    def recycle(self, path: str) -> None:
        from ctypes import wintypes

        # pFrom is a list of paths ending in an empty one: "path\0\0". An explicit buffer
        # keeps both NULs regardless of how ctypes converts strings.
        buf = ctypes.create_unicode_buffer(to_display_path(path) + "\x00\x00")
        op = self._struct()
        op.hwnd = None
        op.wFunc = self.FO_DELETE
        op.pFrom = ctypes.cast(buf, wintypes.LPCWSTR)
        op.pTo = None
        op.fFlags = (
            self.FOF_ALLOWUNDO | self.FOF_NOCONFIRMATION | self.FOF_SILENT | self.FOF_NOERRORUI | self.FOF_WANTNUKEWARNING
        )
        rc = self._shell32.SHFileOperationW(ctypes.byref(op))
        if rc != 0:
            raise OSError(rc, f"Windows could not move it to the Recycle Bin (code 0x{rc:X})")
        if op.fAnyOperationsAborted:
            raise OSError(1223, "Cancelled: Windows could not recycle it and you chose not to delete it")

    def _bin_dirs(self, drive: str) -> list[Path]:
        base = Path(drive + "\\") / "$Recycle.Bin"
        try:
            return [base / n for n in os.listdir(base) if n.upper().startswith("S-1-")]
        except OSError:
            return []

    def find(self, original: str, size: int, deleted_after: float) -> BinEntry | None:
        return self._find(original, size, deleted_after, want_dir=False)

    def find_dir(self, original: str, deleted_after: float) -> BinEntry | None:
        return self._find(original, None, deleted_after, want_dir=True)

    def _find(self, original: str, size: int | None, deleted_after: float, want_dir: bool) -> BinEntry | None:
        drive = os.path.splitdrive(to_display_path(original))[0]
        best: BinEntry | None = None
        for d in self._bin_dirs(drive):
            e = _scan_bin_dir(d, original, size, deleted_after, want_dir)
            if e and (best is None or e.deleted_at > best.deleted_at):
                best = e
        return best

    def restore(self, entry: BinEntry, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        move_no_replace(entry.data_path, dest)
        forget_index_file(entry)


def default_bin(data_dir: Path) -> RecycleBin:
    if os.name == "nt":
        return WindowsRecycleBin()
    return FolderRecycleBin(data_dir / "dev-recycle-bin")
