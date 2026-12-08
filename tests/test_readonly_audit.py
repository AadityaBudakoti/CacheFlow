"""Tests for the strictly read-only Downloads and build artifact auditor."""

from __future__ import annotations

import os
import shutil
import time
import unittest
from pathlib import Path

from core.readonly_audit import run_readonly_audit


class ReadOnlyAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_readonly_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.downloads = self.base / "Downloads"
        self.projects = self.base / "Projects"
        self.downloads.mkdir(parents=True, exist_ok=True)
        self.projects.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)

    def test_validates_project_markers_and_flags_stale_installers(self) -> None:
        # Real Rust project with Cargo.toml + target/
        rust_proj = self.projects / "fast_cli"
        (rust_proj / "target" / "debug").mkdir(parents=True)
        (rust_proj / "Cargo.toml").write_text("[package]\nname='fast_cli'\n", encoding="utf-8")
        (rust_proj / "target" / "debug" / "app.exe").write_bytes(b"r" * 4096)

        # Unrelated user folder coincidentally named "target" (must NOT be flagged).
        personal = self.projects / "archery_notes" / "target"
        personal.mkdir(parents=True)
        (personal / "scores.txt").write_text("100", encoding="utf-8")

        # Real node_modules + venv
        web_proj = self.projects / "web_app"
        (web_proj / "node_modules" / "pkg").mkdir(parents=True)
        (web_proj / "package.json").write_text("{}", encoding="utf-8")
        (web_proj / "node_modules" / "pkg" / "index.js").write_bytes(b"n" * 2048)

        py_proj = self.projects / "py_tool"
        (py_proj / ".venv").mkdir(parents=True)
        (py_proj / ".venv" / "pyvenv.cfg").write_text("home=C:\\Python", encoding="utf-8")
        (py_proj / ".venv" / "lib.bin").write_bytes(b"v" * 1024)

        # Downloads: one stale installer (90 days ago) and one fresh document.
        old_exe = self.downloads / "installer_v1.exe"
        old_exe.write_bytes(b"e" * 8192)
        ninety_days_ago = time.time() - (90 * 86400)
        os.utime(old_exe, (ninety_days_ago, ninety_days_ago))
        # Simulate now 90 days forward so even ctime on NTFS makes it 90 days old.
        future_now = time.time() + (90 * 86400)

        audit = run_readonly_audit(
            roots=[self.projects],
            downloads_dir=self.downloads,
            stale_days=30,
            now_ts=future_now,
        )
        kinds = {a.kind for a in audit.build_artifacts}
        paths = {a.path for a in audit.build_artifacts}
        self.assertIn("Rust target/", kinds)
        self.assertIn("node_modules/", kinds)
        self.assertIn("Python venv", kinds)
        self.assertNotIn(str(personal), paths)
        self.assertEqual(len(audit.stale_installers), 1)
        self.assertEqual(audit.stale_installers[0].name, "installer_v1.exe")
        # Confirm strictly read-only: nothing modified or deleted.
        self.assertTrue(old_exe.exists())
        self.assertTrue((rust_proj / "target" / "debug" / "app.exe").exists())


if __name__ == "__main__":
    unittest.main()
