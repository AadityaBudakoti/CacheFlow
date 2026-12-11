# CacheFlow (`sweep`)

A **100% offline Windows storage cleaner, Recycle-Bin-safe duplicate finder and folder tidier, `Downloads`/build-folder explorer, and user-data inventory tracker** built purely on the Python standard library (zero external dependencies, zero cloud calls).

> For the complete walkthrough—including Web UI screenshots/workflows, every CLI flag, all 19 cleanable targets, safety guardrails, UAC elevation flow, and troubleshooting—read the **[Comprehensive User Guide](GUIDE.md)**.

---

## Key Features

- **Zero-Friction Local Web UI + Short CLI:** Double-click `sweep.bat` or run `sweep` with no arguments to launch and auto-open the browser dashboard at `127.0.0.1`. Use `sweep /commands` anytime in a terminal for the quick command sheet.
- **Direct Permanent Deletion for Caches & `%TEMP%`:** Never stages temporary files back into the Recycle Bin; queries and empties the Recycle Bin natively via Win32 `SHQueryRecycleBinW` / `SHEmptyRecycleBinW`.
- **Configurable Temp Recency Guard:** Presets (`24h` default, `48h`, `7 days`, `30 days`, `0h`) plus custom hours, evaluated against `max(st_mtime, st_ctime)` so recently extracted files with old embedded timestamps are protected.
- **Strict Lock-Skipping & Read-Only Retry:** Automatically clears `FILE_ATTRIBUTE_READONLY` (`WinError 5`) once, skips `FILE_ATTRIBUTE_SYSTEM` markers in `%TEMP%`, and safely skips open/locked files (`WinError 32`) with helpful hints (e.g., *"Close Chrome and re-run to reclaim..."*) without killing processes or Windows services.
- **Optional Least-Privilege UAC Mode:** The dashboard runs as a standard user; Admin-only Tier 2 Windows caches run in a short-lived elevated worker validated strictly against compiled-in Target IDs.
- **Tidy: Duplicates & Folder Sorting (`tidy`) — never deletes:** Finds byte-identical copies of files in a folder (Downloads, Desktop, Documents or any folder you pick) inside it *and* across your other folders, using size → 8 KB head/tail sample → full SHA-256 with a cache, so repeat scans only re-read changed files. Duplicates go to the **Recycle Bin**, loose files are sorted into `Documents`, `Images`, `Installers`, `Archives`, `Media` and `Code & Data`, and every run is journaled so any of the last 10 can be **undone** — even after the Recycle Bin is emptied, by re-creating the file from the verified copy you kept. A test fails the build if Tidy's code ever reaches for a delete API.
- **Explorer (`audit`):** Lists `Downloads` (old installers/archives and largest files, read-only) and validated developer build folders (`target/` with sibling `Cargo.toml`, `node_modules/` with `package.json`, `.venv` with `pyvenv.cfg`, `__pycache__`, `.NET` `bin`/`obj`) with **Last used** and one-click Reveal in File Explorer. Build folders you tick go to the **Recycle Bin** (never deleted), skipping any whose project was used in the last 14 days, and can be undone.
- **Space map:** A zoomable treemap of any drive or folder, coloured by file type: bigger tile, more space. Live progress while it reads, one click to show any tile in File Explorer, and build folders can go to the Recycle Bin from the map (with undo). Read-only otherwise; links aren't followed and online-only OneDrive files aren't counted.
- **Shrink WSL and Docker disks:** Finds the `.vhdx` disk files of WSL 2 distros and Docker Desktop and walks you through getting their space back: remove unused Docker images and build cache (containers and volumes kept) or back up a distro with `wsl --export`, stop WSL, then compact with `diskpart` behind an admin prompt. Works on Windows Home; every step runs only when you click it.
- **More developer caches:** Yarn, pnpm, Gradle, Maven, NuGet, Go and conda join pip, uv, Cargo and npm. pnpm and conda are cleaned with their own commands so hard-linked projects and environments never break.
- **Prompted First-Run Machine Sweep (`inventory`):** Opt-in baseline scan of user-saved data (`Images`, `Audio`, `Video`, `Documents`, `Archives`, `.env` locations) across fixed drives while excluding `Windows`, `Program Files`, `AppData`, dev internals, and OneDrive cloud placeholders.

