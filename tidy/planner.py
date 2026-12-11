"""Builds a Tidy plan (dry run). Nothing on disk changes here."""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tidy.categorize import CATEGORY_ORDER, category_for, existing_names, free_name
from tidy.hashing import Candidate, HashProgress, find_duplicate_sets, fingerprint
from tidy.journal import TidyStore
from tidy.model import DupFile, DupGroup, MoveItem, Plan, Skipped
from tidy.walker import LightFile, WalkStats, walk_reference, walk_target

COPY_SUFFIX = re.compile(r"(\s\(\d+\)|\s*-\s*copy(\s\(\d+\))?|[_ ]copy\d*)$|^copy of ", re.IGNORECASE)

PHASES = ("listing", "searching", "matching", "sampling", "hashing", "planning")

@dataclass
class ScanState:
    """Live progress, read by the API while the scan runs."""

    phase: str = "listing"
    target_files: int = 0
    walk: WalkStats = field(default_factory=WalkStats)
    hashing: HashProgress = field(default_factory=HashProgress)
    started: float = field(default_factory=time.monotonic)

    def snapshot(self) -> dict[str, Any]:
        h = self.hashing
        return {
            "phase": self.phase,
            "phases": list(PHASES),
            "target_files": self.target_files,
            "files_seen": self.walk.files_seen,
            "dirs_seen": self.walk.dirs_seen,
            "current": self.walk.current,
            "files_total": h.files_total,
            "files_done": h.files_done,
            "bytes_total": h.bytes_total,
            "bytes_done": h.bytes_done,
            "cache_hits": h.cache_hits,
            "elapsed": round(time.monotonic() - self.started, 1),
        }

def looks_like_copy(name: str) -> bool:
    stem = os.path.splitext(name)[0]
    return bool(COPY_SUFFIX.search(stem))

def _keeper_key(f: LightFile) -> tuple[Any, ...]:
    return (
        0 if not f.in_target else 1,                      # a copy kept elsewhere is already "organised"
        0 if (not f.in_target or f.depth > 0) else 1,     # inside the target: a subfolder beats loose
        1 if looks_like_copy(f.name) else 0,              # "report.pdf" beats "report (1).pdf"
        f.path.count(os.sep) + f.path.count("/"),         # shallower path
        f.mtime_ns,                                       # oldest
        f.path.lower(),
    )

def _reason(keeper: LightFile, runner_up: LightFile, target_name: str) -> str:
    a, b = _keeper_key(keeper), _keeper_key(runner_up)
    if a[0] != b[0]:
        return f"It's outside {target_name}, where you've already put it away."
    if a[1] != b[1]:
        return f"It's already in a subfolder; the other copy is loose in {target_name}."
    if a[2] != b[2]:
        return "It has the original name; the others look like browser copies, e.g. “(1)”."
    if a[3] != b[3]:
        return "It's in the least deeply nested folder."
    if a[4] != b[4]:
        return "It's the oldest copy."
    return "All copies look alike, so the first by name is kept."

def _groups_from_sets(sets: list[list[Candidate]], target_name: str) -> list[DupGroup]:
    groups: list[DupGroup] = []
    for cands in sets:
        cands = sorted(cands, key=lambda c: _keeper_key(c.file))
        keeper = cands[0]
        # Explain the choice against a copy in the scanned folder: that's the one the user
        # is wondering about.
        rival = next((c for c in cands[1:] if c.file.in_target), cands[1])
        reason = _reason(keeper.file, rival.file, target_name)
        files: list[DupFile] = []
        for i, c in enumerate(cands):
            if i == 0:
                action = "keep"
            elif c.file.in_target:
                action = "recycle"
            else:
                action = "leave"
            files.append(
                DupFile(
                    path=c.file.path,
                    size=c.file.size,
                    mtime=c.file.mtime_ns / 1e9,
                    fp=c.fp,
                    in_target=c.file.in_target,
                    action=action,  # type: ignore[arg-type]
                )
            )
        groups.append(
            DupGroup(id=uuid.uuid4().hex[:10], size=keeper.file.size, sha256=keeper.sha256 or "", files=files, keeper_reason=reason)
        )
    groups.sort(key=lambda g: g.recyclable_bytes, reverse=True)
    return groups

