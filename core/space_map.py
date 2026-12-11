"""Space map: how much room each folder and file type takes, for the treemap. Read-only.

One walk of the chosen folder (or drive) builds a size tree. Nothing is opened, changed
or followed: links and junctions count as nothing, cloud-only files (OneDrive placeholders)
take no disk space so they're tallied apart, and folders that can't be read are counted.

To keep the result small enough for the browser, the tree is trimmed twice:
- while walking, a finished folder smaller than `FLOOR` becomes one leaf (its largest file
  type gives the colour), so the hundreds of thousands of tiny folders on a system drive
  never sit in memory together;
- at the end, anything smaller than 1/`DETAIL` of the total is folded the same way, and
  files below it are grouped per type ("1,204 smaller files").
Sizes are what files take on this drive: the listed size, except that sparse, compressed
and partly-downloaded cloud files count only the space they really use ("Size on disk").
The walk never leaves the drive it started on. Hard links are counted wherever they appear.
"""

from __future__ import annotations

import os
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.fs_utils import is_cloud_placeholder, is_reparse_or_symlink, size_on_disk, to_display_path, to_long_path
from core.progress import Cancelled
from core.readonly_audit import _classify_build_dir

FLOOR = 2 * 1024 * 1024  # 2 MB: at most this; smaller finished folders are folded while walking
MIN_FLOOR = 64 * 1024  # small maps (one project) keep detail down to 64 KB
DETAIL = 40_000  # keep items of at least total / DETAIL
CHECK_EVERY = 512

CATEGORIES: list[dict[str, str]] = [
    {"id": "video", "label": "Videos"},
    {"id": "image", "label": "Pictures"},
    {"id": "audio", "label": "Music and audio"},
    {"id": "doc", "label": "Documents"},
    {"id": "archive", "label": "Archives and installers"},
    {"id": "app", "label": "Apps and games"},
    {"id": "code", "label": "Code and build output"},
    {"id": "system", "label": "System and temp"},
    {"id": "other", "label": "Other files"},
    {"id": "free", "label": "Free space"},
]

_EXT: dict[str, str] = {}
for _cat, _exts in {
    "video": "mp4 mkv mov avi wmv webm m4v flv mpg mpeg ts m2ts 3gp vob",
    "image": "jpg jpeg png gif bmp tif tiff webp heic heif raw cr2 cr3 nef arw dng psd svg ico avif",
    "audio": "mp3 flac wav m4a aac ogg opus wma aiff alac mid midi",
    "doc": "pdf doc docx xls xlsx ppt pptx odt ods odp txt rtf md csv epub one pst ost",
    "archive": "zip 7z rar tar gz tgz bz2 xz zst iso img msi msix appx cab dmg",
    "app": "exe dll pak bundle assets uasset ucas utoc vpk bsa ba2 so dylib apk",
    "code": "js mjs cjs ts tsx jsx py pyc pyd java class jar c h cpp hpp cs rs go rb php o obj lib a pdb rlib rmeta node wasm map whl lock",
    "system": "sys tmp log etl dmp mdmp evtx db sqlite ldb blob dat bak old chk cache",
}.items():
    for _e in _exts.split():
        _EXT[_e] = _cat
# Directory names whose contents count as code/build output whatever the extension.
_CODE_DIRS = {"node_modules", "target", ".venv", "venv", "__pycache__", ".git", ".gradle", "obj"}


def category_of(name: str) -> str:
    dot = name.rfind(".")
    if dot <= 0:
        return "other"
    return _EXT.get(name[dot + 1 :].lower(), "other")


@dataclass
class _Dir:
    name: str
    path: str
    parent: _Dir | None
    in_code: bool
    size: int = 0
    count: int = 0
    big: list[tuple[str, int, str]] = field(default_factory=list)  # (name, size, category)
    small: dict[str, list[int]] = field(default_factory=dict)  # category -> [size, count]
    kids: list[Any] = field(default_factory=list)  # _Dir or a folded leaf dict
    cats: dict[str, int] = field(default_factory=dict)
    build: str | None = None


def _fold(d: _Dir) -> dict[str, Any]:
    """A folder too small to break down: one leaf with its largest type as the colour."""
    cat = max(d.cats.items(), key=lambda kv: kv[1])[0] if d.cats else "other"
    leaf: dict[str, Any] = {"id": d.name, "label": d.name, "value": d.size, "category": cat, "count": d.count, "kind": "dir"}
    if d.build:
        leaf["build"] = d.build
    return leaf


