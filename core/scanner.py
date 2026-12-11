"""Non-destructive dry-run scanner for CacheFlow targets."""

from __future__ import annotations

import fnmatch
import os
import time
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.config import DEFAULT_AGE_HOURS, TargetDefinition
from core.progress import Cancelled, Progress
from core.tools import find_tool, iter_unshared_files
from core.fs_utils import (
    safe_exists,
    safe_is_dir,
    effective_timestamp,
    is_cloud_placeholder,
    is_reparse_or_symlink,
    is_system_marked,
    to_display_path,
    to_long_path,
)
from core.targets import resolve_targets
from core.win_shell import get_running_process_names, is_user_admin, query_recycle_bin


@dataclass
class TargetScanResult:
    """Dry-run scan metrics for a single cleanable target."""

    id: str
    name: str
    tier: int
    description: str
    requires_admin: bool
    respect_age_filter: bool
    default_selected: bool
    reclaimable_bytes: int = 0
    reclaimable_files: int = 0
    skipped_recent_bytes: int = 0
    skipped_recent_files: int = 0
    skipped_system_files: int = 0
    access_denied_dirs: int = 0
    status: str = "empty"
    size_is_partial: bool = False
    running_app_hint: str | None = None
    paths: list[str] = field(default_factory=list)


@dataclass
class ScanReport:
    """Aggregated dry-run scan summary across all allowlisted targets."""

    cutoff_hours: int
    generated_at: str
    is_admin: bool
    total_reclaimable_bytes: int
    total_reclaimable_files: int
    total_skipped_recent_bytes: int
    total_skipped_recent_files: int
    targets: list[TargetScanResult]
    total_elevation_bytes: int = 0
    total_elevation_files: int = 0

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "cutoff_hours": self.cutoff_hours,
            "generated_at": self.generated_at,
            "is_admin": self.is_admin,
            "total_reclaimable_bytes": self.total_reclaimable_bytes,
            "total_reclaimable_files": self.total_reclaimable_files,
            "total_skipped_recent_bytes": self.total_skipped_recent_bytes,
            "total_skipped_recent_files": self.total_skipped_recent_files,
            "total_elevation_bytes": self.total_elevation_bytes,
            "total_elevation_files": self.total_elevation_files,
            "targets": [asdict(t) for t in self.targets],
        }


def iter_target_files(
    target: TargetDefinition,
) -> Iterator[tuple[str, os.stat_result | None, int]]:
    """Yield (long_file_path, stat_result, denied_dir_count_delta) for a target.

    Directory junctions, symlinks, and cloud placeholders are skipped safely.
    """
    if target.kind == "glob_files":
        for root in target.paths:
            if not safe_is_dir(root):
                continue
            try:
                with os.scandir(to_long_path(root)) as it:
                    for entry in it:
                        if is_reparse_or_symlink(entry):
                            continue
                        try:
                            if not entry.is_file(follow_symlinks=False):
                                continue
                            if not any(
                                fnmatch.fnmatch(entry.name.lower(), pat.lower())
                                for pat in target.file_globs
                            ):
                                continue
                            st = entry.stat(follow_symlinks=False)
                            if not is_cloud_placeholder(st):
                                yield (to_long_path(entry.path), st, 0)
                        except OSError:
                            continue
            except PermissionError:
                yield ("", None, 1)
            except OSError:
                continue
        return

    for root in target.paths:
        if not safe_is_dir(root):
            continue
        stack: list[str] = [to_long_path(root)]
        while stack:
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
                            stack.append(to_long_path(entry.path))
                        else:
                            if not is_cloud_placeholder(st):
                                yield (to_long_path(entry.path), st, 0)
            except PermissionError:
                yield ("", None, 1)
            except OSError:
                continue


def _scan_recycle_bin(target: TargetDefinition) -> TargetScanResult:
    size_bytes, item_count = query_recycle_bin()
    status = "ready" if (size_bytes > 0 or item_count > 0) else "empty"
    return TargetScanResult(
        id=target.id,
        name=target.name,
        tier=target.tier,
        description=target.description,
        requires_admin=target.requires_admin,
        respect_age_filter=target.respect_age_filter,
        default_selected=target.default_selected,
        reclaimable_bytes=size_bytes,
        reclaimable_files=item_count,
        status=status,
        paths=["$Recycle.Bin (Windows Shell API)"],
    )


