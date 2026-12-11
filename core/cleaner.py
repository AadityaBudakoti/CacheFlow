"""Direct permanent cleaner with timestamp guard, read-only retry, and lock-skipping."""

from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.config import DEFAULT_AGE_HOURS, TargetDefinition
from core.fs_utils import (
    safe_is_dir,
    effective_timestamp,
    format_bytes,
    is_cloud_placeholder,
    is_readonly_marked,
    is_reparse_or_symlink,
    is_system_marked,
    to_display_path,
    to_long_path,
)
from core.progress import Progress
from core.tools import find_tool, measure_unshared, run_tool
from core.scanner import iter_target_files
from core.targets import get_target_map
from core.win_shell import (
    empty_recycle_bin,
    is_user_admin,
    launch_elevated_worker,
    query_recycle_bin,
    read_json_handoff,
)


@dataclass
class TargetCleanResult:
    """Execution stats for one cleaned target."""

    id: str
    name: str
    tier: int
    freed_bytes: int = 0
    files_deleted: int = 0
    dirs_removed: int = 0
    skipped_recent_files: int = 0
    skipped_locked_files: int = 0
    skipped_locked_bytes: int = 0
    skipped_system_files: int = 0
    skipped_denied_files: int = 0
    skipped_denied_bytes: int = 0
    errors: list[str] = field(default_factory=list)
    lock_hint: str | None = None


@dataclass
class CleanReport:
    """Aggregated cleanup report returned after executing a cleanup run."""

    executed_at: str
    cutoff_hours: int
    elevated: bool
    total_freed_bytes: int
    total_files_deleted: int
    total_dirs_removed: int
    total_skipped_recent: int
    total_skipped_locked: int
    total_skipped_locked_bytes: int
    results: list[TargetCleanResult]
    total_skipped_denied: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "executed_at": self.executed_at,
            "cutoff_hours": self.cutoff_hours,
            "elevated": self.elevated,
            "total_freed_bytes": self.total_freed_bytes,
            "total_files_deleted": self.total_files_deleted,
            "total_dirs_removed": self.total_dirs_removed,
            "total_skipped_recent": self.total_skipped_recent,
            "total_skipped_locked": self.total_skipped_locked,
            "total_skipped_locked_bytes": self.total_skipped_locked_bytes,
            "total_skipped_denied": self.total_skipped_denied,
            "results": [asdict(r) for r in self.results],
            "errors": list(self.errors),
        }


DELETE_OK = "deleted"
DELETE_LOCKED = "locked"
DELETE_DENIED = "denied"
DELETE_ERROR = "error"
DELETE_GONE = "gone"

# Cap per-target sample messages so thousands of denied files don't flood the report.
MAX_ERROR_SAMPLES = 5

# WinError 32/33: the file is open in another process (sharing or lock violation).
_LOCK_WINERRORS = frozenset({32, 33})


def _unlink_with_readonly_retry(
    long_path: str,
    stat_res: os.stat_result,
) -> tuple[str, str | None]:
    """Delete a file directly, clearing READONLY attribute once if needed.

    Returns (outcome, error_message) where outcome is one of DELETE_OK,
    DELETE_LOCKED (in use by another process), DELETE_GONE (already removed),
    DELETE_DENIED (access denied,
    e.g. a running executable or an ACL the user lacks), or DELETE_ERROR
    (anything else; error_message is set).
    """
    try:
        os.unlink(long_path)
        return (DELETE_OK, None)
    except OSError as exc:
        first_exc: OSError = exc

    if isinstance(first_exc, PermissionError) and is_readonly_marked(stat_res):
        try:
            os.chmod(long_path, stat.S_IWRITE)
            os.unlink(long_path)
            return (DELETE_OK, None)
        except OSError as retry_exc:
            first_exc = retry_exc

    if isinstance(first_exc, FileNotFoundError):
        # Removed by its owner between scan and delete; nothing to reclaim.
        return (DELETE_GONE, None)
    winerror = getattr(first_exc, "winerror", None)
    if winerror in _LOCK_WINERRORS:
        return (DELETE_LOCKED, None)
    if isinstance(first_exc, PermissionError):
        return (DELETE_DENIED, f"{to_display_path(long_path)}: {first_exc}")
    return (DELETE_ERROR, f"{to_display_path(long_path)}: {first_exc}")


