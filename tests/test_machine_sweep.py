"""Tests for user-data machine sweep exclusions, .env metadata indexing, and SQLite deltas."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path

from core.cleaner import CleanReport, TargetCleanResult
from core.machine_sweep import run_machine_sweep
from core.storage import SweepStorage


class MachineSweepAndStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_sweep_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.drive = self.base / "DriveC"
        self.data_dir = self.base / "SweepData"
        self.drive.mkdir(parents=True, exist_ok=True)
        self.storage = SweepStorage(data_dir=self.data_dir)

    def tearDown(self) -> None:
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)

    def test_excludes_windows_and_appdata_assets_and_indexes_env_metadata(self) -> None:
        # Noisy OS & AppData icons that must be excluded.
        (self.drive / "Windows" / "System32").mkdir(parents=True)
        (self.drive / "Windows" / "System32" / "icon1.png").write_bytes(b"os" * 100)
        (self.drive / "Program Files" / "SomeApp").mkdir(parents=True)
        (self.drive / "Program Files" / "SomeApp" / "chime.wav").write_bytes(b"wav" * 100)
        (self.drive / "Users" / "Me" / "AppData" / "Local" / "Temp").mkdir(parents=True)
        (self.drive / "Users" / "Me" / "AppData" / "Local" / "Temp" / "cache.png").write_bytes(b"c")

        # Real user-saved files.
        photos = self.drive / "Users" / "Me" / "Pictures"
        photos.mkdir(parents=True)
        (photos / "vacation.jpg").write_bytes(b"img" * 200)
        music = self.drive / "Users" / "Me" / "Music"
        music.mkdir(parents=True)
        (music / "track.mp3").write_bytes(b"aud" * 300)

        repo = self.drive / "Users" / "Me" / "Dev" / "api"
        repo.mkdir(parents=True)
        secret_text = "OPENAI_API_KEY=super-secret-value-never-index"
        (repo / ".env").write_text(secret_text, encoding="utf-8")
        (repo / ".env.example").write_text("OPENAI_API_KEY=", encoding="utf-8")

        prog1 = run_machine_sweep(self.storage, roots=[self.drive])
        self.assertEqual(prog1.status, "done")
        self.assertEqual(prog1.counts["images"], 1)
        self.assertEqual(prog1.counts["audio"], 1)
        self.assertEqual(prog1.counts["env_files"], 1)

        # Verify secret value never appears in SQLite DB.
        inv = self.storage.get_inventory_summary()
        self.assertTrue(inv["has_baseline"])
        self.assertEqual(len(inv["env_files"]), 1)
        self.assertTrue(inv["env_files"][0]["path"].endswith(".env"))
        db_bytes = (self.data_dir / "sweep.db").read_bytes()
        self.assertNotIn(b"super-secret-value-never-index", db_bytes)

        # Second sweep tracks delta against baseline.
        (photos / "portrait.png").write_bytes(b"p" * 50)
        run_machine_sweep(self.storage, roots=[self.drive])
        inv2 = self.storage.get_inventory_summary()
        self.assertEqual(inv2["deltas"]["images"]["count_delta"], 1)

    def test_cleanup_history_records_sqlite_and_jsonl(self) -> None:
        report = CleanReport(
            executed_at="2026-12-08T16:00:00+00:00",
            cutoff_hours=24,
            elevated=False,
            total_freed_bytes=4096,
            total_files_deleted=3,
            total_dirs_removed=1,
            total_skipped_recent=2,
            total_skipped_locked=1,
            total_skipped_locked_bytes=1024,
            results=[
                TargetCleanResult(
                    id="user_temp", name="User Temp (%TEMP%)", tier=1, freed_bytes=4096, files_deleted=3
                )
            ],
        )
        run_id = self.storage.record_cleanup_run(report)
        self.assertGreater(run_id, 0)
        hist = self.storage.get_cleanup_history()
        self.assertEqual(hist["lifetime_freed_bytes"], 4096)
        self.assertEqual(hist["total_runs"], 1)
        self.assertTrue(self.storage.jsonl_path.exists())


if __name__ == "__main__":
    unittest.main()
