"""Localhost HTTP server for DiskSweep with CSRF token, Host/Origin check, and single-instance lock."""

from __future__ import annotations

import json
import os
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from core.cleaner import execute_cleanup
from core.config import DEFAULT_AGE_HOURS
from core.machine_sweep import BackgroundSweepManager
from core.readonly_audit import DEFAULT_STALE_DAYS, run_readonly_audit
from core.scanner import scan_targets
from core.storage import SweepStorage
from core.win_shell import is_pid_alive, reveal_in_explorer

STATIC_DIR = Path(__file__).resolve().parent / "static"


class DiskSweepAppContext:
    """Shared state passed to HTTP request handlers."""

    def __init__(
        self,
        *,
        storage: SweepStorage,
        script_path: Path,
        token: str,
        port: int = 0,
    ) -> None:
        self.storage = storage
        self.script_path = script_path
        self.token = token
        self.port = port
        self.sweep_manager = BackgroundSweepManager(storage)
        self.httpd: ThreadingHTTPServer | None = None
        self.shutdown_event = threading.Event()


def _build_handler(ctx: DiskSweepAppContext) -> type[BaseHTTPRequestHandler]:
    class DiskSweepHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            # Keep terminal output quiet while serving UI requests.
            return

        def _allowed_hosts(self) -> set[str]:
            return {f"127.0.0.1:{ctx.port}", f"localhost:{ctx.port}"}

        def _is_valid_host_and_origin(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            if host not in self._allowed_hosts():
                return False
            origin = (self.headers.get("Origin") or "").strip().lower()
            if origin:
                allowed_origins = {f"http://127.0.0.1:{ctx.port}", f"http://localhost:{ctx.port}"}
                if origin not in allowed_origins:
                    return False
            return True

        def _is_authorized_token(self) -> bool:
            header_tok = (self.headers.get("X-Sweep-Token") or "").strip()
            return bool(header_tok) and secrets.compare_digest(header_tok, ctx.token)

        def _send_bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data).encode("utf-8")
            self._send_bytes(status, body, "application/json; charset=utf-8")

        def _read_json_body(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                return None
            if length <= 0 or length > 1_048_576:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        def do_GET(self) -> None:  # noqa: N802
            if not self._is_valid_host_and_origin():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid Host or Origin header."})
                return

            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            if path in ("/", "/index.html"):
                html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
                rendered = html.replace("__SWEEP_TOKEN__", ctx.token)
                self._send_bytes(HTTPStatus.OK, rendered.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/styles.css":
                css = (STATIC_DIR / "styles.css").read_bytes()
                self._send_bytes(HTTPStatus.OK, css, "text/css; charset=utf-8")
                return
            if path == "/app.js":
                js = (STATIC_DIR / "app.js").read_bytes()
                self._send_bytes(HTTPStatus.OK, js, "application/javascript; charset=utf-8")
                return
            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"ok": True, "pid": os.getpid()})
                return

            if not self._is_authorized_token():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Missing or invalid X-Sweep-Token."})
                return

            if path == "/api/scan":
                try:
                    cutoff_hours = max(0, int(qs.get("cutoff_hours", [str(DEFAULT_AGE_HOURS)])[0]))
                except ValueError:
                    cutoff_hours = DEFAULT_AGE_HOURS
                report = scan_targets(cutoff_hours=cutoff_hours)
                self._send_json(HTTPStatus.OK, report.to_dict())
                return

            if path == "/api/readonly":
                try:
                    stale_days = max(0, int(qs.get("stale_days", [str(DEFAULT_STALE_DAYS)])[0]))
                except ValueError:
                    stale_days = DEFAULT_STALE_DAYS
                audit = run_readonly_audit(stale_days=stale_days)
                self._send_json(HTTPStatus.OK, audit.to_dict())
                return

            if path == "/api/inventory":
                inv = ctx.storage.get_inventory_summary()
                inv["sweep_status"] = ctx.sweep_manager.get_status()
                self._send_json(HTTPStatus.OK, inv)
                return

            if path == "/api/sweep/status":
                status = ctx.sweep_manager.get_status()
                payload: dict[str, Any] = {"sweep_status": status}
                if status["status"] == "done":
                    payload["inventory"] = ctx.storage.get_inventory_summary()
                self._send_json(HTTPStatus.OK, payload)
                return

            if path == "/api/history":
                self._send_json(HTTPStatus.OK, ctx.storage.get_cleanup_history())
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

        def do_POST(self) -> None:  # noqa: N802
            if not self._is_valid_host_and_origin():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid Host or Origin header."})
                return
            if not self._is_authorized_token():
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Missing or invalid X-Sweep-Token."})
                return

            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            body = self._read_json_body()
            if body is None:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid JSON body."})
                return

            if path == "/api/clean":
                target_ids = body.get("target_ids", [])
                if not isinstance(target_ids, list) or not all(
                    isinstance(t, str) for t in target_ids
                ):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "target_ids must be strings."})
                    return
                try:
                    cutoff_hours = max(0, int(body.get("cutoff_hours", DEFAULT_AGE_HOURS)))
                except (TypeError, ValueError):
                    cutoff_hours = DEFAULT_AGE_HOURS

                report = execute_cleanup(
                    target_ids=target_ids,
                    cutoff_hours=cutoff_hours,
                    allow_elevation_split=True,
                    script_path=ctx.script_path,
                    handoff_dir=ctx.storage.data_dir,
                )
                ctx.storage.record_cleanup_run(report)
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "report": report.to_dict(),
                        "history": ctx.storage.get_cleanup_history(),
                    },
                )
                return

            if path == "/api/reveal":
                target_path = body.get("path", "")
                if not isinstance(target_path, str) or not target_path.strip():
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Missing path."})
                    return
                ok, err = reveal_in_explorer(target_path)
                if not ok:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": err or "Reveal failed."})
                    return
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/sweep/start":
                started, msg = ctx.sweep_manager.start()
                self._send_json(
                    HTTPStatus.OK if started else HTTPStatus.CONFLICT,
                    {"started": started, "message": msg, "sweep_status": ctx.sweep_manager.get_status()},
                )
                return

            if path == "/api/sweep/cancel":
                ctx.sweep_manager.cancel()
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/shutdown":
                ctx.shutdown_event.set()
                self._send_json(HTTPStatus.OK, {"ok": True, "message": "Server shutting down."})
                if ctx.httpd is not None:
                    threading.Thread(target=ctx.httpd.shutdown, daemon=True).start()
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    return DiskSweepHandler


