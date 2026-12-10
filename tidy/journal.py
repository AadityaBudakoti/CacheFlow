"""Tidy's SQLite tables: hash cache, runs and per-file operations (the undo journal).

Lives in CacheFlow's own database file. Every operation is written as ``pending`` before
anything on disk changes and committed as ``done``/``failed`` right after, with
``synchronous=FULL``, so a crash at any point leaves an exact record of what happened.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from tidy.model import Fingerprint

MAX_UNDO_RUNS = 10

SCHEMA = """
-- volume and file_id are TEXT: NTFS file ids are unsigned 64-bit (ReFS: 128-bit) and
-- don't fit SQLite's signed INTEGER.
CREATE TABLE IF NOT EXISTS tidy_hash_cache (
    volume TEXT NOT NULL,
    file_id TEXT NOT NULL,
    size INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    sample TEXT,
    sha256 TEXT,
    PRIMARY KEY (volume, file_id)
);

CREATE TABLE IF NOT EXISTS tidy_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id TEXT NOT NULL,
    target TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    undone_at TEXT,
    summary_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS tidy_ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    kind TEXT NOT NULL,
    src TEXT NOT NULL,
    dst TEXT,
    keeper TEXT,
    sha256 TEXT,
    size INTEGER NOT NULL DEFAULT 0,
    fp_json TEXT,
    keeper_fp_json TEXT,
    state TEXT NOT NULL,
    error TEXT,
    done_at TEXT,
    undo_state TEXT,
    undo_note TEXT,
    restored_to TEXT,
    FOREIGN KEY (run_id) REFERENCES tidy_runs(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_tidy_ops_run ON tidy_ops (run_id, seq);
"""

# Run status values.
RUNNING = "running"
DONE = "done"
PARTIAL = "partial"          # finished, some items failed or were skipped
CANCELLED = "cancelled"
INTERRUPTED = "interrupted"  # app died mid-run; user chooses Finish or Roll back
UNDONE = "undone"
UNDO_PARTIAL = "undo_partial"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class OpRow:
    id: int
    run_id: int
    seq: int
    kind: str  # "recycle" | "mkdir" | "move"
    src: str
    dst: str | None
    keeper: str | None
    sha256: str | None
    size: int
    fp: Fingerprint | None
    keeper_fp: Fingerprint | None
    state: str
    error: str | None
    done_at: str | None
    undo_state: str | None
    undo_note: str | None
    restored_to: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "seq": self.seq,
            "kind": self.kind,
            "src": self.src,
            "dst": self.dst,
            "keeper": self.keeper,
            "size": self.size,
            "state": self.state,
            "error": self.error,
            "undo_state": self.undo_state,
            "undo_note": self.undo_note,
            "restored_to": self.restored_to,
        }


def _fp(raw: str | None) -> Fingerprint | None:
    return Fingerprint.from_dict(json.loads(raw)) if raw else None


class TidyStore:
    """All Tidy persistence. Safe to share across threads (one connection per call)."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        with self._tx() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        with self._lock, closing(sqlite3.connect(str(self.db_path), timeout=10.0)) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=FULL;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA foreign_keys=ON;")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    # ---- hash cache --------------------------------------------------------
    def cached_hashes(self, fps: Iterable[Fingerprint]) -> dict[Fingerprint, tuple[str | None, str | None]]:
        """(sample, sha256) for fingerprints whose cached size and mtime still match."""
        fps = list(fps)
        out: dict[Fingerprint, tuple[str | None, str | None]] = {}
        if not fps:
            return out
        with self._tx() as conn:
            for fp in fps:
                if fp.file_id == 0:
                    continue  # no stable id on this filesystem: never trust a cache entry
                row = conn.execute(
                    "SELECT size, mtime_ns, sample, sha256 FROM tidy_hash_cache WHERE volume=? AND file_id=?",
                    (str(fp.volume), str(fp.file_id)),
                ).fetchone()
                if row and row["size"] == fp.size and row["mtime_ns"] == fp.mtime_ns:
                    out[fp] = (row["sample"], row["sha256"])
        return out

    def store_hashes(self, items: Iterable[tuple[Fingerprint, str | None, str | None]]) -> None:
        rows = [
            (str(fp.volume), str(fp.file_id), fp.size, fp.mtime_ns, sample, sha)
            for fp, sample, sha in items
            if fp.file_id != 0
        ]
        if not rows:
            return
        with self._tx() as conn:
            conn.executemany(
                """
                INSERT INTO tidy_hash_cache (volume, file_id, size, mtime_ns, sample, sha256)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(volume, file_id) DO UPDATE SET
                    size=excluded.size, mtime_ns=excluded.mtime_ns,
                    sample=COALESCE(excluded.sample, tidy_hash_cache.sample),
                    sha256=excluded.sha256
                """,
                rows,
            )

    # ---- runs and ops -----------------------------------------------------
    def begin_run(self, plan_id: str, target: str, ops: list[dict[str, Any]]) -> int:
        """Write the whole intended plan as pending ops, before any file changes."""
        with self._tx() as conn:
            cur = conn.execute(
                "INSERT INTO tidy_runs (plan_id, target, started_at, status) VALUES (?, ?, ?, ?)",
                (plan_id, target, now_iso(), RUNNING),
            )
            run_id = int(cur.lastrowid or 0)
            conn.executemany(
                """
                INSERT INTO tidy_ops (run_id, seq, kind, src, dst, keeper, sha256, size,
                                      fp_json, keeper_fp_json, state)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending')
                """,
                [
                    (
                        run_id,
                        i,
                        op["kind"],
                        op["src"],
                        op.get("dst"),
                        op.get("keeper"),
                        op.get("sha256"),
                        int(op.get("size", 0)),
                        json.dumps(op["fp"].to_dict()) if op.get("fp") else None,
                        json.dumps(op["keeper_fp"].to_dict()) if op.get("keeper_fp") else None,
                    )
                    for i, op in enumerate(ops)
                ],
            )
        return run_id

    def mark_op(self, op_id: int, state: str, error: str | None = None, dst: str | None = None) -> None:
        with self._tx() as conn:
            if dst is not None:
                conn.execute(
                    "UPDATE tidy_ops SET state=?, error=?, dst=?, done_at=? WHERE id=?",
                    (state, error, dst, now_iso(), op_id),
                )
            else:
                conn.execute(
                    "UPDATE tidy_ops SET state=?, error=?, done_at=? WHERE id=?",
                    (state, error, now_iso(), op_id),
                )

    def mark_undo(self, op_id: int, undo_state: str, note: str | None = None, restored_to: str | None = None) -> None:
        with self._tx() as conn:
            conn.execute(
                "UPDATE tidy_ops SET undo_state=?, undo_note=?, restored_to=? WHERE id=?",
                (undo_state, note, restored_to, op_id),
            )

    def finish_run(self, run_id: int, status: str, summary: dict[str, Any]) -> None:
        with self._tx() as conn:
            conn.execute(
                "UPDATE tidy_runs SET status=?, finished_at=?, summary_json=? WHERE id=?",
                (status, now_iso(), json.dumps(summary), run_id),
            )

    def set_run_status(self, run_id: int, status: str, undone: bool = False) -> None:
        with self._tx() as conn:
            if undone:
                conn.execute("UPDATE tidy_runs SET status=?, undone_at=? WHERE id=?", (status, now_iso(), run_id))
            else:
                conn.execute("UPDATE tidy_runs SET status=? WHERE id=?", (status, run_id))

    def ops(self, run_id: int) -> list[OpRow]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM tidy_ops WHERE run_id=? ORDER BY seq", (run_id,)).fetchall()
        return [
            OpRow(
                id=r["id"],
                run_id=r["run_id"],
                seq=r["seq"],
                kind=r["kind"],
                src=r["src"],
                dst=r["dst"],
                keeper=r["keeper"],
                sha256=r["sha256"],
                size=r["size"],
                fp=_fp(r["fp_json"]),
                keeper_fp=_fp(r["keeper_fp_json"]),
                state=r["state"],
                error=r["error"],
                done_at=r["done_at"],
                undo_state=r["undo_state"],
                undo_note=r["undo_note"],
                restored_to=r["restored_to"],
            )
            for r in rows
        ]

    def run(self, run_id: int) -> dict[str, Any] | None:
        with self._tx() as conn:
            r = conn.execute("SELECT * FROM tidy_runs WHERE id=?", (run_id,)).fetchone()
        return _run_dict(r) if r else None

    def runs(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM tidy_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        undoable = set(self.undoable_run_ids())
        out = []
        for r in rows:
            d = _run_dict(r)
            d["can_undo"] = d["id"] in undoable
            out.append(d)
        return out

    def undoable_run_ids(self) -> list[int]:
        """The last MAX_UNDO_RUNS runs that changed something and haven't been undone."""
        with self._tx() as conn:
            rows = conn.execute(
                """
                SELECT id FROM tidy_runs
                WHERE status IN (?, ?, ?) AND undone_at IS NULL
                ORDER BY id DESC LIMIT ?
                """,
                (DONE, PARTIAL, CANCELLED, MAX_UNDO_RUNS),
            ).fetchall()
        return [int(r["id"]) for r in rows]

    def interrupted_runs(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM tidy_runs WHERE status IN (?, ?) ORDER BY id DESC", (RUNNING, INTERRUPTED)
            ).fetchall()
        return [_run_dict(r) for r in rows]

    def mark_stale_running_interrupted(self) -> int:
        """Called once at startup: a run still 'running' means the app died mid-run."""
        with self._tx() as conn:
            cur = conn.execute("UPDATE tidy_runs SET status=? WHERE status=?", (INTERRUPTED, RUNNING))
            return cur.rowcount

    def undoable_recycled_count(self) -> int:
        """How many recycled files and build folders would lose their undo if the bin were emptied."""
        ids = self.undoable_run_ids()
        if not ids:
            return 0
        marks = ",".join("?" * len(ids))
        with self._tx() as conn:
            row = conn.execute(
                f"SELECT COUNT(*) AS n FROM tidy_ops WHERE kind IN ('recycle', 'recycle_dir') AND state='done' "
                f"AND undo_state IS NULL AND run_id IN ({marks})",
                ids,
            ).fetchone()
        return int(row["n"] if row else 0)


def _run_dict(r: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": r["id"],
        "plan_id": r["plan_id"],
        "target": r["target"],
        "started_at": r["started_at"],
        "finished_at": r["finished_at"],
        "status": r["status"],
        "undone_at": r["undone_at"],
        "summary": json.loads(r["summary_json"] or "{}"),
    }
