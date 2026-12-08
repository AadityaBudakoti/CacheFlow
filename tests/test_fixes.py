"""Tests for denied-vs-locked classification, admin-target sizing, and data-dir migration."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path
from unittest import mock

from core import cleaner
from core.cleaner import (
    DELETE_DENIED,
    DELETE_ERROR,
    DELETE_GONE,
    DELETE_LOCKED,
    DELETE_OK,
    MAX_ERROR_SAMPLES,
    execute_cleanup,
)
from core.fs_utils import migrate_legacy_data_dir
from core.scanner import scan_targets


def _winerror(exc_type: type[OSError], code: int) -> OSError:
    exc = exc_type(13, "simulated")
    exc.winerror = code  # type: ignore[attr-defined]
    return exc


class _TmpCase(unittest.TestCase):
    name = "_tmp_fixes"

    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / self.name
        shutil.rmtree(self.base, ignore_errors=True)
        self.base.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)


class UnlinkClassificationTests(_TmpCase):
    name = "_tmp_unlink_classify"

    def _classify(self, side_effect: BaseException | None) -> str:
        f = self.base / "x.bin"
        f.write_bytes(b"x")
        st = f.stat()
        if side_effect is None:
            return cleaner._unlink_with_readonly_retry(str(f), st)[0]
        with mock.patch.object(cleaner.os, "unlink", side_effect=side_effect):
            return cleaner._unlink_with_readonly_retry(str(f), st)[0]

    def test_plain_delete(self) -> None:
        self.assertEqual(self._classify(None), DELETE_OK)

    def test_sharing_violation_is_locked(self) -> None:
        self.assertEqual(self._classify(_winerror(PermissionError, 32)), DELETE_LOCKED)
        self.assertEqual(self._classify(_winerror(OSError, 33)), DELETE_LOCKED)

    def test_access_denied_is_not_locked(self) -> None:
        outcome = self._classify(_winerror(PermissionError, 5))
        self.assertEqual(outcome, DELETE_DENIED)

    def test_other_errors_are_reported(self) -> None:
        f = self.base / "y.bin"
        f.write_bytes(b"y")
        with mock.patch.object(cleaner.os, "unlink", side_effect=OSError(5, "I/O error")):
            outcome, msg = cleaner._unlink_with_readonly_retry(str(f), f.stat())
        self.assertEqual(outcome, DELETE_ERROR)
        self.assertIn("I/O error", msg or "")

    def test_vanished_file_is_not_counted_as_freed(self) -> None:
        self.assertEqual(self._classify(FileNotFoundError(2, "gone")), DELETE_GONE)

    def test_denied_files_are_counted_and_errors_capped(self) -> None:
        temp = self.base / "Temp"
        temp.mkdir()
        for i in range(MAX_ERROR_SAMPLES + 3):
            (temp / f"f{i}.bin").write_bytes(b"z" * 10)
        env = {"TEMP": str(temp), "TMP": str(temp), "LOCALAPPDATA": str(self.base / "L")}
        with mock.patch.object(cleaner.os, "unlink", side_effect=_winerror(PermissionError, 5)):
            report = execute_cleanup(["user_temp"], cutoff_hours=0, env=env, admin_override=False)
        res = report.results[0]
        self.assertEqual(res.skipped_denied_files, MAX_ERROR_SAMPLES + 3)
        self.assertEqual(res.skipped_locked_files, 0)
        self.assertEqual(report.total_skipped_denied, MAX_ERROR_SAMPLES + 3)
        # 5 sample messages + 1 summary line.
        self.assertEqual(len(res.errors), MAX_ERROR_SAMPLES + 1)
        self.assertIn("3 more", res.errors[-1])


class AdminTargetSizingTests(_TmpCase):
    name = "_tmp_admin_sizing"

    def test_admin_target_is_sized_without_admin(self) -> None:
        win_temp = self.base / "Windows" / "Temp"
        win_temp.mkdir(parents=True)
        (win_temp / "old.log").write_bytes(b"a" * 2048)
        env = {
            "SystemRoot": str(self.base / "Windows"),
            "TEMP": str(self.base / "UserTemp"),
            "LOCALAPPDATA": str(self.base / "L"),
        }
        report = scan_targets(cutoff_hours=0, env=env, admin_override=False)
        target = next(t for t in report.targets if t.id == "win_temp")
        self.assertEqual(target.status, "requires_elevation")
        self.assertEqual(target.reclaimable_bytes, 2048)
        self.assertFalse(target.size_is_partial)
        self.assertEqual(report.total_elevation_bytes, 2048)
        # Elevation-only bytes must not inflate what a standard user can clean now.
        self.assertEqual(report.total_reclaimable_bytes, 0)


class DataDirMigrationTests(_TmpCase):
    name = "_tmp_migration"

    def test_moves_legacy_folder_once(self) -> None:
        legacy = self.base / "DiskSweep"
        new = self.base / "CacheFlow"
        legacy.mkdir()
        (legacy / "sweep.db").write_bytes(b"db")
        self.assertTrue(migrate_legacy_data_dir(legacy, new))
        self.assertEqual((new / "sweep.db").read_bytes(), b"db")
        self.assertFalse(legacy.exists())

    def test_never_overwrites_existing_cacheflow_data(self) -> None:
        legacy = self.base / "DiskSweep"
        new = self.base / "CacheFlow"
        legacy.mkdir()
        new.mkdir()
        (new / "sweep.db").write_bytes(b"new")
        self.assertFalse(migrate_legacy_data_dir(legacy, new))
        self.assertEqual((new / "sweep.db").read_bytes(), b"new")
        self.assertTrue(legacy.exists())

    def test_no_legacy_folder_is_a_no_op(self) -> None:
        self.assertFalse(migrate_legacy_data_dir(self.base / "nope", self.base / "CacheFlow"))


if __name__ == "__main__":
    unittest.main()
