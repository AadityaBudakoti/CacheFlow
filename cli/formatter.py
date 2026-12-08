"""Terminal formatting helpers and /commands cheat-sheet renderer."""

from __future__ import annotations

from typing import Any

from core.cleaner import CleanReport
from core.config import TIER_LABELS
from core.fs_utils import format_bytes
from core.readonly_audit import ReadOnlyAuditReport
from core.scanner import ScanReport


def render_commands_sheet() -> str:
    """Return the compact /commands reference sheet."""
    return """CacheFlow — Short Offline Commands
==================================

  sweep                    Launch & auto-open the Local Web UI dashboard
  sweep ui                 Same as `sweep` (options: --no-browser, --port N)
  sweep scan               Non-destructive dry-run scan of all safe targets
  sweep clean              Preview and clean selected temp/cache targets
  sweep audit              Read-only report for Downloads & project build folders
  sweep inventory          Show user-saved file baseline (Images/Audio/Video/.env)
  sweep history            Show per-run freed space log and lifetime total
  sweep tidy               Find duplicates + sort Downloads (Recycle Bin only, undoable)
  sweep /commands          Show this command list (also: commands, /?)

Common Flags
------------
  --age <hours>            Skip %TEMP% files newer than N hours (default: 24, 0 = all)
  --tiers <1,3,4>          Select tiers to clean (default: Tier 1; add 2 for Elevated)
  --targets <id1,id2>      Clean specific allowlisted target IDs
  --elevated               Include Tier 2 system targets (triggers UAC prompt)
  --yes                    Skip interactive confirmation during `sweep clean`
  --sweep                  Run (or re-run) the user-data machine inventory sweep
  --stale-days <days>      Downloads stale installer age threshold (default: 30)
  --roots <dir1,dir2>      Workspace roots for `audit` build-folder scan
  --folder <path>          Folder for `tidy` (default: Downloads)
  --here-only              `tidy`: only look for duplicates inside that folder
  --apply / --undo <id>    `tidy`: apply the plan, or undo a run (`--runs` lists them)

Examples
--------
  sweep scan --age 48
  sweep clean --tiers 1,3 --age 24
  sweep clean --tiers 1,2 --elevated --yes
  sweep inventory --sweep
  sweep audit --stale-days 60
  sweep tidy --folder "%USERPROFILE%\\Desktop"
  sweep tidy --apply
"""


def print_scan_report(report: ScanReport) -> None:
    """Print a readable dry-run summary grouped by tier."""
    mode = "Elevated Admin" if report.is_admin else "Standard Mode"
    print(f"\nCacheFlow Dry-Run Scan  [{mode} | Temp Age Guard: {report.cutoff_hours}h]")
    print("-" * 74)

    by_tier: dict[int, list] = {1: [], 2: [], 3: [], 4: []}
    for target in report.targets:
        by_tier.setdefault(target.tier, []).append(target)

    for tier_num in (1, 2, 3, 4):
        items = by_tier.get(tier_num, [])
        if not items:
            continue
        print(f"\n{TIER_LABELS[tier_num]}")
        for t in items:
            if t.status == "requires_elevation":
                if t.reclaimable_bytes > 0:
                    prefix = ">= " if t.size_is_partial else ""
                    size_str = f"{prefix}{format_bytes(t.reclaimable_bytes)} [Requires UAC]"
                elif t.size_is_partial:
                    size_str = "[Requires UAC — size hidden]"
                else:
                    size_str = "[Requires UAC]"
            elif t.status == "missing":
                size_str = "[Not found]"
            else:
                size_str = f"{format_bytes(t.reclaimable_bytes):>10} ({t.reclaimable_files} items)"
            print(f"  - {t.id:<20} {t.name:<34} {size_str}")
            if t.running_app_hint:
                print(f"      * Note: {t.running_app_hint}")

    print("\n" + "-" * 74)
    print(
        f"Total Reclaimable (unlocked user targets): "
        f"{format_bytes(report.total_reclaimable_bytes)} ({report.total_reclaimable_files} items)"
    )
    if report.total_elevation_bytes:
        print(
            f"Extra with Admin (--elevated): at least "
            f"{format_bytes(report.total_elevation_bytes)} ({report.total_elevation_files} items)"
        )
    if report.total_skipped_recent_files:
        print(
            f"Protected Recent Temp Files (< {report.cutoff_hours}h): "
            f"{report.total_skipped_recent_files} files ({format_bytes(report.total_skipped_recent_bytes)})"
        )


