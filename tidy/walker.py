"""Directory walks for Tidy: the chosen folder, then the user's other folders.

Only files whose size matches some file in the chosen folder are kept from the second walk,
so memory stays small even when a whole drive is walked.
"""

from __future__ import annotations

import os
import stat
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from core.config import APP_INTERNAL_EXCLUDED_DIRS, DEV_INTERNAL_EXCLUDED_DIRS, SYSTEM_EXCLUDED_DIRS
from core.fs_utils import (
    get_file_attributes,
    is_cloud_placeholder,
    is_reparse_or_symlink,
    is_system_marked,
    to_display_path,
    to_long_path,
)

FILE_ATTRIBUTE_HIDDEN = getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0x00000002)

# Browsers and download managers write these while a download is still in progress.
PARTIAL_DOWNLOAD_EXTS: frozenset[str] = frozenset(
    {".crdownload", ".part", ".partial", ".download", ".tmp", ".!ut", ".opdownload"}
)

REFERENCE_EXCLUDED_DIRS: frozenset[str] = (
    SYSTEM_EXCLUDED_DIRS | APP_INTERNAL_EXCLUDED_DIRS | DEV_INTERNAL_EXCLUDED_DIRS
)


class Cancelled(Exception):
    """Raised inside a walk when the user cancels."""


@dataclass
class LightFile:
    path: str  # display path (no \\?\ prefix)
    name: str
    size: int
    mtime_ns: int
    in_target: bool
    depth: int  # depth below the target folder, -1 outside it


@dataclass
class WalkStats:
    files_seen: int = 0
    dirs_seen: int = 0
    unreadable_dirs: int = 0
    current: str = ""
    skipped: list[tuple[str, str]] = field(default_factory=list)


def norm_key(path: str | Path) -> str:
    """Case- and separator-insensitive key for comparing Windows paths."""
    return os.path.normcase(os.path.abspath(to_display_path(path)))


def is_within(child: str | Path, parent: str | Path) -> bool:
    c, p = norm_key(child), norm_key(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


def skip_reason(name: str, st: os.stat_result) -> str | None:
    """Why a file is never touched, or None if it can be considered."""
    attrs = get_file_attributes(st)
    if name.startswith(".") or attrs & FILE_ATTRIBUTE_HIDDEN:
        return "hidden file"
    if is_system_marked(st):
        return "system file"
    if is_cloud_placeholder(st):
        return "online-only cloud file (not downloaded)"
    if os.path.splitext(name)[1].lower() in PARTIAL_DOWNLOAD_EXTS:
        return "download still in progress"
    if st.st_size <= 0:
        return "empty file"
    return None


def _hidden_dir(name: str, st: os.stat_result) -> bool:
    return name.startswith(".") or bool(get_file_attributes(st) & FILE_ATTRIBUTE_HIDDEN)


def walk_target(
    target: Path,
    stats: WalkStats,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
) -> list[LightFile]:
    """Every considerable file under the chosen folder (recursive)."""
    out: list[LightFile] = []
    stack: list[tuple[str, int]] = [(to_long_path(target), 0)]
    while stack:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        current, depth = stack.pop()
        stats.current = to_display_path(current)
        stats.dirs_seen += 1
        try:
            with os.scandir(current) as it:
                entries = list(it)
        except OSError:
            stats.unreadable_dirs += 1
            continue
        for entry in entries:
            try:
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if is_reparse_or_symlink(entry, st):
                stats.skipped.append((to_display_path(entry.path), "shortcut, link or junction"))
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                low = entry.name.lower()
                if _hidden_dir(entry.name, st) or low in DEV_INTERNAL_EXCLUDED_DIRS:
                    continue
                stack.append((to_long_path(entry.path), depth + 1))
                continue
            stats.files_seen += 1
            reason = skip_reason(entry.name, st)
            if reason:
                if depth == 0 or reason != "empty file":
                    stats.skipped.append((to_display_path(entry.path), reason))
                continue
            out.append(
                LightFile(
                    path=to_display_path(entry.path),
                    name=entry.name,
                    size=int(st.st_size),
                    mtime_ns=int(st.st_mtime_ns),
                    in_target=True,
                    depth=depth,
                )
            )
            if on_progress and stats.files_seen % 400 == 0:
                on_progress()
    return out


def walk_reference(
    roots: Iterable[Path],
    target: Path,
    wanted_sizes: set[int],
    stats: WalkStats,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
) -> list[LightFile]:
    """Files elsewhere whose size matches a file in the target (cheap metadata pass only)."""
    out: list[LightFile] = []
    if not wanted_sizes:
        return out
    target_key = norm_key(target)
    seen_roots: set[str] = set()
    for root in roots:
        if not Path(root).is_dir():
            continue
        rk = norm_key(root)
        if rk in seen_roots:
            continue
        seen_roots.add(rk)
        stack = [to_long_path(root)]
        while stack:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            current = stack.pop()
            stats.current = to_display_path(current)
            stats.dirs_seen += 1
            try:
                with os.scandir(current) as it:
                    entries = list(it)
            except OSError:
                stats.unreadable_dirs += 1
                continue
            for entry in entries:
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if is_reparse_or_symlink(entry, st):
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if is_dir:
                    if entry.name.lower() in REFERENCE_EXCLUDED_DIRS or _hidden_dir(entry.name, st):
                        continue
                    if norm_key(entry.path) == target_key:
                        continue  # already walked as the target
                    stack.append(to_long_path(entry.path))
                    continue
                stats.files_seen += 1
                if on_progress and stats.files_seen % 2000 == 0:
                    on_progress()
                if int(st.st_size) not in wanted_sizes:
                    continue
                if skip_reason(entry.name, st):
                    continue
                out.append(
                    LightFile(
                        path=to_display_path(entry.path),
                        name=entry.name,
                        size=int(st.st_size),
                        mtime_ns=int(st.st_mtime_ns),
                        in_target=False,
                        depth=-1,
                    )
                )
    return out
