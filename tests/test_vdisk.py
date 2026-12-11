"""Guided WSL / Docker disk shrinking: discovery, each step's checks, and the commands it runs."""

from __future__ import annotations

import json
import shutil
import unittest
from datetime import datetime
from pathlib import Path
from typing import Any

from core.vdisk import VDiskError, VDiskService, default_backup_path, diskpart_script, discover

BASE = Path(__file__).resolve().parent / "_tmp_vdisk"
# Fake disk files stay small: on Windows a truncated file is really written out.
GB = 2**20


class FakeSystem:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.distros: list[dict[str, Any]] = []
        self.running: list[str] | None = []
        self.procs: set[str] = set()
        self.tools = {"wsl.exe": "C:/Windows/System32/wsl.exe", "docker": "C:/Docker/docker.exe"}
        self.calls: list[list[str]] = []
        self.elevated: list[tuple[str, str]] = []
        self.results: dict[str, tuple[int, str]] = {}
        self.shrink_to: int | None = None
        self.elevate_ok = (True, None, 0)
        self.environ = {"LOCALAPPDATA": str(root / "LAD"), "APPDATA": str(root / "AD"), "USERPROFILE": str(root / "home")}

    def wsl_distros(self):
        return self.distros

    def running_distros(self):
        return self.running

    def process_names(self):
        return self.procs

    def which(self, name):
        return self.tools.get(name)

    def run(self, args, timeout):
        self.calls.append(args)
        key = " ".join(args[1:3])
        if args[1:2] == ["--export"]:
            Path(args[3]).write_bytes(b"tar")
        if args[1:2] == ["--shutdown"]:
            self.running = []
        return self.results.get(key, (0, f"ran {key}\n"))

    def run_elevated(self, exe, params, cwd):
        self.elevated.append((exe, params))
        script = params.split('/s "')[1].split('"')[0]
        log = params.split('> "')[1].split('"')[0]
        text = Path(script).read_text(encoding="utf-8")
        Path(log).write_text("DiskPart successfully compacted the virtual disk file.\n" + text, encoding="utf-8")
        vhd = text.split('file="')[1].split('"')[0]
        if self.shrink_to is not None:
            with open(vhd, "r+b") as fh:
                fh.truncate(self.shrink_to)
        return self.elevate_ok

    def env(self):
        return self.environ


