"""Tests for Win32 SHQueryRecycleBinW struct layout, long-path normalization, and target discovery."""

from __future__ import annotations

import ctypes
import os
import shutil
import unittest
from pathlib import Path

from core.fs_utils import to_display_path, to_long_path
from core.targets import get_target_map
from core.win_shell import query_recycle_bin


class WinShellAndTargetsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_targets_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.base.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)

    def test_recycle_bin_struct_alignment_and_query(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows ctypes test")
        from core.win_shell import SHQUERYRBINFO

        # On 64-bit Windows: DWORD (4) + pad (4) + int64 (8) + int64 (8) = 24 bytes.
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(ctypes.sizeof(SHQUERYRBINFO), 24)
        size_bytes, count = query_recycle_bin(None)
        self.assertGreaterEqual(size_bytes, 0)
        self.assertGreaterEqual(count, 0)

    def test_long_path_and_display_roundtrip(self) -> None:
        if os.name != "nt":
            self.skipTest("Windows path normalization test")
        deep = "C:\\" + ("a" * 60 + "\\") * 5 + "file.txt"
        long_p = to_long_path(deep)
        self.assertTrue(long_p.startswith("\\\\?\\"))
        self.assertEqual(to_display_path(long_p), deep)

        unc = "\\\\fileserver\\share\\" + ("b" * 240)
        long_unc = to_long_path(unc)
        self.assertTrue(long_unc.startswith("\\\\?\\UNC\\fileserver\\share\\"))
        self.assertEqual(to_display_path(long_unc), unc)

    def test_multi_profile_and_custom_env_vars_discovered(self) -> None:
        local_app = self.base / "Local"
        roaming_app = self.base / "Roaming"
        for profile in ("Default", "Profile 1", "Profile 2"):
            (local_app / "Google" / "Chrome" / "User Data" / profile / "Cache").mkdir(parents=True)
        (local_app / "Mozilla" / "Firefox" / "Profiles" / "abc123.default-release" / "cache2").mkdir(
            parents=True
        )
        custom_cargo = self.base / "CustomCargo"
        custom_pip = self.base / "CustomPip"
        custom_npm = self.base / "CustomNpm"

        env = {
            "LOCALAPPDATA": str(local_app),
            "APPDATA": str(roaming_app),
            "USERPROFILE": str(self.base / "User"),
            "CARGO_HOME": str(custom_cargo),
            "PIP_CACHE_DIR": str(custom_pip),
            "NPM_CONFIG_CACHE": str(custom_npm),
        }
        tmap = get_target_map(env=env)
        self.assertEqual(len(tmap["chrome_cache"].paths), 3)
        self.assertEqual(len(tmap["firefox_cache"].paths), 1)
        self.assertEqual(tmap["cargo_cache"].paths[0], custom_cargo / "registry" / "cache")
        self.assertEqual(tmap["pip_cache"].paths[0], custom_pip)
        self.assertEqual(tmap["npm_cache"].paths[0], custom_npm)


if __name__ == "__main__":
    unittest.main()
