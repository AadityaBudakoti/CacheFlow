"""Tidy over the local web API, and CacheFlow's Recycle Bin target guarding Tidy's undo."""

from __future__ import annotations

import json
import shutil
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from core.storage import SweepStorage
from tidy.jobs import TidyService
from tidy.recyclebin import FolderRecycleBin
from web.server import create_server

BASE = Path(__file__).resolve().parent / "_tmp_tidy_web"


class TidyWebTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.dl = BASE / "User" / "Downloads"
        self.dl.mkdir(parents=True)
        (self.dl / "a.pdf").write_bytes(b"a" * 900)
        (self.dl / "a (1).pdf").write_bytes(b"a" * 900)
        storage = SweepStorage(data_dir=BASE / "data")
        self.httpd, self.ctx = create_server(storage=storage, script_path=Path("sweep.py"), port=0)
        self.ctx.tidy = TidyService(
            storage.db_path, storage.data_dir, recycle_bin=FolderRecycleBin(BASE / "bin"), roots_provider=lambda: [BASE / "User"]
        )
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.ctx.port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(BASE, ignore_errors=True)

    def call(self, path: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        req = urllib.request.Request(
            self.base + path,
            data=json.dumps(body).encode() if body is not None else None,
            method="POST" if body is not None else "GET",
            headers={"X-Sweep-Token": self.ctx.token, "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def wait_job(self) -> dict[str, Any]:
        for _ in range(100):
            code, data = self.call("/api/tidy/status")
            self.assertEqual(code, 200)
            if data["job"]["status"] != "running":
                return data
            time.sleep(0.05)
        self.fail("Tidy job never finished")

    def test_scan_apply_guard_undo(self) -> None:
        code, state = self.call("/api/tidy/state")
        self.assertEqual(code, 200)
        self.assertEqual([p["id"] for p in state["presets"]], ["downloads", "desktop", "documents"])

        code, _ = self.call("/api/tidy/scan", {"folder": str(BASE / "missing")})
        self.assertEqual(code, 400)
        code, _ = self.call("/api/tidy/scan", {"folder": str(self.dl), "mode": "everything"})
        self.assertEqual(code, 400)
        code, _ = self.call("/api/tidy/scan", {"folder": str(self.dl), "mode": "sort"})
        self.assertEqual(code, 200)
        sorted_only = self.wait_job()["state"]["plan"]
        self.assertEqual((sorted_only["mode"], sorted_only["groups"]), ("sort", []))
        self.call("/api/tidy/discard", {})

        code, _ = self.call("/api/tidy/scan", {"folder": str(self.dl)})
        self.assertEqual(code, 200)
        done = self.wait_job()
        plan = done["state"]["plan"]
        self.assertEqual(plan["stats"]["recycle_count"], 1)

        code, _ = self.call("/api/tidy/apply", {"plan_id": "stale", "decisions": {}})
        self.assertEqual(code, 400)
        code, _ = self.call("/api/tidy/apply", {"plan_id": plan["id"], "decisions": {}})
        self.assertEqual(code, 200)
        done = self.wait_job()
        run_id = done["job"]["result"]["run_id"]
        self.assertEqual(done["state"]["undoable_recycled"], 1)

        # CacheFlow's own Recycle Bin target now warns and is unticked by default.
        code, scan = self.call("/api/scan?cutoff_hours=24")
        self.assertEqual(code, 200)
        rb = next((t for t in scan["targets"] if t["id"] == "recycle_bin"), None)
        if rb is not None:
            self.assertFalse(rb["default_selected"])
            self.assertIn("Tidy", rb["tidy_warning"])

        # Emptying the bin needs an explicit acknowledgement while Tidy can still undo.
        code, data = self.call("/api/clean", {"target_ids": ["recycle_bin"], "cutoff_hours": 24})
        self.assertEqual(code, 409)
        self.assertEqual(data["tidy_undoable_recycled"], 1)

        code, detail = self.call(f"/api/tidy/run?id={run_id}")
        self.assertEqual(code, 200)
        self.assertTrue(detail["can_undo"])
        self.assertEqual({o["kind"] for o in detail["ops"]}, {"recycle", "mkdir", "move"})

        code, _ = self.call("/api/tidy/undo", {"run_id": run_id})
        self.assertEqual(code, 200)
        done = self.wait_job()
        self.assertEqual(done["job"]["status"], "done")
        self.assertTrue((self.dl / "a (1).pdf").exists())
        self.assertEqual(done["state"]["undoable_recycled"], 0)

        code, _ = self.call("/api/tidy/undo", {"run_id": run_id})
        self.assertEqual(code, 400)


if __name__ == "__main__":
    unittest.main()
