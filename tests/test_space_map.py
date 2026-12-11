"""Space map: the read-only size walk behind the treemap, its trimming, the job and the HTTP API."""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import unittest
from pathlib import Path

from core.progress import Cancelled
from core.space_map import SpaceJobs, SpaceProgress, category_of, scan_space

BASE = Path(__file__).resolve().parent / "_tmp_space_map"
KB = 1024
MB = 1024 * KB


def _file(path: Path, size: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        if size:
            fh.seek(size - 1)
            fh.write(b"\0")


def _find(node: dict, *names: str) -> dict:
    for n in names:
        node = next(c for c in node["children"] if c["id"] == n)
    return node


def _total(node: dict) -> int:
    if "children" in node:
        return sum(_total(c) for c in node["children"])
    return int(node["value"])


class CategoryTests(unittest.TestCase):
    def test_extensions(self) -> None:
        self.assertEqual(category_of("Clip.MP4"), "video")
        self.assertEqual(category_of("a.tar.gz"), "archive")
        self.assertEqual(category_of("setup.msi"), "archive")
        self.assertEqual(category_of("pagefile.sys"), "system")
        self.assertEqual(category_of("README"), "other")
        self.assertEqual(category_of(".gitignore"), "other")


class ScanTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.root = BASE / "disk"
        _file(self.root / "Videos" / "holiday.mp4", 40 * MB)
        _file(self.root / "Videos" / "short.mkv", 6 * MB)
        for i in range(30):
            _file(self.root / "Pictures" / f"img{i}.jpg", 200 * KB)
        _file(self.root / "Projects" / "app" / "package.json", 1 * KB)
        _file(self.root / "Projects" / "app" / "node_modules" / "lib" / "index.js", 3 * MB)
        _file(self.root / "Projects" / "app" / "node_modules" / "lib" / "big.bin", 5 * MB)
        _file(self.root / "Tiny" / "a" / "b" / "note.txt", 10 * KB)
        (self.root / "Empty").mkdir()
        _file(self.root / "loose.zip", 3 * MB)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def scan(self, **kw) -> dict:
        return scan_space(self.root, **kw)

    def test_totals_match_the_files(self) -> None:
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        expected = 40 * MB + 6 * MB + 30 * 200 * KB + 1 * KB + 3 * MB + 5 * MB + 10 * KB + 3 * MB
        self.assertEqual(r["bytes"], expected)
        self.assertEqual(_total(r["tree"]), expected)
        self.assertEqual(r["files"], 2 + 30 + 3 + 1 + 1)
        self.assertEqual(r["tree"]["count"], r["files"])
        self.assertIsNone(r["disk"])  # not a whole drive
        self.assertEqual(r["unreadable"], 0)

    def test_large_files_stay_and_small_ones_group_by_type(self) -> None:
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        videos = _find(r["tree"], "Videos")
        self.assertEqual({c["id"] for c in videos["children"]}, {"holiday.mp4", "short.mkv"})
        self.assertEqual(_find(videos, "holiday.mp4")["category"], "video")
        # 30 pictures of 200 KB: under the 1 MB floor, so the folder is one grouped leaf... but
        # it's 6 MB in total, so it stays a folder with a "30 smaller files" group inside.
        pics = _find(r["tree"], "Pictures")
        group = pics["children"][0]
        self.assertEqual(group["kind"], "group")
        self.assertEqual((group["count"], group["category"], group["label"]), (30, "image", "30 smaller files"))

    def test_small_folders_fold_into_one_leaf(self) -> None:
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        tiny = _find(r["tree"], "Tiny")
        self.assertEqual(tiny["kind"], "dir")
        self.assertNotIn("children", tiny)
        self.assertEqual((tiny["value"], tiny["count"], tiny["category"]), (10 * KB, 1, "doc"))
        self.assertFalse(any(c["id"] == "Empty" for c in r["tree"]["children"]))

    def test_build_folders_are_marked_and_count_as_code(self) -> None:
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        nm = _find(r["tree"], "Projects", "app", "node_modules")
        self.assertEqual(nm["build"], "node_modules/")
        big = _find(nm, "lib", "big.bin")
        self.assertEqual(big["category"], "code")  # inside node_modules, whatever the extension

    def test_detail_threshold_trims_relative_to_total(self) -> None:
        # total ≈ 63 MB; detail=4 → threshold ≈ 15.8 MB: only holiday.mp4 and Videos survive as items.
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=4)
        top = {c["id"]: c for c in r["tree"]["children"]}
        self.assertIn("children", top["Videos"])
        self.assertEqual(top["Projects"]["kind"], "dir")  # 8 MB < threshold: folded (root keeps it visible)
        videos = top["Videos"]
        kinds = {c["id"]: c.get("kind") for c in videos["children"]}
        self.assertEqual(kinds, {"holiday.mp4": None, "__small_video": "group"})
        self.assertEqual(_total(r["tree"]), r["bytes"])

    def test_small_maps_keep_detail(self) -> None:
        # Default floors: a 63 MB folder is broken down to 64 KB, so the 200 KB pictures show one by one.
        r = self.scan()
        pics = _find(r["tree"], "Pictures")
        self.assertEqual(len(pics["children"]), 30)
        self.assertEqual(_total(r["tree"]), r["bytes"])

    def test_never_leaves_the_drive(self) -> None:
        from unittest import mock

        real_stat = os.stat
        other = str(self.root / "Videos")

        def fake_stat(path, *a, **kw):
            st = real_stat(path, *a, **kw)
            if str(path).endswith(other) or str(path) == other:
                return os.stat_result((st.st_mode, st.st_ino, st.st_dev + 1, *tuple(st)[3:10]))
            return st

        with mock.patch("core.space_map.os.stat", side_effect=fake_stat):
            r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        self.assertFalse(any(c["id"] == "Videos" for c in r["tree"]["children"]))
        self.assertEqual(r["other_drives"], 1)
        self.assertTrue(r["other_drive_examples"][0].endswith("Videos"))
        self.assertEqual(r["bytes"], _total(r["tree"]))

    def test_size_on_disk_for_sparse_and_cloud_files(self) -> None:
        from unittest import mock

        from core import fs_utils

        st = os.stat_result((0o100644, 0, 0, 1, 0, 0, 50 * MB, 0, 0, 0))
        self.assertEqual(fs_utils.size_on_disk("x", st), 50 * MB)  # plain file: listed size
        with mock.patch.object(fs_utils, "get_file_attributes", return_value=fs_utils.FILE_ATTRIBUTE_SPARSE_FILE), mock.patch.object(fs_utils, "_compressed_size", return_value=3 * MB):
            self.assertEqual(fs_utils.size_on_disk("x", st), 3 * MB)
        with mock.patch.object(fs_utils, "get_file_attributes", return_value=fs_utils.FILE_ATTRIBUTE_COMPRESSED), mock.patch.object(fs_utils, "_compressed_size", return_value=None):
            self.assertEqual(fs_utils.size_on_disk("x", st), 50 * MB)  # can't tell: listed size

    @unittest.skipIf(os.name == "nt", "symlink creation needs extra rights on Windows")
    def test_links_are_not_followed(self) -> None:
        os.symlink(self.root / "Videos", self.root / "Shortcut")
        r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        self.assertFalse(any(c["id"] == "Shortcut" for c in r["tree"]["children"]))
        self.assertEqual(r["links_skipped"], 1)

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs a non-root POSIX user")
    def test_unreadable_folders_are_counted(self) -> None:
        locked = self.root / "Locked"
        _file(locked / "secret.bin", 1 * MB)
        os.chmod(locked, 0)
        try:
            r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        finally:
            os.chmod(locked, 0o755)
        self.assertEqual(r["unreadable"], 1)
        self.assertTrue(r["unreadable_examples"][0].endswith("Locked"))

    def test_bad_roots(self) -> None:
        with self.assertRaises(ValueError):
            scan_space("relative/path")
        with self.assertRaises(ValueError):
            scan_space(self.root / "nope")

    def test_cancel(self) -> None:
        ev = threading.Event()
        ev.set()
        for i in range(600):
            _file(self.root / "Many" / f"f{i}.txt", 1)
        with self.assertRaises(Cancelled):
            scan_space(self.root, SpaceProgress(ev))

    def test_nothing_is_changed(self) -> None:
        before = {p: (p.stat().st_size, p.stat().st_mtime) for p in self.root.rglob("*") if p.is_file()}
        self.scan()
        after = {p: (p.stat().st_size, p.stat().st_mtime) for p in self.root.rglob("*") if p.is_file()}
        self.assertEqual(before, after)

    def test_drive_root_adds_free_and_unseen_space(self) -> None:
        anchor = Path(self.root.anchor)
        if not os.access(anchor, os.R_OK):
            self.skipTest("can't read the drive root")
        # Only check the shape on a tiny detail so the walk stays quick: cancel would hide it,
        # so map a folder and fake the drive check instead.
        from unittest import mock

        with mock.patch("core.space_map.shutil.disk_usage") as du, mock.patch.object(Path, "anchor", new=str(self.root)):
            du.return_value = type("D", (), {"total": 500 * MB, "used": 200 * MB, "free": 300 * MB})()
            r = self.scan(floor=1 * MB, min_floor=1 * MB, detail=1000)
        ids = {c["id"]: c for c in r["tree"]["children"]}
        self.assertEqual(ids["__free"]["value"], 300 * MB)
        self.assertEqual(ids["__unseen"]["value"], 200 * MB - r["bytes"])
        self.assertEqual(r["disk"]["free"], 300 * MB)


class JobTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.root = BASE / "disk"
        _file(self.root / "Projects" / "app" / "package.json", 1 * KB)
        _file(self.root / "Projects" / "app" / "node_modules" / "x.js", 4 * MB)
        _file(self.root / "Videos" / "a.mp4", 10 * MB)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_run_result_and_forget(self) -> None:
        jobs = SpaceJobs()
        jobs.start(str(self.root))
        jobs.wait(10)
        st = jobs.status()
        self.assertEqual((st["status"], st["has_result"]), ("done", True))
        self.assertGreaterEqual(st["progress"]["files"], 3)
        res = jobs.result()
        before = res["bytes"]
        jobs.forget_path(str(self.root / "Projects" / "app" / "node_modules"))
        app = _find(jobs.result()["tree"], "Projects", "app")
        self.assertFalse(any(c["id"] == "node_modules" for c in app["children"]))
        self.assertEqual(jobs.result()["bytes"], before - 4 * MB)
        self.assertEqual(_total(jobs.result()["tree"]), jobs.result()["bytes"])
        jobs.forget_path(str(BASE / "elsewhere"))  # outside the map: ignored
        jobs.forget_path(str(self.root / "No" / "Such"))

    def test_bad_start(self) -> None:
        with self.assertRaises(ValueError):
            SpaceJobs().start("not/absolute")


class SpaceHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        from core.storage import SweepStorage
        from web.server import create_server

        shutil.rmtree(BASE, ignore_errors=True)
        self.root = BASE / "disk"
        _file(self.root / "Music" / "song.flac", 3 * MB)
        storage = SweepStorage(data_dir=BASE / "data")
        self.httpd, self.ctx = create_server(storage=storage, script_path=Path("sweep.py"), port=0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(BASE, ignore_errors=True)

    def call(self, path: str, body: dict | None = None, token: bool = True) -> tuple[int, dict]:
        import http.client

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

    def test_scan_status_result(self) -> None:
        self.assertEqual(self.call("/api/space/scan", {"path": str(self.root)}, token=False)[0], 403)
        self.assertEqual(self.call("/api/space/scan", {"path": 3})[0], 400)
        self.assertEqual(self.call("/api/space/scan", {"path": "relative"})[0], 400)
        self.assertEqual(self.call("/api/space/result")[0], 404)
        code, data = self.call("/api/space/scan", {"path": str(self.root)})
        self.assertEqual(code, 200)
        for _ in range(200):
            _, st = self.call("/api/space/status")
            if st["job"]["status"] != "running":
                break
            time.sleep(0.03)
        self.assertEqual(st["job"]["status"], "done")
        code, res = self.call("/api/space/result")
        self.assertEqual(code, 200)
        self.assertEqual(res["bytes"], 3 * MB)
        self.assertEqual(_find(res["tree"], "Music", "song.flac")["category"], "audio")
        self.assertEqual(res["sep"], os.sep)
        self.assertTrue(any(c["id"] == "free" for c in res["categories"]))
        code, roots = self.call("/api/space/roots")
        self.assertEqual(code, 200)
        self.assertIsInstance(roots["roots"], list)


if __name__ == "__main__":
    unittest.main()
