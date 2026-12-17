"""Localhost HTTP server for CacheFlow with CSRF token, Host/Origin check, and single-instance lock."""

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

from core.build_folders import DEFAULT_IDLE_DAYS
from core.cache_jobs import CacheJobs, JobBusy
from core.space_map import SpaceJobs, space_roots
from core.vdisk import VDiskError, VDiskService
from core.cleaner import execute_cleanup
from core.config import DEFAULT_AGE_HOURS
from core.machine_sweep import BackgroundSweepManager
from core.readonly_audit import DEFAULT_STALE_DAYS, run_readonly_audit
from core.scanner import scan_targets
from core.storage import SweepStorage
from core.win_shell import is_pid_alive, reveal_in_explorer
from tidy.executor import DecisionError
from core import desktop_shortcut
from tidy.folders import pick_folder_dialog
from tidy.jobs import Busy, TidyService, tidy_bin_warning

STATIC_DIR = Path(__file__).resolve().parent / "static"


class CacheFlowAppContext:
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
        self.tidy = TidyService(storage.db_path, storage.data_dir)
        self.jobs = CacheJobs()
        self.space = SpaceJobs()
        self.vdisk = VDiskService(work_dir=storage.data_dir / "vdisk")
        self.httpd: ThreadingHTTPServer | None = None
        self.shutdown_event = threading.Event()


def annotate_recycle_bin(report: dict[str, Any], tidy: TidyService) -> dict[str, Any]:
    """Untick and explain the Recycle Bin target while Tidy runs can still be undone."""
    pending = tidy.store.undoable_recycled_count()
    for t in report.get("targets", []):
        t["tidy_warning"] = None
        if t.get("id") == "recycle_bin" and pending:
            t["default_selected"] = False
            t["tidy_warning"] = tidy_bin_warning(pending)
    report["tidy_undoable_recycled"] = pending
    return report


def _parse_hours(raw: Any) -> int:
    try:
        return max(0, int(raw))
    except (TypeError, ValueError):
        return DEFAULT_AGE_HOURS


def _clean_request(body: dict[str, Any], ctx: CacheFlowAppContext) -> tuple[int, dict[str, Any]] | tuple[list[str], int]:
    """Validate a cleanup request. Returns (target_ids, cutoff_hours) or (http_status, error_payload)."""
    target_ids = body.get("target_ids", [])
    if not isinstance(target_ids, list) or not all(isinstance(t, str) for t in target_ids):
        return HTTPStatus.BAD_REQUEST, {"error": "target_ids must be strings."}
    cutoff_hours = _parse_hours(body.get("cutoff_hours", DEFAULT_AGE_HOURS))
    pending = ctx.tidy.store.undoable_recycled_count()
    if "recycle_bin" in target_ids and pending and body.get("acknowledge_tidy_undo") is not True:
        return HTTPStatus.CONFLICT, {"error": tidy_bin_warning(pending), "tidy_undoable_recycled": pending}
    return target_ids, cutoff_hours