def _plan_moves(target: Path, loose: Iterable[LightFile], skipped: list[Skipped]) -> list[MoveItem]:
    moves: list[MoveItem] = []
    taken: dict[str, set[str]] = {}
    existing: dict[str, set[str]] = {}
    blocked: set[str] = set()
    for cat in CATEGORY_ORDER:
        p = target / cat
        if p.exists() and not p.is_dir():
            blocked.add(cat)
    for f in sorted(loose, key=lambda x: x.name.lower()):
        cat = category_for(f.name)
        if cat is None:
            continue
        if cat in blocked:
            skipped.append(Skipped(f.path, f"a file named “{cat}” is in the way of its category folder"))
            continue
        dest_dir = target / cat
        if cat not in existing:
            existing[cat] = existing_names(dest_dir)
            taken[cat] = set()
        name, renamed = free_name(f.name, existing[cat], taken[cat])
        try:
            fp = fingerprint(f.path)
        except OSError:
            skipped.append(Skipped(f.path, "disappeared during the scan"))
            continue
        moves.append(
            MoveItem(
                id=uuid.uuid4().hex[:10],
                src=f.path,
                name=f.name,
                category=cat,
                dest_dir=str(dest_dir),
                dest_name=name,
                size=f.size,
                fp=fp,
                renamed=renamed,
            )
        )
    return moves

def build_plan(
    target: Path,
    store: TidyStore,
    reference_roots: list[Path] | None,
    state: ScanState | None = None,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
    mode: str = "both",
) -> Plan:
    """Scan `target` (and optionally `reference_roots`) and return a reviewable plan.

    Raises tidy.walker.Cancelled if `cancel` is set.
    """
    state = state or ScanState()
    t0 = time.monotonic()
    target_name = target.name or str(target)

    state.phase = "listing"
    target_files = walk_target(target, state.walk, cancel, on_progress)
    state.target_files = len(target_files)
    if on_progress:
        on_progress()

    find_dups = mode in ("both", "duplicates")
    sort_loose = mode in ("both", "sort")
    if not find_dups:
        reference_roots = None  # sorting alone never looks outside the folder

    ref_files: list[LightFile] = []
    if reference_roots:
        state.phase = "searching"
        if on_progress:
            on_progress()
        ref_files = walk_reference(
            reference_roots, target, {f.size for f in target_files}, state.walk, cancel, on_progress
        )

    def phase_tick() -> None:
        state.phase = state.hashing.phase
        if on_progress:
            on_progress()

    # Sorting alone skips hashing entirely, so it's quick even on a big folder.
    sets = find_duplicate_sets(target_files + ref_files, store, state.hashing, cancel, phase_tick) if find_dups else []

    state.phase = "planning"
    if on_progress:
        on_progress()
    groups = _groups_from_sets(sets, target_name)

    skipped = [Skipped(p, r) for p, r in state.walk.skipped]
    skipped += [Skipped(p, r) for p, r in state.hashing.unreadable]

    # Every loose file gets a planned move, even one the default plan recycles: if the user
    # keeps that copy instead, it still gets sorted. Apply skips moves of recycled files.
    recycled = {os.path.normcase(f.path) for g in groups for f in g.files if f.action == "recycle"}
    loose = [f for f in target_files if f.depth == 0]
    moves = _plan_moves(target, loose, skipped) if sort_loose else []

    stats = {
        "target_files": len(target_files),
        "other_files_seen": max(0, state.walk.files_seen - len(target_files)) if reference_roots else 0,
        "duplicate_groups": len(groups),
        "recycle_count": sum(1 for g in groups for f in g.files if f.action == "recycle"),
        "recycle_bytes": sum(g.recyclable_bytes for g in groups),
        "move_count": sum(1 for m in moves if os.path.normcase(m.src) not in recycled),
        "unreadable": len(state.hashing.unreadable),
        "cache_hits": state.hashing.cache_hits,
        "duration_sec": round(time.monotonic() - t0, 2),
    }
    return Plan(
        id=uuid.uuid4().hex[:12],
        target=str(target),
        searched_elsewhere=bool(reference_roots),
        created_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        groups=groups,
        moves=moves,
        skipped=skipped,
        stats=stats,
        mode=mode,
    )
