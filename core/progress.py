"""Live progress for cache scans and cleanups, read by the web UI while the work runs.

The scanner and cleaner call into a `Progress` when one is passed and behave exactly as
before when it isn't (the CLI and the old blocking endpoints pass none). Counters for the
target being worked on are plain attribute writes (cheap per file); lists and snapshots
are guarded by a lock.
"""

from __future__ import annotations

import threading
import time
from typing import Any


class Cancelled(Exception):
    """Raised inside a scan when the user cancels or a newer scan replaces it."""


class Progress:
    # Check the cancel flag every N files so a huge cache can still be stopped quickly.
    CANCEL_EVERY = 256

    def __init__(self, kind: str, total_targets: int = 0, cancel: threading.Event | None = None) -> None:
        self.kind = kind
        self.phase = "starting"
        self.message = ""
        self.total_targets = total_targets
        self.started = time.time()
        self._cancel = cancel
        self._lock = threading.Lock()
        self._done: list[dict[str, Any]] = []
        self._current: dict[str, Any] | None = None
        self._files = 0
        self._bytes = 0
        self._since_check = 0

    # ---- called by the worker --------------------------------------------------------
    def set_phase(self, phase: str, message: str = "") -> None:
        with self._lock:
            self.phase = phase
            self.message = message

    def set_total(self, n: int) -> None:
        with self._lock:
            self.total_targets = n

    def start_target(self, target_id: str, name: str, tier: int) -> None:
        self.check_cancel()
        with self._lock:
            self._current = {"id": target_id, "name": name, "tier": tier}
            self._files = 0
            self._bytes = 0

    def tick(self, files: int, size: int) -> None:
        """Running totals for the current target (files counted/deleted, bytes)."""
        self._files = files
        self._bytes = size
        self._since_check += 1
        if self._since_check >= self.CANCEL_EVERY:
            self._since_check = 0
            self.check_cancel()

    def finish_target(self, result: dict[str, Any]) -> None:
        with self._lock:
            self._done.append(result)
            self._current = None
            self._files = 0
            self._bytes = 0

    def check_cancel(self) -> None:
        if self._cancel is not None and self._cancel.is_set():
            raise Cancelled()

    # ---- called by the status endpoint -----------------------------------------------
    def snapshot(self, since: int = 0) -> dict[str, Any]:
        """Everything the UI needs; `since` skips finished targets it already has."""
        with self._lock:
            current = dict(self._current, files=self._files, bytes=self._bytes) if self._current else None
            done = self._done[since:] if since > 0 else list(self._done)
            return {
                "kind": self.kind,
                "phase": self.phase,
                "message": self.message,
                "total_targets": self.total_targets,
                "done_count": len(self._done),
                "done_from": since if since > 0 else 0,
                "done": done,
                "current": current,
                "elapsed": round(time.time() - self.started, 2),
            }