def _prune_empty_subdirs(
    target: TargetDefinition,
    cutoff_ts: float,
    cutoff_hours: int,
) -> int:
    """Remove empty subdirectories inside target roots (never the roots themselves)."""
    if target.kind != "directory":
        return 0
    removed = 0
    for root in target.paths:
        if not safe_is_dir(root):
            continue
        root_long = to_long_path(root)
        # Collect subdirectories depth-first so deepest folders are pruned first.
        subdirs: list[str] = []
        stack = [root_long]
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
                            if entry.is_dir(follow_symlinks=False):
                                child_long = to_long_path(entry.path)
                                subdirs.append(child_long)
                                stack.append(child_long)
                        except OSError:
                            continue
            except OSError:
                continue

        for subdir in reversed(subdirs):
            try:
                if target.respect_age_filter and cutoff_hours > 0:
                    st = os.stat(subdir, follow_symlinks=False)
                    if effective_timestamp(st) >= cutoff_ts:
                        continue
                os.rmdir(subdir)
                removed += 1
            except OSError:
                continue
    return removed


def _clean_with_tool(target: TargetDefinition) -> TargetCleanResult:
    """Run the store's own cleanup and report what it actually freed (before − after)."""
    res = TargetCleanResult(id=target.id, name=target.name, tier=target.tier)
    exe = find_tool(target.tool or "", target.tool_candidates)
    if exe is None:
        res.errors.append(f"{target.tool} wasn't found, so {target.name} was left alone.")
        return res
    stores = [p for p in target.paths if safe_is_dir(p)]
    if not stores:
        return res
    before_bytes, before_files = measure_unshared(stores)
    # pnpm resolves its store from the working directory's drive, so prune each store
    # from its own drive; other tools clean everything they know about in one run.
    cwds: list[str | None] = [p.anchor or None for p in stores] if target.tool_per_path else [None]
    for cwd in dict.fromkeys(cwds):
        ok, msg = run_tool(exe, target.tool_args, cwd=cwd)
        if not ok:
            res.errors.append(msg)
    after_bytes, after_files = measure_unshared(stores)
    res.freed_bytes = max(0, before_bytes - after_bytes)
    res.files_deleted = max(0, before_files - after_files)
    return res


def _clean_single_target(
    target: TargetDefinition,
    cutoff_hours: int,
    cutoff_ts: float,
    progress: Progress | None = None,
) -> TargetCleanResult:
    """Clean one allowlisted target directly without caching or force-killing locks."""
    if target.kind == "recycle_bin":
        before_bytes, before_items = query_recycle_bin()
        ok, err = empty_recycle_bin()
        res = TargetCleanResult(id=target.id, name=target.name, tier=target.tier)
        if ok:
            after_bytes, _ = query_recycle_bin()
            res.freed_bytes = max(0, before_bytes - after_bytes)
            res.files_deleted = before_items if after_bytes == 0 else 0
        else:
            res.errors.append(err or "Failed to empty Recycle Bin.")
        return res

    if target.kind == "tool_prune":
        return _clean_with_tool(target)

    res = TargetCleanResult(id=target.id, name=target.name, tier=target.tier)
    for file_path, st, denied_delta in iter_target_files(target):
        if denied_delta:
            res.errors.append("Access denied scanning one or more subdirectories.")
            continue
        if st is None or not file_path:
            continue
        if is_cloud_placeholder(st):
            continue
        if target.id == "user_temp" and is_system_marked(st):
            res.skipped_system_files += 1
            continue

        size = max(0, int(st.st_size))
        if target.respect_age_filter and cutoff_hours > 0:
            if effective_timestamp(st) >= cutoff_ts:
                res.skipped_recent_files += 1
                continue

        outcome, err_msg = _unlink_with_readonly_retry(file_path, st)
        if outcome == DELETE_OK:
            res.files_deleted += 1
            res.freed_bytes += size
            if progress is not None:
                progress.tick(res.files_deleted, res.freed_bytes)
        elif outcome == DELETE_LOCKED:
            res.skipped_locked_files += 1
            res.skipped_locked_bytes += size
        elif outcome == DELETE_DENIED:
            res.skipped_denied_files += 1
            res.skipped_denied_bytes += size
            if err_msg and res.skipped_denied_files <= MAX_ERROR_SAMPLES:
                res.errors.append(err_msg)
        elif outcome == DELETE_ERROR and err_msg:
            res.errors.append(err_msg)

    res.dirs_removed = _prune_empty_subdirs(target, cutoff_ts, cutoff_hours)
    if res.skipped_denied_files > MAX_ERROR_SAMPLES:
        res.errors.append(
            f"Access denied on {res.skipped_denied_files - MAX_ERROR_SAMPLES} more file(s) "
            "(running programs or files you don't own)."
        )
    if target.app_label and res.skipped_locked_bytes > 0:
        res.lock_hint = (
            f"Close {target.app_label} and re-run to reclaim an extra "
            f"{format_bytes(res.skipped_locked_bytes)}."
        )
    return res


