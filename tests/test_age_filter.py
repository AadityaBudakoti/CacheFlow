"""Tests for %TEMP% age guard (max(mtime, ctime)), empty dir pruning, and SYSTEM skip."""

from __future__ import annotations

import ctypes
import os
import shutil
import time
import unittest
from pathlib import Path

from core.cleaner import execute_cleanup
from core.fs_utils import FILE_ATTRIBUTE_SYSTEM
from core.scanner import scan_targets


class AgeFilterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_age_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.temp_dir = self.base / "Temp"
        self.local_app = self.base / "LocalAppData"
        self.roaming_app = self.base / "RoamingAppData"
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.local_app.mkdir(parents=True, exist_ok=True)
        self.roaming_app.mkdir(parents=True, exist_ok=True)
        self.env = {
            "TEMP": str(self.temp_dir),
            "TMP": str(self.temp_dir),
            "LOCALAPPDATA": str(self.local_app),
            "APPDATA": str(self.roaming_app),
            "USERPROFILE": str(self.base / "User"),
        }

    def tearDown(self) -> None:
        if self.base.exists():
            # Clear system/readonly attributes before recursive cleanup.
            for root, _, files in os.walk(self.base):
                for name in files:
                    p = Path(root) / name
                    if os.name == "nt":
                        ctypes.windll.kernel32.SetFileAttributesW(str(p), 0x80)
            shutil.rmtree(self.base, ignore_errors=True)

    def test_extracted_file_with_old_mtime_protected_by_recent_ctime(self) -> None:
        extracted = self.temp_dir / "extracted_old_mtime.txt"
        extracted.write_text("archive payload", encoding="utf-8")
        # Backdate mtime by 30 days while ctime remains right now.
        thirty_days_ago = time.time() - (30 * 86400)
        os.utime(extracted, (thirty_days_ago, thirty_days_ago))

        scan = scan_targets(cutoff_hours=24, env=self.env, admin_override=False)
        user_temp = next(t for t in scan.targets if t.id == "user_temp")
        self.assertEqual(user_temp.reclaimable_files, 0)
        self.assertEqual(user_temp.skipped_recent_files, 1)

        clean = execute_cleanup(["user_temp"], cutoff_hours=24, env=self.env, admin_override=False)
        self.assertTrue(extracted.exists())
        self.assertEqual(clean.total_files_deleted, 0)
        self.assertEqual(clean.total_skipped_recent, 1)

    def test_old_temp_file_and_old_empty_subdir_deleted_when_past_cutoff(self) -> None:
        sub = self.temp_dir / "old_installer"
        sub.mkdir()
        stale = sub / "setup.tmp"
        stale.write_bytes(b"x" * 2048)

        # Simulate cleanup 48 hours in the future (now_ts > max(mtime, ctime) + 24h).
        future_now = time.time() + (48 * 3600)
        scan = scan_targets(cutoff_hours=24, env=self.env, now_ts=future_now, admin_override=False)
        user_temp = next(t for t in scan.targets if t.id == "user_temp")
        self.assertEqual(user_temp.reclaimable_files, 1)
        self.assertEqual(user_temp.reclaimable_bytes, 2048)

        clean = execute_cleanup(
            ["user_temp"], cutoff_hours=24, env=self.env, now_ts=future_now, admin_override=False
        )
        self.assertFalse(stale.exists())
        self.assertFalse(sub.exists())
        self.assertTrue(self.temp_dir.exists())  # Root %TEMP% is never removed.
        self.assertEqual(clean.total_files_deleted, 1)
        self.assertEqual(clean.total_freed_bytes, 2048)
        self.assertEqual(clean.total_dirs_removed, 1)

    def test_system_marked_file_in_temp_is_skipped(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows file attributes test")
        sys_marker = self.temp_dir / "service_ipc.lock"
        sys_marker.write_text("system", encoding="utf-8")
        ctypes.windll.kernel32.SetFileAttributesW(str(sys_marker), FILE_ATTRIBUTE_SYSTEM)

        future_now = time.time() + (48 * 3600)
        clean = execute_cleanup(
            ["user_temp"], cutoff_hours=24, env=self.env, now_ts=future_now, admin_override=False
        )
        self.assertTrue(sys_marker.exists())
        self.assertEqual(clean.total_files_deleted, 0)
        self.assertEqual(clean.results[0].skipped_system_files, 1)


if __name__ == "__main__":
    unittest.main()
