"""Guided shrinking of WSL and Docker Desktop virtual disks (.vhdx).

WSL 2 distros and Docker Desktop keep their files in .vhdx disk files that grow as they're
used but never give space back by themselves. Getting it back takes a few steps, and here
each one runs only when you click it:

1. Free space inside the disk (Docker: remove unused images and build cache).
   WSL distros can be backed up first with `wsl --export`.
2. Stop WSL (`wsl --shutdown`) once Docker Desktop has been quit by you.
3. Compact the file with diskpart (`attach vdisk readonly` → `compact vdisk` → `detach`),
   behind a Windows admin prompt. diskpart works on every Windows edition.

Nothing here turns on WSL's "sparse" mode: it now needs an --allow-unsafe flag because it can
corrupt data. Disks that are already sparse are left alone (they can't be compacted).
Disk paths only ever come from WSL's registry entries and Docker's known locations; the API
takes a disk id, never a path.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Protocol

FILE_ATTRIBUTE_SPARSE_FILE = 0x200
DOCKER_PROCESSES = {"docker desktop.exe", "com.docker.backend.exe"}
CREATE_NO_WINDOW = 0x08000000
STEP_TIMEOUT = 60 * 60  # export and compact can take a while on big disks


class VDiskError(Exception):
    """A step that can't run right now; the message says why, in plain words."""


@dataclass
class VDisk:
    id: str
    kind: str  # "wsl" | "docker"
    name: str
    path: str
    size: int
    sparse: bool
    distro: str | None = None  # WSL distro name (for export)

    def as_dict(self) -> dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": self.name, "path": self.path, "size": self.size, "sparse": self.sparse, "distro": self.distro}


class System(Protocol):
    """What vdisk needs from Windows; tests swap in a fake."""

    def wsl_distros(self) -> list[dict[str, Any]]: ...
    def running_distros(self) -> list[str] | None: ...
    def process_names(self) -> set[str]: ...
    def which(self, name: str) -> str | None: ...
    def run(self, args: list[str], timeout: int) -> tuple[int, str]: ...
    def run_elevated(self, exe: str, params: str, cwd: str | None) -> tuple[bool, str | None, int | None]: ...
    def env(self) -> dict[str, str]: ...


def _decode(raw: bytes) -> str:
    # wsl.exe writes UTF-16LE; docker and diskpart write the console code page / UTF-8.
    if raw[:2] in (b"\xff\xfe",) or (len(raw) > 3 and raw[1:2] == b"\0" and raw[3:4] == b"\0"):
        try:
            return raw.decode("utf-16-le").lstrip("﻿")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "mbcs" if os.name == "nt" else "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("latin-1", errors="replace")


