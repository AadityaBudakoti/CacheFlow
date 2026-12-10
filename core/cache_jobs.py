"""Background cache scan / cleanup for the web UI, with live progress.

One job at a time. A new scan replaces a running scan (the user changed the age limit,
so the old numbers no longer matter). A cleanup never runs alongside a scan: starting one
stops the scan first. A running cleanup can't be cancelled or replaced, because files it
already deleted can't come back and the report must describe all of them.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any

from core.progress import Cancelled, Progress


class JobBusy(RuntimeError):
    pass


class CacheJobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._seq = 0
        self._job: dict[str, Any] = {"id": 0, "kind": None, "status": "idle"}
        self._progress: Progress | None = None

    # ---- plumbing ------------------------------------------------------------------
    def _running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _stop_scan_locked(self, timeout: float = 10.0) -> None:
        """Cancel a running scan and wait for its thread (lock is released while waiting)."""
        if not self._running() or self._job.get("kind") != "scan":
            return
        self._cancel.set()
        t = self._thread
        self._lock.release()
        try:
            if t is not None:
                t.join(timeout)
        finally:
            self._lock.acquire()
        if self._running():
            raise JobBusy("The previous scan is still stopping. Try again in a moment.")

    def _start(self, kind: str, fn: Callable[[Progress], Any], meta: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self._running():
                if self._job.get("kind") == "clean":
                    raise JobBusy("A cleanup is running. Wait for it to finish.")
                self._stop_scan_locked()
            cancel = threading.Event()
            self._cancel = cancel
            self._seq += 1
            job_id = self._seq
            progress = Progress(kind, cancel=cancel if kind == "scan" else None)
            self._progress = progress
            self._job = {
                "id": job_id,
                "kind": kind,
                "status": "running",
                "started": time.time(),
                "result": None,
                "error": None,
                **meta,
            }

            def worker() -> None:
                try:
                    result = fn(progress)
                    status, error = "done", None
                except Cancelled:
                    result, status, error = None, "cancelled", None
                except Exception as exc:  # pragma: no cover - defensive boundary
                    result, status, error = None, "error", f"Something went wrong: {exc}"
                with self._lock:
                    # A newer job may already own the slot; only update our own record.
                    if self._job.get("id") == job_id:
                        progress.set_phase(status)
                        self._job.update(status=status, result=result, error=error, finished=time.time())

            self._thread = threading.Thread(target=worker, daemon=True, name=f"CacheFlow-{kind}-{job_id}")
            self._thread.start()
            return self._status_locked(0)

    def _status_locked(self, since: int) -> dict[str, Any]:
        job = dict(self._job)
        if self._progress is not None and job.get("kind"):
            job["progress"] = self._progress.snapshot(since)
        # Results are only sent once the job is over; while running they're None anyway.
        return job

    # ---- public --------------------------------------------------------------------
    def start_scan(self, fn: Callable[[Progress], Any], **meta: Any) -> dict[str, Any]:
        return self._start("scan", fn, meta)

    def start_clean(self, fn: Callable[[Progress], Any], **meta: Any) -> dict[str, Any]:
        return self._start("clean", fn, meta)

    def cancel_scan(self) -> bool:
        with self._lock:
            if self._running() and self._job.get("kind") == "scan":
                self._cancel.set()
                return True
            return False

    def status(self, since: int = 0) -> dict[str, Any]:
        with self._lock:
            return self._status_locked(max(0, since))

    @property
    def busy(self) -> bool:
        return self._running()

    def wait(self, timeout: float | None = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)
