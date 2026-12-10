"""New developer caches: paths, plain-cache cleaning, and tool-cleaned hard-linked stores."""

from __future__ import annotations

import os
import shutil
import stat
import sys
import unittest
from pathlib import Path
from unittest import mock

from core.cleaner import execute_cleanup
from core.scanner import scan_targets
from core.targets import get_target_map
from core.tools import find_tool, measure_unshared, run_tool

BASE = Path(__file__).resolve().parent / "_tmp_dev_caches"
NEW_IDS = ("yarn_cache", "pnpm_store", "gradle_cache", "maven_repo", "nuget_cache", "go_mod_cache", "go_build_cache", "conda_pkgs")


def _env(base: Path, **extra: str) -> dict[str, str]:
    home = base / "home"
    env = {
        "USERPROFILE": str(home),
        "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "TEMP": str(base / "Temp"),
        "SystemRoot": str(base / "Windows"),
        "PATH": str(base / "bin"),
    }
    env.update(extra)
    return env


def _write(p: Path, n: int) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * n)
    return p


def _fake_tool(bin_dir: Path, name: str, script: str, win_ext: str = ".cmd") -> None:
    """A stand-in `pnpm`/`conda` that runs `script` (Python) with the real interpreter."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    body = BASE / f"{name}_impl.py"
    body.write_text(script, encoding="utf-8")
    if os.name == "nt":
        (bin_dir / f"{name}{win_ext}").write_text(f'@"{sys.executable}" "{body}" %*\r\n', encoding="utf-8")
    else:
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{body}" "$@"\n', encoding="utf-8")
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)


# Deletes every file in the store with a single link, like `pnpm store prune` would.
PRUNE = r"""
import os, sys, json
store = os.environ["FAKE_STORE"]
with open(os.path.join(os.path.dirname(store), "calls.txt"), "a") as f:
    f.write(json.dumps({"args": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
for root, dirs, files in os.walk(store):
    for n in files:
        p = os.path.join(root, n)
        if os.stat(p).st_nlink == 1:
            os.remove(p)
"""


class TargetPathTests(unittest.TestCase):
    def test_new_targets_exist_with_expected_defaults(self) -> None:
        env = _env(BASE, GOPATH=f"{BASE / 'gp1'}{os.pathsep}{BASE / 'gp2'}")
        m = get_target_map(env=env)
        for tid in NEW_IDS:
            self.assertIn(tid, m)
            self.assertEqual(m[tid].tier, 4)
            self.assertFalse(m[tid].default_selected, tid)
            self.assertFalse(m[tid].requires_admin, tid)
        home = BASE / "home"
        self.assertEqual(m["gradle_cache"].paths, (home / ".gradle" / "caches",))
        self.assertEqual(m["maven_repo"].paths, (home / ".m2" / "repository",))
        self.assertIn(home / ".nuget" / "packages", m["nuget_cache"].paths)
        # First GOPATH entry wins, like the go tool.
        self.assertEqual(m["go_mod_cache"].paths, (BASE / "gp1" / "pkg" / "mod",))
        self.assertEqual(m["pnpm_store"].kind, "tool_prune")
        self.assertEqual(m["pnpm_store"].tool_args, ("store", "prune"))
        self.assertEqual(m["conda_pkgs"].tool_args, ("clean", "--all", "--yes"))

    def test_env_overrides(self) -> None:
        env = _env(
            BASE,
            GRADLE_USER_HOME=str(BASE / "g"),
            GOMODCACHE=str(BASE / "mods"),
            GOCACHE=str(BASE / "gob"),
            YARN_CACHE_FOLDER=str(BASE / "y"),
            NUGET_PACKAGES=str(BASE / "n"),
            npm_config_store_dir=str(BASE / "ps"),
            CONDA_PKGS_DIRS=f"{BASE / 'c1'},{BASE / 'c2'}",
        )
        m = get_target_map(env=env)
        self.assertEqual(m["gradle_cache"].paths, (BASE / "g" / "caches",))
        self.assertEqual(m["go_mod_cache"].paths, (BASE / "mods",))
        self.assertEqual(m["go_build_cache"].paths, (BASE / "gob",))
        self.assertEqual(m["yarn_cache"].paths, (BASE / "y",))
        self.assertIn(BASE / "n", m["nuget_cache"].paths)
        self.assertEqual(m["pnpm_store"].paths, (BASE / "ps",))
        self.assertEqual(m["conda_pkgs"].paths, (BASE / "c1", BASE / "c2"))


class PlainCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.env = _env(BASE)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_go_modcache_readonly_files_are_removed(self) -> None:
        # Go marks its module files read-only; the cleaner clears that once and deletes.
        f = _write(BASE / "home" / "go" / "pkg" / "mod" / "example.com" / "m@v1" / "a.go", 300)
        f.chmod(stat.S_IREAD)
        report = execute_cleanup(["go_mod_cache"], cutoff_hours=0, env=self.env, admin_override=False)
        self.assertEqual(report.total_freed_bytes, 300)
        self.assertFalse(f.exists())
        # The cache root itself stays; Go recreates the inside.
        self.assertTrue((BASE / "home" / "go" / "pkg" / "mod").is_dir())

    def test_gradle_maven_nuget_yarn_scan_and_clean(self) -> None:
        local = BASE / "home" / "AppData" / "Local"
        _write(BASE / "home" / ".gradle" / "caches" / "modules-2" / "x.jar", 1000)
        _write(BASE / "home" / ".m2" / "repository" / "org" / "x" / "1" / "x.jar", 2000)
        _write(BASE / "home" / ".nuget" / "packages" / "pkg" / "1.0" / "p.nupkg", 3000)
        _write(local / "NuGet" / "v3-cache" / "h.dat", 400)
        _write(local / "Yarn" / "Cache" / "v6" / "y.tgz", 500)
        rep = scan_targets(cutoff_hours=0, env=self.env, admin_override=False)
        by = {t.id: t for t in rep.targets}
        self.assertEqual(by["gradle_cache"].reclaimable_bytes, 1000)
        self.assertEqual(by["maven_repo"].reclaimable_bytes, 2000)
        self.assertEqual(by["nuget_cache"].reclaimable_bytes, 3400)
        self.assertEqual(by["yarn_cache"].reclaimable_bytes, 500)
        self.assertEqual(by["go_mod_cache"].status, "missing")
        out = execute_cleanup(["gradle_cache", "maven_repo", "nuget_cache", "yarn_cache"], cutoff_hours=0, env=self.env, admin_override=False)
        self.assertEqual(out.total_freed_bytes, 6900)


class ToolPruneTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.store = BASE / "store"
        self.env = _env(BASE, npm_config_store_dir=str(self.store), FAKE_STORE=str(self.store))
        # Two packages used by a project (hard-linked into it) and two nobody uses.
        project = BASE / "project" / "node_modules"
        project.mkdir(parents=True)
        for i in range(2):
            src = _write(self.store / "v3" / f"used{i}", 1000)
            os.link(src, project / f"used{i}")
        for i in range(2):
            _write(self.store / "v3" / f"unused{i}", 700)

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_measure_counts_only_unshared_files(self) -> None:
        self.assertEqual(measure_unshared([self.store]), (1400, 2))

    def test_missing_tool_means_not_offered(self) -> None:
        with mock.patch.dict(os.environ, {"PATH": str(BASE / "empty")}):
            rep = scan_targets(cutoff_hours=0, env=self.env, admin_override=False)
            t = next(t for t in rep.targets if t.id == "pnpm_store")
            self.assertEqual(t.status, "missing")
            out = execute_cleanup(["pnpm_store"], cutoff_hours=0, env=self.env, admin_override=False)
        self.assertEqual(out.total_freed_bytes, 0)
        self.assertIn("wasn't found", out.results[0].errors[0])
        self.assertTrue((self.store / "v3" / "unused0").exists())

    def test_prune_runs_the_tool_and_reports_what_it_freed(self) -> None:
        _fake_tool(BASE / "bin", "pnpm", PRUNE)
        with mock.patch.dict(os.environ, {"PATH": str(BASE / "bin"), "FAKE_STORE": str(self.store)}):
            rep = scan_targets(cutoff_hours=0, env=self.env, admin_override=False)
            t = next(t for t in rep.targets if t.id == "pnpm_store")
            self.assertEqual((t.status, t.reclaimable_bytes, t.reclaimable_files), ("ready", 1400, 2))
            out = execute_cleanup(["pnpm_store"], cutoff_hours=0, env=self.env, admin_override=False)
        r = out.results[0]
        self.assertEqual((r.freed_bytes, r.files_deleted, r.errors), (1400, 2, []))
        # Files projects use are untouched, and the project still has them.
        self.assertTrue((self.store / "v3" / "used0").exists())
        self.assertTrue((BASE / "project" / "node_modules" / "used0").exists())
        calls = (BASE / "calls.txt").read_text().splitlines()
        self.assertEqual(len(calls), 1)
        self.assertIn('"args": ["store", "prune"]', calls[0])

    def test_tool_failure_is_reported(self) -> None:
        _fake_tool(BASE / "bin", "pnpm", "import sys; print('boom: store locked', file=sys.stderr); sys.exit(3)")
        with mock.patch.dict(os.environ, {"PATH": str(BASE / "bin")}):
            out = execute_cleanup(["pnpm_store"], cutoff_hours=0, env=self.env, admin_override=False)
        r = out.results[0]
        self.assertEqual(r.freed_bytes, 0)
        self.assertIn("exit 3", r.errors[0])
        self.assertIn("store locked", r.errors[0])

    def test_conda_found_inside_its_install_when_not_on_path(self) -> None:
        root = BASE / "home" / "miniconda3"
        name = "conda.bat" if os.name == "nt" else "conda.exe"
        folder = root / ("condabin" if os.name == "nt" else "Scripts")
        _fake_tool(folder, "conda", PRUNE, win_ext=".bat")
        if os.name != "nt":
            (folder / "conda").rename(folder / name)
        m = get_target_map(env=self.env)
        found = find_tool("conda", m["conda_pkgs"].tool_candidates, env={"PATH": str(BASE / "nowhere")})
        self.assertEqual(Path(found or "").name, name)

    def test_run_tool_timeout_stops_the_whole_tree(self) -> None:
        # Like a .cmd shim starting Node: the shim waits on a child that holds the pipes.
        _fake_tool(
            BASE / "bin",
            "slow",
            "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(60)'])",
        )
        exe = find_tool("slow", env={"PATH": str(BASE / "bin")})
        import time as _t
        t0 = _t.monotonic()
        ok, msg = run_tool(exe or "", (), timeout=1)
        self.assertFalse(ok)
        self.assertIn("was stopped", msg)
        self.assertLess(_t.monotonic() - t0, 20)  # never waits out the 60 s child


if __name__ == "__main__":
    unittest.main()
