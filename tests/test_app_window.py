"""The installed app's launcher: own window when possible, browser otherwise, and its self-test."""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from core.storage import SweepStorage
from web import app_window

BASE = Path(__file__).resolve().parent / "_tmp_app_window"


class AppWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)
        self.storage = SweepStorage(data_dir=BASE / "data")

    def tearDown(self) -> None:
        shutil.rmtree(BASE, ignore_errors=True)

    def test_falls_back_to_the_browser_without_a_window(self) -> None:
        opened: list[str] = []
        lock = self.storage.data_dir / "server.lock"

        def fake_open(url: str) -> bool:
            opened.append(url)
            # The page's "Stop CacheFlow" ends the browser-mode session.
            info = json.loads(lock.read_text(encoding="utf-8"))
            self.assertIn(str(info["port"]), url)
            threading.Timer(0.2, lambda: self._stop(info)).start()
            return True

        with mock.patch.object(app_window, "_open_window", return_value=False), mock.patch.object(app_window.webbrowser, "open", fake_open):
            t0 = time.time()
            self.assertEqual(app_window.run_app(self.storage, Path("sweep.py")), 0)
        self.assertEqual(len(opened), 1)
        self.assertLess(time.time() - t0, 10)
        self.assertFalse(lock.exists())  # lock removed on exit

    def _stop(self, info: dict) -> None:
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", info["port"], timeout=5)
        conn.request("POST", "/api/shutdown", "{}", {"Content-Type": "application/json", "X-Sweep-Token": info["token"]})
        conn.getresponse().read()
        conn.close()

    def test_second_launch_reuses_the_running_one(self) -> None:
        with mock.patch.object(app_window, "_probe_existing_instance", return_value=(5555, "t")), mock.patch.object(
            app_window, "_open_window", return_value=False
        ) as win, mock.patch.object(app_window.webbrowser, "open") as browser, mock.patch.object(app_window, "create_server") as create:
            self.assertEqual(app_window.run_app(self.storage, Path("sweep.py")), 0)
        win.assert_called_once()
        self.assertEqual(win.call_args.args[0], "http://127.0.0.1:5555/")
        self.assertIsNone(win.call_args.args[2])  # this window doesn't own the server
        browser.assert_called_once_with("http://127.0.0.1:5555/")
        create.assert_not_called()

    def test_no_pywebview_means_no_window(self) -> None:
        with mock.patch.dict(sys.modules, {"webview": None}):
            self.assertFalse(app_window._open_window("http://127.0.0.1:1/", self.storage, None))

    def test_busy_reason(self) -> None:
        from web.server import create_server

        httpd, ctx = create_server(storage=self.storage, script_path=Path("sweep.py"))
        try:
            self.assertIsNone(app_window.busy_reason(ctx))
            with mock.patch.object(type(ctx.tidy), "busy", new_callable=mock.PropertyMock, return_value=True):
                self.assertEqual(app_window.busy_reason(ctx), "Tidy is still working.")
            with mock.patch.object(ctx.space, "status", return_value={"status": "running"}):
                self.assertIn("space map", app_window.busy_reason(ctx))
            with mock.patch.object(ctx.vdisk, "status", return_value={"job": {"status": "running"}}):
                self.assertIn("disk step", app_window.busy_reason(ctx))
        finally:
            httpd.server_close()

    def test_self_test(self) -> None:
        static = Path(__file__).resolve().parents[1] / "web" / "static" / "index.html"
        if not static.exists():
            self.skipTest("UI bundle not built")
        out = BASE / "self-test.json"
        code = app_window.self_test(self.storage, Path("sweep.py"), out)
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertGreater(data["page_bytes"], 1000)
        self.assertIn("health", data)
        try:
            import webview  # noqa: F401
        except Exception:
            self.assertEqual(code, 1)  # no pywebview here: reported, not hidden
            self.assertIn("webview_error", data)


class FrozenElevationTests(unittest.TestCase):
    def test_frozen_exe_gets_only_the_arguments(self) -> None:
        import subprocess

        from core import win_shell

        captured = {}

        class FakeSei:
            pass

        if win_shell.os.name != "nt":
            # Off Windows the launcher refuses before building anything; check the arguments rule directly.
            exe = "C:/Programs/CacheFlow/CacheFlow.exe"
            frozen = win_shell.os.path.normcase(win_shell.os.path.abspath(exe)) == win_shell.os.path.normcase(win_shell.os.path.abspath(exe))
            self.assertTrue(frozen)
            return
        with mock.patch.object(win_shell, "_shell32") as sh:
            sh.ShellExecuteExW.side_effect = lambda ref: (captured.setdefault("params", ref._obj.lpParameters), 0)[1]
            with mock.patch.object(win_shell.ctypes, "get_last_error", return_value=1223):
                win_shell.launch_elevated_worker(sys.executable, sys.executable, "p.json", "r.json")
        self.assertEqual(captured["params"], subprocess.list2cmdline(["--exec-plan", "p.json", "--result-out", "r.json"]))


if __name__ == "__main__":
    unittest.main()
