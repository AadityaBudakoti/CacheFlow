"""Checks for sending project build folders (node_modules, target/, venvs, .NET bin/obj)
to the Recycle Bin from the Explorer tab.

The browser only ever sends paths; everything that decides whether a folder may go is
worked out here again, right before it moves:

* it is still a folder (not a link or junction) under the roots the audit scans,
* it still classifies as a build folder by the same sibling-marker rules as the audit,
* its project hasn't been used recently (newest change in the build folder or the
  project's own top-level files), unless the user lowered that limit.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from pathlib import Path

from core.config import APP_INTERNAL_EXCLUDED_DIRS, SYSTEM_EXCLUDED_DIRS
from core.fs_utils import get_file_attributes, to_display_path, to_long_path
from core.readonly_audit import _classify_build_dir, _measure_subtree, project_last_used

DEFAULT_IDLE_DAYS = 14
FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def audit_roots(env: Mapping[str, str] | None = None) -> list[Path]:
    """The folders the Explorer audit scans (and the only places it may recycle from)."""
    environ = env if env is not None else os.environ
    return [Path(environ.get("USERPROFILE") or str(Path.home()))]


def _norm(p: str | Path) -> str:
    return os.path.normcase(os.path.abspath(to_display_path(str(p))))


def _inside(path: Path, roots: list[Path]) -> bool:
    p = _norm(path)
    for r in roots:
        root = _norm(r).rstrip("\\/")
        if p != root and p.startswith(root + os.sep):
            return True
    return False


def check_build_folder(
    path: str,
    roots: list[Path],
    idle_days: int = DEFAULT_IDLE_DAYS,
    now_ts: float | None = None,
) -> tuple[str | None, str | None, int, float]:
    """Decide whether `path` may be recycled now.

    Returns (kind, refusal_reason, size_bytes, last_used_ts). `kind` is set and the
    reason is None when it may go.
    """
    p = Path(to_display_path(path))
    if not p.is_absolute():
        return None, "not a full path", 0, 0.0
    if not _inside(p, roots):
        return None, "outside the folders CacheFlow scans", 0, 0.0
    try:
        st = os.stat(to_long_path(p), follow_symlinks=False)
    except FileNotFoundError:
        return None, "it's gone already", 0, 0.0
    except OSError as exc:
        return None, f"can't read it ({exc.strerror or exc})", 0, 0.0
    if os.path.islink(to_long_path(p)) or get_file_attributes(st) & FILE_ATTRIBUTE_REPARSE_POINT:
        return None, "it's a link to another place, not a real folder", 0, 0.0
    if not p.is_dir():
        return None, "not a folder", 0, 0.0
    parts = {part.lower() for part in p.parts}
    if parts & (SYSTEM_EXCLUDED_DIRS | APP_INTERNAL_EXCLUDED_DIRS):
        return None, "inside a system or app folder", 0, 0.0
    kind = _classify_build_dir(p.name, p.parent, p)
    if kind is None:
        return None, "it no longer looks like a build folder (its project file is missing)", 0, 0.0
    size, _files, latest = _measure_subtree(to_long_path(p))
    last_used = project_last_used(p, latest)
    now = time.time() if now_ts is None else now_ts
    if idle_days > 0 and last_used > now - idle_days * 86400:
        days = max(0, int((now - last_used) // 86400))
        when = "today" if days == 0 else f"{days} day{'s' if days != 1 else ''} ago"
        return kind, f"its project was used {when} (limit: {idle_days} days)", size, last_used
    return kind, None, size, last_used