---

## Quick Start

### Install with the setup .exe (no Python needed)

The setup installs CacheFlow for your Windows account only (no admin prompt) into `%LOCALAPPDATA%\Programs\CacheFlow` by default; you can pick any folder on any drive, or *for all users* (Program Files, admin prompt). To remove it, click **Uninstall CacheFlow** in the Start menu or in the folder you installed to (or use **Settings › Apps › Installed apps**). Your CacheFlow history is kept. CacheFlow then opens in its own window, which uses Microsoft Edge WebView2 (already part of Windows 11 and most Windows 10 PCs); without it, CacheFlow opens in your browser instead. Closing the window stops CacheFlow, after asking first if something is still running.

The setup .exe isn't code-signed yet, so the first time you run it Windows SmartScreen may show **"Windows protected your PC"**. Choose **More info**, check the publisher line says *Unknown publisher* and the file is the one you downloaded, then **Run anyway**.

To build it yourself on Windows (Python 3.11+ and [Inno Setup](https://jrsoftware.org/isdl.php) 6.3+): `powershell -ExecutionPolicy Bypass -File packaging\build.ps1`. The setup .exe lands in `dist\`. Every push also builds one on GitHub as a test download (Actions › the run › *CacheFlow-Setup*), installs it, checks it starts, and uninstalls it.

### Or run from source

### 1. Prerequisites
- **Windows 10 / 11**
- **Python 3.11+** (`python` or `py -3` on PATH)

### 2. Clone & Run Immediately (No `pip install` Required)

```powershell
git clone https://github.com/AadityaBudakoti/CacheFlow.git
cd CacheFlow
.\sweep.bat
```

Running `.\sweep.bat` (or double-clicking `sweep.bat` in File Explorer) starts the local server on a free `127.0.0.1` port and automatically opens your browser.

### 3. Optional: Install `sweep` Globally

```powershell
pip install -e .
```

Once installed, you can run `sweep`, `sweep scan`, `sweep clean`, or `sweep /commands` from any directory.

---

## Short Commands Cheat-Sheet

| Command | Purpose |
| --- | --- |
| `sweep` | Launch & auto-open the Local Web UI dashboard |
| `sweep ui [--no-browser] [--port N]` | Start the Web UI with optional port / headless control |
| `sweep scan [--age 24]` | Non-destructive dry-run scan of all safe targets |
| `sweep clean [--age 24] [--tiers 1,3] [--elevated] [--yes]` | Preview and permanently delete selected temp/cache targets |
| `sweep audit [--stale-days 30] [--roots dir1,dir2]` | Read-only report for `Downloads` & project build folders |
| `sweep inventory [--sweep]` | View or run the user-saved data baseline sweep |
| `sweep history` | Show per-run freed space log and lifetime total |
| `sweep tidy [--folder PATH] [--here-only] [--apply] [--undo ID] [--runs]` | Find duplicates and sort a folder (Recycle Bin only, undoable) |
| `sweep /commands` | Print all commands, flags, and examples (`commands`, `/?`) |

---

## Developing the Web UI

The dashboard is a React app in [`ui/`](ui/) built with components from the [`AadityaBudakoti/react`](https://github.com/AadityaBudakoti/react) library (`@lib/core` and `@lib/react`, vendored in `ui/vendor/lib`). The built files are committed to `web/static/`, so **using CacheFlow never needs Node**. Only changing the UI does (Node 20+):

```powershell
cd ui
npm ci
npm run build                     # type-checks, then writes web/static/{index.html,app.js,app.css}
npx vite build --mode preview     # ui/dist-preview/index.html: one file with made-up data, no server needed
npm run sync-lib -- ..\..\react    # refresh the vendored components from a local checkout of the library
```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```

---

## Documentation

- **[Comprehensive User Guide (`GUIDE.md`)](GUIDE.md)** — Full step-by-step usage, Web UI tabs, safety architecture, target catalog, security model, and FAQ.
