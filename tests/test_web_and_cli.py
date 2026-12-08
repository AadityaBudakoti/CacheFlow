"""Integration tests for Web UI security (CSRF token, Host/Origin) and CLI commands."""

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

from core.storage import SweepStorage
from web.server import create_server


class WebAndCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.base = Path(__file__).resolve().parent / "_tmp_web_test"
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)
        self.data_dir = self.base / "SweepData"
        self.storage = SweepStorage(data_dir=self.data_dir)
        self.script_path = Path(__file__).resolve().parent.parent / "sweep.py"

    def tearDown(self) -> None:
        if self.base.exists():
            shutil.rmtree(self.base, ignore_errors=True)

    def test_web_server_csrf_origin_and_shutdown(self) -> None:
        httpd, ctx = create_server(storage=self.storage, script_path=self.script_path, port=0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{ctx.port}"

        try:
            # 1. HTML injects session token cleanly.
            with urllib.request.urlopen(f"{base_url}/", timeout=2) as resp:
                self.assertEqual(resp.status, 200)
                html = resp.read().decode("utf-8")
                self.assertIn(ctx.token, html)
                self.assertNotIn("__SWEEP_TOKEN__", html)
                self.assertIn('src="/app.js"', html)
                self.assertIn('href="/app.css"', html)

            # 1b. The built React bundle and stylesheet are served with the right types.
            for asset, ctype in (("/app.js", "application/javascript"), ("/app.css", "text/css")):
                with urllib.request.urlopen(f"{base_url}{asset}", timeout=2) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertTrue(resp.headers["Content-Type"].startswith(ctype))
                    self.assertGreater(len(resp.read()), 1000)

            # 2. Unauthorized API request without X-Sweep-Token is rejected with 403.
            req_no_tok = urllib.request.Request(f"{base_url}/api/history")
            with self.assertRaises(urllib.error.HTTPError) as err_ctx:
                urllib.request.urlopen(req_no_tok, timeout=2)
            self.assertEqual(err_ctx.exception.code, 403)

            # 3. Cross-origin POST even with token is rejected with 403.
            req_bad_origin = urllib.request.Request(
                f"{base_url}/api/clean",
                data=json.dumps({"target_ids": []}).encode("utf-8"),
                method="POST",
                headers={
                    "X-Sweep-Token": ctx.token,
                    "Origin": "http://evil.example",
                    "Content-Type": "application/json",
                },
            )
            with self.assertRaises(urllib.error.HTTPError) as origin_ctx:
                urllib.request.urlopen(req_bad_origin, timeout=2)
            self.assertEqual(origin_ctx.exception.code, 403)

            # 4. Authorized GET /api/history succeeds.
            req_ok = urllib.request.Request(
                f"{base_url}/api/history",
                headers={"X-Sweep-Token": ctx.token},
            )
            with urllib.request.urlopen(req_ok, timeout=2) as ok_resp:
                payload = json.loads(ok_resp.read().decode("utf-8"))
                self.assertEqual(payload["total_runs"], 0)

            # 5. Authorized POST /api/shutdown returns OK and stops server.
            req_stop = urllib.request.Request(
                f"{base_url}/api/shutdown",
                data=b"{}",
                method="POST",
                headers={
                    "X-Sweep-Token": ctx.token,
                    "Origin": base_url,
                    "Content-Type": "application/json",
                },
            )
            with urllib.request.urlopen(req_stop, timeout=2) as stop_resp:
                self.assertEqual(stop_resp.status, 200)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=2)

    def test_cli_slash_commands_runs_cleanly(self) -> None:
        env = dict(os.environ)
        env["SWEEP_DATA_DIR"] = str(self.data_dir)
        proc = subprocess.run(
            [sys.executable, str(self.script_path), "/commands"],
            capture_output=True,
            text=True,
            timeout=10,
            env=env,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertIn("sweep /commands", proc.stdout)
        self.assertIn("sweep scan", proc.stdout)
        self.assertIn("sweep clean", proc.stdout)


if __name__ == "__main__":
    unittest.main()
