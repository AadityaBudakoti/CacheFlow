"""Tests for lock-skipping, WinError 5 read-only retry, and elevated plan allowlist checks."""

from __future__ import annotations

import json
import os
import shutil
import stat
import unittest
from pathlib import Path

from core.cleaner import execute_cleanup, execute_elevated_plan_file


class LockSkippingAndSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_lock_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.temp_dir = self.base / "Temp"
        self.local_app = self.base / "LocalAppData"
        self.roaming_app = self.base / "RoamingAppData"
        self.chrome_cache = self.local_app / "Google" / "Chrome" / "User Data" / "Default" / "Cache"
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        self.chrome_cache.mkdir(parents=True, exist_ok=True)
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
            for root, _, files in os.walk(self.base):
                for name in files:
                    p = Path(root) / name
                    try:
                        os.chmod(p, stat.S_IWRITE)
                    except OSError:
                        pass
            shutil.rmtree(self.base, ignore_errors=True)

    def test_readonly_file_is_cleared_and_deleted(self) -> None:
        ro_file = self.temp_dir / "readonly_obj.bin"
        ro_file.write_bytes(b"a" * 512)
        os.chmod(ro_file, stat.S_IREAD)

        clean = execute_cleanup(["user_temp"], cutoff_hours=0, env=self.env, admin_override=False)
        self.assertFalse(ro_file.exists())
        self.assertEqual(clean.total_files_deleted, 1)
        self.assertEqual(clean.total_freed_bytes, 512)

    def test_locked_chrome_cache_is_skipped_with_app_hint(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows sharing-lock behavior test")
        locked = self.chrome_cache / "data_0"
        unlocked = self.chrome_cache / "data_1"
        locked.write_bytes(b"b" * 4096)
        unlocked.write_bytes(b"c" * 1024)

        # Standard Python open() on Windows omits FILE_SHARE_DELETE, forcing WinError 32 on unlink.
        with locked.open("rb"):
            clean = execute_cleanup(["chrome_cache"], cutoff_hours=0, env=self.env, admin_override=False)

        self.assertTrue(locked.exists())
        self.assertFalse(unlocked.exists())
        self.assertEqual(clean.total_files_deleted, 1)
        self.assertEqual(clean.total_freed_bytes, 1024)
        self.assertEqual(clean.total_skipped_locked, 1)
        self.assertEqual(clean.total_skipped_locked_bytes, 4096)
        self.assertIsNotNone(clean.results[0].lock_hint)
        self.assertIn("Close Chrome", clean.results[0].lock_hint or "")

    def test_elevated_plan_rejects_unknown_target_ids(self) -> None:
        victim_dir = self.base / "SensitiveSystemFolder"
        victim_dir.mkdir(parents=True, exist_ok=True)
        victim_file = victim_dir / "important.dll"
        victim_file.write_text("keep me", encoding="utf-8")

        plan_file = self.base / "spoofed_plan.json"
        result_file = self.base / "result.json"
        plan_file.write_text(
            json.dumps(
                {
                    "target_ids": ["evil_custom_path", str(victim_dir)],
                    "cutoff_hours": 0,
                }
            ),
            encoding="utf-8",
        )

        code = execute_elevated_plan_file(
            plan_file, result_file, env=self.env, admin_override=True
        )
        self.assertEqual(code, 0)
        self.assertTrue(victim_file.exists())
        result = json.loads(result_file.read_text(encoding="utf-8"))
        self.assertEqual(result["total_files_deleted"], 0)
        self.assertTrue(any("rejected non-allowlisted" in err for err in result["errors"]))


if __name__ == "__main__":
    unittest.main()
