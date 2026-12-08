"""Prompted first-run user-data inventory sweep (strictly metadata-only)."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.config import (
    APP_INTERNAL_EXCLUDED_DIRS,
    DEV_INTERNAL_EXCLUDED_DIRS,
    LARGE_FILE_THRESHOLD_BYTES,
    MEDIA_EXTENSIONS,
    SYSTEM_EXCLUDED_DIRS,
    is_real_env_filename,
)
from core.fs_utils import (
    effective_timestamp,
    is_cloud_placeholder,
    is_reparse_or_symlink,
    to_display_path,
    to_long_path,
)
from core.storage import SweepStorage
from core.win_shell import get_fixed_drives

INVENTORY_CATEGORIES: tuple[str, ...] = (
    "images",
    "audio",
    "video",
    "documents",
    "archives",
    "env_files",
    "other",
)

MAX_LARGE_FILE_INDEX = 500


@dataclass
class SweepProgress:
    """Thread-safe progress snapshot shared with the UI and CLI."""

    status: str = "idle"  # idle | running | done | cancelled | error
    files_scanned: int = 0
    total_bytes: int = 0
    current_root: str = ""
    counts: dict[str, int] = field(default_factory=lambda: {k: 0 for k in INVENTORY_CATEGORIES})
    sizes: dict[str, int] = field(default_factory=lambda: {k: 0 for k in INVENTORY_CATEGORIES})
    cloud_placeholders_count: int = 0
    cloud_placeholders_bytes: int = 0
    error: str | None = None
    snapshot_id: int | None = None


def run_machine_sweep(
    storage: SweepStorage,
    roots: list[Path] | None = None,
    progress_callback: Callable[[SweepProgress], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> SweepProgress:
    """Sweep user-saved data across fixed drives without reading file contents.

    Prunes Windows/Program system folders, AppData, and dev internals so counts
    reflect user-owned data rather than OS/app assets.
    """
    start_time = time.monotonic()
    scan_roots = roots if roots is not None else get_fixed_drives()
    excluded_dirs = SYSTEM_EXCLUDED_DIRS | APP_INTERNAL_EXCLUDED_DIRS | DEV_INTERNAL_EXCLUDED_DIRS

    progress = SweepProgress(status="running")
    env_entries: list[dict[str, Any]] = []
    large_entries: list[dict[str, Any]] = []

    seen_roots: set[str] = set()
    for root in scan_roots:
        if cancel_event and cancel_event.is_set():
            progress.status = "cancelled"
            return progress
        if not root.is_dir():
            continue
        norm_root = os.path.normcase(os.path.abspath(str(root)))
        if norm_root in seen_roots:
            continue
        seen_roots.add(norm_root)

        progress.current_root = to_display_path(root)
        if progress_callback:
            progress_callback(progress)

        stack = [to_long_path(root)]
        while stack:
            if cancel_event and cancel_event.is_set():
                progress.status = "cancelled"
                return progress
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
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
                            if entry.name.lower() in excluded_dirs:
                                continue
                            stack.append(to_long_path(entry.path))
                            continue

                        size = max(0, int(st.st_size))
                        if is_cloud_placeholder(st):
                            progress.cloud_placeholders_count += 1
                            progress.cloud_placeholders_bytes += size
                            continue

                        progress.files_scanned += 1
                        progress.total_bytes += size

                        display_path = to_display_path(entry.path)
                        mtime = effective_timestamp(st)
                        if is_real_env_filename(entry.name):
                            category = "env_files"
                            env_entries.append(
                                {
                                    "category": "env_file",
                                    "path": display_path,
                                    "size_bytes": size,
                                    "modified_ts": mtime,
                                }
                            )
                        else:
                            ext = Path(entry.name).suffix.lower()
                            category = MEDIA_EXTENSIONS.get(ext, "other")

                        progress.counts[category] += 1
                        progress.sizes[category] += size

                        if size >= LARGE_FILE_THRESHOLD_BYTES:
                            large_entries.append(
                                {
                                    "category": "large_file",
                                    "path": display_path,
                                    "size_bytes": size,
                                    "modified_ts": mtime,
                                }
                            )

                        if progress_callback and (progress.files_scanned % 500 == 0):
                            progress_callback(progress)
            except OSError:
                continue

    large_entries.sort(key=lambda item: item["size_bytes"], reverse=True)
    indexed_paths = env_entries + large_entries[:MAX_LARGE_FILE_INDEX]
    duration = round(time.monotonic() - start_time, 3)

    snapshot_id = storage.save_machine_snapshot(
        swept_at=datetime.now(timezone.utc).isoformat(),
        duration_sec=duration,
        roots=[to_display_path(r) for r in scan_roots if r.exists()],
        counts=dict(progress.counts),
        sizes=dict(progress.sizes),
        cloud_placeholders_count=progress.cloud_placeholders_count,
        cloud_placeholders_bytes=progress.cloud_placeholders_bytes,
        total_files=progress.files_scanned,
        total_bytes=progress.total_bytes,
        indexed_paths=indexed_paths,
    )
    progress.status = "done"
    progress.snapshot_id = snapshot_id
    if progress_callback:
        progress_callback(progress)
    return progress


class BackgroundSweepManager:
    """Runs the machine sweep in a non-blocking background thread for the Web UI."""

    def __init__(self, storage: SweepStorage) -> None:
        self.storage = storage
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel_event = threading.Event()
        self._progress = SweepProgress(status="idle")

    def start(self, roots: list[Path] | None = None) -> tuple[bool, str]:
        """Start a background sweep if none is currently active."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return (False, "A machine sweep is already running.")
            self._cancel_event.clear()
            self._progress = SweepProgress(status="running")
            self._thread = threading.Thread(
                target=self._run_worker,
                args=(roots,),
                daemon=True,
                name="DiskSweep-MachineSweep",
            )
            self._thread.start()
            return (True, "Machine sweep started.")

    def cancel(self) -> None:
        """Request cooperative cancellation of an active sweep."""
        self._cancel_event.set()

    def _on_progress(self, snap: SweepProgress) -> None:
        with self._lock:
            self._progress = SweepProgress(
                status=snap.status,
                files_scanned=snap.files_scanned,
                total_bytes=snap.total_bytes,
                current_root=snap.current_root,
                counts=dict(snap.counts),
                sizes=dict(snap.sizes),
                cloud_placeholders_count=snap.cloud_placeholders_count,
                cloud_placeholders_bytes=snap.cloud_placeholders_bytes,
                error=snap.error,
                snapshot_id=snap.snapshot_id,
            )

    def _run_worker(self, roots: list[Path] | None) -> None:
        try:
            final = run_machine_sweep(
                self.storage,
                roots=roots,
                progress_callback=self._on_progress,
                cancel_event=self._cancel_event,
            )
            self._on_progress(final)
        except Exception as exc:  # pragma: no cover - defensive boundary
            with self._lock:
                self._progress.status = "error"
                self._progress.error = str(exc)

    def get_status(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of sweep progress."""
        with self._lock:
            p = self._progress
            return {
                "status": p.status,
                "files_scanned": p.files_scanned,
                "total_bytes": p.total_bytes,
                "current_root": p.current_root,
                "counts": dict(p.counts),
                "sizes": dict(p.sizes),
                "cloud_placeholders_count": p.cloud_placeholders_count,
                "cloud_placeholders_bytes": p.cloud_placeholders_bytes,
                "error": p.error,
                "snapshot_id": p.snapshot_id,
            }