def _probe_existing_instance(lock_file: Path) -> tuple[int, str] | None:
    """Return (port, token) if a live DiskSweep instance is responding, else None."""
    if not lock_file.exists():
        return None
    try:
        data = json.loads(lock_file.read_text(encoding="utf-8"))
        pid = int(data.get("pid", 0))
        port = int(data.get("port", 0))
        token = str(data.get("token", ""))
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return None

    if port <= 0 or not token:
        return None
    if os.name == "nt" and pid > 0 and not is_pid_alive(pid):
        return None

    url = f"http://127.0.0.1:{port}/api/health"
    try:
        with urllib.request.urlopen(url, timeout=0.8) as resp:
            if resp.status == 200:
                payload = json.loads(resp.read().decode("utf-8"))
                if payload.get("ok") is True:
                    return (port, token)
    except (OSError, urllib.error.URLError, json.JSONDecodeError):
        return None
    return None


def create_server(
    *,
    storage: SweepStorage,
    script_path: Path,
    port: int = 0,
) -> tuple[ThreadingHTTPServer, DiskSweepAppContext]:
    """Create a configured ThreadingHTTPServer bound to 127.0.0.1."""
    token = secrets.token_urlsafe(24)
    ctx = DiskSweepAppContext(storage=storage, script_path=script_path, token=token, port=port)
    handler_cls = _build_handler(ctx)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler_cls)
    ctx.port = httpd.server_address[1]
    ctx.httpd = httpd
    return (httpd, ctx)


def serve_web_ui(
    *,
    storage: SweepStorage,
    script_path: Path,
    open_browser: bool = True,
    port: int = 0,
) -> int:
    """Launch the local Web UI with single-instance protection and clean lock cleanup."""
    lock_file = storage.data_dir / "server.lock"
    existing = _probe_existing_instance(lock_file)
    if existing is not None:
        existing_port, existing_token = existing
        url = f"http://127.0.0.1:{existing_port}/?token={existing_token}"
        print(f"DiskSweep is already running at http://127.0.0.1:{existing_port}/")
        if open_browser:
            webbrowser.open(url)
        return 0

    httpd, ctx = create_server(storage=storage, script_path=script_path, port=port)
    lock_payload = {"pid": os.getpid(), "port": ctx.port, "token": ctx.token}
    lock_file.write_text(json.dumps(lock_payload), encoding="utf-8")

    display_url = f"http://127.0.0.1:{ctx.port}/"
    launch_url = f"{display_url}?token={ctx.token}"
    print(f"DiskSweep Web UI running at {display_url}")
    print("Press Ctrl+C or click 'Stop Server' in the dashboard to exit.")

    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(launch_url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctx.sweep_manager.cancel()
        httpd.server_close()
        try:
            if lock_file.exists():
                current = json.loads(lock_file.read_text(encoding="utf-8"))
                if int(current.get("pid", 0)) == os.getpid():
                    lock_file.unlink()
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return 0
