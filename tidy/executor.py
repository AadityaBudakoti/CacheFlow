"""Applies a reviewed plan, undoes runs, and resolves runs interrupted by a crash.

Order inside a run: recycle duplicates -> create category folders -> move loose files.
Undo walks the same ops in reverse. Every op is re-checked against the scan before it runs
and its outcome is committed to the journal immediately.
"""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from core.fs_utils import to_long_path
from tidy.categorize import numbered
from tidy.fsops import copy_verified, move_no_replace, remove_empty_dir, restored_name, sweep_own_temps
from tidy.hashing import fingerprint, full_hash
from tidy.journal import (
    CANCELLED,
    DONE,
    INTERRUPTED,
    PARTIAL,
    UNDO_PARTIAL,
    UNDONE,
    OpRow,
    TidyStore,
)
from tidy.model import Fingerprint, Plan
from tidy.recyclebin import RecycleBin
from core.build_folders import DEFAULT_IDLE_DAYS, audit_roots, check_build_folder

NOT_IN_BIN_NOTE = "Not found in the Recycle Bin afterwards; undo will re-create it from the kept copy."


class DecisionError(ValueError):
    """The user's choices don't fit the plan (e.g. a group with no kept copy)."""


@dataclass
class ApplyProgress:
    total: int = 0
    done: int = 0
    current: str = ""
    kind: str = ""
    recycled: int = 0
    recycled_bytes: int = 0
    moved: int = 0
    failed: int = 0
    skipped: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)  # last few, for the animation

    def snapshot(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "done": self.done,
            "current": self.current,
            "kind": self.kind,
            "recycled": self.recycled,
            "recycled_bytes": self.recycled_bytes,
            "moved": self.moved,
            "failed": self.failed,
            "skipped": self.skipped,
            "events": self.events[-12:],
        }


def _key(p: str) -> str:
    return os.path.normcase(os.path.abspath(p))