def _build_handler(ctx: CacheFlowAppContext) -> type[BaseHTTPRequestHandler]:
    class CacheFlowHandler(BaseHTTPRequestHandler):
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
            if length <= 0 or length > 8_388_608:
                return {}
            raw = self.rfile.read(length)
            try:
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else None
            except (UnicodeDecodeError, json.JSONDecodeError):
                return None

        def _tidy_post(self, path: str, body: dict[str, Any]) -> None:
            tidy = ctx.tidy
            try:
                if path == "/api/tidy/scan":
                    folder = body.get("folder")
                    if not isinstance(folder, str) or not folder.strip():
                        raise DecisionError("Choose a folder first.")
                    mode = body.get("mode", "both")
                    if not isinstance(mode, str):
                        raise DecisionError("Choose what Tidy should do: duplicates, sorting, or both.")
                    job = tidy.start_scan(folder, bool(body.get("search_elsewhere", True)), mode)
                elif path == "/api/tidy/apply":
                    plan_id = body.get("plan_id")
                    decisions = body.get("decisions") or {}
                    if not isinstance(plan_id, str) or not isinstance(decisions, dict):
                        raise DecisionError("Missing plan.")
                    job = tidy.start_apply(plan_id, decisions)
                elif path == "/api/tidy/undo":
                    job = tidy.start_undo(int(body.get("run_id", 0)))
                elif path == "/api/tidy/recycle-builds":
                    # Explorer: build folders to the Recycle Bin. Paths are checked again
                    # server-side (core.build_folders); this only passes them along.
                    paths = body.get("paths")
                    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths) or len(paths) > 500:
                        raise DecisionError("Choose up to 500 build folders.")
                    try:
                        idle_days = max(0, min(3650, int(body.get("idle_days", DEFAULT_IDLE_DAYS))))
                    except (TypeError, ValueError):
                        idle_days = DEFAULT_IDLE_DAYS
                    job = tidy.start_recycle_builds(paths, idle_days)
                elif path == "/api/tidy/recover":
                    action = body.get("action")
                    if action not in ("finish", "rollback"):
                        raise DecisionError("Choose finish or rollback.")
                    job = tidy.start_recover(int(body.get("run_id", 0)), action)
                elif path == "/api/tidy/cancel":
                    tidy.cancel()
                    job = tidy.status()
                elif path == "/api/tidy/discard":
                    tidy.discard_plan()
                    job = tidy.status()
                elif path == "/api/tidy/pick-folder":
                    initial = body.get("initial")
                    picked = pick_folder_dialog(initial if isinstance(initial, str) else None)
                    self._send_json(HTTPStatus.OK, {"path": picked})
                    return
                else:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})
                    return
            except Busy as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "job": tidy.status()})
                return
            except (DecisionError, TypeError, ValueError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                return
            self._send_json(HTTPStatus.OK, {"job": job})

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
            if path == "/app.css":
                css = (STATIC_DIR / "app.css").read_bytes()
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
                self._send_json(HTTPStatus.OK, annotate_recycle_bin(report.to_dict(), ctx.tidy))
                return

            if path == "/api/job":
                try:
                    since = max(0, int(qs.get("since", ["0"])[0]))
                except ValueError:
                    since = 0
                self._send_json(HTTPStatus.OK, {"job": ctx.jobs.status(since)})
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

            if path == "/api/space/status":
                self._send_json(HTTPStatus.OK, {"job": ctx.space.status()})
                return
            if path == "/api/space/result":
                res = ctx.space.result()
                if res is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No space map yet."})
                    return
                self._send_json(HTTPStatus.OK, res)
                return
            if path == "/api/vdisk/state":
                self._send_json(HTTPStatus.OK, ctx.vdisk.state())
                return
            if path == "/api/vdisk/status":
                self._send_json(HTTPStatus.OK, ctx.vdisk.status())
                return
            if path == "/api/space/roots":
                self._send_json(HTTPStatus.OK, {"roots": space_roots()})
                return
            if path == "/api/shortcut":
                self._send_json(HTTPStatus.OK, desktop_shortcut.status(desktop_shortcut.installed_exe(), desktop_shortcut.desktop_dir()))
                return
            if path == "/api/tidy/state":
                self._send_json(HTTPStatus.OK, ctx.tidy.state())
                return
            if path == "/api/tidy/status":
                payload = {"job": ctx.tidy.status()}
                if payload["job"].get("status") != "running":
                    payload["state"] = ctx.tidy.state()
                self._send_json(HTTPStatus.OK, payload)
                return
            if path == "/api/tidy/run":
                try:
                    run_id = int(qs.get("id", ["0"])[0])
                except ValueError:
                    run_id = 0
                detail = ctx.tidy.run_detail(run_id)
                if detail is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "No such Tidy run."})
                    return
                self._send_json(HTTPStatus.OK, detail)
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
                # Blocking cleanup (kept for older pages and scripts; the UI uses /api/clean/start).
                parsed_req = _clean_request(body, ctx)
                if isinstance(parsed_req[0], int):
                    self._send_json(parsed_req[0], parsed_req[1])  # type: ignore[arg-type]
                    return
                target_ids, cutoff_hours = parsed_req  # type: ignore[misc]
                if ctx.jobs.busy and ctx.jobs.status().get("kind") == "clean":
                    self._send_json(HTTPStatus.CONFLICT, {"error": "A cleanup is already running."})
                    return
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

            if path == "/api/scan/start":
                cutoff_hours = _parse_hours(body.get("cutoff_hours", DEFAULT_AGE_HOURS))

                def run_scan(progress: Any) -> dict[str, Any]:
                    report = scan_targets(cutoff_hours=cutoff_hours, progress=progress)
                    return annotate_recycle_bin(report.to_dict(), ctx.tidy)

                try:
                    job = ctx.jobs.start_scan(run_scan, cutoff_hours=cutoff_hours)
                except JobBusy as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "job": ctx.jobs.status()})
                    return
                self._send_json(HTTPStatus.OK, {"job": job})
                return

            if path == "/api/scan/cancel":
                self._send_json(HTTPStatus.OK, {"cancelled": ctx.jobs.cancel_scan(), "job": ctx.jobs.status()})
                return

            if path == "/api/clean/start":
                parsed_req = _clean_request(body, ctx)
                if isinstance(parsed_req[0], int):
                    self._send_json(parsed_req[0], parsed_req[1])  # type: ignore[arg-type]
                    return
                target_ids, cutoff_hours = parsed_req  # type: ignore[misc]

                def run_clean(progress: Any) -> dict[str, Any]:
                    report = execute_cleanup(
                        target_ids=target_ids,
                        cutoff_hours=cutoff_hours,
                        allow_elevation_split=True,
                        script_path=ctx.script_path,
                        handoff_dir=ctx.storage.data_dir,
                        progress=progress,
                    )
                    progress.set_phase("saving")
                    ctx.storage.record_cleanup_run(report)
                    return {"report": report.to_dict(), "history": ctx.storage.get_cleanup_history()}

                try:
                    job = ctx.jobs.start_clean(run_clean, target_ids=target_ids, cutoff_hours=cutoff_hours)
                except JobBusy as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc), "job": ctx.jobs.status()})
                    return
                self._send_json(HTTPStatus.OK, {"job": job})
                return

            if path == "/api/space/scan":
                root = body.get("path")
                if not isinstance(root, str) or not root.strip() or len(root) > 4096:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Choose a folder."})
                    return
                try:
                    job = ctx.space.start(root.strip())
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"job": job})
                return

            if path == "/api/vdisk/step":
                disk_id, step = body.get("disk_id"), body.get("step")
                if not isinstance(disk_id, str) or not isinstance(step, str) or len(disk_id) > 200:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Choose a disk and a step."})
                    return
                try:
                    job = ctx.vdisk.start(disk_id, step)
                except VDiskError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"job": job})
                return

            if path == "/api/space/cancel":
                self._send_json(HTTPStatus.OK, {"cancelled": ctx.space.cancel(), "job": ctx.space.status()})
                return

            if path == "/api/space/forget":
                gone = body.get("path")
                if isinstance(gone, str) and gone:
                    ctx.space.forget_path(gone)
                self._send_json(HTTPStatus.OK, {"ok": True})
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

            if path == "/api/shortcut/desktop":
                try:
                    st = desktop_shortcut.create(desktop_shortcut.installed_exe(), desktop_shortcut.desktop_dir())
                except desktop_shortcut.ShortcutError as exc:
                    self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, st)
                return
            if path.startswith("/api/tidy/"):
                self._tidy_post(path, body)
                return

            if path == "/api/shutdown":
                if ctx.jobs.busy and ctx.jobs.status().get("kind") == "clean":
                    # Stopping now would kill the cleanup mid-way and lose its record.
                    self._send_json(HTTPStatus.CONFLICT, {"error": "A cleanup is running. Stop CacheFlow once it finishes."})
                    return
                ctx.jobs.cancel_scan()
                ctx.shutdown_event.set()
                self._send_json(HTTPStatus.OK, {"ok": True, "message": "Server shutting down."})
                if ctx.httpd is not None:
                    threading.Thread(target=ctx.httpd.shutdown, daemon=True).start()
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."})

    return CacheFlowHandler


