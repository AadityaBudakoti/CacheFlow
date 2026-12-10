"""Background cache scan/clean jobs: progress, replacement, refusals, and the HTTP endpoints."""

from __future__ import annotations

import http.client
import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from core.cache_jobs import CacheJobs, JobBusy
from core.cleaner import execute_cleanup
from core.progress import Cancelled, Progress
from core.scanner import scan_targets
from core.storage import SweepStorage
from web.server import create_server

BASE = Path(__file__).resolve().parent / "_tmp_cache_jobs"


def _fake_env(base: Path) -> dict[str, str]:
    home = base / "home"
    return {
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "TEMP": str(base / "Temp"),
        "TMP": str(base / "Temp"),
        "SystemRoot": str(base / "Windows"),
        "ProgramData": str(base / "ProgramData"),
    }


def _old(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


def _wait(jobs: CacheJobs, timeout: float = 10.0) -> dict[str, Any]:
    end = time.time() + timeout
    while time.time() < end:
        st = jobs.status()
        if st["status"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError("job never finished")


class ProgressInScannerAndCleanerTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.env = _fake_env(BASE)
        for i in range(30):
            _old(BASE / "Temp" / f"f{i}.tmp", 1000)
        _old(Path(self.env["LOCALAPPDATA"]) / "pip" / "Cache" / "w.whl", 5000)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_scan_reports_every_target_and_matches_plain_scan(self) -> None:
        prog = Progress("scan")
        report = scan_targets(cutoff_hours=0, env=self.env, admin_override=False, progress=prog)
        plain = scan_targets(cutoff_hours=0, env=self.env, admin_override=False)
        snap = prog.snapshot()
        self.assertEqual(snap["total_targets"], len(report.targets))
        self.assertEqual(snap["done_count"], len(report.targets))
        self.assertIsNone(snap["current"])
        # Same numbers with and without progress.
        self.assertEqual(report.total_reclaimable_bytes, plain.total_reclaimable_bytes)
        by_id = {d["id"]: d for d in snap["done"]}
        self.assertEqual(by_id["user_temp"]["reclaimable_bytes"], 30_000)
        self.assertEqual(by_id["pip_cache"]["reclaimable_bytes"], 5000)
        # `since` returns only targets the caller hasn't seen.
        self.assertEqual(len(prog.snapshot(since=5)["done"]), len(report.targets) - 5)
        self.assertEqual(prog.snapshot(since=5)["done_from"], 5)

    def test_scan_stops_when_cancelled(self) -> None:
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(Cancelled):
            scan_targets(cutoff_hours=0, env=self.env, admin_override=False, progress=Progress("scan", cancel=cancel))

    def test_clean_reports_targets_and_freed_bytes(self) -> None:
        prog = Progress("clean")
        report = execute_cleanup(["user_temp", "pip_cache"], cutoff_hours=0, env=self.env, admin_override=False, progress=prog)
        snap = prog.snapshot()
        self.assertEqual(snap["total_targets"], 2)
        self.assertEqual([d["id"] for d in snap["done"]], ["user_temp", "pip_cache"])
        self.assertEqual(sum(d["freed_bytes"] for d in snap["done"]), report.total_freed_bytes)
        self.assertEqual(report.total_freed_bytes, 35_000)
        self.assertEqual(list((BASE / "Temp").iterdir()), [])


class CacheJobsTests(unittest.TestCase):
    def test_new_scan_replaces_running_scan(self) -> None:
        jobs = CacheJobs()
        started = threading.Event()

        def slow(progress: Progress) -> str:
            started.set()
            for _ in range(500):
                progress.tick(0, 0)
                progress.check_cancel()
                time.sleep(0.01)
            return "slow"

        first = jobs.start_scan(slow)
        started.wait(2)
        second = jobs.start_scan(lambda p: "fast")
        self.assertGreater(second["id"], first["id"])
        st = _wait(jobs)
        self.assertEqual((st["id"], st["status"], st["result"]), (second["id"], "done", "fast"))

    def test_cleanup_cannot_be_replaced_or_overlapped(self) -> None:
        jobs = CacheJobs()
        release = threading.Event()
        jobs.start_clean(lambda p: release.wait(5) and "cleaned")
        with self.assertRaises(JobBusy):
            jobs.start_scan(lambda p: "scan")
        with self.assertRaises(JobBusy):
            jobs.start_clean(lambda p: "again")
        self.assertFalse(jobs.cancel_scan())
        release.set()
        st = _wait(jobs)
        self.assertEqual((st["kind"], st["status"], st["result"]), ("clean", "done", "cleaned"))

    def test_clean_stops_a_running_scan_first(self) -> None:
        jobs = CacheJobs()
        started = threading.Event()

        def slow(progress: Progress) -> None:
            started.set()
            while True:
                progress.check_cancel()
                time.sleep(0.01)

        jobs.start_scan(slow)
        started.wait(2)
        jobs.start_clean(lambda p: "cleaned")
        st = _wait(jobs)
        self.assertEqual((st["kind"], st["result"]), ("clean", "cleaned"))

    def test_cancel_scan(self) -> None:
        jobs = CacheJobs()
        jobs.start_scan(lambda p: [p.check_cancel() or time.sleep(0.01) for _ in range(500)])
        self.assertTrue(jobs.cancel_scan())
        self.assertEqual(_wait(jobs)["status"], "cancelled")

    def test_error_is_reported_not_raised(self) -> None:
        jobs = CacheJobs()
        jobs.start_scan(lambda p: 1 / 0)
        st = _wait(jobs)
        self.assertEqual(st["status"], "error")
        self.assertIn("division", st["error"])


class CacheJobsHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.env_patch = mock.patch.dict(os.environ, _fake_env(BASE))
        self.env_patch.start()
        for i in range(12):
            _old(BASE / "Temp" / f"f{i}.tmp", 2000)
        storage = SweepStorage(data_dir=BASE / "data")
        self.httpd, self.ctx = create_server(storage=storage, script_path=Path("sweep.py"), port=0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.env_patch.stop()
        shutil.rmtree(BASE, ignore_errors=True)

    def call(self, path: str, body: dict[str, Any] | None = None, token: bool = True) -> tuple[int, dict[str, Any]]:
        # http.client, not urllib: these tests fake SystemRoot, and on Windows urllib
        # builds an SSL context (even for http://) that needs the real one.
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Sweep-Token"] = self.ctx.token
        conn = http.client.HTTPConnection("127.0.0.1", self.ctx.port, timeout=10)
        try:
            conn.request(
                "POST" if body is not None else "GET",
                path,
                body=json.dumps(body).encode() if body is not None else None,
                headers=headers,
            )
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def poll(self) -> dict[str, Any]:
        for _ in range(400):
            code, data = self.call("/api/job")
            self.assertEqual(code, 200)
            if data["job"]["status"] != "running":
                return data["job"]
            time.sleep(0.025)
        self.fail("job never finished")

    def test_endpoints_need_the_token(self) -> None:
        for path, body in (("/api/scan/start", {}), ("/api/clean/start", {"target_ids": []}), ("/api/scan/cancel", {})):
            self.assertEqual(self.call(path, body, token=False)[0], 403)
        self.assertEqual(self.call("/api/job", token=False)[0], 403)

    def test_scan_job_matches_blocking_scan(self) -> None:
        code, data = self.call("/api/scan/start", {"cutoff_hours": 0})
        self.assertEqual(code, 200)
        self.assertEqual(data["job"]["kind"], "scan")
        job = self.poll()
        self.assertEqual(job["status"], "done")
        report = job["result"]
        self.assertIn("tidy_undoable_recycled", report)  # same annotation as /api/scan
        temp = next(t for t in report["targets"] if t["id"] == "user_temp")
        self.assertEqual(temp["reclaimable_bytes"], 24_000)
        self.assertEqual(job["progress"]["done_count"], len(report["targets"]))
        _, blocking = self.call("/api/scan?cutoff_hours=0")
        self.assertEqual(blocking["total_reclaimable_bytes"], report["total_reclaimable_bytes"])

    def test_clean_job_records_history_and_deletes(self) -> None:
        code, data = self.call("/api/clean/start", {"target_ids": ["user_temp", "nope"], "cutoff_hours": 0})
        self.assertEqual(code, 200)
        job = self.poll()
        self.assertEqual(job["status"], "done")
        rep = job["result"]["report"]
        self.assertEqual(rep["total_freed_bytes"], 24_000)
        self.assertIn("Rejected unknown target ID: nope", rep["errors"])
        self.assertEqual(job["result"]["history"]["total_runs"], 1)
        self.assertEqual(list((BASE / "Temp").iterdir()), [])
        self.assertEqual(job["progress"]["done"][0]["id"], "user_temp")

    def test_clean_job_validates_like_blocking_clean(self) -> None:
        self.assertEqual(self.call("/api/clean/start", {"target_ids": "user_temp"})[0], 400)
        self.assertEqual(self.call("/api/clean/start", {"target_ids": [1]})[0], 400)

    def test_tidy_recycle_guard_applies_to_clean_job(self) -> None:
        with mock.patch.object(self.ctx.tidy.store, "undoable_recycled_count", return_value=3):
            code, data = self.call("/api/clean/start", {"target_ids": ["recycle_bin"]})
            self.assertEqual(code, 409)
            self.assertEqual(data["tidy_undoable_recycled"], 3)
            self.assertFalse(self.ctx.jobs.busy)

    def test_shutdown_waits_for_a_running_cleanup(self) -> None:
        release = threading.Event()
        self.ctx.jobs.start_clean(lambda p: release.wait(5))
        code, data = self.call("/api/shutdown", {})
        self.assertEqual(code, 409)
        self.assertFalse(self.ctx.shutdown_event.is_set())
        # The blocking endpoint refuses to run a second cleanup alongside.
        self.assertEqual(self.call("/api/clean", {"target_ids": ["user_temp"]})[0], 409)
        release.set()
        self.poll()

    def test_since_returns_only_new_targets(self) -> None:
        self.call("/api/scan/start", {"cutoff_hours": 0})
        job = self.poll()
        n = job["progress"]["done_count"]
        _, data = self.call(f"/api/job?since={n - 2}")
        self.assertEqual(len(data["job"]["progress"]["done"]), 2)
        self.assertEqual(data["job"]["progress"]["done_from"], n - 2)


if __name__ == "__main__":
    unittest.main()
