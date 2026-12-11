"""CacheFlow in its own window (pywebview on Microsoft Edge WebView2), falling back to the browser.

The local server runs on a background thread exactly as in browser mode (same token, Host and
Origin checks); the window is just another client of it. Closing the window stops CacheFlow;
if a clean, Tidy run, space map or disk step is still going, a confirmation comes first.
"""

from __future__ import annotations

import json
import os
import threading
import webbrowser
from pathlib import Path
from typing import Any

from core.storage import SweepStorage
from web.server import CacheFlowAppContext, _probe_existing_instance, create_server

TITLE = "CacheFlow"


def busy_reason(ctx: CacheFlowAppContext) -> str | None:
    """What would be cut off by quitting now, in plain words, or None."""
    try:
        if ctx.jobs.busy:
            return "A scan or clean is still running."
    except Exception:
        pass
    try:
        if ctx.tidy.busy:
            return "Tidy is still working."
    except Exception:
        pass
    try:
        if ctx.space.status().get("status") == "running":
            return "The space map is still being made."
    except Exception:
        pass
    try:
        job = ctx.vdisk.status().get("job")
        if job and job.get("status") == "running":
            return "A WSL or Docker disk step is still running."
    except Exception:
        pass
    return None


def _write_lock(lock_file: Path, ctx: CacheFlowAppContext) -> None:
    lock_file.write_text(json.dumps({"pid": os.getpid(), "port": ctx.port, "token": ctx.token}), encoding="utf-8")


def _remove_lock(lock_file: Path) -> None:
    try:
        if lock_file.exists() and int(json.loads(lock_file.read_text(encoding="utf-8")).get("pid", 0)) == os.getpid():
            lock_file.unlink()
    except (OSError, ValueError):
        pass


def _stop(httpd: Any, ctx: CacheFlowAppContext, lock_file: Path) -> None:
    ctx.shutdown_event.set()
    try:
        ctx.sweep_manager.cancel()
        ctx.tidy.cancel()
        ctx.space.cancel()
        ctx.tidy.wait(10)
    finally:
        try:
            httpd.shutdown()
        except Exception:
            pass
        httpd.server_close()
        _remove_lock(lock_file)


def _open_window(url: str, storage: SweepStorage, ctx: CacheFlowAppContext | None) -> bool:
    """Show the window and block until it closes. False when no window could be made."""
    try:
        import webview  # type: ignore[import-not-found]
    except Exception:
        return False
    window = webview.create_window(
        TITLE,
        url,
        width=1240,
        height=880,
        min_size=(820, 600),
        background_color="#F2F2F7",
        text_select=True,
    )
    allow_close = threading.Event()

    def on_closing() -> bool | None:
        if ctx is None or allow_close.is_set():
            return None
        reason = busy_reason(ctx)
        if not reason:
            return None

        # Ask off the window's own thread (asking from inside its closing event can stall it).
        def ask() -> None:
            try:
                if window.create_confirmation_dialog("Quit CacheFlow?", f"{reason} Quitting now stops it partway. Quit anyway?"):
                    allow_close.set()
                    window.destroy()
            except Exception:
                pass

        threading.Thread(target=ask, daemon=True).start()
        return False  # keep the window open until answered

    window.events.closing += on_closing

    if ctx is not None:
        # "Stop CacheFlow" in the page closes the window too.
        def watch() -> None:
            ctx.shutdown_event.wait()
            allow_close.set()
            try:
                window.destroy()
            except Exception:
                pass

        threading.Thread(target=watch, daemon=True).start()

    try:
        webview.start(gui="edgechromium", private_mode=False, storage_path=str(storage.data_dir / "webview"))
    except Exception:
        return False
    return True


def run_app(storage: SweepStorage, script_path: Path) -> int:
    """Start CacheFlow and show it in its own window; use the browser if that isn't possible."""
    lock_file = storage.data_dir / "server.lock"
    existing = _probe_existing_instance(lock_file)
    if existing is not None:
        url = f"http://127.0.0.1:{existing[0]}/"
        if not _open_window(url, storage, None):
            webbrowser.open(url)
        return 0

    httpd, ctx = create_server(storage=storage, script_path=script_path)
    _write_lock(lock_file, ctx)
    server = threading.Thread(target=httpd.serve_forever, daemon=True, name="CacheFlow-server")
    server.start()
    url = f"http://127.0.0.1:{ctx.port}/"
    try:
        if not _open_window(url, storage, ctx):
            # No WebView2 (or no pywebview): same app in the default browser, until "Stop CacheFlow".
            webbrowser.open(url)
            ctx.shutdown_event.wait()
    except KeyboardInterrupt:
        pass
    finally:
        _stop(httpd, ctx, lock_file)
    return 0


def self_test(storage: SweepStorage, script_path: Path, out: Path) -> int:
    """For the installer build: start the server, ask it for its status, check the window parts load."""
    import sys
    import urllib.error
    import urllib.request

    result: dict[str, Any] = {"ok": False}
    httpd, ctx = create_server(storage=storage, script_path=script_path)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        page = urllib.request.urlopen(f"http://127.0.0.1:{ctx.port}/", timeout=10).read()
        result["page_bytes"] = len(page)
        req = urllib.request.Request(f"http://127.0.0.1:{ctx.port}/api/health", headers={"X-Sweep-Token": ctx.token})
        result["health"] = json.loads(urllib.request.urlopen(req, timeout=10).read())
        # The parts that touch the PC: a real (read-only) cache scan, drives, WSL/Docker disks.
        result["where"] = {"exe": sys.executable, "data": str(storage.data_dir), "cwd": os.getcwd()}
        api: dict[str, int | str] = {}
        for path in ("/api/scan?cutoff_hours=24", "/api/space/roots", "/api/vdisk/state", "/api/tidy/state"):
            try:
                r = urllib.request.urlopen(
                    urllib.request.Request(f"http://127.0.0.1:{ctx.port}{path}", headers={"X-Sweep-Token": ctx.token}), timeout=180
                )
                api[path] = r.status
            except urllib.error.HTTPError as exc:
                api[path] = exc.code
            except Exception as exc:
                api[path] = f"{type(exc).__name__}: {exc}"
        result["api"] = api
        try:
            import webview  # type: ignore[import-not-found]

            result["webview"] = getattr(webview, "__version__", "loaded")
            from webview.platforms import winforms  # noqa: F401  (pythonnet + WebView2 loader bundled)

            result["winforms"] = True
        except Exception as exc:
            result["webview_error"] = f"{type(exc).__name__}: {exc}"
        # The real page, not an error page: it loads CacheFlow's own script.
        result["page_has_app"] = b"/app.js" in page
        result["ok"] = bool(result["page_has_app"]) and "webview_error" not in result and all(v == 200 for v in api.values())
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        httpd.shutdown()
        httpd.server_close()
    out.write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    return 0 if result["ok"] else 1