def _merge_reports(reports: list[CleanReport], cutoff_hours: int, elevated: bool) -> CleanReport:
    results: list[TargetCleanResult] = []
    errors: list[str] = []
    for rep in reports:
        results.extend(rep.results)
        errors.extend(rep.errors)
    return CleanReport(
        executed_at=datetime.now(timezone.utc).isoformat(),
        cutoff_hours=cutoff_hours,
        elevated=elevated,
        total_freed_bytes=sum(r.freed_bytes for r in results),
        total_files_deleted=sum(r.files_deleted for r in results),
        total_dirs_removed=sum(r.dirs_removed for r in results),
        total_skipped_recent=sum(r.skipped_recent_files for r in results),
        total_skipped_locked=sum(r.skipped_locked_files for r in results),
        total_skipped_locked_bytes=sum(r.skipped_locked_bytes for r in results),
        total_skipped_denied=sum(r.skipped_denied_files for r in results),
        results=results,
        errors=errors,
    )


def execute_cleanup(
    target_ids: list[str],
    cutoff_hours: int = DEFAULT_AGE_HOURS,
    env: Mapping[str, str] | None = None,
    now_ts: float | None = None,
    allow_elevation_split: bool = False,
    script_path: Path | None = None,
    admin_override: bool | None = None,
    handoff_dir: Path | None = None,
    progress: Progress | None = None,
) -> CleanReport:
    """Execute direct permanent cleanup strictly on allowlisted target IDs.

    With `progress`, reports each target as it starts and finishes and the running freed
    total in between. A cleanup is never cancelled part-way: deletions can't be undone, so
    the report always describes everything that happened.
    """
    cutoff_hours = max(0, int(cutoff_hours))
    now = time.time() if now_ts is None else float(now_ts)
    cutoff_ts = now - (cutoff_hours * 3600.0)
    target_map = get_target_map(env=env)
    is_admin = is_user_admin() if admin_override is None else bool(admin_override)

    # Deduplicate and strictly validate against compiled-in target allowlist.
    valid_targets: list[TargetDefinition] = []
    seen_ids: set[str] = set()
    unknown_errors: list[str] = []
    for tid in target_ids:
        if tid in seen_ids:
            continue
        seen_ids.add(tid)
        target = target_map.get(tid)
        if target is None:
            unknown_errors.append(f"Rejected unknown target ID: {tid}")
            continue
        valid_targets.append(target)

    standard_targets = [t for t in valid_targets if not t.requires_admin or is_admin]
    admin_targets = [t for t in valid_targets if t.requires_admin and not is_admin]

    if progress is not None:
        progress.set_total(len(standard_targets) + len(admin_targets))
        progress.set_phase("cleaning")
    standard_results: list[TargetCleanResult] = []
    for t in standard_targets:
        if progress is not None:
            progress.start_target(t.id, t.name, t.tier)
        r = _clean_single_target(t, cutoff_hours=cutoff_hours, cutoff_ts=cutoff_ts, progress=progress)
        standard_results.append(r)
        if progress is not None:
            progress.finish_target(asdict(r))
    standard_report = CleanReport(
        executed_at=datetime.now(timezone.utc).isoformat(),
        cutoff_hours=cutoff_hours,
        elevated=is_admin,
        total_freed_bytes=sum(r.freed_bytes for r in standard_results),
        total_files_deleted=sum(r.files_deleted for r in standard_results),
        total_dirs_removed=sum(r.dirs_removed for r in standard_results),
        total_skipped_recent=sum(r.skipped_recent_files for r in standard_results),
        total_skipped_locked=sum(r.skipped_locked_files for r in standard_results),
        total_skipped_locked_bytes=sum(r.skipped_locked_bytes for r in standard_results),
        total_skipped_denied=sum(r.skipped_denied_files for r in standard_results),
        results=standard_results,
        errors=unknown_errors,
    )

    if not admin_targets:
        return standard_report

    if not allow_elevation_split or script_path is None:
        for t in admin_targets:
            standard_report.results.append(
                TargetCleanResult(
                    id=t.id,
                    name=t.name,
                    tier=t.tier,
                    errors=["Requires Administrator elevation."],
                )
            )
        standard_report.errors.append(
            "One or more selected targets require Administrator elevation."
        )
        return standard_report

    # Run a short-lived elevated worker on Target IDs only; parent owns SQLite writes.
    work_dir = handoff_dir or Path(tempfile.gettempdir())
    work_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work_dir, prefix="sweep_uac_") as tmp:
        tmp_path = Path(tmp)
        plan_file = tmp_path / "plan.json"
        result_file = tmp_path / "result.json"
        plan_payload = {
            "target_ids": [t.id for t in admin_targets],
            "cutoff_hours": cutoff_hours,
        }
        plan_file.write_text(json.dumps(plan_payload), encoding="utf-8")
        if progress is not None:
            progress.set_phase(
                "elevating",
                "Waiting for Windows to approve admin access for "
                + ", ".join(t.name for t in admin_targets)
                + ".",
            )

        ok, uac_err = launch_elevated_worker(
            python_exe=sys.executable,
            script_path=str(script_path),
            plan_path=str(plan_file),
            result_path=str(result_file),
        )
        if not ok:
            standard_report.errors.append(uac_err or "Elevated cleanup failed.")
            for t in admin_targets:
                standard_report.results.append(
                    TargetCleanResult(
                        id=t.id,
                        name=t.name,
                        tier=t.tier,
                        errors=[uac_err or "Elevated cleanup did not run."],
                    )
                )
            return standard_report

        handoff = read_json_handoff(result_file)
        if not handoff:
            standard_report.errors.append("Elevated worker returned no readable result.")
            return standard_report

        elevated_results = [TargetCleanResult(**r) for r in handoff.get("results", [])]
        if progress is not None:
            for r in elevated_results:
                progress.finish_target(asdict(r))
        elevated_report = CleanReport(
            executed_at=handoff.get("executed_at", standard_report.executed_at),
            cutoff_hours=cutoff_hours,
            elevated=True,
            total_freed_bytes=sum(r.freed_bytes for r in elevated_results),
            total_files_deleted=sum(r.files_deleted for r in elevated_results),
            total_dirs_removed=sum(r.dirs_removed for r in elevated_results),
            total_skipped_recent=sum(r.skipped_recent_files for r in elevated_results),
            total_skipped_locked=sum(r.skipped_locked_files for r in elevated_results),
            total_skipped_locked_bytes=sum(r.skipped_locked_bytes for r in elevated_results),
            total_skipped_denied=sum(r.skipped_denied_files for r in elevated_results),
            results=elevated_results,
            errors=list(handoff.get("errors", [])),
        )
        return _merge_reports([standard_report, elevated_report], cutoff_hours, elevated=True)


