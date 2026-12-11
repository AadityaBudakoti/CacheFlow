"""Shared Windows-safe filesystem utilities and attribute helpers."""

from __future__ import annotations

import os
import stat
from pathlib import Path

FILE_ATTRIBUTE_READONLY = getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x00000001)
FILE_ATTRIBUTE_SYSTEM = getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0x00000004)
FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x00000400)
FILE_ATTRIBUTE_OFFLINE = getattr(stat, "FILE_ATTRIBUTE_OFFLINE", 0x00001000)
FILE_ATTRIBUTE_RECALL_ON_OPEN = getattr(stat, "FILE_ATTRIBUTE_RECALL_ON_OPEN", 0x00040000)
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = getattr(
    stat, "FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS", 0x00400000
)

CLOUD_PLACEHOLDER_MASK = (
    FILE_ATTRIBUTE_OFFLINE
    | FILE_ATTRIBUTE_RECALL_ON_OPEN
    | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

LONG_PATH_THRESHOLD = 240


def to_long_path(path: str | Path) -> str:
    """Return an extended-length Windows path when approaching MAX_PATH.

    Normalizes relative segments first because the Win32 `\\\\?\\` namespace
    disables `.`/`..` and forward-slash normalization.
    """
    raw = str(path)
    if os.name != "nt":
        return raw
    if raw.startswith("\\\\?\\"):
        return raw
    norm = os.path.abspath(raw)
    if len(norm) < LONG_PATH_THRESHOLD:
        return norm
    if norm.startswith("\\\\"):
        return "\\\\?\\UNC\\" + norm[2:]
    return "\\\\?\\" + norm


def to_display_path(path: str | Path) -> str:
    """Strip any `\\\\?\\` or `\\\\?\\UNC\\` prefix for UI, logs, and Shell APIs."""
    raw = str(path)
    if raw.startswith("\\\\?\\UNC\\"):
        return "\\\\" + raw[8:]
    if raw.startswith("\\\\?\\"):
        return raw[4:]
    return raw


def format_bytes(num_bytes: int) -> str:
    """Format a byte count into a human-readable string."""
    size = float(max(0, int(num_bytes)))
    units = ("B", "KB", "MB", "GB", "TB")
    for unit in units:
        if size < 1024.0 or unit == units[-1]:
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{int(num_bytes)} B"


def get_file_attributes(stat_result: os.stat_result) -> int:
    """Return Windows file attributes bitmask, or 0 when unavailable."""
    return int(getattr(stat_result, "st_file_attributes", 0) or 0)


def is_cloud_placeholder(stat_result: os.stat_result) -> bool:
    """Return True if a file is an unhydrated cloud placeholder (e.g., OneDrive)."""
    return bool(get_file_attributes(stat_result) & CLOUD_PLACEHOLDER_MASK)


def is_system_marked(stat_result: os.stat_result) -> bool:
    """Return True if FILE_ATTRIBUTE_SYSTEM is set."""
    return bool(get_file_attributes(stat_result) & FILE_ATTRIBUTE_SYSTEM)


def is_readonly_marked(stat_result: os.stat_result) -> bool:
    """Return True if FILE_ATTRIBUTE_READONLY is set."""
    return bool(get_file_attributes(stat_result) & FILE_ATTRIBUTE_READONLY)


def is_reparse_or_symlink(entry: os.DirEntry[str], stat_result: os.stat_result | None = None) -> bool:
    """Return True for symlinks or NTFS directory junctions/reparse points."""
    try:
        if entry.is_symlink():
            return True
    except OSError:
        return True
    if stat_result is None:
        try:
            stat_result = entry.stat(follow_symlinks=False)
        except OSError:
            return True
    return bool(get_file_attributes(stat_result) & FILE_ATTRIBUTE_REPARSE_POINT)


def effective_timestamp(stat_result: os.stat_result) -> float:
    """Return max(mtime, ctime) so freshly extracted files with old mtime stay safe."""
    return max(float(stat_result.st_mtime), float(stat_result.st_ctime))


def resolve_data_dir() -> Path:
    """Return the local directory for CacheFlow database, lock, and audit logs."""
    override = os.environ.get("SWEEP_DATA_DIR", "").strip()
    if override:
        return Path(override)
    local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
    base = Path(local_app_data) if local_app_data else Path.home() / ".local" / "share"
    data_dir = base / "CacheFlow"
    migrate_legacy_data_dir(base / LEGACY_DATA_DIR_NAME, data_dir)
    return data_dir


LEGACY_DATA_DIR_NAME = "DiskSweep"


def migrate_legacy_data_dir(legacy_dir: Path, data_dir: Path) -> bool:
    """Move the pre-rename DiskSweep data folder to CacheFlow once.

    Only runs when the old folder exists and the new one does not, so it never
    overwrites newer CacheFlow data. Returns True when a move happened.
    """
    try:
        if data_dir.exists() or not legacy_dir.is_dir():
            return False
        os.replace(legacy_dir, data_dir)
        return True
    except OSError:
        # A running old instance can hold the SQLite file open; fall back to a fresh folder.
        return False


FILE_ATTRIBUTE_SPARSE_FILE = 0x00000200
FILE_ATTRIBUTE_COMPRESSED = 0x00000800
# Files whose listed size can be far from the space they take: sparse (virtual disks, some
# game data), NTFS-compressed, and cloud files that are only partly on this PC.
SIZE_ON_DISK_MASK = FILE_ATTRIBUTE_SPARSE_FILE | FILE_ATTRIBUTE_COMPRESSED | CLOUD_PLACEHOLDER_MASK


def _compressed_size(path: str) -> int | None:
    """GetCompressedFileSizeW: bytes actually allocated (Windows only, else None)."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        fn = ctypes.windll.kernel32.GetCompressedFileSizeW
        fn.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        fn.restype = wintypes.DWORD
        high = wintypes.DWORD(0)
        low = fn(to_long_path(path), ctypes.byref(high))
        if low == 0xFFFFFFFF and ctypes.GetLastError() != 0:
            return None
        return (int(high.value) << 32) + int(low)
    except Exception:
        return None


def size_on_disk(path: str, stat_result: os.stat_result) -> int:
    """Space a file really takes: the listed size, except for sparse, compressed and cloud files."""
    listed = int(stat_result.st_size)
    if not get_file_attributes(stat_result) & SIZE_ON_DISK_MASK:
        return listed
    real = _compressed_size(path)
    return listed if real is None else min(listed, real)


def safe_exists(path: Path) -> bool:
    """Path.exists() that never raises. A path Windows won't let us look at (Access is denied,
    as with system service profiles) counts as present, so it shows up as locked, not missing."""
    try:
        return path.exists()
    except PermissionError:
        return True
    except OSError:
        return False


def safe_is_dir(path: Path) -> bool:
    """Path.is_dir() that never raises; an access-denied path counts as a folder we can't open."""
    try:
        return path.is_dir()
    except PermissionError:
        return True
    except OSError:
        return False
