"""DiskSweep entrypoint with UTF-8 console reconfiguration."""

from __future__ import annotations

import sys
from pathlib import Path

from cli.commands import run_cli


def _configure_console_utf8() -> None:
    """Prevent UnicodeEncodeError on Windows cp1252 terminals."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except OSError:
                pass


def main() -> int:
    """Entrypoint for both `sweep` console script and `python sweep.py`."""
    _configure_console_utf8()
    return run_cli(sys.argv[1:], script_path=Path(__file__).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
