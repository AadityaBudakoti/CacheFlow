# CacheFlow (`sweep`) — Comprehensive User Guide

Welcome to **CacheFlow** (`sweep`), a completely offline Windows storage cleaner, read-only project bloat explorer, and personal data baseline tracker built exclusively with Python's standard library.

---

## Table of Contents

1. [Installation & Launching](#1-installation--launching)
2. [Using the Local Web UI](#2-using-the-local-web-ui)
3. [Using the CLI & `/commands`](#3-using-the-cli--commands)
4. [Cleanable Target Catalog (Tiers 1–4)](#4-cleanable-target-catalog-tiers-14)
5. [Safety Guardrails & What Is Never Touched](#5-safety-guardrails--what-is-never-touched)
6. [Optional Elevated Mode (UAC Deep Clean)](#6-optional-elevated-mode-uac-deep-clean)
7. [First-Run User-Data Machine Sweep & `.env` Privacy](#7-first-run-user-data-machine-sweep--env-privacy)
8. [Read-Only Explorer (`Downloads` & Build Artifacts)](#8-read-only-explorer-downloads--build-artifacts)
9. [Freed Space Audit Log & Local Storage Files](#9-freed-space-audit-log--local-storage-files)
10. [Local Web Server Security Model](#10-local-web-server-security-model)
11. [Troubleshooting & FAQ](#11-troubleshooting--faq)

---

## 1. Installation & Launching

### Requirements
- Windows 10 or Windows 11 (works on standard user accounts; UAC only prompted if you explicitly enable Tier 2 system targets).
- Python **3.11 or newer** (`python` or `py -3` available in Command Prompt / PowerShell).
- Zero third-party Python packages or external CDN assets required.

### Option A: Run Directly From the Repository
```powershell
git clone https://github.com/AadityaBudakoti/CacheFlow.git
cd CacheFlow
```
- **Web UI (one click):** Double-click `sweep.bat` in File Explorer, or run `.\sweep.bat` in PowerShell/CMD.
- **Python direct:** `python sweep.py` (opens the Web UI) or `python sweep.py /commands`.

### Option B: Install the Global `sweep` Command
```powershell
cd CacheFlow
pip install -e .
```
After editable installation (make sure Python's `Scripts` folder is on your Windows `PATH`), run `sweep` from any folder:
```powershell
sweep /commands
```

---

## 2. Using the Local Web UI

Running `sweep` (with no arguments) or `sweep ui`:
1. Checks `%LOCALAPPDATA%\CacheFlow\server.lock` to see if an instance is already alive. If so, it brings up the existing dashboard instead of starting a conflicting server.
2. Starts a local `ThreadingHTTPServer` bound strictly to `127.0.0.1` on an OS-assigned free port (unless `--port N` is specified).
3. Automatically opens your default web browser.

### Top Bar Controls
- **Standard / Admin pill:** Shows whether CacheFlow is running elevated.
- **Freed so far pill:** Total space reclaimed across all recorded cleanup runs.
- **Appearance:** Match system, Light or Dark (remembered in this browser).
- **Rescan (↻):** Re-evaluates disk targets, inventory and history (plus the Explorer if it has been opened).
- **Stop (⏻):** Asks to confirm, then shuts down the Python server and removes `server.lock` so nothing keeps running in the background.

### Dashboard Tabs

1. **Overview**
   - Total space you can reclaim right now, a ring showing where it sits (Temp & Trash, Windows caches, Browser & app caches, Developer caches), and the biggest caches as a bar chart.
   - Cards for space cleanable now, extra space available with admin, space freed so far (with a trend), and recent temp files kept safe.
   - A summary of your last inventory, or a button to start the first one.

2. **Clean**
   - **Keep temp files newer than:** `24 h` (default), `48 h`, `7 days`, `30 days`, `No limit`, or **Custom** hours. Applies to targets marked **Age guard**.
   - **Targets** grouped by tier, each with a **Select all** box. Badges show **Needs admin**, **Age guard**, how many recent files are kept, and when an app is open (its cache files may be locked). Hover or focus a size to see the folders it covers.
   - **Admin-only targets are measured before you clean:** folders a standard user can read show their size; folders that can't be read say **Hidden** or show **≥** (at least) a size.
   - Apps or tools that aren't installed collapse into one "Not on this PC" line per group.
   - **Clean selected** opens a confirmation listing every target and size, the age rule, whether the Recycle Bin is included, and whether Windows will ask for admin. The result card shows space freed, files kept as recent, files **in use** (with "close the app" hints) and files where **access was denied**, plus any messages.

3. **Explorer** (read-only)
   - Loads when first opened. Nothing here can be deleted from CacheFlow.
   - **Project build folders** with totals per kind and a size bar; **Downloads** switches between **Old installers** (set **Older than** in days) and **Largest**.
   - **Show** opens the item in Windows File Explorer (`explorer.exe /select,...`).

4. **Inventory**
   - Before the first sweep, a panel explains what is counted and skipped, with **Start sweep**.
   - While sweeping: live counts, the drive being scanned, and **Cancel**.
   - Afterwards: Images, Video, Audio, Documents, Archives & installers and `.env` files, each with count, size and change since the baseline; plus **Large files (100 MB and up)** and **.env files** lists with a path filter and **Show** buttons.

5. **History**
   - Total freed, number of cleanups, biggest single cleanup, a chart of the last runs, and the cleanup log. Click a run to see each target's result. The path to `history.jsonl` is shown.

---

## 3. Using the CLI & `/commands`

View the built-in cheat-sheet anytime:
```powershell
sweep /commands
```
*(Aliases: `sweep commands`, `sweep /?`, `sweep --help`)*

### `sweep ui`
```powershell
sweep ui                  # Start server and open browser automatically
sweep ui --no-browser     # Start server and print URL without opening a tab
sweep ui --port 8765      # Bind to a specific localhost port
```

### `sweep scan`
Runs a non-destructive dry-run scan across all 19 allowlisted targets:
```powershell
sweep scan                # Uses default 24h temp age guard
sweep scan --age 48       # Protects temp files created/modified in last 48h
sweep scan --age 0        # Includes all unlocked temp files regardless of age
```

### `sweep clean`
Previews your selected targets, prompts `[y/N]` for confirmation unless `--yes` is supplied, executes permanent deletion on unlocked files, and logs the run to SQLite + `history.jsonl`.

```powershell
# Interactive clean of Tier 1 (User Temp, Recycle Bin, User Crash Dumps) with 24h guard
sweep clean

# Clean Tier 1 + Tier 3 (Browsers, Apps, GPU caches) with 48h temp guard
sweep clean --tiers 1,3 --age 48

# Non-interactive clean of specific target IDs
sweep clean --targets user_temp,pip_cache,npm_cache --age 72 --yes

# Include Tier 2 Admin targets (triggers one UAC prompt)
sweep clean --tiers 1,2 --elevated
```

### `sweep audit`
Strictly read-only triage for `Downloads` and project build folders:
```powershell
sweep audit                                    # Default: Downloads + %USERPROFILE%, 30-day threshold
sweep audit --stale-days 60                    # Flag installers/archives >= 60 days old
sweep audit --roots "D:\Projects,C:\Work"      # Scan specific workspace roots for target/, node_modules/, etc.
```

### `sweep inventory`
Inspects or runs your user-data baseline sweep:
```powershell
sweep inventory           # Prints latest snapshot (prompts to start if no baseline exists yet)
sweep inventory --sweep   # Runs a fresh user-data sweep immediately
```

### `sweep history`
Prints your lifetime space reclaimed and recent cleanup runs:
```powershell
sweep history
```

---

## 4. Cleanable Target Catalog (Tiers 1–4)

### Tier 1 — Core Temp & Trash *(Default Selected)*
| Target ID | Name | Path / Mechanism | Age Guard | Admin |
| --- | --- | --- | --- | --- |
| `user_temp` | User Temp (`%TEMP%`) | `%TEMP%`, `%TMP%`, `%LOCALAPPDATA%\Temp` | Yes | No |
| `recycle_bin` | Windows Recycle Bin | `SHQueryRecycleBinW` / `SHEmptyRecycleBinW` | No | No |
| `user_crash_dumps` | User Crash Dumps | `%LOCALAPPDATA%\CrashDumps` | Yes | No |

### Tier 2 — Windows & System Caches *(Opt-In)*
| Target ID | Name | Path | Age Guard | Admin |
| --- | --- | --- | --- | --- |
| `win_thumb_cache` | Windows Thumbnail & Icon Cache | `%LOCALAPPDATA%\Microsoft\Windows\Explorer\thumbcache_*.db`, `iconcache_*.db` | No | No |
| `win_temp` | Windows System Temp | `C:\Windows\Temp` | Yes | **Yes** |
| `windows_update_dl` | Windows Update Download Cache | `C:\Windows\SoftwareDistribution\Download` | No | **Yes** |
| `delivery_opt_cache` | Delivery Optimization Cache | `...\ServiceProfiles\NetworkService\...\DeliveryOptimization\Cache` | No | **Yes** |
| `wer_reports` | Windows Error Reporting Archives | `%ProgramData%\Microsoft\Windows\WER\ReportArchive`, `ReportQueue` | No | **Yes** |

### Tier 3 — Browser, App & GPU Caches *(Opt-In)*
*(Targets cache folders **only** across all profiles—Cookies, History, Bookmarks, Saved Logins, Local Storage, and IndexedDB are never touched.)*

| Target ID | Name | Discovered Locations |
| --- | --- | --- |
| `chrome_cache` | Google Chrome Cache | `Chrome\User Data\<Default / Profile *>\<Cache, Code Cache, GPUCache>` |
| `edge_cache` | Microsoft Edge Cache | `Edge\User Data\<Default / Profile *>\<Cache, Code Cache, GPUCache>` |
| `brave_cache` | Brave Browser Cache | `Brave-Browser\User Data\<Default / Profile *>\<Cache, Code Cache, GPUCache>` |
| `firefox_cache` | Mozilla Firefox Cache | `Mozilla\Firefox\Profiles\*\cache2` |
| `vscode_cache` | VS Code Caches | `%APPDATA%\Code\<Cache, CachedData, CachedExtensionVSIXs>` |
| `discord_cache` | Discord Cache | `%APPDATA%\discord\<Cache, Code Cache, GPUCache>` |
| `gpu_shader_cache` | GPU & DirectX Shader Caches | `D3DSCache`, `NVIDIA\DXCache`, `NVIDIA\GLCache`, `AMD\DxCache` |

### Tier 4 — Developer & Package Caches *(Opt-In, Env-Var Aware)*
| Target ID | Name | Env Override Checked First | Fallback Path |
| --- | --- | --- | --- |
| `pip_cache` | Python pip Cache | `PIP_CACHE_DIR` | `%LOCALAPPDATA%\pip\Cache` |
| `uv_cache` | Python uv Cache | `UV_CACHE_DIR` | `%LOCALAPPDATA%\uv\cache` |
| `cargo_cache` | Rust Cargo Registry Cache | `CARGO_HOME` (`\registry\cache`) | `%USERPROFILE%\.cargo\registry\cache` |
| `npm_cache` | Node npm Cache | `NPM_CONFIG_CACHE` | `%LOCALAPPDATA%\npm-cache`, `%APPDATA%\npm-cache` |

---

## 5. Safety Guardrails & What Is Never Touched

1. **Archive Extraction Timestamp Guard (`max(mtime, ctime)`):**
   When you extract an old `.zip` into `%TEMP%`, extracted files often retain a modified date (`mtime`) from years ago while their NTFS creation date (`ctime`) is right now. CacheFlow evaluates `max(st_mtime, st_ctime)` so newly extracted files are protected by your recency window.
2. **System Marker Skip (`FILE_ATTRIBUTE_SYSTEM`):**
   Files inside `%TEMP%` with `FILE_ATTRIBUTE_SYSTEM` set are skipped automatically.
3. **Strict Lock-Skipping (`WinError 32`):**
   CacheFlow never terminates running apps or stops Windows services (`wuauserv`, `dosvc`). Open/locked files are skipped, counted, and surfaced with app-close hints.
4. **Read-Only File Handling (`WinError 5`):**
   Only when `FILE_ATTRIBUTE_READONLY` is set on a target file will CacheFlow clear the read-only attribute and retry deletion once.
5. **Long-Path & Junction Safety:**
   Uses normalized `\\?\` paths internally for low-level traversal past Windows' 260-character `MAX_PATH` limit while stripping `\\?\` for logs, UI display, and Explorer shell commands. Symlinks and NTFS directory junctions are never followed.
6. **Stale Empty Subdirectory Guard:**
   Root directories (like `%TEMP%`) are never removed. Empty subdirectories inside `%TEMP%` are removed only if the directory itself is older than your cutoff.
7. **System Folders Never Auto-Deleted:**
   `C:\Windows\WinSxS`, `C:\Windows\Prefetch`, browser user databases/cookies, `Downloads`, and personal folders are never auto-cleaned.

---

## 6. Optional Elevated Mode (UAC Deep Clean)

CacheFlow follows **least-privilege separation**:
- The Local Web UI server and SQLite database run strictly under your standard user account.
- If your cleanup selection includes any Tier 2 Admin target (`win_temp`, `windows_update_dl`, `delivery_opt_cache`, `wer_reports`):
  1. The parent process writes a temporary plan containing **only Target IDs and `cutoff_hours`** (never arbitrary file paths).
  2. Windows prompts UAC once via `ShellExecuteExW(..., "runas", ...)` to launch a short-lived worker (`--exec-plan ... --result-out ...`).
  3. Inside the elevated process, every Target ID is independently re-validated against the compiled-in target allowlist before any directory is scanned or cleaned.
  4. The elevated worker writes a JSON result summary back to the handoff file and exits immediately. The non-elevated parent records the result into `sweep.db`—so Admin processes never touch SQLite `-wal`/`-shm` files.

---

## 7. First-Run User-Data Machine Sweep & `.env` Privacy

When you run CacheFlow for the first time (no baseline exists yet), the UI shows a **Start First-Run Machine Sweep** banner (and `sweep inventory` asks before scanning).

- **What it counts:** Scans all fixed local drives (`DRIVE_FIXED`) for **Images**, **Audio**, **Video**, **Documents**, **Archives/Installers**, **`.env` files** (excluding `.env.example`, `.env.sample`, `.env.template`, `.env.dist`), and overall user files.
- **Anti-Inflation Exclusions:** Prunes `Windows`, `Program Files`, `Program Files (x86)`, `ProgramData`, `$Recycle.Bin`, `System Volume Information`, `Recovery`, `PerfLogs`, `AppData`, `.git`, `node_modules`, `target`, `.venv`, `venv`, `__pycache__`, `.cargo`, `.nuget`, and `.gradle` before descending—keeping counts focused on user-saved files rather than OS/app UI assets.
- **OneDrive "Files On-Demand" Protection:** Checks `st_file_attributes` for `FILE_ATTRIBUTE_OFFLINE`, `FILE_ATTRIBUTE_RECALL_ON_OPEN`, and `FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS`. Cloud-only placeholders are tallied separately without opening file handles or triggering cloud downloads.
- **`.env` Privacy Guarantee:** File contents are **never opened or read**. Only counts, byte sizes, timestamps, and local file paths are stored in local SQLite (`%LOCALAPPDATA%\CacheFlow\sweep.db`).
- **Baseline Deltas:** Running **Re-Sweep Machine** (`sweep inventory --sweep`) later shows category count and byte deltas compared to your first baseline snapshot.

---

## 8. Read-Only Explorer (`Downloads` & Build Artifacts)

Both `sweep audit` and the **Read-Only Explorer** tab are strictly read-only:

- **Downloads Triage:** Lists stale installers/archives (`.exe`, `.msi`, `.msix`, `.iso`, `.zip`, `.7z`, `.rar`, `.tar`, `.gz`, `.xz`) older than `--stale-days` (default `30`), plus the top 25 largest files in `Downloads`.
- **Validated Project Build Aggregation:** Aggregating at the folder root keeps huge build caches fast to inspect while verifying sibling marker files so unrelated user folders aren't mislabeled:
  - `target/` -> flagged **only** when a sibling `Cargo.toml` exists
  - `node_modules/` -> flagged **only** when a sibling `package.json` exists
  - `.venv/` or `venv/` -> flagged **only** when `pyvenv.cfg` exists inside it
  - `bin/` and `obj/` -> flagged **only** when a sibling `.csproj`, `.fsproj`, or `.vbproj` exists
  - `__pycache__/` and `.pytest_cache/`

---

## 9. Freed Space Audit Log & Local Storage Files

All persistence lives locally under `%LOCALAPPDATA%\CacheFlow\` (override with the `SWEEP_DATA_DIR` environment variable):

| File | Purpose |
| --- | --- |
| `sweep.db` | SQLite database (`WAL` mode + `busy_timeout=5000`) storing `cleanup_runs`, `machine_snapshots`, and indexed metadata paths |
| `history.jsonl` | Append-only line-delimited JSON audit log of every cleanup run |
| `server.lock` | Ephemeral PID/port/token lock while the Web UI server is running (auto-removed on clean exit) |

Upgrading from DiskSweep: on first run, an existing `%LOCALAPPDATA%\DiskSweep\` folder is moved to `%LOCALAPPDATA%\CacheFlow\`, as long as a `CacheFlow` folder doesn't exist yet. Your history and inventory baseline come along.

---

## 10. Local Web Server Security Model

Even though the UI only listens on loopback (`127.0.0.1`), CacheFlow protects against local cross-site request forgery (CSRF) and duplicate instances:

- **Per-Session Token (`X-Sweep-Token`):** Generated via `secrets.token_urlsafe(24)` at server startup, injected into `index.html`, stripped from the URL via `history.replaceState`, and required on all mutating `POST` routes and sensitive `GET` routes.
- **Host & Origin Validation:** Rejects any request whose `Host` or `Origin` does not match `http://127.0.0.1:<port>` or `http://localhost:<port>` (`403 Forbidden`).
- **Self-Healing Single-Instance Lock:** Probes `/api/health` on an existing `server.lock` port before reusing it so stale lock files left behind after a power failure recover automatically.

---

## 11. Troubleshooting & FAQ

**Q: Why did `sweep clean` free less space than expected for Chrome/Edge/VS Code?**
Open browsers and Electron apps keep active file locks on their cache files. CacheFlow skips locked files safely (`WinError 32`) and shows a hint telling you how much extra space can be reclaimed once you close that app and re-run.

**Q: Does `sweep` require Admin rights?**
No. Tier 1 (`%TEMP%`, Recycle Bin, User Crash Dumps), Tier 3 (browser/app/GPU caches), Tier 4 (pip/uv/cargo/npm caches), `audit`, and `inventory` all work as a standard user. Admin elevation via UAC is only requested if you choose Tier 2 system targets.

**Q: Why did `sweep audit` miss projects stored on my `D:\` drive?**
By default, `sweep audit` scans `%USERPROFILE%`. Pass `--roots` to include other drives or project directories:
```powershell
sweep audit --roots "D:\Projects,E:\Repos"
```

**Q: Can I test or run CacheFlow with an isolated data directory?**
Yes—set `SWEEP_DATA_DIR` before running:
```powershell
$env:SWEEP_DATA_DIR = "C:\Temp\CacheFlowTest"
python sweep.py scan
```

**Q: How do I run the automated test suite?**
```powershell
python -m unittest discover -s tests -v
```