def _vhd(path: Path, size: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.truncate(size)
    return path


class VDiskTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        BASE.mkdir(parents=True, exist_ok=True)
        self.sys = FakeSystem(BASE)
        self.ubuntu = _vhd(BASE / "pkgs" / "Ubuntu" / "LocalState" / "ext4.vhdx", 3 * GB)
        self.docker = _vhd(BASE / "LAD" / "Docker" / "wsl" / "disk" / "docker_data.vhdx", 5 * GB)
        self.sys.distros = [
            {"guid": "{a1}", "DistributionName": "Ubuntu", "BasePath": "\\\\?\\" + str(self.ubuntu.parent), "Version": 2},
            {"guid": "{a2}", "DistributionName": "Legacy", "BasePath": str(BASE / "legacy"), "Version": 1},
            {"guid": "{a3}", "DistributionName": "docker-desktop", "BasePath": str(BASE / "LAD" / "Docker" / "wsl" / "main"), "Version": 2},
            {"guid": "{a4}", "DistributionName": "Gone", "BasePath": str(BASE / "missing"), "Version": 2},
        ]
        self.svc = VDiskService(self.sys, work_dir=BASE / "work")

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def run_step(self, disk_id: str, step: str) -> dict:
        self.svc.start(disk_id, step)
        self.svc.wait(10)
        return self.svc.status()["job"]

    # ---- discovery
    def test_discovers_wsl2_and_docker_only(self) -> None:
        disks = discover(self.sys)
        self.assertEqual([(d.id, d.kind, d.name) for d in disks], [("wsl:{a1}", "wsl", "Ubuntu"), ("docker", "docker", "Docker Desktop data")])
        self.assertEqual(disks[0].size, 3 * GB)
        self.assertEqual(disks[0].path, str(self.ubuntu))  # \\?\ prefix dropped
        self.assertFalse(disks[0].sparse)

    def test_docker_moved_disk_from_settings(self) -> None:
        self.docker.unlink()
        moved = _vhd(BASE / "D" / "DockerDesktopWSL" / "disk" / "docker_data.vhdx", GB)
        (BASE / "AD" / "Docker").mkdir(parents=True)
        (BASE / "AD" / "Docker" / "settings-store.json").write_text(json.dumps({"CustomWslDistroDir": str(BASE / "D" / "DockerDesktopWSL")}))
        d = [x for x in discover(self.sys) if x.kind == "docker"][0]
        self.assertEqual(d.path, str(moved))

    def test_older_docker_layout(self) -> None:
        self.docker.unlink()
        old = _vhd(BASE / "LAD" / "Docker" / "wsl" / "data" / "ext4.vhdx", GB)
        self.assertEqual([x.path for x in discover(self.sys) if x.kind == "docker"], [str(old)])

    def test_state(self) -> None:
        st = self.svc.state()
        self.assertEqual(len(st["disks"]), 2)
        self.assertTrue(st["wsl_available"] and st["docker_cli"])
        self.assertFalse(st["docker_desktop_running"])
        self.assertIsNone(st["job"])

    # ---- the diskpart script
    def test_diskpart_script(self) -> None:
        self.assertEqual(
            diskpart_script(r"C:\x\ext4.vhdx"),
            'select vdisk file="C:\\x\\ext4.vhdx"\nattach vdisk readonly\ncompact vdisk\ndetach vdisk\nexit\n',
        )
        for bad in ['C:\\x"\\a.vhdx', "C:\\x\\a.vhd", "C:\\x\n\\a.vhdx"]:
            with self.assertRaises(VDiskError):
                diskpart_script(bad)

    # ---- compact
    def test_compact_runs_diskpart_elevated_and_measures(self) -> None:
        self.sys.shrink_to = 1 * GB
        job = self.run_step("wsl:{a1}", "compact")
        self.assertEqual(job["status"], "done", job)
        self.assertEqual(job["result"], {"before": 3 * GB, "after": 1 * GB, "saved": 2 * GB})
        exe, params = self.sys.elevated[0]
        self.assertTrue(params.startswith('/c diskpart /s "'))
        self.assertIn("compacted", "\n".join(job["log"]))
        self.assertEqual(list((BASE / "work").iterdir()), [])  # script and log cleaned up

    def test_compact_refuses_while_running(self) -> None:
        self.sys.running = ["Ubuntu"]
        with self.assertRaisesRegex(VDiskError, "still running \\(Ubuntu\\)"):
            self.svc.start("wsl:{a1}", "compact")
        self.sys.running = None
        with self.assertRaisesRegex(VDiskError, "Couldn't tell"):
            self.svc.start("wsl:{a1}", "compact")
        self.sys.running = []
        self.sys.procs = {"docker desktop.exe"}
        with self.assertRaisesRegex(VDiskError, "Quit Docker Desktop"):
            self.svc.start("docker", "compact")
        self.assertEqual(self.sys.elevated, [])

    def test_compact_refuses_sparse_disks(self) -> None:
        from unittest import mock

        with mock.patch("core.vdisk._is_sparse", return_value=True):
            with self.assertRaisesRegex(VDiskError, "sparse"):
                self.svc.start("wsl:{a1}", "compact")

    def test_admin_prompt_cancelled(self) -> None:
        self.sys.elevate_ok = (False, "The Windows admin prompt was cancelled, so nothing was changed.", None)
        job = self.run_step("docker", "compact")
        self.assertEqual(job["status"], "error")
        self.assertIn("cancelled", job["error"])

    def test_diskpart_error_exit(self) -> None:
        self.sys.elevate_ok = (True, None, 2)
        job = self.run_step("docker", "compact")
        self.assertEqual((job["status"], "exit 2" in job["error"]), ("error", True))

    # ---- shutdown
    def test_shutdown_needs_docker_quit_first(self) -> None:
        self.sys.procs = {"com.docker.backend.exe"}
        with self.assertRaisesRegex(VDiskError, "Quit Docker Desktop"):
            self.svc.start("wsl:{a1}", "shutdown")
        self.sys.procs = set()
        self.sys.running = ["Ubuntu"]
        job = self.run_step("wsl:{a1}", "shutdown")
        self.assertEqual(job["status"], "done")
        self.assertIn(["C:/Windows/System32/wsl.exe", "--shutdown"], self.sys.calls)
        self.assertEqual(job["result"], {"running": []})

    # ---- docker
    def test_prune_keeps_containers_and_volumes(self) -> None:
        self.sys.procs = {"docker desktop.exe"}
        job = self.run_step("docker", "prune")
        self.assertEqual(job["status"], "done")
        cmds = [c[1:] for c in self.sys.calls]
        self.assertEqual(cmds, [["image", "prune", "--all", "--force"], ["builder", "prune", "--all", "--force"]])
        flat = " ".join(" ".join(c) for c in self.sys.calls)
        self.assertNotIn("volume", flat)
        self.assertNotIn("system prune", flat)

    def test_prune_needs_docker_running(self) -> None:
        with self.assertRaisesRegex(VDiskError, "isn't running"):
            self.svc.start("docker", "prune")
        self.sys.procs = {"docker desktop.exe"}
        del self.sys.tools["docker"]
        with self.assertRaisesRegex(VDiskError, "wasn't found"):
            self.svc.start("docker", "prune")
        with self.assertRaisesRegex(VDiskError, "Docker's disk"):
            self.svc.start("wsl:{a1}", "prune")

    def test_prune_error(self) -> None:
        self.sys.procs = {"docker desktop.exe"}
        self.sys.results["image prune"] = (1, "Cannot connect to the Docker daemon")
        job = self.run_step("docker", "prune")
        self.assertEqual(job["status"], "error")
        self.assertIn("Cannot connect", "\n".join(job["log"]))

    def test_docker_usage(self) -> None:
        self.sys.procs = {"docker desktop.exe"}
        self.sys.results["system df"] = (0, "TYPE  TOTAL  ACTIVE  SIZE  RECLAIMABLE\nImages  12  3  8.1GB  6.2GB (76%)\n")
        job = self.run_step("docker", "docker_usage")
        self.assertIn("Images", job["result"]["table"])

    # ---- backup
    def test_export_backup(self) -> None:
        job = self.run_step("wsl:{a1}", "export")
        self.assertEqual(job["status"], "done", job)
        backup = Path(job["result"]["backup"])
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.parent, BASE / "home" / "Documents" / "CacheFlow backups")
        self.assertEqual(self.sys.calls[0][1:3], ["--export", "Ubuntu"])

    def test_export_only_for_wsl(self) -> None:
        with self.assertRaises(VDiskError):
            self.svc.start("docker", "export")

    def test_backup_name(self) -> None:
        p = default_backup_path({"USERPROFILE": "C:/Users/you"}, "Ubuntu-22.04", datetime(2026, 12, 11, 9, 5))
        self.assertEqual(p.name, "Ubuntu-22.04 2026-12-11 0905.tar")

    # ---- one at a time, unknown things
    def test_one_step_at_a_time_and_unknowns(self) -> None:
        with self.assertRaisesRegex(VDiskError, "isn't there"):
            self.svc.start("wsl:{zz}", "compact")
        with self.assertRaisesRegex(VDiskError, "Unknown step"):
            self.svc.start("docker", "rm -rf")
        import threading

        gate = threading.Event()
        orig = self.sys.run_elevated

        def slow(*a):
            gate.wait(5)
            return orig(*a)

        self.sys.run_elevated = slow
        self.svc.start("wsl:{a1}", "compact")
        with self.assertRaisesRegex(VDiskError, "still running"):
            self.svc.start("docker", "compact")
        gate.set()
        self.svc.wait(5)


class VDiskHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        import threading

        from core.storage import SweepStorage
        from web.server import create_server

        shutil.rmtree(BASE, ignore_errors=True)
        BASE.mkdir(parents=True, exist_ok=True)
        self.httpd, self.ctx = create_server(storage=SweepStorage(data_dir=BASE / "data"), script_path=Path("sweep.py"), port=0)
        self.sys = FakeSystem(BASE)
        _vhd(BASE / "LAD" / "Docker" / "wsl" / "disk" / "docker_data.vhdx", GB)
        self.ctx.vdisk.sys = self.sys
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(BASE, ignore_errors=True)

    def call(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.ctx.port, timeout=10)
        try:
            conn.request("POST" if body is not None else "GET", path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json", "X-Sweep-Token": self.ctx.token})
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_state_and_steps(self) -> None:
        code, st = self.call("/api/vdisk/state")
        self.assertEqual((code, [d["id"] for d in st["disks"]]), (200, ["docker"]))
        self.assertEqual(self.call("/api/vdisk/step", {"disk_id": 5, "step": "compact"})[0], 400)
        code, err = self.call("/api/vdisk/step", {"disk_id": "docker", "step": "prune"})
        self.assertEqual((code, "isn't running" in err["error"]), (409, True))
        code, data = self.call("/api/vdisk/step", {"disk_id": "docker", "step": "compact"})
        self.assertEqual(code, 200)
        self.ctx.vdisk.wait(5)
        code, st = self.call("/api/vdisk/status")
        self.assertEqual(st["job"]["status"], "done")


if __name__ == "__main__":
    unittest.main()