def _probe_existing_instance(lock_file: Path) -> tuple[int, str] | None:
    """Return (port, token) if a live CacheFlow instance is responding, else None."""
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
) -> tuple[ThreadingHTTPServer, CacheFlowAppContext]:
    """Create a configured ThreadingHTTPServer bound to 127.0.0.1."""
    token = secrets.token_urlsafe(24)
    ctx = CacheFlowAppContext(storage=storage, script_path=script_path, token=token, port=port)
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
        existing_port, _existing_token = existing
        url = f"http://127.0.0.1:{existing_port}/"
        print(f"CacheFlow is already running at http://127.0.0.1:{existing_port}/")
        if open_browser:
            webbrowser.open(url)
        return 0

    httpd, ctx = create_server(storage=storage, script_path=script_path, port=port)
    lock_payload = {"pid": os.getpid(), "port": ctx.port, "token": ctx.token}
    lock_file.write_text(json.dumps(lock_payload), encoding="utf-8")

    display_url = f"http://127.0.0.1:{ctx.port}/"
    print(f"CacheFlow Web UI running at {display_url}")
    print("Press Ctrl+C or click 'Stop Server' in the dashboard to exit.")

    if open_browser:
        threading.Timer(0.25, lambda: webbrowser.open(display_url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ctx.sweep_manager.cancel()
        ctx.tidy.cancel()
        ctx.tidy.wait(10)
        httpd.server_close()
        try:
            if lock_file.exists():
                current = json.loads(lock_file.read_text(encoding="utf-8"))
                if int(current.get("pid", 0)) == os.getpid():
                    lock_file.unlink()
        except (OSError, ValueError, json.JSONDecodeError):
            pass
    return 0
