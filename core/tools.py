"""Package stores that must be cleaned by their own tool, not by deleting files.

pnpm and conda keep one central store and hard-link its files into every project or
environment that uses them. Deleting store files directly would free almost nothing (the
projects still hold the other links) and would leave the tool's store index pointing at
files that are gone. So for these targets CacheFlow:

* measures only files with a single link: files no project uses any more, which is
  what the tool's cleanup can actually free, and
* cleans by running the tool's own command (`pnpm store prune`, `conda clean --all`).

If the tool can't be found, the target is reported as not available rather than
cleaned some other way.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

from core.fs_utils import is_cloud_placeholder, is_reparse_or_symlink, safe_is_dir, to_long_path

TOOL_TIMEOUT_SEC = 15 * 60
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW


def find_tool(name: str, candidates: Iterable[Path] = (), env: Mapping[str, str] | None = None) -> str | None:
    """Return the tool's full path: PATH first (honouring PATHEXT), then known install spots."""
    environ = env if env is not None else os.environ
    found = shutil.which(name, path=environ.get("PATH") or environ.get("Path"))
    if found:
        return found
    for c in candidates:
        try:
            if c.is_file():
                return str(c)
        except OSError:
            continue
    return None


def iter_unshared_files(roots: Iterable[Path]) -> Iterator[tuple[str, int]]:
    """Yield (path, size) for files under `roots` that no project links to (link count 1).

    Uses os.stat per file: on Windows, DirEntry.stat() always reports st_nlink as 0.
    """
    for root in roots:
        if not safe_is_dir(root):
            continue
        stack = [to_long_path(root)]
        while stack:
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        try:
                            if is_reparse_or_symlink(entry):
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(to_long_path(entry.path))
                                continue
                            st = os.stat(entry.path, follow_symlinks=False)
                        except OSError:
                            continue
                        if is_cloud_placeholder(st) or st.st_nlink > 1:
                            continue
                        yield (entry.path, max(0, int(st.st_size)))
            except OSError:
                continue


def measure_unshared(roots: Iterable[Path]) -> tuple[int, int]:
    """(bytes, files) a store prune could free right now."""
    total = count = 0
    for _, size in iter_unshared_files(roots):
        total += size
        count += 1
    return total, count


def _kill_tree(proc: subprocess.Popen[str]) -> None:
    """Stop the tool and everything it started.

    pnpm on Windows is a .cmd shim that starts Node: killing only cmd.exe would leave
    Node holding the output pipes, and waiting for them would never end.
    """
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=30,
                creationflags=_NO_WINDOW,
            )
        else:
            os.killpg(proc.pid, 9)
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        proc.kill()
    except OSError:
        pass


def run_tool(
    exe: str, args: tuple[str, ...], cwd: str | None = None, timeout: int = TOOL_TIMEOUT_SEC
) -> tuple[bool, str]:
    """Run a fixed, allowlisted cleanup command without a console window.

    Arguments are constants from the target definition (never user input). Returns
    (ok, message) where message is the last few output lines when it fails. On timeout
    the whole process tree is stopped, so a hung tool can't hang CacheFlow.
    """
    label = f"{Path(exe).name} {' '.join(args)}".strip()
    try:
        proc = subprocess.Popen(
            [exe, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            cwd=cwd,
            creationflags=_NO_WINDOW,
            start_new_session=os.name != "nt",
        )
    except OSError as exc:
        return False, f"Couldn't run {Path(exe).name}: {exc}"
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        try:
            proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return False, f"{label} took longer than {max(1, timeout // 60)} minute(s) and was stopped."
    if proc.returncode != 0:
        tail = "\n".join((err or out or "").strip().splitlines()[-3:])
        return False, f"{label} failed (exit {proc.returncode}). {tail}".strip()
    return True, ""
