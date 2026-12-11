"""Entry point of the installed CacheFlow.exe (and `python cacheflow_app.py`).

With no arguments it opens CacheFlow in its own window. Any arguments go to the usual CLI,
which is also how the short-lived elevated worker for admin-only caches is started.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def _fix_streams() -> None:
    # A windowed .exe has no console: print() would fail on a missing stdout.
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _script_path() -> Path:
    # Frozen: the .exe is its own "script" (the elevated worker re-runs it with --exec-plan).
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve()


def main() -> int:
    _fix_streams()
    argv = sys.argv[1:]
    from core.storage import SweepStorage

    if argv[:1] == ["--self-test"]:
        from web.app_window import self_test

        out = Path(argv[1]) if len(argv) > 1 else Path("cacheflow-self-test.json")
        return self_test(SweepStorage(), _script_path(), out)
    if argv:
        from cli.commands import run_cli

        return run_cli(argv, script_path=_script_path())
    from web.app_window import run_app

    return run_app(SweepStorage(), _script_path())


if __name__ == "__main__":
    raise SystemExit(main())
