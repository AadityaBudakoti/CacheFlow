"""The only file-changing primitives Tidy uses besides the Recycle Bin.

- `move_no_replace`: rename that fails instead of overwriting an existing file.
- `copy_verified`: re-create a file from its kept duplicate, checked by SHA-256 before it
  appears under its real name.
- `discard_own_temp`: removes Tidy's own `.cf-…part` temp files and nothing else.
- `remove_empty_dir`: `os.rmdir`, which Windows refuses for any folder that isn't empty.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import os
import re
import secrets
import shutil
import time
from pathlib import Path

from core.fs_utils import to_long_path

OWN_TEMP = re.compile(r"^\.cf-[0-9a-z]+-[0-9a-f]{8}\.part$")
_SHARING_VIOLATIONS = {32, 33}  # ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION

_renameat2 = None
if os.name != "nt":  # pragma: no cover - platform specific
    try:
        _libc = ctypes.CDLL(ctypes.util.find_library("c") or "libc.so.6", use_errno=True)
        _renameat2 = getattr(_libc, "renameat2", None)
    except OSError:
        _renameat2 = None

AT_FDCWD = -100
RENAME_NOREPLACE = 1


def _rename_noreplace(src: str, dst: str) -> None:
    if os.name == "nt":
        os.rename(src, dst)  # MoveFileExW without MOVEFILE_REPLACE_EXISTING: fails if dst exists
        return
    if _renameat2 is not None:
        res = _renameat2(AT_FDCWD, os.fsencode(src), AT_FDCWD, os.fsencode(dst), RENAME_NOREPLACE)
        if res == 0:
            return
        err = ctypes.get_errno()
        if err not in (22, 38, 95):  # EINVAL/ENOSYS/EOPNOTSUPP: filesystem can't, fall through
            raise OSError(err, os.strerror(err), dst)
    if os.path.lexists(dst):
        raise FileExistsError(17, "File exists", dst)
    os.rename(src, dst)


def move_no_replace(src: str | Path, dst: str | Path, retries: int = 8) -> None:
    """Move src to dst. Never overwrites: raises FileExistsError if dst exists.

    Retries briefly on Windows sharing violations (antivirus or the indexer holding the file).
    """
    s, d = to_long_path(src), to_long_path(dst)
    delay = 0.05
    for attempt in range(retries + 1):
        try:
            _rename_noreplace(s, d)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) in _SHARING_VIOLATIONS and attempt < retries:
                time.sleep(delay)
                delay = min(delay * 2, 0.6)
                continue
            raise


def restored_name(path: Path) -> Path:
    """A free sibling name for a restore whose original spot is taken: name (restored).ext."""
    stem, ext = path.stem, path.suffix
    for n in range(1, 1000):
        label = "restored" if n == 1 else f"restored {n}"
        cand = path.with_name(f"{stem} ({label}){ext}")
        if not os.path.lexists(to_long_path(cand)):
            return cand
    raise FileExistsError(17, "No free name to restore to", str(path))


def _temp_path(dest_dir: Path, tag: str) -> Path:
    return dest_dir / f".cf-{tag}-{secrets.token_hex(4)}.part"


def discard_own_temp(path: str | Path) -> bool:
    """Delete one of Tidy's own temp files. Refuses any other name."""
    p = Path(path)
    if not OWN_TEMP.match(p.name):
        raise ValueError(f"Refusing to remove a file Tidy did not create: {p}")
    try:
        os.remove(to_long_path(p))
        return True
    except FileNotFoundError:
        return False


def copy_verified(source: str | Path, dest: Path, expected_sha256: str, tag: str) -> None:
    """Copy `source` to `dest` via a hidden temp file; only renamed into place if the copy's
    SHA-256 equals `expected_sha256`. Never overwrites `dest`."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = _temp_path(dest.parent, tag)
    h = hashlib.sha256()
    try:
        with open(to_long_path(source), "rb") as fin, open(to_long_path(tmp), "xb") as fout:
            while True:
                chunk = fin.read(1024 * 1024)
                if not chunk:
                    break
                h.update(chunk)
                fout.write(chunk)
            fout.flush()
            os.fsync(fout.fileno())
        if h.hexdigest() != expected_sha256:
            raise ValueError("the kept copy no longer matches the recorded contents")
        try:
            shutil.copystat(to_long_path(source), to_long_path(tmp))
        except OSError:
            pass
        move_no_replace(tmp, dest)
    except BaseException:
        discard_own_temp(tmp)
        raise


def remove_empty_dir(path: str | Path) -> bool:
    """Remove a folder only if it is empty (os.rmdir refuses otherwise)."""
    try:
        os.rmdir(to_long_path(path))
        return True
    except OSError:
        return False


def sweep_own_temps(folders: list[Path]) -> int:
    """Remove leftover `.cf-…part` files from a crash, in the given folders only."""
    n = 0
    for folder in folders:
        try:
            names = os.listdir(to_long_path(folder))
        except OSError:
            continue
        for name in names:
            if OWN_TEMP.match(name):
                try:
                    if discard_own_temp(folder / name):
                        n += 1
                except OSError:
                    pass
    return n
