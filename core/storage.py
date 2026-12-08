"""Local SQLite WAL storage and JSONL audit log for CacheFlow."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from core.cleaner import CleanReport
from core.fs_utils import resolve_data_dir


class SweepStorage:
    """Thread-safe local persistence layer owned strictly by the non-elevated process."""

    def __init__(self, data_dir: Path | None = None) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else resolve_data_dir()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.data_dir / "sweep.db"
        self.jsonl_path = self.data_dir / "history.jsonl"
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS cleanup_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    executed_at TEXT NOT NULL,
                    elevated INTEGER NOT NULL,
                    cutoff_hours INTEGER NOT NULL,
                    freed_bytes INTEGER NOT NULL,
                    files_deleted INTEGER NOT NULL,
                    dirs_removed INTEGER NOT NULL,
                    skipped_recent INTEGER NOT NULL,
                    skipped_locked INTEGER NOT NULL,
                    skipped_locked_bytes INTEGER NOT NULL,
                    details_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS machine_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    swept_at TEXT NOT NULL,
                    is_baseline INTEGER NOT NULL,
                    duration_sec REAL NOT NULL,
                    roots_json TEXT NOT NULL,
                    counts_json TEXT NOT NULL,
                    sizes_json TEXT NOT NULL,
                    cloud_placeholders_count INTEGER NOT NULL,
                    cloud_placeholders_bytes INTEGER NOT NULL,
                    total_files INTEGER NOT NULL,
                    total_bytes INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS snapshot_paths (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    snapshot_id INTEGER NOT NULL,
                    category TEXT NOT NULL,
                    path TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL,
                    modified_ts REAL NOT NULL,
                    FOREIGN KEY (snapshot_id) REFERENCES machine_snapshots(id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_snapshot_paths_lookup
                    ON snapshot_paths (snapshot_id, category, size_bytes DESC);
                """
            )

    def record_cleanup_run(self, report: CleanReport) -> int:
        """Persist an executed cleanup run into SQLite and append to history.jsonl."""
        payload = report.to_dict()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO cleanup_runs (
                    executed_at, elevated, cutoff_hours, freed_bytes,
                    files_deleted, dirs_removed, skipped_recent,
                    skipped_locked, skipped_locked_bytes, details_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report.executed_at,
                    int(report.elevated),
                    report.cutoff_hours,
                    report.total_freed_bytes,
                    report.total_files_deleted,
                    report.total_dirs_removed,
                    report.total_skipped_recent,
                    report.total_skipped_locked,
                    report.total_skipped_locked_bytes,
                    json.dumps(payload),
                ),
            )
            run_id = int(cur.lastrowid or 0)

        try:
            with self.jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"id": run_id, **payload}) + "\n")
        except OSError:
            pass
        return run_id

    def get_cleanup_history(self, limit: int = 50) -> dict[str, Any]:
        """Return recent cleanup runs plus lifetime freed totals."""
        with self._connect() as conn:
            agg = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_runs,
                    COALESCE(SUM(freed_bytes), 0) AS lifetime_freed_bytes,
                    COALESCE(SUM(files_deleted), 0) AS lifetime_files_deleted
                FROM cleanup_runs
                """
            ).fetchone()
            rows = conn.execute(
                """
                SELECT id, executed_at, elevated, cutoff_hours, freed_bytes,
                       files_deleted, dirs_removed, skipped_recent,
                       skipped_locked, skipped_locked_bytes, details_json
                FROM cleanup_runs
                ORDER BY id DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()

        runs = []
        for row in rows:
            try:
                details = json.loads(row["details_json"])
            except json.JSONDecodeError:
                details = {}
            runs.append(
                {
                    "id": row["id"],
                    "executed_at": row["executed_at"],
                    "elevated": bool(row["elevated"]),
                    "cutoff_hours": row["cutoff_hours"],
                    "freed_bytes": row["freed_bytes"],
                    "files_deleted": row["files_deleted"],
                    "dirs_removed": row["dirs_removed"],
                    "skipped_recent": row["skipped_recent"],
                    "skipped_locked": row["skipped_locked"],
                    "skipped_locked_bytes": row["skipped_locked_bytes"],
                    "results": details.get("results", []),
                    "errors": details.get("errors", []),
                }
            )
        return {
            "total_runs": int(agg["total_runs"]),
            "lifetime_freed_bytes": int(agg["lifetime_freed_bytes"]),
            "lifetime_files_deleted": int(agg["lifetime_files_deleted"]),
            "runs": runs,
            "jsonl_path": str(self.jsonl_path),
        }

    def has_baseline_snapshot(self) -> bool:
        """Return True if at least one machine inventory snapshot exists."""
        with self._connect() as conn:
            row = conn.execute("SELECT 1 FROM machine_snapshots LIMIT 1").fetchone()
            return row is not None

    def save_machine_snapshot(
        self,
        *,
        swept_at: str,
        duration_sec: float,
        roots: list[str],
        counts: dict[str, int],
        sizes: dict[str, int],
        cloud_placeholders_count: int,
        cloud_placeholders_bytes: int,
        total_files: int,
        total_bytes: int,
        indexed_paths: list[dict[str, Any]],
    ) -> int:
        """Persist a machine sweep snapshot; marks the first snapshot as baseline."""
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT id FROM machine_snapshots WHERE is_baseline = 1 LIMIT 1"
            ).fetchone()
            is_baseline = 0 if existing is not None else 1
            cur = conn.execute(
                """
                INSERT INTO machine_snapshots (
                    swept_at, is_baseline, duration_sec, roots_json,
                    counts_json, sizes_json, cloud_placeholders_count,
                    cloud_placeholders_bytes, total_files, total_bytes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    swept_at,
                    is_baseline,
                    duration_sec,
                    json.dumps(roots),
                    json.dumps(counts),
                    json.dumps(sizes),
                    cloud_placeholders_count,
                    cloud_placeholders_bytes,
                    total_files,
                    total_bytes,
                ),
            )
            snapshot_id = int(cur.lastrowid or 0)
            if indexed_paths:
                conn.executemany(
                    """
                    INSERT INTO snapshot_paths (snapshot_id, category, path, size_bytes, modified_ts)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            snapshot_id,
                            str(item["category"]),
                            str(item["path"]),
                            int(item["size_bytes"]),
                            float(item["modified_ts"]),
                        )
                        for item in indexed_paths
                    ],
                )
        return snapshot_id

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "id": row["id"],
            "swept_at": row["swept_at"],
            "is_baseline": bool(row["is_baseline"]),
            "duration_sec": row["duration_sec"],
            "roots": json.loads(row["roots_json"]),
            "counts": json.loads(row["counts_json"]),
            "sizes": json.loads(row["sizes_json"]),
            "cloud_placeholders_count": row["cloud_placeholders_count"],
            "cloud_placeholders_bytes": row["cloud_placeholders_bytes"],
            "total_files": row["total_files"],
            "total_bytes": row["total_bytes"],
        }

    def get_inventory_summary(self) -> dict[str, Any]:
        """Return baseline snapshot, latest snapshot, category deltas, and indexed paths."""
        with self._connect() as conn:
            baseline_row = conn.execute(
                "SELECT * FROM machine_snapshots WHERE is_baseline = 1 ORDER BY id ASC LIMIT 1"
            ).fetchone()
            latest_row = conn.execute(
                "SELECT * FROM machine_snapshots ORDER BY id DESC LIMIT 1"
            ).fetchone()

        baseline = self._row_to_snapshot(baseline_row)
        latest = self._row_to_snapshot(latest_row)
        deltas: dict[str, dict[str, int]] = {}
        if baseline and latest:
            all_keys = set(baseline["counts"].keys()) | set(latest["counts"].keys())
            for key in sorted(all_keys):
                deltas[key] = {
                    "count_delta": int(latest["counts"].get(key, 0))
                    - int(baseline["counts"].get(key, 0)),
                    "bytes_delta": int(latest["sizes"].get(key, 0))
                    - int(baseline["sizes"].get(key, 0)),
                }

        env_files: list[dict[str, Any]] = []
        large_files: list[dict[str, Any]] = []
        if latest:
            env_files = self.query_snapshot_paths(latest["id"], category="env_file", limit=250)
            large_files = self.query_snapshot_paths(latest["id"], category="large_file", limit=250)

        return {
            "has_baseline": baseline is not None,
            "baseline": baseline,
            "latest": latest,
            "deltas": deltas,
            "env_files": env_files,
            "large_files": large_files,
        }

    def query_snapshot_paths(
        self,
        snapshot_id: int,
        category: str | None = None,
        search: str = "",
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        """Query indexed local paths for a snapshot (metadata only)."""
        sql = "SELECT category, path, size_bytes, modified_ts FROM snapshot_paths WHERE snapshot_id = ?"
        params: list[Any] = [int(snapshot_id)]
        if category:
            sql += " AND category = ?"
            params.append(category)
        if search.strip():
            sql += " AND LOWER(path) LIKE ?"
            params.append(f"%{search.strip().lower()}%")
        sql += " ORDER BY size_bytes DESC, path ASC LIMIT ?"
        params.append(max(1, int(limit)))

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "category": row["category"],
                "path": row["path"],
                "size_bytes": row["size_bytes"],
                "modified_ts": row["modified_ts"],
            }
            for row in rows
        ]