class WindowsSystem:
    def wsl_distros(self) -> list[dict[str, Any]]:
        if os.name != "nt":
            return []
        import winreg

        out: list[dict[str, Any]] = []
        try:
            root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss")
        except OSError:
            return out
        with root:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(root, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(root, sub) as k:
                        vals: dict[str, Any] = {}
                        for name in ("DistributionName", "BasePath", "Version", "VhdFileName"):
                            try:
                                vals[name] = winreg.QueryValueEx(k, name)[0]
                            except OSError:
                                pass
                        vals["guid"] = sub
                        out.append(vals)
                except OSError:
                    continue
        return out

    def running_distros(self) -> list[str] | None:
        exe = self.which("wsl.exe")
        if not exe:
            return None
        code, text = self.run([exe, "--list", "--running", "--quiet"], 30)
        if code == 0:
            return [line.strip() for line in text.splitlines() if line.strip()]
        # With nothing running, wsl.exe exits non-zero with a (translated) message. WSL 2's
        # VM process is the language-free tell: no VM, nothing running.
        procs = self.process_names()
        if not procs & {"vmmemwsl", "vmmemwsl.exe", "vmmem", "vmmem.exe"}:
            return []
        return None

    def process_names(self) -> set[str]:
        from core.win_shell import get_running_process_names

        return get_running_process_names()

    def which(self, name: str) -> str | None:
        return shutil.which(name)

    def run(self, args: list[str], timeout: int) -> tuple[int, str]:
        try:
            p = subprocess.run(
                args,
                capture_output=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
        except subprocess.TimeoutExpired:
            return (124, f"Stopped after {timeout // 60} minutes.")
        except OSError as exc:
            return (127, str(exc))
        return (p.returncode, (_decode(p.stdout) + _decode(p.stderr)).replace("\r\n", "\n").replace("\0", ""))

    def run_elevated(self, exe: str, params: str, cwd: str | None) -> tuple[bool, str | None, int | None]:
        from core.win_shell import run_elevated

        return run_elevated(exe, params, cwd, timeout_ms=STEP_TIMEOUT * 1000)

    def env(self) -> dict[str, str]:
        return dict(os.environ)


def _is_sparse(path: Path) -> bool:
    try:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & FILE_ATTRIBUTE_SPARSE_FILE)


def _size(path: Path) -> int:
    try:
        return int(path.stat().st_size)
    except OSError:
        return 0


def _docker_candidates(env: dict[str, str]) -> list[Path]:
    lad = env.get("LOCALAPPDATA")
    appdata = env.get("APPDATA")
    out: list[Path] = []
    # A data folder moved in Docker Desktop's settings (Resources › Advanced › Disk image location).
    for name in ("settings-store.json", "settings.json"):
        if not appdata:
            continue
        try:
            data = json.loads((Path(appdata) / "Docker" / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in ("CustomWslDistroDir", "customWslDistroDir", "dataFolder", "DataFolder"):
            v = data.get(key) if isinstance(data, dict) else None
            if isinstance(v, str) and v.strip():
                base = Path(v)
                out += [base / "disk" / "docker_data.vhdx", base / "DockerDesktopWSL" / "disk" / "docker_data.vhdx", base / "docker_data.vhdx"]
    if lad:
        out += [Path(lad) / "Docker" / "wsl" / "disk" / "docker_data.vhdx", Path(lad) / "Docker" / "wsl" / "data" / "ext4.vhdx"]
    return out


def discover(sys: System) -> list[VDisk]:
    """WSL 2 distro disks from WSL's registry entries, then Docker Desktop's data disk."""
    disks: list[VDisk] = []
    seen: set[str] = set()
    for d in sys.wsl_distros():
        name = str(d.get("DistributionName") or "")
        base = d.get("BasePath")
        if not name or not base or int(d.get("Version") or 2) != 2:
            continue  # WSL 1 distros have no virtual disk
        if name.lower().startswith("docker-desktop"):
            continue  # Docker's own system distro: its data disk is listed below
        base_s = str(base)
        if base_s.startswith("\\\\?\\"):
            base_s = base_s[4:]
        path = Path(base_s) / str(d.get("VhdFileName") or "ext4.vhdx")
        if not path.is_file() or str(path).lower() in seen:
            continue
        seen.add(str(path).lower())
        disks.append(VDisk(id=f"wsl:{d.get('guid') or name}", kind="wsl", name=name, path=str(path), size=_size(path), sparse=_is_sparse(path), distro=name))
    for path in _docker_candidates(sys.env()):
        if path.is_file() and str(path).lower() not in seen:
            seen.add(str(path).lower())
            disks.append(VDisk(id="docker", kind="docker", name="Docker Desktop data", path=str(path), size=_size(path), sparse=_is_sparse(path)))
            break
    return disks


def diskpart_script(path: str) -> str:
    if '"' in path or "\n" in path or not path.lower().endswith(".vhdx"):
        raise VDiskError("That disk path can't be used safely.")
    return f'select vdisk file="{path}"\nattach vdisk readonly\ncompact vdisk\ndetach vdisk\nexit\n'


def default_backup_path(env: dict[str, str], distro: str, now: datetime | None = None) -> Path:
    home = Path(env.get("USERPROFILE") or env.get("HOME") or tempfile.gettempdir())
    stamp = (now or datetime.now()).strftime("%Y-%m-%d %H%M")
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in distro)
    return home / "Documents" / "CacheFlow backups" / f"{safe} {stamp}.tar"


@dataclass
class StepJob:
    id: int
    disk_id: str
    step: str
    status: str = "running"  # running | done | error
    log: list[str] = field(default_factory=list)
    result: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    started: float = field(default_factory=time.time)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "disk_id": self.disk_id,
            "step": self.step,
            "status": self.status,
            "log": self.log[-200:],
            "result": self.result,
            "error": self.error,
            "elapsed": round(time.time() - self.started, 1),
        }


class VDiskService:
    """Lists the disks and runs one step at a time, each started by a click."""

    STEPS = ("docker_usage", "prune", "export", "shutdown", "compact")

    def __init__(self, system: System | None = None, work_dir: Path | None = None) -> None:
        self.sys: System = system or WindowsSystem()
        self.work_dir = work_dir or Path(tempfile.gettempdir()) / "CacheFlow-vdisk"
        self._lock = threading.Lock()
        self._job: StepJob | None = None
        self._thread: threading.Thread | None = None
        self._seq = 0

    # ---- read-only state
    def state(self) -> dict[str, Any]:
        disks = discover(self.sys)
        running = self.sys.running_distros()
        procs = self.sys.process_names()
        return {
            "disks": [d.as_dict() for d in disks],
            "wsl_available": self.sys.which("wsl.exe") is not None,
            "docker_cli": self.sys.which("docker") is not None,
            "docker_desktop_running": bool(procs & DOCKER_PROCESSES),
            "running_distros": running or [],
            "job": self.status()["job"],
        }

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"job": self._job.as_dict() if self._job else None}

    def _disk(self, disk_id: str) -> VDisk:
        for d in discover(self.sys):
            if d.id == disk_id:
                return d
        raise VDiskError("That disk isn't there any more. Refresh the list.")

    # ---- steps
    def start(self, disk_id: str, step: str) -> dict[str, Any]:
        if step not in self.STEPS:
            raise VDiskError("Unknown step.")
        disk = self._disk(disk_id)
        self._check(disk, step)
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise VDiskError("Another step is still running. Wait for it to finish.")
            self._seq += 1
            job = StepJob(id=self._seq, disk_id=disk_id, step=step)
            self._job = job
            fn: Callable[[VDisk, StepJob], None] = getattr(self, f"_step_{step}")

            def worker() -> None:
                try:
                    fn(disk, job)
                    status, error = "done", None
                except VDiskError as exc:
                    status, error = "error", str(exc)
                except Exception as exc:  # pragma: no cover - defensive boundary
                    status, error = "error", f"Something went wrong: {exc}"
                with self._lock:
                    job.status, job.error = status, error

            self._thread = threading.Thread(target=worker, daemon=True, name=f"CacheFlow-vdisk-{job.id}")
            self._thread.start()
            return job.as_dict()

    def wait(self, timeout: float | None = None) -> None:
        t = self._thread
        if t is not None:
            t.join(timeout)

    def _check(self, disk: VDisk, step: str) -> None:
        """Refuse a step up front, with the reason, when it can't work right now."""
        docker_up = bool(self.sys.process_names() & DOCKER_PROCESSES)
        if step in ("docker_usage", "prune"):
            if disk.kind != "docker":
                raise VDiskError("That step is for Docker's disk.")
            if not self.sys.which("docker"):
                raise VDiskError("The docker command wasn't found. Start Docker Desktop, then try again.")
            if not docker_up:
                raise VDiskError("Docker Desktop isn't running. Start it, then try again.")
        if step == "export":
            if disk.kind != "wsl" or not disk.distro:
                raise VDiskError("Backups are for WSL distros.")
            if not self.sys.which("wsl.exe"):
                raise VDiskError("wsl.exe wasn't found.")
        if step == "shutdown":
            if not self.sys.which("wsl.exe"):
                raise VDiskError("wsl.exe wasn't found.")
            if docker_up:
                raise VDiskError("Quit Docker Desktop first (right-click its icon by the clock, then Quit), so it isn't cut off mid-write.")
        if step == "compact":
            if disk.sparse:
                raise VDiskError("This disk is sparse: it gives space back by itself and can't be compacted.")
            if docker_up:
                raise VDiskError("Quit Docker Desktop first.")
            running = self.sys.running_distros()
            if running is None and self.sys.which("wsl.exe"):
                raise VDiskError("Couldn't tell whether WSL is running. Stop WSL first.")
            if running:
                raise VDiskError(f"WSL is still running ({', '.join(running)}). Stop WSL first.")
            diskpart_script(disk.path)  # raises on an unusable path

    def _log_output(self, job: StepJob, text: str) -> None:
        for line in text.splitlines():
            if line.strip():
                job.log.append(line.rstrip())

    def _step_docker_usage(self, disk: VDisk, job: StepJob) -> None:
        code, text = self.sys.run([self.sys.which("docker") or "docker", "system", "df"], 120)
        self._log_output(job, text)
        if code != 0:
            raise VDiskError("Docker didn't answer. Is Docker Desktop fully started?")
        job.result = {"table": text.strip()}

    def _step_prune(self, disk: VDisk, job: StepJob) -> None:
        docker = self.sys.which("docker") or "docker"
        # Images no container uses, and the build cache. Containers, volumes and networks stay.
        for args, label in (([docker, "image", "prune", "--all", "--force"], "Unused images"), ([docker, "builder", "prune", "--all", "--force"], "Build cache")):
            job.log.append(f"$ {' '.join(args[1:])}")
            code, text = self.sys.run(args, STEP_TIMEOUT)
            self._log_output(job, text)
            if code != 0:
                raise VDiskError(f"{label}: docker stopped with an error (exit {code}).")
        job.result = {"note": "Removed. The disk file only gets smaller after you compact it."}

    def _step_export(self, disk: VDisk, job: StepJob) -> None:
        target = default_backup_path(self.sys.env(), disk.distro or disk.name)
        target.parent.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(target.parent).free
        if free < disk.size:
            raise VDiskError(f"Not enough free space on that drive for a backup ({free // 2**30} GB free, the disk is {disk.size // 2**30} GB).")
        job.log.append(f"$ wsl --export {disk.distro} \"{target}\"")
        code, text = self.sys.run([self.sys.which("wsl.exe") or "wsl.exe", "--export", disk.distro or "", str(target)], STEP_TIMEOUT)
        self._log_output(job, text)
        if code != 0 or not target.is_file():
            raise VDiskError(f"The backup didn't finish (exit {code}).")
        job.result = {"backup": str(target), "size": _size(target)}

    def _step_shutdown(self, disk: VDisk, job: StepJob) -> None:
        job.log.append("$ wsl --shutdown")
        code, text = self.sys.run([self.sys.which("wsl.exe") or "wsl.exe", "--shutdown"], 120)
        self._log_output(job, text)
        if code != 0:
            raise VDiskError(f"WSL didn't stop (exit {code}).")
        for _ in range(20):
            running = self.sys.running_distros()
            if not running:
                break
            time.sleep(0.5)
        job.result = {"running": self.sys.running_distros() or []}

    def _step_compact(self, disk: VDisk, job: StepJob) -> None:
        before = _size(Path(disk.path))
        self.work_dir.mkdir(parents=True, exist_ok=True)
        script = self.work_dir / f"compact-{job.id}.txt"
        log = self.work_dir / f"compact-{job.id}.log"
        script.write_text(diskpart_script(disk.path), encoding="utf-8")
        job.log.append(f"diskpart: select vdisk file=\"{disk.path}\" › attach vdisk readonly › compact vdisk › detach vdisk")
        params = f'/c diskpart /s "{script}" > "{log}" 2>&1'
        ok, err, code = self.sys.run_elevated(os.environ.get("ComSpec", "cmd.exe"), params, str(self.work_dir))
        try:
            text = _decode(log.read_bytes()) if log.exists() else ""
        finally:
            for f in (script, log):
                try:
                    f.unlink()
                except OSError:
                    pass
        self._log_output(job, text)
        if not ok:
            raise VDiskError(err or "diskpart didn't run.")
        if code not in (0, None):
            raise VDiskError(f"diskpart reported a problem (exit {code}). Its output is in the log.")
        after = _size(Path(disk.path))
        job.result = {"before": before, "after": after, "saved": max(0, before - after)}
