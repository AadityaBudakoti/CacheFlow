"""`sweep tidy`: the Tidy tab from a terminal."""

from __future__ import annotations

import argparse
import sys
import time

from core.fs_utils import format_bytes
from core.storage import SweepStorage
from tidy.executor import DecisionError
from tidy.folders import preset_folders
from tidy.jobs import Busy, TidyService


def _wait(svc: TidyService, label: str) -> dict:
    spinner = "|/-\\"
    i = 0
    try:
        while svc.busy:
            st = svc.status()
            prog = st.get("progress") or {}
            if st.get("kind") == "scan":
                detail = f"{prog.get('phase', '')}: {prog.get('files_seen', 0):,} files looked at"
                if prog.get("phase") == "hashing" and prog.get("bytes_total"):
                    detail = f"hashing {format_bytes(prog.get('bytes_done', 0))} of {format_bytes(prog['bytes_total'])}"
            else:
                detail = f"{prog.get('done', 0)} of {prog.get('total', 0)}"
            sys.stdout.write(f"\r{spinner[i % 4]} {label} {detail}".ljust(78))
            sys.stdout.flush()
            i += 1
            time.sleep(0.2)
    except KeyboardInterrupt:
        svc.cancel()
        svc.wait()
    sys.stdout.write("\r".ljust(79) + "\r")
    return svc.status()


def _print_plan(plan: dict) -> None:
    st = plan["stats"]
    where = "inside it and in your other folders" if plan["searched_elsewhere"] else "inside it only"
    print(f"\nTidy plan for {plan['target']} (duplicates searched {where})")
    print("-" * 74)
    print(f"  Duplicate sets:   {st['duplicate_groups']:,}")
    copies = "copy" if st["recycle_count"] == 1 else "copies"
    print(f"  To Recycle Bin:   {st['recycle_count']:,} {copies} ({format_bytes(st['recycle_bytes'])})")
    print(f"  Files to sort:    {st['move_count']:,}")
    for g in plan["groups"][:15]:
        keep = next(f for f in g["files"] if f["action"] == "keep")
        print(f"\n  {format_bytes(g['size'])} × {len(g['files'])}  keep {keep['path']}")
        print(f"      why: {g['keeper_reason']}")
        for f in g["files"]:
            if f["action"] == "recycle":
                print(f"      → Recycle Bin: {f['path']}")
            elif f["action"] == "leave":
                print(f"      · left alone (outside the folder): {f['path']}")
    if len(plan["groups"]) > 15:
        print(f"\n  … and {len(plan['groups']) - 15:,} more sets (open the Tidy tab to review them all)")
    recycled = {f["path"] for g in plan["groups"] for f in g["files"] if f["action"] == "recycle"}
    moves = [m for m in plan["moves"] if m["src"] not in recycled]
    if moves:
        print("\n  Sorting:")
        by_cat: dict[str, int] = {}
        for m in moves:
            by_cat[m["category"]] = by_cat.get(m["category"], 0) + 1
        for cat, n in by_cat.items():
            print(f"      {cat:<12} {n:,} file(s)")
    if plan["skipped_total"]:
        print(f"\n  Left alone: {plan['skipped_total']:,} file(s) (hidden, in use, still downloading, …)")


def run_tidy_cli(ns: argparse.Namespace, storage: SweepStorage) -> int:
    from web.server import _probe_existing_instance

    if _probe_existing_instance(storage.data_dir / "server.lock") is not None:
        print("CacheFlow's dashboard is running. Use its Tidy tab, or stop it first (sweep ui → Stop).")
        return 1

    svc = TidyService(storage.db_path, storage.data_dir)

    if ns.runs:
        runs = svc.store.runs()
        if not runs:
            print("No Tidy runs yet.")
        for r in runs:
            s = r["summary"]
            undo = "  [undo: sweep tidy --undo %d]" % r["id"] if r.get("can_undo") else ""
            print(
                f"#{r['id']:<4} {r['started_at']}  {r['status']:<12} {r['target']}\n"
                f"       recycled {s.get('recycled', 0)} ({format_bytes(s.get('recycled_bytes', 0))}), "
                f"moved {s.get('moved', 0)}{undo}"
            )
        for r in svc.store.interrupted_runs():
            print(f"\nRun #{r['id']} was interrupted. Open the Tidy tab to finish it or roll it back.")
        return 0

    try:
        if ns.undo:
            svc.start_undo(ns.undo)
            st = _wait(svc, "Undoing")
            if st["status"] != "done":
                print(st.get("error") or "Undo didn't finish.")
                return 1
            c = st["result"]["counts"]
            print(f"Undo finished: {c['restored']} put back, {c['recreated']} re-created from kept copies, {c['problems']} problem(s).")
            return 0 if c["problems"] == 0 else 1

        folder = ns.folder or next(p["path"] for p in preset_folders() if p["id"] == "downloads")
        svc.start_scan(folder, search_elsewhere=not ns.here_only)
        st = _wait(svc, "Scanning")
        if st["status"] == "cancelled":
            print("Scan cancelled.")
            return 1
        if st["status"] != "done" or svc.plan is None:
            print(st.get("error") or "Scan failed.")
            return 1
        plan = svc.plan.to_dict()
        _print_plan(plan)
        if not ns.apply:
            print("\nNothing changed. Run again with --apply to do this.")
            return 0
        if not plan["stats"]["recycle_count"] and not plan["stats"]["move_count"]:
            print("\nNothing to do.")
            return 0
        if not ns.yes:
            reply = input("\nRecycle the duplicates and sort the files? You can undo this later. [y/N]: ")
            if reply.strip().lower() not in ("y", "yes"):
                print("Cancelled. Nothing changed.")
                return 0
        svc.start_apply(plan["id"], None)
        st = _wait(svc, "Applying")
        run = (st.get("result") or {}).get("run") or {}
        s = run.get("summary", {})
        print(
            f"Done: {s.get('recycled', 0)} duplicate(s) to the Recycle Bin ({format_bytes(s.get('recycled_bytes', 0))}), "
            f"{s.get('moved', 0)} file(s) sorted, {s.get('skipped', 0)} skipped, {s.get('failed', 0)} failed."
        )
        if run.get("id"):
            print(f"Undo any time with: sweep tidy --undo {run['id']}")
        return 0
    except (Busy, DecisionError) as exc:
        print(str(exc))
        return 1