def execute_elevated_plan_file(
    plan_path: Path,
    result_path: Path,
    env: Mapping[str, str] | None = None,
    admin_override: bool | None = None,
) -> int:
    """Validate and run an allowlisted Target-ID plan inside the elevated worker."""
    try:
        raw = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        result_path.write_text(
            json.dumps({"results": [], "errors": [f"Invalid plan file: {exc}"]}),
            encoding="utf-8",
        )
        return 1

    raw_ids = raw.get("target_ids")
    cutoff_hours = raw.get("cutoff_hours", DEFAULT_AGE_HOURS)
    if not isinstance(raw_ids, list) or not all(isinstance(item, str) for item in raw_ids):
        result_path.write_text(
            json.dumps({"results": [], "errors": ["Malformed target_ids in plan."]}),
            encoding="utf-8",
        )
        return 1

    if not isinstance(cutoff_hours, int) or cutoff_hours < 0:
        cutoff_hours = DEFAULT_AGE_HOURS

    # Re-resolve and re-validate every target strictly inside the elevated process.
    target_map = get_target_map(env=env)
    approved_ids = [tid for tid in raw_ids if tid in target_map]
    rejected_ids = [tid for tid in raw_ids if tid not in target_map]

    report = execute_cleanup(
        target_ids=approved_ids,
        cutoff_hours=cutoff_hours,
        env=env,
        allow_elevation_split=False,
        admin_override=admin_override,
    )
    if rejected_ids:
        report.errors.append(
            f"Elevated worker rejected non-allowlisted target IDs: {', '.join(rejected_ids)}"
        )

    result_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return 0
