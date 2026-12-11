"""Tidy: scanning, duplicate choice, apply, undo, Recycle Bin restore, crash recovery."""

from __future__ import annotations

import os
import shutil
import struct
import time
import unittest
from pathlib import Path
from unittest import mock

from tidy import hashing
from tidy.executor import DecisionError, apply_plan, recover_run, undo_run
from tidy.fsops import discard_own_temp
from tidy.folders import refusal_reason
from tidy.jobs import TidyService
from tidy.journal import INTERRUPTED, TidyStore
from tidy.planner import build_plan, looks_like_copy
from tidy.recyclebin import FolderRecycleBin, build_index, parse_index

BASE = Path(__file__).resolve().parent / "_tmp_tidy"


def write(p: Path, data: bytes, mtime: float | None = None) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


class TidyTestBase(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.dl = BASE / "User" / "Downloads"
        self.other = BASE / "User" / "Documents"
        self.dl.mkdir(parents=True)
        self.other.mkdir(parents=True)
        self.store = TidyStore(BASE / "tidy.db")
        self.bin = FolderRecycleBin(BASE / "bin")

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def plan(self, elsewhere: bool = True):
        roots = [BASE / "User"] if elsewhere else None
        return build_plan(self.dl, self.store, roots)

    def bin_items(self) -> list[str]:
        return sorted(n for n in os.listdir(self.bin.folder) if n.startswith("$R"))


class ScanAndPlanTests(TidyTestBase):
    def test_modes_choose_duplicates_sorting_or_both(self) -> None:
        write(self.dl / "report.pdf", b"A" * 9000, mtime=time.time() - 100)
        write(self.dl / "report (1).pdf", b"A" * 9000)
        write(self.dl / "photo.jpg", b"P" * 4000)
        write(self.other / "photo copy.jpg", b"P" * 4000)
        both = build_plan(self.dl, self.store, [BASE / "User"])
        self.assertEqual((both.mode, len(both.groups), len(both.moves)), ("both", 2, 3))
        dups = build_plan(self.dl, self.store, [BASE / "User"], mode="duplicates")
        self.assertEqual((dups.mode, len(dups.groups), dups.moves, dups.stats["move_count"]), ("duplicates", 2, [], 0))
        sort = build_plan(self.dl, self.store, [BASE / "User"], mode="sort")
        self.assertEqual((sort.mode, sort.groups, len(sort.moves)), ("sort", [], 3))
        self.assertFalse(sort.searched_elsewhere)  # sorting never looks outside the folder
        self.assertEqual(sort.stats["other_files_seen"], 0)
        self.assertEqual(sort.to_dict()["mode"], "sort")

    def test_sort_only_never_hashes(self) -> None:
        from unittest import mock

        write(self.dl / "a.txt", b"x" * 10)
        with mock.patch("tidy.planner.find_duplicate_sets") as find:
            plan = build_plan(self.dl, self.store, None, mode="sort")
        find.assert_not_called()
        self.assertEqual(len(plan.moves), 1)

    def test_copy_suffix_detection(self) -> None:
        for name in ("report (1).pdf", "report - Copy.pdf", "report - Copy (2).pdf", "Copy of report.pdf", "report_copy.pdf"):
            self.assertTrue(looks_like_copy(name), name)
        for name in ("report.pdf", "invoice 2025.pdf", "copyright.txt"):
            self.assertFalse(looks_like_copy(name), name)

    def test_duplicates_inside_target_keep_clean_name(self) -> None:
        write(self.dl / "report.pdf", b"A" * 9000, mtime=time.time() - 100)
        write(self.dl / "report (1).pdf", b"A" * 9000)
        write(self.dl / "other.pdf", b"B" * 9000)  # same size, different bytes
        plan = self.plan(elsewhere=False)
        self.assertEqual(len(plan.groups), 1)
        actions = {Path(f.path).name: f.action for f in plan.groups[0].files}
        self.assertEqual(actions, {"report.pdf": "keep", "report (1).pdf": "recycle"})
        self.assertIn("original name", plan.groups[0].keeper_reason)

    def test_copy_elsewhere_is_kept_and_never_recycled_by_default(self) -> None:
        write(self.other / "Tax.pdf", b"T" * 5000)
        write(self.other / "Old" / "Tax copy.pdf", b"T" * 5000)
        write(self.dl / "Tax.pdf", b"T" * 5000)
        plan = self.plan()
        self.assertEqual(len(plan.groups), 1)
        by_path = {f.path: f for f in plan.groups[0].files}
        self.assertEqual(by_path[str(self.dl / "Tax.pdf")].action, "recycle")
        outside = [f for f in plan.groups[0].files if not f.in_target]
        self.assertEqual(sorted(f.action for f in outside), ["keep", "leave"])
        self.assertIn("outside", plan.groups[0].keeper_reason)

    def test_groups_entirely_outside_target_are_ignored(self) -> None:
        write(self.other / "a.bin", b"x" * 3000)
        write(self.other / "b.bin", b"x" * 3000)
        write(self.dl / "c.bin", b"y" * 3000)
        self.assertEqual(self.plan().groups, [])

    def test_skips_hidden_partial_empty_and_hardlinks(self) -> None:
        write(self.dl / "movie.mp4.crdownload", b"p" * 100)
        write(self.dl / ".secret", b"s" * 100)
        write(self.dl / "empty.txt", b"")
        a = write(self.dl / "big.iso", b"z" * 7000)
        try:
            os.link(a, self.dl / "big-link.iso")
        except OSError:
            self.skipTest("hard links unsupported here")
        plan = self.plan(elsewhere=False)
        self.assertEqual(plan.groups, [], "hard links of one file are not duplicates")
        reasons = {Path(s.path).name: s.reason for s in plan.skipped}
        self.assertEqual(reasons["movie.mp4.crdownload"], "download still in progress")
        self.assertEqual(reasons[".secret"], "hidden file")
        self.assertEqual(reasons["empty.txt"], "empty file")
        self.assertFalse(any(m.name.endswith(".crdownload") for m in plan.moves))

    def test_moves_only_loose_root_files_with_collision_names(self) -> None:
        write(self.dl / "notes.txt", b"n" * 10)
        write(self.dl / "photo.JPG", b"j" * 11)
        write(self.dl / "setup.exe", b"e" * 12)
        write(self.dl / "mystery.xyz", b"?" * 13)
        write(self.dl / "Project" / "readme.md", b"r" * 14)  # inside a subfolder: untouched
        write(self.dl / "Documents" / "notes.txt", b"older")  # name clash in the category folder
        plan = self.plan(elsewhere=False)
        got = {m.name: (m.category, m.dest_name) for m in plan.moves}
        self.assertEqual(
            got,
            {
                "notes.txt": ("Documents", "notes (1).txt"),
                "photo.JPG": ("Images", "photo.JPG"),
                "setup.exe": ("Installers", "setup.exe"),
            },
        )

    def test_hash_cache_skips_rereading_unchanged_files(self) -> None:
        write(self.dl / "a.zip", b"q" * 20000)
        write(self.dl / "a (1).zip", b"q" * 20000)
        self.plan(elsewhere=False)
        if hashing.fingerprint(str(self.dl / "a.zip")).file_id == 0:
            self.skipTest("no stable file ids on this filesystem")
        with mock.patch.object(hashing, "full_hash", side_effect=AssertionError("re-read")):
            plan = self.plan(elsewhere=False)
        self.assertEqual(len(plan.groups), 1)
        self.assertEqual(plan.stats["cache_hits"], 2)


class ApplyUndoTests(TidyTestBase):
    def test_apply_then_undo_round_trip(self) -> None:
        write(self.dl / "report.pdf", b"R" * 6000)
        write(self.dl / "report (1).pdf", b"R" * 6000)
        write(self.dl / "song.mp3", b"m" * 100)
        plan = self.plan(elsewhere=False)
        run_id = apply_plan(plan, None, self.store, self.bin)
        self.assertFalse((self.dl / "report (1).pdf").exists())
        self.assertTrue((self.dl / "Documents" / "report.pdf").exists())
        self.assertTrue((self.dl / "Media" / "song.mp3").exists())
        self.assertEqual(len(self.bin_items()), 1)
        self.assertEqual(self.store.run(run_id)["status"], "done")
        self.assertEqual(self.store.undoable_recycled_count(), 1)

        counts = undo_run(run_id, self.store, self.bin)
        self.assertEqual(counts["problems"], 0)
        self.assertEqual(sorted(os.listdir(self.dl)), ["report (1).pdf", "report.pdf", "song.mp3"])
        self.assertEqual(self.bin_items(), [])
        self.assertEqual([n for n in os.listdir(self.bin.folder) if n.startswith("$I")], [])
        self.assertEqual(self.store.run(run_id)["status"], "undone")
        with self.assertRaises(DecisionError):
            undo_run(run_id, self.store, self.bin)

    def test_undo_after_bin_emptied_recreates_from_keeper(self) -> None:
        data = os.urandom(50_000)
        write(self.other / "keep.bin", data)
        write(self.dl / "keep.bin", data)
        plan = self.plan()
        run_id = apply_plan(plan, None, self.store, self.bin)
        shutil.rmtree(self.bin.folder)  # the user empties the Recycle Bin
        self.bin.folder.mkdir()
        undo_run(run_id, self.store, self.bin)
        self.assertEqual((self.dl / "keep.bin").read_bytes(), data)
        op = next(o for o in self.store.ops(run_id) if o.kind == "recycle")
        self.assertEqual(op.undo_state, "recreated")
        self.assertEqual([n for n in os.listdir(self.dl) if n.startswith(".cf-")], [])

    def test_undo_refuses_to_recreate_from_an_edited_keeper(self) -> None:
        write(self.other / "k.bin", b"k" * 4000)
        write(self.dl / "k.bin", b"k" * 4000)
        run_id = apply_plan(self.plan(), None, self.store, self.bin)
        shutil.rmtree(self.bin.folder)
        self.bin.folder.mkdir()
        write(self.other / "k.bin", b"edited" * 10)
        undo_run(run_id, self.store, self.bin)
        self.assertFalse((self.dl / "k.bin").exists())
        op = next(o for o in self.store.ops(run_id) if o.kind == "recycle")
        self.assertEqual(op.undo_state, "lost")
        self.assertEqual(self.store.run(run_id)["status"], "undo_partial")

    def test_undo_never_overwrites_a_file_now_at_the_original_path(self) -> None:
        write(self.dl / "a.txt", b"1" * 50)
        write(self.dl / "a (1).txt", b"1" * 50)
        run_id = apply_plan(self.plan(elsewhere=False), None, self.store, self.bin)
        write(self.dl / "a (1).txt", b"a new file the user made")
        undo_run(run_id, self.store, self.bin)
        self.assertEqual((self.dl / "a (1).txt").read_bytes(), b"a new file the user made")
        self.assertEqual((self.dl / "a (1) (restored).txt").read_bytes(), b"1" * 50)

    def test_file_changed_after_scan_is_skipped(self) -> None:
        write(self.dl / "x.pdf", b"x" * 3000)
        dup = write(self.dl / "x (1).pdf", b"x" * 3000)
        plan = self.plan(elsewhere=False)
        write(dup, b"y" * 3001)
        run_id = apply_plan(plan, None, self.store, self.bin)
        self.assertTrue(dup.exists())
        op = next(o for o in self.store.ops(run_id) if o.kind == "recycle")
        self.assertEqual(op.state, "skipped")
        self.assertEqual(self.store.run(run_id)["status"], "partial")

    def test_changed_keeper_protects_the_duplicate(self) -> None:
        keeper = write(self.other / "z.pdf", b"z" * 3000)
        write(self.dl / "z.pdf", b"z" * 3000)
        plan = self.plan()
        write(keeper, b"edited")
        run_id = apply_plan(plan, None, self.store, self.bin)
        self.assertTrue((self.dl / "Documents" / "z.pdf").exists() or (self.dl / "z.pdf").exists())
        self.assertEqual(self.bin_items(), [])
        op = next(o for o in self.store.ops(run_id) if o.kind == "recycle")
        self.assertIn("kept changed", op.error or "")

    def test_user_can_keep_a_different_copy_and_it_still_gets_sorted(self) -> None:
        write(self.dl / "doc.pdf", b"d" * 700)
        write(self.dl / "doc (1).pdf", b"d" * 700)
        plan = self.plan(elsewhere=False)
        g = plan.groups[0]
        swap = {f.path: ("recycle" if f.action == "keep" else "keep") for f in g.files}
        apply_plan(plan, {"groups": {g.id: swap}}, self.store, self.bin)
        self.assertEqual(os.listdir(self.dl / "Documents"), ["doc (1).pdf"])

    def test_outside_copy_is_recycled_only_when_ticked(self) -> None:
        write(self.other / "a.bin", b"a" * 900)
        write(self.other / "Old" / "a.bin", b"a" * 900)
        write(self.dl / "a.bin", b"a" * 900)
        plan = self.plan()
        g = plan.groups[0]
        leave = next(f for f in g.files if f.action == "leave")
        apply_plan(plan, {"groups": {g.id: {leave.path: "recycle"}}}, self.store, self.bin)
        self.assertFalse(Path(leave.path).exists())
        self.assertEqual(len(self.bin_items()), 2)

    def test_invalid_decisions_are_rejected_before_anything_changes(self) -> None:
        write(self.dl / "q.pdf", b"q" * 700)
        write(self.dl / "q (1).pdf", b"q" * 700)
        plan = self.plan(elsewhere=False)
        g = plan.groups[0]
        with self.assertRaises(DecisionError):
            apply_plan(plan, {"groups": {g.id: {f.path: "keep" for f in g.files}}}, self.store, self.bin)
        with self.assertRaises(DecisionError):
            apply_plan(plan, {"groups": {"nope": {}}}, self.store, self.bin)
        self.assertEqual(self.store.runs(), [])
        self.assertTrue((self.dl / "q (1).pdf").exists())

    def test_name_taken_after_scan_gets_next_free_name(self) -> None:
        write(self.dl / "plan.pdf", b"p")
        plan = self.plan(elsewhere=False)
        write(self.dl / "Documents" / "plan.pdf", b"someone else's")
        apply_plan(plan, None, self.store, self.bin)
        self.assertEqual((self.dl / "Documents" / "plan.pdf").read_bytes(), b"someone else's")
        self.assertEqual((self.dl / "Documents" / "plan (1).pdf").read_bytes(), b"p")

    def test_undo_keeps_category_folder_that_gained_files(self) -> None:
        write(self.dl / "one.pdf", b"1")
        run_id = apply_plan(self.plan(elsewhere=False), None, self.store, self.bin)
        write(self.dl / "Documents" / "new.pdf", b"user saved this later")
        undo_run(run_id, self.store, self.bin)
        self.assertTrue((self.dl / "one.pdf").exists())
        self.assertTrue((self.dl / "Documents" / "new.pdf").exists())


class RecoveryTests(TidyTestBase):
    def _half_run(self) -> int:
        write(self.dl / "a.pdf", b"a" * 500)
        write(self.dl / "a (1).pdf", b"a" * 500)
        write(self.dl / "b.png", b"b" * 50)
        plan = self.plan(elsewhere=False)
        from tidy.executor import build_ops

        run_id = self.store.begin_run(plan.id, plan.target, build_ops(plan, None))
        # Crash after the recycle happened on disk but before it was journaled.
        self.bin.recycle(str(self.dl / "a (1).pdf"))
        return run_id

    def test_new_session_marks_crashed_run_interrupted(self) -> None:
        run_id = self._half_run()
        svc = TidyService(BASE / "tidy.db", BASE, recycle_bin=self.bin, roots_provider=lambda: [])
        self.assertEqual(svc.store.run(run_id)["status"], INTERRUPTED)
        self.assertEqual([r["id"] for r in svc.state()["interrupted"]], [run_id])

    def test_finish_interrupted_run(self) -> None:
        run_id = self._half_run()
        self.store.mark_stale_running_interrupted()
        recover_run(run_id, "finish", self.store, self.bin)
        self.assertTrue((self.dl / "Images" / "b.png").exists())
        self.assertTrue((self.dl / "Documents" / "a.pdf").exists())
        self.assertEqual(self.store.run(run_id)["status"], "done")

    def test_roll_back_interrupted_run(self) -> None:
        run_id = self._half_run()
        self.store.mark_stale_running_interrupted()
        recover_run(run_id, "rollback", self.store, self.bin)
        self.assertEqual(sorted(os.listdir(self.dl)), ["a (1).pdf", "a.pdf", "b.png"])
        self.assertEqual(self.bin_items(), [])


class ServiceTests(TidyTestBase):
    def test_background_scan_apply_undo(self) -> None:
        write(self.dl / "f.pdf", b"f" * 800)
        write(self.dl / "f (1).pdf", b"f" * 800)
        svc = TidyService(BASE / "tidy.db", BASE, recycle_bin=self.bin, roots_provider=lambda: [BASE / "User"])
        svc.start_scan(str(self.dl))
        svc.wait(10)
        st = svc.state()
        self.assertEqual(st["job"]["status"], "done")
        self.assertEqual(st["plan"]["stats"]["recycle_count"], 1)
        svc.start_apply(st["plan"]["id"], None)
        svc.wait(10)
        run_id = svc.status()["result"]["run_id"]
        self.assertIsNone(svc.plan, "a plan is applied at most once")
        self.assertEqual(svc.state()["undoable_recycled"], 1)
        svc.start_undo(run_id)
        svc.wait(10)
        self.assertEqual(svc.status()["status"], "done")
        self.assertTrue((self.dl / "f (1).pdf").exists())

    def test_refuses_drive_root_and_missing_folder(self) -> None:
        self.assertIsNotNone(refusal_reason(Path(os.path.abspath(os.sep))))
        self.assertIsNotNone(refusal_reason(BASE / "nope"))
        self.assertIsNone(refusal_reason(self.dl))


class HashCacheTests(unittest.TestCase):
    def test_full_size_ntfs_ids_round_trip(self) -> None:
        # NTFS file ids and volume serials use all 64 bits; SQLite INTEGER is signed.
        from tidy.model import Fingerprint

        shutil.rmtree(BASE, ignore_errors=True)
        BASE.mkdir(parents=True)
        try:
            store = TidyStore(BASE / "t.db")
            fp = Fingerprint(size=10, mtime_ns=2**62, file_id=2**64 - 7, volume=2**63 + 5)
            store.store_hashes([(fp, "s", "h")])
            self.assertEqual(store.cached_hashes([fp]), {fp: ("s", "h")})
        finally:
            shutil.rmtree(BASE, ignore_errors=True)


class FormatTests(unittest.TestCase):
    def test_index_v2_round_trip(self) -> None:
        raw = build_index(r"C:\Users\you\Downloads\a (1).pdf", 1234, 1_700_000_000.5)
        name, size, when = parse_index(raw)  # type: ignore[misc]
        self.assertEqual((name, size), (r"C:\Users\you\Downloads\a (1).pdf", 1234))
        self.assertAlmostEqual(when, 1_700_000_000.5, places=3)

    def test_index_v1_is_read(self) -> None:
        path = r"D:\old\file.txt"
        raw = struct.pack("<qqq", 1, 42, 133_000_000_000_000_000) + path.encode("utf-16-le").ljust(520, b"\x00")
        self.assertEqual(parse_index(raw)[:2], (path, 42))  # type: ignore[index]

    def test_garbage_index_is_ignored(self) -> None:
        self.assertIsNone(parse_index(b"\x07" * 40))
        self.assertIsNone(parse_index(b""))

    def test_own_temp_cleanup_refuses_other_files(self) -> None:
        with self.assertRaises(ValueError):
            discard_own_temp(Path("C:/Users/you/Downloads/report.pdf"))
        with self.assertRaises(ValueError):
            discard_own_temp(Path(".cf-x-zz.part"))


if __name__ == "__main__":
    unittest.main()
