"""'Add shortcut to desktop' from inside the installed app."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from core import desktop_shortcut as ds
from core.storage import SweepStorage
from web.server import create_server

ON_WINDOWS = os.name == "nt"


class DesktopShortcutTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_shortcut_test"
        shutil.rmtree(self.base, ignore_errors=True)
        self.desktop = self.base / "Desk töp with spaces"
        self.desktop.mkdir(parents=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)

    def test_not_offered_outside_the_installed_app(self) -> None:
        st = ds.status(exe=None, desktop=self.desktop)
        self.assertFalse(st["supported"])
        self.assertFalse(st["exists"])
        with self.assertRaises(ds.ShortcutError):
            ds.create(exe=None, desktop=self.desktop)

    def test_status_sees_an_existing_shortcut(self) -> None:
        exe = Path(sys.executable)
        self.assertFalse(ds.status(exe=exe, desktop=self.desktop)["exists"])
        (self.desktop / ds.SHORTCUT_NAME).write_bytes(b"x")
        st = ds.status(exe=exe, desktop=self.desktop)
        self.assertTrue(st["exists"])
        self.assertEqual(st["path"], str(self.desktop / ds.SHORTCUT_NAME))

    def test_existing_shortcut_is_not_replaced(self) -> None:
        lnk = self.desktop / ds.SHORTCUT_NAME
        lnk.write_bytes(b"theirs")
        st = ds.create(exe=Path(sys.executable), desktop=self.desktop)
        self.assertTrue(st["exists"])
        self.assertEqual(lnk.read_bytes(), b"theirs")

    def test_no_desktop_folder_is_a_clear_error(self) -> None:
        with self.assertRaises(ds.ShortcutError) as cm:
            ds.create(exe=Path(sys.executable), desktop=self.base / "missing")
        self.assertIn("desktop", str(cm.exception).lower())

    @unittest.skipUnless(ON_WINDOWS, "needs Windows shortcuts")
    def test_creates_a_working_shortcut(self) -> None:
        target = Path(sys.executable).resolve()
        st = ds.create(exe=target, desktop=self.desktop)
        lnk = self.desktop / ds.SHORTCUT_NAME
        self.assertTrue(st["exists"])
        self.assertTrue(lnk.is_file())
        env = dict(os.environ, CF_LNK=str(lnk))
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:CF_LNK); $s.TargetPath; $s.WorkingDirectory"],
            capture_output=True, text=True, env=env, check=True, encoding="utf-8",
        ).stdout.splitlines()
        self.assertEqual(os.path.normcase(out[0]), os.path.normcase(str(target)))
        self.assertEqual(os.path.normcase(out[1]), os.path.normcase(str(target.parent)))

    @unittest.skipUnless(ON_WINDOWS, "needs Windows known folders")
    def test_finds_the_real_desktop(self) -> None:
        d = ds.desktop_dir()
        self.assertIsNotNone(d)
        self.assertTrue(d.is_dir())

    def test_not_installed_when_run_from_source(self) -> None:
        self.assertIsNone(ds.installed_exe())


class DesktopShortcutApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_shortcut_api"
        shutil.rmtree(self.base, ignore_errors=True)
        self.storage = SweepStorage(data_dir=self.base / "data")
        script = Path(__file__).resolve().parent.parent / "sweep.py"
        self.httpd, self.ctx = create_server(storage=self.storage, script_path=script, port=0)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.ctx.port}"

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.base, ignore_errors=True)

    def _call(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        headers = {"X-Sweep-Token": self.ctx.token, "Origin": self.url, "Content-Type": "application/json"}
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, headers=headers, method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_status_and_refusal_from_source(self) -> None:
        code, st = self._call("/api/shortcut")
        self.assertEqual(code, 200)
        self.assertEqual(st["supported"], False)
        code, err = self._call("/api/shortcut/desktop", {})
        self.assertEqual(code, 409)
        self.assertIn("installed", err["error"])


if __name__ == "__main__":
    unittest.main()
