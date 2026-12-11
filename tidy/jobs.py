"""Tidy service for the web UI and CLI: one background job at a time (scan, apply, undo,
recover), live progress, cancel, and the latest plan kept in memory."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from tidy.executor import ApplyProgress, DecisionError, apply_plan, recover_run, recycle_build_folders, undo_run
from tidy.folders import preset_folders, reference_roots, refusal_reason
from tidy.journal import MAX_UNDO_RUNS, TidyStore
from tidy.model import TIDY_MODES, Plan
from tidy.planner import ScanState, build_plan
from tidy.recyclebin import RecycleBin, default_bin
from tidy.walker import Cancelled


def tidy_bin_warning(count: int) -> str:
    noun = "file" if count == 1 else "files"
    return (
        f"Tidy recently moved {count:,} duplicate {noun} to the Recycle Bin. "
        "Emptying it means undo has to re-create them from the copies you kept, "
        "which only works while those copies are unchanged."
    )


class Busy(RuntimeError):
    pass


class TidyService:
    def __init__(
        self,
        db_path: Path,
        data_dir: Path,
        recycle_bin: RecycleBin | None = None,
        roots_provider: Callable[[], list[Path]] = reference_roots,
    ) -> None:
        self.store = TidyStore(db_path)
        self.bin = recycle_bin or default_bin(data_dir)
        self.roots_provider = roots_provider
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._job: dict[str, Any] = {"kind": None, "status": "idle"}
        self._scan_state: ScanState | None = None
        self._apply_prog: ApplyProgress | None = None
        self.plan: Plan | None = None
        # Anything still marked running belongs to a previous process that died.
        self.store.mark_stale_running_interrupted()

    # ---- job plumbing ----------------------------------------------------------
    def _start(self, kind: str, fn: Callable[[], Any], **meta: Any) -> dict[str, Any]:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise Busy("Tidy is already busy. Wait for it to finish or cancel it.")
            self._cancel.clear()
            self._job = {"kind": kind, "status": "running", "started": time.time(), "result": None, "error": None, **meta}

            def worker() -> None:
                try:
                    result = fn()
                    status = "done"
                except Cancelled:
                    result, status = None, "cancelled"
                except DecisionError as exc:
                    with self._lock:
                        self._job.update(status="error", error=str(exc))
                    return
                except Exception as exc:  # pragma: no cover - defensive boundary
                    with self._lock:
                        self._job.update(status="error", error=f"Something went wrong: {exc}")
                    return
                with self._lock:
                    if status == "done" and self._cancel.is_set() and kind in ("apply", "recycle_builds"):
                        status = "cancelled"
                    self._job.update(status=status, result=result)

            self._thread = threading.Thread(target=worker, daemon=True, name=f"CacheFlow-Tidy-{kind}")
            self._thread.start()
        return self.status()

    def wait(self, timeout: float | None = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def busy(self) -> bool:
        t = self._thread
        return t is not None and t.is_alive()

    # ---- actions ------------------------------------------------------------------
    def start_scan(self, folder: str, search_elsewhere: bool = True, mode: str = "both") -> dict[str, Any]:
        target = Path(folder.strip())
        why = refusal_reason(target)
        if why:
            raise DecisionError(why)
        if mode not in TIDY_MODES:
            raise DecisionError("Choose what Tidy should do: duplicates, sorting, or both.")
        if mode == "sort":
            search_elsewhere = False
        state = ScanState()
        self._scan_state = state

        def run() -> dict[str, Any]:
            roots = self.roots_provider() if search_elsewhere else None
            plan = build_plan(target, self.store, roots, state, self._cancel, mode=mode)
            self.plan = plan
            return {"plan_id": plan.id}

        return self._start("scan", run, folder=str(target), search_elsewhere=search_elsewhere, mode=mode)

    def start_apply(self, plan_id: str, decisions: dict[str, Any] | None) -> dict[str, Any]:
        plan = self.plan
        if plan is None or plan.id != plan_id:
            raise DecisionError("That scan is out of date. Scan again before applying.")
        prog = ApplyProgress()
        self._apply_prog = prog

        def run() -> dict[str, Any]:
            run_id = apply_plan(plan, decisions, self.store, self.bin, prog, self._cancel)
            self.plan = None  # a plan is applied at most once
            return {"run_id": run_id, "run": self.store.run(run_id)}

        return self._start("apply", run, plan_id=plan_id)

    def start_undo(self, run_id: int) -> dict[str, Any]:
        if run_id not in self.store.undoable_run_ids():
            raise DecisionError(f"Only the last {MAX_UNDO_RUNS} runs can be undone, and each only once.")
        prog = ApplyProgress()
        self._apply_prog = prog

        def run() -> dict[str, Any]:
            counts = undo_run(run_id, self.store, self.bin, prog)
            return {"run_id": run_id, "counts": counts, "run": self.store.run(run_id)}

        return self._start("undo", run, run_id=run_id)

    def start_recycle_builds(self, paths: list[str], idle_days: int) -> dict[str, Any]:
        """Explorer: send build folders to the Recycle Bin as one undoable run."""
        if not paths:
            raise DecisionError("Choose at least one build folder.")
        prog = ApplyProgress()
        self._apply_prog = prog

        def run() -> dict[str, Any]:
            run_id = recycle_build_folders(paths, self.store, self.bin, idle_days, None, prog, self._cancel)
            return {"run_id": run_id, "run": self.run_detail(run_id)}

        return self._start("recycle_builds", run, count=len(paths))

    def start_recover(self, run_id: int, action: str) -> dict[str, Any]:
        prog = ApplyProgress()
        self._apply_prog = prog

        def run() -> dict[str, Any]:
            summary = recover_run(run_id, action, self.store, self.bin, prog)
            return {"run_id": run_id, "action": action, "summary": summary, "run": self.store.run(run_id)}

        return self._start("recover", run, run_id=run_id, action=action)

    def discard_plan(self) -> None:
        if not self.busy:
            self.plan = None

    # ---- read models ---------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        with self._lock:
            job = dict(self._job)
        if job.get("kind") == "scan" and self._scan_state is not None:
            job["progress"] = self._scan_state.snapshot()
        elif job.get("kind") in ("apply", "undo", "recover", "recycle_builds") and self._apply_prog is not None:
            job["progress"] = self._apply_prog.snapshot()
        return job

    def state(self) -> dict[str, Any]:
        return {
            "presets": preset_folders(),
            "bin_label": self.bin.label,
            "job": self.status(),
            "plan": self.plan.to_dict() if self.plan else None,
            "runs": self.store.runs(),
            "interrupted": self.store.interrupted_runs(),
            "max_undo_runs": MAX_UNDO_RUNS,
            "undoable_recycled": self.store.undoable_recycled_count(),
        }

    def run_detail(self, run_id: int) -> dict[str, Any] | None:
        run = self.store.run(run_id)
        if run is None:
            return None
        run["ops"] = [o.to_dict() for o in self.store.ops(run_id)]
        run["can_undo"] = run_id in self.store.undoable_run_ids()
        return run
