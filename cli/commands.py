"""Short CLI commands and internal elevated-worker entrypoint."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path

from cli.formatter import (
    print_clean_report,
    print_history,
    print_inventory_summary,
    print_readonly_audit,
    print_scan_report,
    render_commands_sheet,
)
from core.cleaner import execute_cleanup, execute_elevated_plan_file
from core.config import DEFAULT_AGE_HOURS
from core.machine_sweep import run_machine_sweep
from core.readonly_audit import DEFAULT_STALE_DAYS, run_readonly_audit
from core.scanner import scan_targets
from core.storage import SweepStorage
from core.targets import resolve_targets
from web.server import serve_web_ui

COMMANDS_ALIASES = {"/commands", "commands", "/?", "-?", "/help"}


def _parse_int_csv(raw: str) -> list[int]:
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            out.append(int(part))
    return out


def _parse_str_csv(raw: str) -> list[str]:
    return [part.strip() for part in raw.split(",") if part.strip()]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="sweep",
        description="CacheFlow — 100% offline Windows cache cleaner and storage observatory.",
        add_help=True,
    )
    parser.add_argument("--exec-plan", help=argparse.SUPPRESS)
    parser.add_argument("--result-out", help=argparse.SUPPRESS)

    sub = parser.add_subparsers(dest="command")

    p_ui = sub.add_parser("ui", help="Launch and auto-open the Local Web UI.")
    p_ui.add_argument("--no-browser", action="store_true", help="Do not open browser tab.")
    p_ui.add_argument("--port", type=int, default=0, help="Bind specific localhost port.")

    p_scan = sub.add_parser("scan", help="Dry-run scan of all reclaimable cache/temp targets.")
    p_scan.add_argument("--age", type=int, default=DEFAULT_AGE_HOURS, help="Temp age guard in hours.")

    p_clean = sub.add_parser("clean", help="Clean selected targets with safety guardrails.")
    p_clean.add_argument("--age", type=int, default=DEFAULT_AGE_HOURS, help="Temp age guard in hours.")
    p_clean.add_argument("--tiers", default="1", help="Comma-separated tier numbers (e.g., 1,3).")
    p_clean.add_argument("--targets", default="", help="Comma-separated target IDs.")
    p_clean.add_argument(
        "--elevated", action="store_true", help="Allow UAC prompt for Tier 2 system targets."
    )
    p_clean.add_argument("--yes", action="store_true", help="Skip interactive confirmation prompt.")

    p_audit = sub.add_parser("audit", help="Read-only Downloads & build artifact explorer.")
    p_audit.add_argument("--stale-days", type=int, default=DEFAULT_STALE_DAYS)
    p_audit.add_argument("--roots", default="", help="Comma-separated workspace roots to scan.")

    p_inv = sub.add_parser("inventory", help="View or run the user-data machine inventory sweep.")
    p_inv.add_argument("--sweep", action="store_true", help="Run a fresh user-data sweep now.")

    sub.add_parser("history", help="Show freed space audit log and lifetime total.")

    p_tidy = sub.add_parser("tidy", help="Find duplicates and sort a folder (Recycle Bin only, undoable).")
    p_tidy.add_argument("--folder", default="", help="Folder to tidy (default: Downloads).")
    p_tidy.add_argument("--here-only", action="store_true", help="Only look for duplicates inside the folder.")
    p_tidy.add_argument("--apply", action="store_true", help="Apply the plan after showing it.")
    p_tidy.add_argument("--yes", action="store_true", help="Don't ask before applying.")
    p_tidy.add_argument("--runs", action="store_true", help="List recent Tidy runs.")
    p_tidy.add_argument("--undo", type=int, default=0, metavar="RUN_ID", help="Undo a Tidy run.")
    return parser


def run_cli(argv: Sequence[str], script_path: Path) -> int:
    """Dispatch CLI subcommands, /commands help, or default Web UI launch."""
    args_list = list(argv)

    if len(args_list) == 1 and args_list[0].lower() in COMMANDS_ALIASES:
        print(render_commands_sheet())
        return 0

    parser = _build_parser()
    ns = parser.parse_args(args_list)

    if ns.exec_plan:
        if not ns.result_out:
            print("Error: --exec-plan requires --result-out.")
            return 1
        return execute_elevated_plan_file(Path(ns.exec_plan), Path(ns.result_out))

    if ns.command == "scan":
        report = scan_targets(cutoff_hours=ns.age)
        print_scan_report(report)
        return 0

    if ns.command == "audit":
        roots = [Path(p) for p in _parse_str_csv(ns.roots)] if ns.roots else None
        audit = run_readonly_audit(roots=roots, stale_days=ns.stale_days)
        print_readonly_audit(audit)
        return 0

    storage = SweepStorage()

    if ns.command is None:
        return serve_web_ui(storage=storage, script_path=script_path, open_browser=True)

    if ns.command == "ui":
        return serve_web_ui(
            storage=storage,
            script_path=script_path,
            open_browser=not ns.no_browser,
            port=ns.port,
        )

    if ns.command == "clean":
        all_targets = resolve_targets()
        if ns.targets:
            selected_ids = _parse_str_csv(ns.targets)
        else:
            tiers = set(_parse_int_csv(ns.tiers))
            selected_ids = [
                t.id
                for t in all_targets
                if t.tier in tiers and (not t.requires_admin or ns.elevated)
            ]

        if "recycle_bin" in selected_ids:
            from tidy.journal import TidyStore
            from web.server import tidy_bin_warning

            pending = TidyStore(storage.db_path).undoable_recycled_count()
            if pending:
                print(f"\nNote: {tidy_bin_warning(pending)}")
                explicit = "recycle_bin" in _parse_str_csv(ns.targets)
                if not explicit:
                    if ns.yes:
                        selected_ids = [t for t in selected_ids if t != "recycle_bin"]
                        print("Leaving the Recycle Bin alone. Pass --targets recycle_bin to empty it anyway.")
                    else:
                        reply = input("Empty the Recycle Bin anyway? [y/N]: ")
                        if reply.strip().lower() not in ("y", "yes"):
                            selected_ids = [t for t in selected_ids if t != "recycle_bin"]

        if not selected_ids:
            print("No matching targets selected (pass --elevated to include Admin targets).")
            return 1

        preview = scan_targets(cutoff_hours=ns.age)
        selected_set = set(selected_ids)
        preview_targets = [t for t in preview.targets if t.id in selected_set]
        print(f"\nPlanned Cleanup Targets (Age Guard: {ns.age}h):")
        for pt in preview_targets:
            tag = " [Requires UAC]" if pt.requires_admin else ""
            print(f"  - {pt.name}{tag}")

        if not ns.yes:
            reply = input("\nProceed with permanent deletion of unlocked cache/temp files? [y/N]: ")
            if reply.strip().lower() not in ("y", "yes"):
                print("Cancelled.")
                return 0

        report = execute_cleanup(
            target_ids=selected_ids,
            cutoff_hours=ns.age,
            allow_elevation_split=bool(ns.elevated),
            script_path=script_path,
            handoff_dir=storage.data_dir,
        )
        storage.record_cleanup_run(report)
        print_clean_report(report)
        return 0

    if ns.command == "inventory":
        if ns.sweep:
            print("Starting user-data machine sweep (excluding Windows/Program Files/AppData)...")
            progress = run_machine_sweep(storage)
            print(f"Sweep complete ({progress.files_scanned:,} user files indexed).")
        elif not storage.has_baseline_snapshot():
            print_inventory_summary(storage.get_inventory_summary())
            reply = input("\nStart First-Run Machine Sweep now? [y/N]: ")
            if reply.strip().lower() in ("y", "yes"):
                progress = run_machine_sweep(storage)
                print(f"Sweep complete ({progress.files_scanned:,} user files indexed).")
                print_inventory_summary(storage.get_inventory_summary())
            return 0
        print_inventory_summary(storage.get_inventory_summary())
        return 0

    if ns.command == "history":
        print_history(storage.get_cleanup_history())
        return 0

    if ns.command == "tidy":
        from cli.tidy_cli import run_tidy_cli

        return run_tidy_cli(ns, storage)

    print(render_commands_sheet())
    return 0