def print_clean_report(report: CleanReport) -> None:
    """Print execution metrics and lock hints after cleanup."""
    print(
        f"\nCleanup Complete [{'Elevated' if report.elevated else 'Standard'} | "
        f"Age Guard: {report.cutoff_hours}h]"
    )
    print("-" * 74)
    for r in report.results:
        line = (
            f"  - {r.name:<34} Freed {format_bytes(r.freed_bytes):>10} "
            f"({r.files_deleted} files, {r.skipped_locked_files} locked, "
            f"{r.skipped_denied_files} denied)"
        )
        print(line)
        if r.lock_hint:
            print(f"      * {r.lock_hint}")
        for err in r.errors:
            print(f"      ! {err}")

    print("-" * 74)
    print(
        f"Total Freed: {format_bytes(report.total_freed_bytes)} | "
        f"Deleted: {report.total_files_deleted} files, {report.total_dirs_removed} empty dirs | "
        f"Skipped (recent/locked/denied): {report.total_skipped_recent} / "
        f"{report.total_skipped_locked} / {report.total_skipped_denied}"
    )


def print_readonly_audit(audit: ReadOnlyAuditReport) -> None:
    """Print read-only Downloads and build artifact findings."""
    print("\nRead-Only Storage Explorer (Nothing is deleted here)")
    print("-" * 74)
    print(
        f"Downloads ({audit.downloads_path}): "
        f"{audit.downloads_total_files} files, {format_bytes(audit.downloads_total_bytes)}"
    )
    if audit.stale_installers:
        print(
            f"\nOld Installers / Archives (>= {audit.stale_days} days, "
            f"total {format_bytes(audit.stale_installers_bytes)}):"
        )
        for item in audit.stale_installers[:15]:
            print(f"  - {format_bytes(item.size_bytes):>10}  [{item.age_days:>3}d]  {item.path}")

    print(f"\nValidated Build Folders (total {format_bytes(audit.total_build_bytes)}):")
    if not audit.build_artifacts:
        print("  (None found)")
    else:
        for art in audit.build_artifacts[:20]:
            print(f"  - {format_bytes(art.size_bytes):>10}  [{art.kind}]  {art.path}")


def print_inventory_summary(inv: dict[str, Any]) -> None:
    """Print baseline and latest machine user-data inventory."""
    latest = inv.get("latest")
    if not latest:
        print("\nNo machine inventory baseline saved yet.")
        print("Run `sweep inventory --sweep` (or click 'Start First-Run Machine Sweep' in the UI).")
        return

    print("\nUser-Saved Data Inventory (OS, Program Files, AppData & Cloud Placeholders Excluded)")
    print("-" * 74)
    print(
        f"Latest Snapshot: {latest['swept_at']} ({latest['duration_sec']}s) | "
        f"Files: {latest['total_files']:,} ({format_bytes(latest['total_bytes'])})"
    )
    print(
        f"Cloud Placeholders Skipped: {latest['cloud_placeholders_count']:,} "
        f"({format_bytes(latest['cloud_placeholders_bytes'])})"
    )
    deltas = inv.get("deltas") or {}
    for key, label in (
        ("images", "Images"),
        ("audio", "Audio"),
        ("video", "Video"),
        ("documents", "Documents"),
        ("archives", "Archives / Installers"),
        ("env_files", ".env Files"),
    ):
        cnt = latest["counts"].get(key, 0)
        sz = latest["sizes"].get(key, 0)
        d = deltas.get(key)
        delta_str = ""
        if d and (d["count_delta"] != 0 or d["bytes_delta"] != 0):
            sign = "+" if d["count_delta"] >= 0 else ""
            delta_str = f"  [delta: {sign}{d['count_delta']}]"
        print(f"  - {label:<24} {cnt:>8,} files  {format_bytes(sz):>11}{delta_str}")

    env_files = inv.get("env_files") or []
    if env_files:
        print(f"\nIndexed .env Locations ({len(env_files)} shown, metadata only):")
        for item in env_files[:15]:
            print(f"  - {item['path']}")


def print_history(history: dict[str, Any]) -> None:
    """Print cleanup audit log and lifetime freed space."""
    print("\nCacheFlow Freed Space History")
    print("-" * 74)
    print(
        f"Lifetime Freed: {format_bytes(history['lifetime_freed_bytes'])} across "
        f"{history['total_runs']} runs ({history['lifetime_files_deleted']:,} files)"
    )
    for run in history["runs"][:20]:
        mode = "Elevated" if run["elevated"] else "Standard"
        print(
            f"  #{run['id']:<3} {run['executed_at'][:19]}  [{mode:<8}]  "
            f"age={run['cutoff_hours']}h  freed={format_bytes(run['freed_bytes']):>10}  "
            f"deleted={run['files_deleted']}  locked={run['skipped_locked']}"
        )