class SpaceProgress:
    def __init__(self, cancel: threading.Event | None = None) -> None:
        self.files = 0
        self.dirs = 0
        self.bytes = 0
        self.current = ""
        self.phase = "walking"
        self.started = time.time()
        self._cancel = cancel

    def check(self) -> None:
        if self._cancel is not None and self._cancel.is_set():
            raise Cancelled()

    def snapshot(self) -> dict[str, Any]:
        return {
            "files": self.files,
            "dirs": self.dirs,
            "bytes": self.bytes,
            "current": self.current,
            "phase": self.phase,
            "elapsed": round(time.time() - self.started, 1),
        }


def scan_space(
    root: str | Path, progress: SpaceProgress | None = None, detail: int = DETAIL, floor: int = FLOOR, min_floor: int = MIN_FLOOR
) -> dict[str, Any]:
    """Walk `root` and return the trimmed size tree plus totals."""
    prog = progress or SpaceProgress()
    root_path = Path(root)
    if not root_path.is_absolute():
        raise ValueError("Choose a full folder path.")
    if not root_path.is_dir():
        raise ValueError("That folder doesn't exist.")
    started = time.time()
    root_label = to_display_path(root_path).rstrip("\\/") or str(root_path)
    top = _Dir(name=root_label, path=str(root_path), parent=None, in_code=False)
    unreadable_examples: list[str] = []
    stack: list[tuple[_Dir, Any]] = [(top, None)]
    counters = {"unreadable": 0, "cloud_files": 0, "cloud_bytes": 0, "links": 0, "other_drives": 0}
    other_drive_examples: list[str] = []
    try:
        root_dev = os.stat(to_long_path(str(root_path))).st_dev
    except OSError:
        root_dev = None
    try:
        _walk(stack, prog, (min(min_floor, floor), floor, max(1, detail)), counters, unreadable_examples, root_dev, other_drive_examples)
    finally:
        # On cancel, close every directory handle still open (Windows keeps folders locked otherwise).
        for _, it in stack:
            if it is not None:
                try:
                    it.close()
                except Exception:  # pragma: no cover
                    pass
    unreadable = counters["unreadable"]
    cloud_files = counters["cloud_files"]
    cloud_bytes = counters["cloud_bytes"]
    links = counters["links"]

    prog.phase = "arranging"
    total = top.size
    threshold = max(min(min_floor, floor), total // max(1, detail))
    tree = _emit(top, threshold, is_root=True)
    disk: dict[str, int] | None = None
    if root_path.anchor and Path(root_path.anchor) == root_path:
        try:
            du = shutil.disk_usage(str(root_path))
            disk = {"total": int(du.total), "used": int(du.used), "free": int(du.free)}
        except OSError:
            disk = None
    if disk:
        # On a whole drive, show the rest of the disk too: free space, and space in use that
        # the walk couldn't see (system files, other users' folders, shadow copies).
        unseen = disk["used"] - total - cloud_bytes
        if unseen >= threshold:
            tree["children"].append({"id": "__unseen", "label": "Used, but not readable here", "value": unseen, "category": "system", "kind": "unseen"})
        if disk["free"] > 0:
            tree["children"].append({"id": "__free", "label": "Free space", "value": disk["free"], "category": "free", "kind": "free"})
    return {
        "root": str(root_path),
        "sep": os.sep,
        "tree": tree,
        "bytes": total,
        "files": top.count,
        "dirs": prog.dirs,
        "unreadable": unreadable,
        "unreadable_examples": unreadable_examples,
        "cloud_only": {"files": cloud_files, "bytes": cloud_bytes},
        "links_skipped": links,
        "other_drives": counters["other_drives"],
        "other_drive_examples": other_drive_examples,
        "disk": disk,
        "categories": CATEGORIES,
        "seconds": round(time.time() - started, 1),
    }


def _walk(
    stack: list[tuple[_Dir, Any]],
    prog: SpaceProgress,
    floors: tuple[int, int, int],
    counters: dict[str, int],
    unreadable_examples: list[str],
    root_dev: int | None = None,
    other_drive_examples: list[str] | None = None,
) -> None:
    """Iterative post-order walk: (dir, iterator over its entries, or None when not opened yet).

    The folding floor grows with what's been found so far (total / detail, between the two
    floors), so a small folder keeps its detail and a whole drive stays small in memory.
    """
    lo, hi, detail = floors
    since = 0
    floor = lo
    while stack:
        d, it = stack[-1]
        if it is None:
            try:
                it = os.scandir(to_long_path(d.path))
            except OSError:
                counters["unreadable"] += 1
                if len(unreadable_examples) < 5:
                    unreadable_examples.append(to_display_path(d.path))
                stack.pop()
                _finish(d, floor)
                continue
            stack[-1] = (d, it)
            prog.dirs += 1
            prog.current = to_display_path(d.path)
        descended = False
        try:
            for entry in it:
                since += 1
                if since >= CHECK_EVERY:
                    since = 0
                    prog.check()
                    floor = min(hi, max(lo, prog.bytes // detail))
                try:
                    st = entry.stat(follow_symlinks=False)
                    if is_reparse_or_symlink(entry, st):
                        counters["links"] += 1
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        child_path = os.path.join(d.path, entry.name)
                        # Stay on the drive being mapped: a folder that is really another
                        # drive (mounted there, or a cloud drive's folder) isn't counted here.
                        if root_dev is not None:
                            try:
                                dev = os.stat(to_long_path(child_path), follow_symlinks=False).st_dev
                            except OSError:
                                dev = root_dev
                            if dev != root_dev:
                                counters["other_drives"] += 1
                                if other_drive_examples is not None and len(other_drive_examples) < 5:
                                    other_drive_examples.append(to_display_path(child_path))
                                continue
                        build = _classify_build_dir(entry.name, Path(d.path), Path(child_path))
                        child = _Dir(
                            name=entry.name,
                            path=child_path,
                            parent=d,
                            in_code=d.in_code or entry.name.lower() in _CODE_DIRS or bool(build),
                            build=build,
                        )
                        stack.append((child, None))
                        descended = True
                        break
                    if is_cloud_placeholder(st):
                        counters["cloud_files"] += 1
                        counters["cloud_bytes"] += int(st.st_size)
                        continue
                    size = size_on_disk(os.path.join(d.path, entry.name), st)
                    cat = "code" if d.in_code else category_of(entry.name)
                    d.size += size
                    d.count += 1
                    d.cats[cat] = d.cats.get(cat, 0) + size
                    if size >= floor:
                        d.big.append((entry.name, size, cat))
                    else:
                        g = d.small.setdefault(cat, [0, 0])
                        g[0] += size
                        g[1] += 1
                    prog.files += 1
                    prog.bytes += size
                except OSError:
                    continue
        except OSError:
            counters["unreadable"] += 1
        if descended:
            continue
        try:
            it.close()
        except Exception:  # pragma: no cover
            pass
        stack.pop()
        _finish(d, floor)


def _finish(d: _Dir, floor: int) -> None:
    """Roll a finished folder into its parent, folding it when small."""
    p = d.parent
    if p is None:
        return
    p.size += d.size
    p.count += d.count
    for c, v in d.cats.items():
        p.cats[c] = p.cats.get(c, 0) + v
    if d.size <= 0:
        return  # empty folders draw nothing
    p.kids.append(_fold(d) if d.size < floor else d)
    # A big folder's file lists are no longer needed once emitted; keep them until then.


def _emit(d: _Dir, threshold: int, is_root: bool = False) -> dict[str, Any]:
    children: list[dict[str, Any]] = []
    small = {c: list(v) for c, v in d.small.items()}
    for name, size, cat in d.big:
        if size >= threshold:
            children.append({"id": name, "label": name, "value": size, "category": cat})
        else:
            g = small.setdefault(cat, [0, 0])
            g[0] += size
            g[1] += 1
    for k in d.kids:
        if isinstance(k, dict):
            if is_root or k["value"] >= threshold:
                children.append(k)
            else:
                g = small.setdefault(k["category"], [0, 0])
                g[0] += k["value"]
                g[1] += k["count"]
        elif k.size < threshold:
            leaf = _fold(k)
            if is_root or leaf["value"] >= threshold:
                children.append(leaf)
            else:
                g = small.setdefault(leaf["category"], [0, 0])
                g[0] += leaf["value"]
                g[1] += leaf["count"]
        else:
            children.append(_emit(k, threshold))
    for cat, (size, count) in small.items():
        if size > 0:
            children.append(
                {"id": f"__small_{cat}", "label": f"{count:,} smaller file{'s' if count != 1 else ''}", "value": size, "category": cat, "count": count, "kind": "group"}
            )
    node: dict[str, Any] = {"id": d.name, "label": d.name, "count": d.count, "children": children}
    if d.build:
        node["build"] = d.build
    return node


class SpaceJobs:
    """One space-map scan at a time; starting a new one stops the old one."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._cancel = threading.Event()
        self._seq = 0
        self._job: dict[str, Any] = {"id": 0, "status": "idle"}
        self._progress: SpaceProgress | None = None
        self._result: dict[str, Any] | None = None

    def _running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, root: str) -> dict[str, Any]:
        path = Path(root)
        if not path.is_absolute():
            raise ValueError("Choose a full folder path.")
        if not path.is_dir():
            raise ValueError("That folder doesn't exist.")
        with self._lock:
            if self._running():
                self._cancel.set()
                t = self._thread
                self._lock.release()
                try:
                    if t is not None:
                        t.join(10)
                finally:
                    self._lock.acquire()
            cancel = threading.Event()
            self._cancel = cancel
            self._seq += 1
            job_id = self._seq
            prog = SpaceProgress(cancel)
            self._progress = prog
            self._result = None
            self._job = {"id": job_id, "status": "running", "root": str(path), "error": None}

            def worker() -> None:
                try:
                    result = scan_space(path, prog)
                    status, error = "done", None
                except Cancelled:
                    result, status, error = None, "cancelled", None
                except Exception as exc:  # pragma: no cover - defensive boundary
                    result, status, error = None, "error", f"Something went wrong: {exc}"
                with self._lock:
                    if self._job.get("id") == job_id:
                        self._job.update(status=status, error=error)
                        self._result = result

            self._thread = threading.Thread(target=worker, daemon=True, name=f"CacheFlow-space-{job_id}")
            self._thread.start()
            return self._status_locked()

    def _status_locked(self) -> dict[str, Any]:
        job = dict(self._job)
        if self._progress is not None:
            job["progress"] = self._progress.snapshot()
        job["has_result"] = self._result is not None
        return job

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._status_locked()

    def result(self) -> dict[str, Any] | None:
        with self._lock:
            return self._result

    def cancel(self) -> bool:
        with self._lock:
            if self._running():
                self._cancel.set()
                return True
            return False

    def forget_path(self, path: str) -> None:
        """Drop a folder from the last result after it was moved to the Recycle Bin."""
        with self._lock:
            res = self._result
            if not res:
                return
            root = res["root"]
            rel = os.path.relpath(path, root) if os.path.isabs(path) else path
            if rel.startswith(".."):
                return
            parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
            chain = [res["tree"]]
            for name in parts:
                nxt = next((c for c in chain[-1].get("children") or [] if c.get("id") == name), None)
                if nxt is None:
                    return
                chain.append(nxt)
            gone = chain[-1]
            size = int(gone.get("value") or _size_of(gone))
            count = int(gone.get("count") or 0)
            parent = chain[-2]
            parent["children"] = [c for c in parent["children"] if c is not gone]
            for n in chain[:-1]:
                n["count"] = max(0, int(n.get("count") or 0) - count)
            res["bytes"] = max(0, res["bytes"] - size)
            res["files"] = max(0, res["files"] - count)

    def wait(self, timeout: float | None = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)


def _size_of(node: dict[str, Any]) -> int:
    if node.get("children"):
        return sum(_size_of(c) for c in node["children"])
    return int(node.get("value") or 0)


def space_roots(env: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """Places worth mapping: each fixed drive, then the user folder."""
    from core.win_shell import get_fixed_drives

    env = dict(os.environ if env is None else env)
    out: list[dict[str, Any]] = []
    for drive in get_fixed_drives():
        try:
            du = shutil.disk_usage(str(drive))
            out.append({"path": str(drive), "label": f"Drive {to_display_path(drive).rstrip(chr(92))}" if os.name == "nt" else str(drive), "kind": "drive", "total": int(du.total), "free": int(du.free)})
        except OSError:
            continue
    home = env.get("USERPROFILE") or env.get("HOME")
    if home and Path(home).is_dir():
        out.append({"path": home, "label": "Your user folder", "kind": "home"})
    return out