# ---- plan + decisions -> ops ---------------------------------------------------
def build_ops(plan: Plan, decisions: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Turn the plan plus the user's edits into an ordered op list.

    decisions = {
        "groups": {group_id: {path: "keep" | "recycle" | "leave"}},   # only groups the user changed
        "skip_moves": [move_id, ...],
        "skip_groups": [group_id, ...],                                  # leave a whole group alone
    }
    """
    decisions = decisions or {}
    edits: dict[str, dict[str, str]] = decisions.get("groups") or {}
    skip_moves = set(decisions.get("skip_moves") or [])
    skip_groups = set(decisions.get("skip_groups") or [])
    known_groups = {g.id for g in plan.groups}
    known_moves = {m.id for m in plan.moves}
    if not set(edits) <= known_groups or not skip_groups <= known_groups or not skip_moves <= known_moves:
        raise DecisionError("The plan changed. Scan again before applying.")

    recycle_ops: list[dict[str, Any]] = []
    recycled_keys: set[str] = set()
    for g in plan.groups:
        if g.id in skip_groups:
            continue
        actions = {f.path: f.action for f in g.files}
        for path, action in (edits.get(g.id) or {}).items():
            if path not in actions or action not in ("keep", "recycle", "leave"):
                raise DecisionError("A duplicate choice doesn't match the scan. Scan again.")
            actions[path] = action
        keepers = [p for p, a in actions.items() if a == "keep"]
        if len(keepers) != 1:
            raise DecisionError("Each set of duplicates needs exactly one copy to keep.")
        keeper = next(f for f in g.files if f.path == keepers[0])
        for f in g.files:
            if actions[f.path] != "recycle":
                continue
            recycle_ops.append(
                {
                    "kind": "recycle",
                    "src": f.path,
                    "keeper": keeper.path,
                    "sha256": g.sha256,
                    "size": f.size,
                    "fp": f.fp,
                    "keeper_fp": keeper.fp,
                }
            )
            recycled_keys.add(_key(f.path))

    move_ops: list[dict[str, Any]] = []
    folders: list[str] = []
    for m in plan.moves:
        if m.id in skip_moves or _key(m.src) in recycled_keys:
            continue
        if m.dest_dir not in folders:
            folders.append(m.dest_dir)
        move_ops.append(
            {"kind": "move", "src": m.src, "dst": str(Path(m.dest_dir) / m.dest_name), "size": m.size, "fp": m.fp}
        )
    mkdir_ops = [{"kind": "mkdir", "src": d, "size": 0} for d in folders]
    return recycle_ops + mkdir_ops + move_ops


# ---- single ops -------------------------------------------------------------
def _matches(path: str, fp: Fingerprint | None) -> bool:
    if fp is None:
        return False
    try:
        now = fingerprint(path)
    except OSError:
        return False
    # file_id 0 means the filesystem doesn't expose one; compare the rest.
    if fp.file_id == 0 or now.file_id == 0:
        return (now.size, now.mtime_ns) == (fp.size, fp.mtime_ns)
    return now == fp


def _do_recycle(op: OpRow, rb: RecycleBin) -> tuple[str, str | None]:
    reason = rb.preflight(op.src, op.size)
    if reason:
        return "skipped", reason
    if not _matches(op.src, op.fp):
        return "skipped", "changed or moved since the scan"
    if not op.keeper or not _matches(op.keeper, op.keeper_fp):
        return "skipped", "the copy being kept changed or is missing, so this one was left alone"
    started = time.time() - 2
    try:
        rb.recycle(op.src)
    except OSError as exc:
        return "failed", str(exc.strerror or exc)
    if os.path.lexists(to_long_path(op.src)):
        return "failed", "Windows reported success but the file is still there"
    if rb.find(op.src, op.size, started) is None:
        return "done", NOT_IN_BIN_NOTE
    return "done", None


def _do_recycle_dir(op: OpRow, rb: RecycleBin, opts: dict[str, Any]) -> tuple[str, str | None]:
    """Recycle one project build folder after re-checking everything about it."""
    if op.fp is not None:
        try:
            st = os.stat(to_long_path(op.src), follow_symlinks=False)
            same = (int(st.st_ino), int(st.st_dev)) == (op.fp.file_id, op.fp.volume) if op.fp.file_id else True
        except OSError:
            same = False
        if not same:
            return "skipped", "it was replaced or moved since you chose it"
    kind, reason, size, _last = check_build_folder(
        op.src,
        opts.get("roots") or audit_roots(),
        int(opts.get("idle_days", DEFAULT_IDLE_DAYS)),
        opts.get("now_ts"),
    )
    if kind is None or reason:
        return "skipped", reason or "it no longer looks like a build folder"
    why = rb.preflight(op.src, size)
    if why:
        return "skipped", why
    started = time.time() - 2
    try:
        rb.recycle(op.src)
    except OSError as exc:
        return "failed", str(exc.strerror or exc)
    if os.path.lexists(to_long_path(op.src)):
        return "failed", "Windows reported success but the folder is still there"
    if rb.find_dir(op.src, started) is None:
        return "done", "Not found in the Recycle Bin afterwards, so this one can't be undone."
    return "done", None


def _do_mkdir(op: OpRow) -> tuple[str, str | None]:
    p = Path(op.src)
    if p.is_dir():
        return "existed", None
    if p.exists():
        return "failed", "a file with this name is in the way"
    try:
        p.mkdir()
    except FileExistsError:
        return "existed", None
    except OSError as exc:
        return "failed", str(exc.strerror or exc)
    return "done", None


def _do_move(op: OpRow) -> tuple[str, str | None, str | None]:
    if not _matches(op.src, op.fp):
        return "skipped", "changed or moved since the scan", None
    dst = Path(op.dst or "")
    if not dst.parent.is_dir():
        return "failed", "its category folder couldn't be created", None
    base = dst.name
    for n in range(0, 200):
        cand = dst if n == 0 else dst.with_name(numbered(base, n))
        try:
            move_no_replace(op.src, cand)
            return "done", None, str(cand)
        except FileExistsError:
            continue  # someone put a file there after the scan: take the next free name
        except OSError as exc:
            if getattr(exc, "winerror", None) in (32, 33) or isinstance(exc, PermissionError):
                return "skipped", "in use by another program", None
            return "failed", str(exc.strerror or exc), None
    return "failed", "no free name in the destination folder", None


def _run_op(
    op: OpRow, rb: RecycleBin, store: TidyStore, prog: ApplyProgress, opts: dict[str, Any] | None = None
) -> None:
    prog.kind, prog.current = op.kind, op.src
    final: str | None = op.dst
    if op.kind == "recycle_dir":
        state, err = _do_recycle_dir(op, rb, opts or {})
        store.mark_op(op.id, state, err)
        if state == "done":
            prog.recycled += 1
            prog.recycled_bytes += op.size
    elif op.kind == "recycle":
        state, err = _do_recycle(op, rb)
        store.mark_op(op.id, state, err)
        if state == "done":
            prog.recycled += 1
            prog.recycled_bytes += op.size
    elif op.kind == "mkdir":
        state, err = _do_mkdir(op)
        store.mark_op(op.id, state, err)
    else:
        state, err, final = _do_move(op)
        store.mark_op(op.id, state, err, dst=final)
        if state == "done":
            prog.moved += 1
    if state == "failed":
        prog.failed += 1
    elif state == "skipped":
        prog.skipped += 1
    prog.events.append({"seq": prog.done, "kind": op.kind, "path": op.src, "dst": final, "state": state, "note": err})
    del prog.events[:-12]
    prog.done += 1


def _summarize(store: TidyStore, run_id: int) -> tuple[dict[str, Any], bool]:
    ops = store.ops(run_id)
    s: dict[str, Any] = {
        "recycled": 0, "recycled_bytes": 0, "moved": 0, "folders_created": 0,
        "build_folders": 0, "build_folders_bytes": 0, "skipped": 0, "failed": 0, "pending": 0,
    }
    for o in ops:
        if o.state == "done":
            if o.kind == "recycle_dir":
                s["build_folders"] += 1
                s["build_folders_bytes"] += o.size
            elif o.kind == "recycle":
                s["recycled"] += 1
                s["recycled_bytes"] += o.size
            elif o.kind == "move":
                s["moved"] += 1
            else:
                s["folders_created"] += 1
        elif o.state in ("skipped", "cancelled"):
            s["skipped"] += 1
        elif o.state == "failed":
            s["failed"] += 1
        elif o.state == "pending":
            s["pending"] += 1
    clean = s["skipped"] == 0 and s["failed"] == 0 and s["pending"] == 0
    return s, clean


def _execute_pending(
    store: TidyStore, rb: RecycleBin, run_id: int, prog: ApplyProgress, cancel: threading.Event | None,
    on_progress: Callable[[], None] | None, opts: dict[str, Any] | None = None,
) -> bool:
    pending = [o for o in store.ops(run_id) if o.state == "pending"]
    prog.total = prog.done + len(pending)
    for op in pending:
        if cancel is not None and cancel.is_set():
            for rest in store.ops(run_id):
                if rest.state == "pending":
                    store.mark_op(rest.id, "cancelled", "cancelled before it ran")
            return True
        _run_op(op, rb, store, prog, opts)
        if on_progress:
            on_progress()
    return False


def apply_plan(
    plan: Plan,
    decisions: dict[str, Any] | None,
    store: TidyStore,
    rb: RecycleBin,
    prog: ApplyProgress | None = None,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
) -> int:
    """Apply the plan. Returns the run id. Raises DecisionError for invalid choices."""
    prog = prog or ApplyProgress()
    ops = build_ops(plan, decisions)
    run_id = store.begin_run(plan.id, plan.target, ops)
    prog.total = len(ops)
    cancelled = _execute_pending(store, rb, run_id, prog, cancel, on_progress)
    summary, clean = _summarize(store, run_id)
    store.finish_run(run_id, CANCELLED if cancelled else (DONE if clean else PARTIAL), summary)
    return run_id


BUILD_FOLDERS_PLAN = "build-folders"


def recycle_build_folders(
    paths: list[str],
    store: TidyStore,
    rb: RecycleBin,
    idle_days: int = DEFAULT_IDLE_DAYS,
    roots: list[Path] | None = None,
    prog: ApplyProgress | None = None,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
    now_ts: float | None = None,
) -> int:
    """Send build folders to the Recycle Bin as one undoable Tidy run. Returns the run id.

    Each folder is checked again just before it moves (see core.build_folders); folders
    that fail a check are skipped with the reason, never deleted another way.
    """
    prog = prog or ApplyProgress()
    seen: set[str] = set()
    ops: list[dict[str, Any]] = []
    for raw in paths:
        k = _key(raw)
        if k in seen:
            continue
        seen.add(k)
        fp: Fingerprint | None = None
        size = 0
        try:
            st = os.stat(to_long_path(raw), follow_symlinks=False)
            fp = Fingerprint(0, 0, int(st.st_ino), int(st.st_dev))
        except OSError:
            pass
        kind, _reason, size, _last = check_build_folder(raw, roots or audit_roots(), 0)
        ops.append({"kind": "recycle_dir", "src": raw, "size": size if kind else 0, "fp": fp})
    if not ops:
        raise DecisionError("Choose at least one build folder.")
    target = os.path.commonpath([os.path.dirname(o["src"]) for o in ops]) if len(ops) > 1 else os.path.dirname(ops[0]["src"])
    run_id = store.begin_run(BUILD_FOLDERS_PLAN, target, ops)
    prog.total = len(ops)
    opts = {"idle_days": idle_days, "roots": roots, "now_ts": now_ts}
    cancelled = _execute_pending(store, rb, run_id, prog, cancel, on_progress, opts)
    summary, clean = _summarize(store, run_id)
    store.finish_run(run_id, CANCELLED if cancelled else (DONE if clean else PARTIAL), summary)
    return run_id


# ---- undo ---------------------------------------------------------------------
def _restore_dest(original: str) -> tuple[Path, bool]:
    p = Path(original)
    if os.path.lexists(to_long_path(p)):
        return restored_name(p), True
    return p, False


def _keeper_now(op: OpRow, ops: list[OpRow]) -> str | None:
    """Where the kept copy is now: its original path, or where this run moved it."""
    if op.keeper and os.path.exists(to_long_path(op.keeper)):
        return op.keeper
    for m in ops:
        if m.kind == "move" and m.state == "done" and m.dst and _key(m.src) == _key(op.keeper or ""):
            if os.path.exists(to_long_path(m.dst)):
                return m.dst
    return None


def _undo_recycle(op: OpRow, ops: list[OpRow], rb: RecycleBin, run_started: float, tag: str) -> tuple[str, str | None, str | None]:
    dest, renamed = _restore_dest(op.src)
    entry = rb.find(op.src, op.size, run_started - 5)
    if entry is not None:
        try:
            rb.restore(entry, dest)
            return "restored", ("Its old spot was taken, so it came back with a new name." if renamed else None), str(dest)
        except OSError as exc:
            bin_error = f"the Recycle Bin wouldn't give it back ({exc.strerror or exc})"
    else:
        bin_error = "not in the Recycle Bin any more"
    keeper = _keeper_now(op, ops)
    if keeper is None or not op.sha256:
        return "lost", f"Couldn't restore: {bin_error}, and the kept copy is gone too.", None
    try:
        if full_hash(keeper) != op.sha256:
            return "lost", f"Couldn't restore: {bin_error}, and the kept copy has been edited since.", None
        copy_verified(keeper, dest, op.sha256, tag)
    except (OSError, ValueError) as exc:
        return "lost", f"Couldn't re-create it from the kept copy: {exc}", None
    note = "Re-created from the kept copy (the Recycle Bin had been emptied)."
    if renamed:
        note += " Its old spot was taken, so it has a new name."
    return "recreated", note, str(dest)


def _undo_recycle_dir(op: OpRow, rb: RecycleBin, run_started: float) -> tuple[str, str | None, str | None]:
    dest, renamed = _restore_dest(op.src)
    entry = rb.find_dir(op.src, run_started - 5)
    if entry is None:
        return "lost", "Couldn't restore: it's not in the Recycle Bin any more (the bin may have been emptied).", None
    try:
        rb.restore(entry, dest)
    except OSError as exc:
        return "failed", f"The Recycle Bin wouldn't give it back ({exc.strerror or exc}).", None
    return "restored", ("Its old spot was taken, so it came back with a new name." if renamed else None), str(dest)


def _undo_move(op: OpRow) -> tuple[str, str | None, str | None]:
    if not op.dst or not os.path.lexists(to_long_path(op.dst)):
        return "missing", "It was moved or deleted after the run, so it couldn't be put back.", None
    dest, renamed = _restore_dest(op.src)
    try:
        move_no_replace(op.dst, dest)
    except OSError as exc:
        return "failed", str(exc.strerror or exc), None
    return "restored", ("Its old spot was taken, so it came back with a new name." if renamed else None), str(dest)


def undo_run(
    run_id: int,
    store: TidyStore,
    rb: RecycleBin,
    prog: ApplyProgress | None = None,
    on_progress: Callable[[], None] | None = None,
) -> dict[str, Any]:
    run = store.run(run_id)
    if run is None:
        raise DecisionError("That run doesn't exist.")
    if run["undone_at"]:
        raise DecisionError("That run was already undone.")
    prog = prog or ApplyProgress()
    ops = store.ops(run_id)
    todo = [o for o in reversed(ops) if o.state in ("done",) and o.undo_state is None]
    prog.total = len(todo)
    started = datetime.fromisoformat(run["started_at"]).timestamp()
    counts = {"restored": 0, "recreated": 0, "problems": 0}
    # Moves first (reverse order), so kept copies are back where the recycle ops recorded them.
    for op in sorted(todo, key=lambda o: {"move": 0, "mkdir": 1, "recycle": 2, "recycle_dir": 3}[o.kind]):
        prog.kind, prog.current = op.kind, op.dst or op.src
        if op.kind == "recycle_dir":
            state, note, where = _undo_recycle_dir(op, rb, started)
        elif op.kind == "move":
            state, note, where = _undo_move(op)
        elif op.kind == "mkdir":
            state, note, where = ("removed", None, None) if remove_empty_dir(op.src) else (
                "kept", "The folder isn't empty any more, so it was left in place.", None)
        else:
            state, note, where = _undo_recycle(op, ops, rb, started, f"u{run_id}")
        store.mark_undo(op.id, state, note, where)
        if state == "restored":
            counts["restored"] += 1
        elif state == "recreated":
            counts["recreated"] += 1
        elif state not in ("removed", "kept"):
            counts["problems"] += 1
        prog.events.append({"seq": prog.done, "kind": op.kind, "path": op.dst or op.src, "dst": where, "state": state, "note": note})
        del prog.events[:-12]
        prog.done += 1
        if on_progress:
            on_progress()
    store.set_run_status(run_id, UNDONE if counts["problems"] == 0 else UNDO_PARTIAL, undone=True)
    sweep_own_temps([Path(run["target"])])
    return counts


# ---- crash recovery -------------------------------------------------------------
def reconcile_interrupted(run_id: int, store: TidyStore) -> None:
    """Work out what actually happened to ops left 'pending' by a crash."""
    for op in store.ops(run_id):
        if op.state != "pending":
            continue
        if op.kind in ("recycle", "recycle_dir") and not os.path.lexists(to_long_path(op.src)):
            store.mark_op(op.id, "done", "Finished just before CacheFlow stopped.")
        elif op.kind == "move" and op.dst and not os.path.lexists(to_long_path(op.src)) and os.path.lexists(to_long_path(op.dst)):
            store.mark_op(op.id, "done")
        elif op.kind == "mkdir" and Path(op.src).is_dir():
            # Can't tell whether Tidy made it; undo only ever removes it if it's empty.
            store.mark_op(op.id, "done")


def recover_run(
    run_id: int,
    action: str,
    store: TidyStore,
    rb: RecycleBin,
    prog: ApplyProgress | None = None,
    on_progress: Callable[[], None] | None = None,
) -> dict[str, Any]:
    run = store.run(run_id)
    if run is None or run["status"] not in (INTERRUPTED,):
        raise DecisionError("That run doesn't need recovering.")
    prog = prog or ApplyProgress()
    reconcile_interrupted(run_id, store)
    sweep_own_temps([Path(run["target"])])
    if action == "finish":
        _execute_pending(store, rb, run_id, prog, None, on_progress)
        summary, clean = _summarize(store, run_id)
        store.finish_run(run_id, DONE if clean else PARTIAL, summary)
        return summary
    if action == "rollback":
        for op in store.ops(run_id):
            if op.state == "pending":
                store.mark_op(op.id, "cancelled", "never ran (rolled back)")
        summary, _ = _summarize(store, run_id)
        store.finish_run(run_id, PARTIAL, summary)
        return undo_run(run_id, store, rb, prog, on_progress)
    raise DecisionError("Choose finish or rollback.")
