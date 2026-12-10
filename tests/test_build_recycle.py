"""Explorer: sending build folders to the Recycle Bin, with checks and undo."""

from __future__ import annotations

import os
import shutil
import time
import unittest
from pathlib import Path

from core.build_folders import check_build_folder
from core.readonly_audit import scan_build_artifacts_readonly
from tidy.executor import BUILD_FOLDERS_PLAN, DecisionError, recycle_build_folders, undo_run
from tidy.journal import TidyStore
from tidy.recyclebin import FolderRecycleBin

BASE = Path(__file__).resolve().parent / "_tmp_build_recycle"
# Files can't be made to look old: the change time on Linux and the creation time on
# Windows are always "now" for a file just written. So the tests move the clock forward
# instead: as of LATER, everything created during the test was last used 60 days ago.
LATER = time.time() + 60 * 86400


def _touch_recent(path: Path) -> None:
    """Mark a project as used 1 day before LATER (mtime can be set forward)."""
    path.write_text("edited", encoding="utf-8")
    ts = LATER - 86400
    os.utime(path, (ts, ts))


def _node_project(root: Path, name: str, size: int = 5000) -> Path:
    proj = root / name
    (proj / "node_modules" / "left-pad").mkdir(parents=True)
    (proj / "package.json").write_text("{}", encoding="utf-8")
    (proj / "node_modules" / "left-pad" / "index.js").write_bytes(b"x" * size)
    return proj / "node_modules"


class CheckTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.home = BASE / "home"
        self.home.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_idle_build_folder_passes(self) -> None:
        nm = _node_project(self.home, "old-app")
        kind, reason, size, last = check_build_folder(str(nm), [self.home], now_ts=LATER)
        self.assertEqual((kind, reason, size), ("node_modules/", None, 5000))
        self.assertLess(last, LATER - 50 * 86400)
        # Measured against the real clock, a project created just now is in use.
        self.assertIn("used today", check_build_folder(str(nm), [self.home])[1] or "")

    def test_recently_used_project_is_refused(self) -> None:
        nm = _node_project(self.home, "busy-app")
        _touch_recent(nm.parent / "src.js")  # project edited a day before LATER
        kind, reason, *_ = check_build_folder(str(nm), [self.home], idle_days=14, now_ts=LATER)
        self.assertEqual(kind, "node_modules/")
        self.assertIn("used 1 day ago", reason or "")
        # A change inside node_modules (npm install) counts as use too.
        nm2 = _node_project(self.home, "installed-app")
        _touch_recent(nm2 / "left-pad" / "package.json")
        self.assertIn("1 day ago", check_build_folder(str(nm2), [self.home], now_ts=LATER)[1] or "")
        # The user can lower the limit to 0.
        self.assertIsNone(check_build_folder(str(nm), [self.home], idle_days=0, now_ts=LATER)[1])

    def test_refusals(self) -> None:
        outside = _node_project(BASE / "elsewhere", "x")
        self.assertIn("outside", check_build_folder(str(outside), [self.home])[1] or "")
        no_marker = self.home / "y" / "node_modules"
        no_marker.mkdir(parents=True)
        self.assertIn("project file is missing", check_build_folder(str(no_marker), [self.home])[1] or "")
        self.assertIn("gone", check_build_folder(str(self.home / "nope" / "node_modules"), [self.home])[1] or "")
        self.assertIn("full path", check_build_folder("relative/node_modules", [self.home])[1] or "")
        # The root itself is never "inside" itself.
        self.assertIn("outside", check_build_folder(str(self.home), [self.home])[1] or "")
        appdata = _node_project(self.home / "AppData" / "Local", "z")
        self.assertIn("system or app folder", check_build_folder(str(appdata), [self.home])[1] or "")

    @unittest.skipIf(os.name == "nt", "symlink creation needs extra rights on Windows")
    def test_links_are_refused(self) -> None:
        real = _node_project(BASE / "real", "r")
        proj = self.home / "linked"
        proj.mkdir()
        (proj / "package.json").write_text("{}", encoding="utf-8")
        os.symlink(real, proj / "node_modules")
        self.assertIn("link", check_build_folder(str(proj / "node_modules"), [self.home])[1] or "")

    def test_audit_reports_last_used(self) -> None:
        nm = _node_project(self.home, "old-app")
        _touch_recent(nm.parent / "src.js")
        items = scan_build_artifacts_readonly([self.home])
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].path, str(nm))
        self.assertAlmostEqual(items[0].last_used_ts, LATER - 86400, delta=2)


class RecycleAndUndoTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.home = BASE / "home"
        self.home.mkdir(parents=True)
        self.store = TidyStore(BASE / "t.db")
        self.bin = FolderRecycleBin(BASE / "bin")

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_recycle_skip_and_undo(self) -> None:
        idle = _node_project(self.home, "old-app", 4000)
        busy = _node_project(self.home, "busy-app", 3000)
        _touch_recent(busy.parent / "README.md")
        run_id = recycle_build_folders(
            [str(idle), str(busy), str(idle)], self.store, self.bin, roots=[self.home], now_ts=LATER
        )

        run = self.store.run(run_id)
        self.assertEqual(run["plan_id"], BUILD_FOLDERS_PLAN)
        self.assertEqual(run["status"], "partial")  # one skipped
        self.assertEqual(run["summary"]["build_folders"], 1)
        self.assertEqual(run["summary"]["build_folders_bytes"], 4000)
        ops = {Path(o.src).parent.name: o for o in self.store.ops(run_id)}
        self.assertEqual(len(ops), 2)  # the duplicate path was dropped
        self.assertEqual(ops["old-app"].state, "done")
        self.assertEqual(ops["busy-app"].state, "skipped")
        self.assertIn("used 1 day ago", ops["busy-app"].error or "")
        self.assertFalse(idle.exists())
        self.assertTrue(busy.exists())
        # The Recycle Bin warning counts recycled build folders too.
        self.assertEqual(self.store.undoable_recycled_count(), 1)
        self.assertIn(run_id, self.store.undoable_run_ids())

        counts = undo_run(run_id, self.store, self.bin)
        self.assertEqual(counts, {"restored": 1, "recreated": 0, "problems": 0})
        self.assertEqual((idle / "left-pad" / "index.js").read_bytes(), b"x" * 4000)
        self.assertEqual(os.listdir(BASE / "bin"), [])  # $I record removed after restore
        self.assertEqual(self.store.undoable_recycled_count(), 0)

    def test_undo_when_original_spot_is_taken(self) -> None:
        nm = _node_project(self.home, "app")
        run_id = recycle_build_folders([str(nm)], self.store, self.bin, roots=[self.home], now_ts=LATER)
        nm.mkdir()  # npm install ran again in the meantime
        undo_run(run_id, self.store, self.bin)
        self.assertTrue((self.home / "app" / "node_modules (restored)" / "left-pad" / "index.js").is_file())

    def test_undo_after_bin_emptied_reports_lost(self) -> None:
        nm = _node_project(self.home, "app")
        run_id = recycle_build_folders([str(nm)], self.store, self.bin, roots=[self.home], now_ts=LATER)
        shutil.rmtree(BASE / "bin")
        (BASE / "bin").mkdir()
        counts = undo_run(run_id, self.store, self.bin)
        self.assertEqual(counts["problems"], 1)
        op = self.store.ops(run_id)[0]
        self.assertEqual(op.undo_state, "lost")

    def test_folder_swapped_after_choosing_is_skipped(self) -> None:
        nm = _node_project(self.home, "app")
        held = BASE / "held"
        # Choose it, then replace it with a different folder of the same name before it runs.
        original_stat = os.stat(nm)
        nm.rename(held)
        _node_project(self.home, "tmp")
        (self.home / "tmp" / "node_modules").rename(nm)  # a different folder, same path
        # The op recorded the old folder's identity when it was chosen.
        from tidy.executor import _do_recycle_dir
        from tidy.journal import OpRow
        from tidy.model import Fingerprint
        op = OpRow(id=0, run_id=0, seq=0, kind="recycle_dir", src=str(nm), dst=None, keeper=None, sha256=None,
                   size=5000, fp=Fingerprint(0, 0, int(original_stat.st_ino), int(original_stat.st_dev)),
                   keeper_fp=None, state="pending", error=None, done_at=None, undo_state=None, undo_note=None, restored_to=None)
        state, note = _do_recycle_dir(op, self.bin, {"roots": [self.home], "now_ts": LATER})
        self.assertEqual(state, "skipped")
        self.assertIn("replaced or moved", note or "")
        self.assertTrue(nm.exists())

    def test_empty_request_rejected(self) -> None:
        with self.assertRaises(DecisionError):
            recycle_build_folders([], self.store, self.bin, roots=[self.home])