def scan_targets(
    cutoff_hours: int = DEFAULT_AGE_HOURS,
    env: Mapping[str, str] | None = None,
    now_ts: float | None = None,
    admin_override: bool | None = None,
    progress: Progress | None = None,
) -> ScanReport:
    """Perform a non-destructive dry-run scan across all allowlisted targets.

    With `progress`, reports each target as it starts and finishes (and running counts in
    between) and stops with `core.progress.Cancelled` when its cancel flag is set.
    """
    cutoff_hours = max(0, int(cutoff_hours))
    now = time.time() if now_ts is None else float(now_ts)
    cutoff_ts = now - (cutoff_hours * 3600.0)
    is_admin = is_user_admin() if admin_override is None else bool(admin_override)
    running_procs = get_running_process_names()

    results: list[TargetScanResult] = []
    total_bytes = 0
    total_files = 0
    total_recent_bytes = 0
    total_recent_files = 0
    total_elevation_bytes = 0
    total_elevation_files = 0

    targets = resolve_targets(env=env)
    if progress is not None:
        progress.set_total(len(targets))
        progress.set_phase("scanning")

    def _done(r: TargetScanResult) -> None:
        if progress is not None:
            progress.finish_target(asdict(r))

    for target in targets:
        before = len(results)
        try:
            if progress is not None:
                progress.start_target(target.id, target.name, target.tier)
            if target.kind == "recycle_bin":
                res = _scan_recycle_bin(target)
                results.append(res)
                total_bytes += res.reclaimable_bytes
                total_files += res.reclaimable_files
                _done(res)
                continue

            existing_paths = [to_display_path(p) for p in target.paths if safe_exists(p)]
            res = TargetScanResult(
                id=target.id,
                name=target.name,
                tier=target.tier,
                description=target.description,
                requires_admin=target.requires_admin,
                respect_age_filter=target.respect_age_filter,
                default_selected=target.default_selected,
                paths=existing_paths,
            )

            needs_elevation = target.requires_admin and not is_admin

            if not existing_paths:
                res.status = "missing"
                results.append(res)
                _done(res)
                continue

            if target.kind == "tool_prune":
                # Hard-linked store: only files no project links to can be freed, and only
                # the tool itself may remove them. No tool, nothing CacheFlow can do here.
                if find_tool(target.tool or "", target.tool_candidates, env=env) is None:
                    res.status = "missing"
                    results.append(res)
                    _done(res)
                    continue
                for _, size in iter_unshared_files([p for p in target.paths if safe_is_dir(p)]):
                    if progress is not None:
                        progress.tick(res.reclaimable_files, res.reclaimable_bytes)
                    res.reclaimable_files += 1
                    res.reclaimable_bytes += size
                res.status = "ready" if res.reclaimable_files else "empty"
                results.append(res)
                total_bytes += res.reclaimable_bytes
                total_files += res.reclaimable_files
                _done(res)
                continue

            for file_path, st, denied_delta in iter_target_files(target):
                if progress is not None:
                    # Counts lag one file behind; also where a long walk notices a cancel.
                    progress.tick(res.reclaimable_files, res.reclaimable_bytes)
                if denied_delta:
                    res.access_denied_dirs += denied_delta
                    continue
                if st is None:
                    continue
                if target.id == "user_temp" and is_system_marked(st):
                    res.skipped_system_files += 1
                    continue

                size = max(0, int(st.st_size))
                if target.respect_age_filter and cutoff_hours > 0:
                    if effective_timestamp(st) >= cutoff_ts:
                        res.skipped_recent_files += 1
                        res.skipped_recent_bytes += size
                        continue

                res.reclaimable_files += 1
                res.reclaimable_bytes += size

            if target.process_names and res.reclaimable_bytes > 0:
                if any(proc.lower() in running_procs for proc in target.process_names):
                    label = target.app_label or target.name
                    res.running_app_hint = f"{label} is open — some cache files may be locked until closed."

            # Sizes are measured read-only even without admin; folders the user can't
            # list are reported as partial so the UI can say "at least X".
            res.size_is_partial = res.access_denied_dirs > 0
            if needs_elevation:
                res.status = "requires_elevation"
                results.append(res)
                total_elevation_bytes += res.reclaimable_bytes
                total_elevation_files += res.reclaimable_files
                _done(res)
                continue
            if res.access_denied_dirs > 0 and res.reclaimable_files == 0:
                res.status = "requires_elevation" if target.requires_admin else "partial"
            elif res.reclaimable_files > 0:
                res.status = "ready"
            else:
                res.status = "empty"

            results.append(res)
            total_bytes += res.reclaimable_bytes
            total_files += res.reclaimable_files
            total_recent_bytes += res.skipped_recent_bytes
            total_recent_files += res.skipped_recent_files
            _done(res)
        except Cancelled:
            raise
        except Exception:
            # One target Windows won't let us read (a system service's cache, say) must not
            # stop the whole scan: show it as locked and carry on with the rest.
            del results[before:]
            res = TargetScanResult(
                id=target.id,
                name=target.name,
                tier=target.tier,
                description=target.description,
                requires_admin=target.requires_admin,
                respect_age_filter=target.respect_age_filter,
                default_selected=target.default_selected,
                access_denied_dirs=1,
                status="requires_elevation" if target.requires_admin else "partial",
                size_is_partial=True,
            )
            results.append(res)
            _done(res)

    return ScanReport(
        cutoff_hours=cutoff_hours,
        generated_at=datetime.now(timezone.utc).isoformat(),
        is_admin=is_admin,
        total_reclaimable_bytes=total_bytes,
        total_reclaimable_files=total_files,
        total_skipped_recent_bytes=total_recent_bytes,
        total_skipped_recent_files=total_recent_files,
        targets=results,
        total_elevation_bytes=total_elevation_bytes,
        total_elevation_files=total_elevation_files,
    )
