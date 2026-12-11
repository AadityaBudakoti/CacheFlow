"""A target Windows won't let us look at (Access is denied) must not stop the scan."""

from __future__ import annotations

import shutil
import unittest
from pathlib import Path
from unittest import mock

from core import scanner
from core.config import TargetDefinition
from core.fs_utils import safe_exists, safe_is_dir

BASE = Path(__file__).resolve().parent / "_tmp_access_denied"


class AccessDeniedTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        (BASE / "ok").mkdir(parents=True)
        (BASE / "ok" / "a.tmp").write_bytes(b"x" * 100)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_safe_helpers(self) -> None:
        locked = BASE / "locked"
        with mock.patch.object(Path, "exists", side_effect=PermissionError(13, "Access is denied")):
            self.assertTrue(safe_exists(locked))
        with mock.patch.object(Path, "is_dir", side_effect=PermissionError(13, "Access is denied")):
            self.assertTrue(safe_is_dir(locked))
        with mock.patch.object(Path, "exists", side_effect=OSError(22, "bad")):
            self.assertFalse(safe_exists(locked))
        self.assertFalse(safe_exists(BASE / "nope"))

    def _targets(self):
        def t(tid, path, admin):
            return TargetDefinition(
                id=tid, name=tid, tier=2 if admin else 1, description="", kind="directory", paths=(path,), requires_admin=admin,
                respect_age_filter=False, default_selected=True,
            )
        return [t("delivery_opt", BASE / "locked", True), t("ok", BASE / "ok", False)]

    def test_locked_target_does_not_stop_the_scan(self) -> None:
        real_exists = Path.exists

        def exists(p, *a, **k):
            if p.name == "locked":
                raise PermissionError(13, "Access is denied", str(p))
            return real_exists(p, *a, **k)

        with mock.patch.object(scanner, "resolve_targets", return_value=self._targets()), mock.patch.object(Path, "exists", exists):
            report = scanner.scan_targets(cutoff_hours=0, admin_override=False)
        by_id = {r.id: r for r in report.targets}
        self.assertEqual(by_id["delivery_opt"].status, "requires_elevation")
        self.assertEqual(by_id["ok"].status, "ready")
        self.assertEqual(by_id["ok"].reclaimable_bytes, 100)

    def test_unexpected_error_in_one_target_is_contained(self) -> None:
        real = scanner.iter_target_files

        def boom(target, *a, **k):
            if target.id == "delivery_opt":
                raise PermissionError(5, "Access is denied")
            return real(target, *a, **k)

        (BASE / "locked").mkdir()
        with mock.patch.object(scanner, "resolve_targets", return_value=self._targets()), mock.patch.object(scanner, "iter_target_files", boom):
            report = scanner.scan_targets(cutoff_hours=0, admin_override=True)
        by_id = {r.id: r for r in report.targets}
        self.assertEqual((by_id["delivery_opt"].status, by_id["delivery_opt"].size_is_partial), ("requires_elevation", True))
        self.assertEqual(by_id["ok"].status, "ready")


if __name__ == "__main__":
    unittest.main()