if __name__ == "__main__":
    unittest.main()


class RecycleBuildsHttpTests(unittest.TestCase):
    """POST /api/tidy/recycle-builds runs in Tidy's job slot and undoes via /api/tidy/undo."""

    def setUp(self) -> None:
        import http.client  # noqa: F401  (see call())
        import threading
        from unittest import mock

        from core.storage import SweepStorage
        from tidy.jobs import TidyService
        from web.server import create_server

        shutil.rmtree(BASE, ignore_errors=True)
        self.home = BASE / "User"
        self.home.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"USERPROFILE": str(self.home)})
        self.env.start()
        storage = SweepStorage(data_dir=BASE / "data")
        self.httpd, self.ctx = create_server(storage=storage, script_path=Path("sweep.py"), port=0)
        self.ctx.tidy = TidyService(storage.db_path, storage.data_dir, recycle_bin=FolderRecycleBin(BASE / "bin"))
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.env.stop()
        shutil.rmtree(BASE, ignore_errors=True)

    def call(self, path: str, body: dict | None = None, token: bool = True) -> tuple[int, dict]:
        import http.client
        import json

        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Sweep-Token"] = self.ctx.token
        conn = http.client.HTTPConnection("127.0.0.1", self.ctx.port, timeout=10)
        try:
            conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, headers)
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def wait(self) -> dict:
        for _ in range(200):
            _, data = self.call("/api/tidy/status")
            if data["job"]["status"] != "running":
                return data
            time.sleep(0.03)
        self.fail("job never finished")

    def test_validation_and_token(self) -> None:
        self.assertEqual(self.call("/api/tidy/recycle-builds", {"paths": ["x"]}, token=False)[0], 403)
        self.assertEqual(self.call("/api/tidy/recycle-builds", {"paths": "C:/x"})[0], 400)
        self.assertEqual(self.call("/api/tidy/recycle-builds", {"paths": [1]})[0], 400)
        self.assertEqual(self.call("/api/tidy/recycle-builds", {"paths": []})[0], 400)
        self.assertEqual(self.call("/api/tidy/recycle-builds", {"paths": ["p"] * 501})[0], 400)

    def test_recycle_then_undo(self) -> None:
        nm = _node_project(self.home, "app", 2500)
        outside = _node_project(BASE / "Other", "x")
        # Default limit: a project created just now counts as in use and stays put.
        code, _ = self.call("/api/tidy/recycle-builds", {"paths": [str(nm)]})
        self.assertEqual(code, 200)
        first = self.wait()
        self.assertEqual(first["job"]["status"], "done")
        self.assertTrue(nm.exists())
        self.assertEqual(first["job"]["result"]["run"]["summary"]["build_folders"], 0)

        code, _ = self.call("/api/tidy/recycle-builds", {"paths": [str(nm), str(outside)], "idle_days": 0})
        self.assertEqual(code, 200)
        done = self.wait()
        run = done["job"]["result"]["run"]
        self.assertEqual(run["summary"]["build_folders"], 1)
        states = {Path(o["src"]).parent.name: (o["state"], o["error"]) for o in run["ops"]}
        self.assertEqual(states["app"][0], "done")
        self.assertEqual(states["x"][0], "skipped")
        self.assertIn("outside", states["x"][1])
        self.assertFalse(nm.exists())
        self.assertTrue(outside.exists())
        # The runs list and the Recycle Bin guard both see it.
        self.assertEqual(done["state"]["undoable_recycled"], 1)
        self.assertEqual(done["state"]["runs"][0]["plan_id"], BUILD_FOLDERS_PLAN)

        code, _ = self.call("/api/tidy/undo", {"run_id": run["id"]})
        self.assertEqual(code, 200)
        self.assertEqual(self.wait()["job"]["status"], "done")
        self.assertTrue((nm / "left-pad" / "index.js").is_file())
