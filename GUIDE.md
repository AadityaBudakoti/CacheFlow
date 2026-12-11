# CacheFlow (`sweep`) — Comprehensive User Guide

Welcome to **CacheFlow** (`sweep`), a completely offline Windows storage cleaner, project build-folder explorer, and personal data baseline tracker built exclusively with Python's standard library.

---

## Table of Contents

1. [Installation & Launching](#1-installation--launching)
2. [Using the Local Web UI](#2-using-the-local-web-ui)
3. [Using the CLI & `/commands`](#3-using-the-cli--commands)
4. [Cleanable Target Catalog (Tiers 1–4)](#4-cleanable-target-catalog-tiers-14)
5. [Safety Guardrails & What Is Never Touched](#5-safety-guardrails--what-is-never-touched)
6. [Optional Elevated Mode (UAC Deep Clean)](#6-optional-elevated-mode-uac-deep-clean)
7. [First-Run User-Data Machine Sweep & `.env` Privacy](#7-first-run-user-data-machine-sweep--env-privacy)
8. [Explorer (`Downloads` & Build Folders)](#8-explorer-downloads--build-folders)
9. [Freed Space Audit Log & Local Storage Files](#9-freed-space-audit-log--local-storage-files)
10. [Local Web Server Security Model](#10-local-web-server-security-model)
11. [Troubleshooting & FAQ](#11-troubleshooting--faq)
12. [Tidy: Duplicates & Folder Sorting](#12-tidy-duplicates--folder-sorting)
13. [Space Map](#13-space-map)
14. [Shrinking WSL and Docker Disks](#14-shrinking-wsl-and-docker-disks)

---

## 1. Installation & Launching

### Requirements
- Windows 10 or Windows 11 (works on standard user accounts; UAC only prompted if you explicitly enable Tier 2 system targets).
- Python **3.11 or newer** (`python` or `py -3` available in Command Prompt / PowerShell).
- Zero third-party Python packages or external CDN assets required.

### Option 0: The Setup .exe
Run `CacheFlow-Setup-<version>.exe`. By default it installs for your account only (no admin prompt) into `%LOCALAPPDATA%\Programs\CacheFlow`; any folder on any drive works too, and *for all users* installs into Program Files after an admin prompt. CacheFlow keeps its data in `%LOCALAPPDATA%\CacheFlow` wherever it's installed.
- **Uninstall:** click **Uninstall CacheFlow** in the Start menu or in the install folder, or use **Settings › Apps › Installed apps**. Windows asks once to confirm; CacheFlow is closed first if it's running. Your history and Tidy journal are kept.
- CacheFlow opens in **its own window** (Microsoft Edge WebView2). If WebView2 isn't available it opens in your default browser, exactly as `sweep.bat` does.
- **Closing the window stops CacheFlow.** If a clean, a Tidy run, a space map or a disk step is still running, it asks first. **Stop CacheFlow** in the page closes the window too.
- Starting it again while it's running opens another window onto the same CacheFlow instead of a second copy.
- The setup isn't code-signed yet: SmartScreen may say *"Windows protected your PC"*; choose **More info › Run anyway**.
- `CacheFlow.exe` with arguments behaves like `sweep` (for example `CacheFlow.exe scan`), though it shows no console window; use `sweep` from source for terminal use.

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
   - Total space you can reclaim right now, a ring showing where it sits (Temp & Trash, Windows caches, Browser & app caches, Developer caches), and the biggest caches as a bar chart. Hover a ring segment (or focus the ring and use the arrow keys) to see that group's size and share.
   - **While a scan runs** the total climbs as each cache is read, with "Checking *name* · 7 of 19" and a progress bar, and the ring fills in group by group. Nothing is deleted while scanning.
   - When less than 1 MB is left anywhere, the top card says **All clean**.
   - Cards for space cleanable now, extra space available with admin, space freed so far (with a trend), and recent temp files kept safe.
   - A summary of your last inventory, or a button to start the first one.

2. **Clean**
   - **Keep temp files newer than:** `24 h` (default), `48 h`, `7 days`, `30 days`, `No limit`, or **Custom** hours. Applies to targets marked **Age guard**.
   - **Targets** grouped by tier, each with a **Select all** box. Badges show **Needs admin**, **Age guard**, how many recent files are kept, and when an app is open (its cache files may be locked). Hover or focus a size to see the folders it covers.
   - **Live scan:** changing the age limit rescans in the background. The cache being read is highlighted and its size counts up; caches not re-read yet say "Up next" and keep their last numbers. A newer age limit replaces a scan still running.
   - **Live cleanup:** after you confirm, each selected cache counts down as files are deleted and gets a tick when done; the clean bar shows the space freed so far. Before system caches, it waits for the Windows admin prompt and says so. A cleanup can't be cancelled part-way (deleted files can't come back), and **Stop** waits until it finishes.
   - **Admin-only targets are measured before you clean:** folders a standard user can read show their size; folders that can't be read say **Hidden** or show **≥** (at least) a size.
   - Apps or tools that aren't installed collapse into one "Not on this PC" line per group.
   - **Clean selected** opens a confirmation listing every target and size, the age rule, whether the Recycle Bin is included, and whether Windows will ask for admin. The result card shows space freed, files kept as recent, files **in use** (with "close the app" hints) and files where **access was denied**, plus any messages.

3. **Tidy** (duplicates and sorting; nothing is ever deleted, every run can be undone)
   - Pick **Downloads**, **Desktop**, **Documents**, or **Choose folder…** (opens the normal Windows folder picker). **Also find copies in my other folders** is on by default.
   - **Scan folder** shows each step as it happens (listing, searching other folders, comparing sizes, checking contents, building the plan) and can be cancelled. Nothing changes while scanning.
   - The plan shows how much space comes back, each set of identical files with the copy being kept (and why), and the category folders loose files will go into. Swap which copy to keep, untick copies or files to leave them alone, or tick a copy outside the folder to recycle it too.
   - **Apply…** confirms, then shows live progress. **Undo** is on the result card and on each of the last 10 runs under **Recent runs**; expand a run to see what happened to every file.
   - If CacheFlow was closed mid-run, a banner offers **Finish** or **Put back**. See [section 12](#12-tidy-duplicates--folder-sorting).

4. **Explorer**
   - Loads when first opened. Nothing here is deleted for good.
   - **Project build folders** with totals per kind, a size bar and **Last used**. Tick the ones you're done with and choose **Move to Recycle Bin**; **Only if unused for** (default 14 days) greys out folders whose project you've touched recently. Progress shows live, and the result card has **Undo** and the reason for anything left alone. See [section 8](#8-explorer-downloads--build-folders).
   - **Downloads** switches between **Old installers** (set **Older than** in days) and **Largest**. These are only listed.
   - **Show** opens the item in Windows File Explorer (`explorer.exe /select,...`).

5. **Space map**
   - Pick a drive, your user folder, or **Choose folder…**, then **Map it**. The size found so far, file and folder counts and the folder being read update live; **Stop mapping** ends it.
   - The map: bigger tile, more space, coloured by file type. Each folder shows what's inside it; double-click (or Enter, or **Open**) goes in, the breadcrumb and ← come back out. The legend picks out one type.
   - **WSL and Docker disks** (below the map) lists the disk files of WSL 2 distros and Docker Desktop. **Shrink…** walks you through freeing space inside, stopping WSL and compacting the file; each step runs only when you click it. See [section 14](#14-shrinking-wsl-and-docker-disks).
   - Click a tile for its size and share. **Show** opens it in File Explorer; build folders (`node_modules`, `target`, `.venv`, …) also offer **Recycle**, with the same checks and undo as Explorer. See [section 13](#13-space-map).

6. **Inventory**
   - Before the first sweep, a panel explains what is counted and skipped, with **Start sweep**.
   - While sweeping: live counts per kind that tick up as files are found, the drive being scanned, and **Cancel**.
   - Afterwards: Images, Video, Audio, Documents, Archives & installers and `.env` files, each with count, size and change since the baseline; plus **Large files (100 MB and up)** and **.env files** lists with a path filter and **Show** buttons.

7. **History**
   - Total freed, number of cleanups, biggest single cleanup, a chart of the last 10 runs with one bar per group (hover or use the arrow keys to see each group's share), and the cleanup log. Click a run to see each target's result. The path to `history.jsonl` is shown.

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

### `sweep tidy`
Shows a Tidy plan for Downloads (or `--folder`), then applies it with `--apply`. Nothing changes without `--apply`.
```powershell
sweep tidy                                   # plan for Downloads, duplicates searched everywhere
sweep tidy --folder "%USERPROFILE%\Desktop" --here-only
sweep tidy --apply                           # asks before changing anything (add --yes to skip)
sweep tidy --runs                            # recent runs and their undo commands
sweep tidy --undo 7
```
While the dashboard is open, use its Tidy tab instead (the CLI refuses so two processes never work on the same journal).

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
| `yarn_cache` | Yarn Cache | `YARN_CACHE_FOLDER` | `%LOCALAPPDATA%\Yarn\Cache`, `%LOCALAPPDATA%\Yarn\Berry\cache` |
| `pnpm_store` | pnpm Store (unused packages) *(cleaned with `pnpm store prune`)* | `NPM_CONFIG_STORE_DIR` | `%LOCALAPPDATA%\pnpm\store`, `<each fixed drive>\.pnpm-store` |
| `gradle_cache` | Gradle Caches | `GRADLE_USER_HOME` (`\caches`) | `%USERPROFILE%\.gradle\caches` |
| `maven_repo` | Maven Local Repository | — | `%USERPROFILE%\.m2\repository` (also holds anything you `mvn install`ed yourself) |
| `nuget_cache` | NuGet Package Caches | `NUGET_PACKAGES` | `%USERPROFILE%\.nuget\packages`, `%LOCALAPPDATA%\NuGet\v3-cache`, `plugins-cache` |
| `go_mod_cache` | Go Module Cache | `GOMODCACHE`, then `GOPATH` | `%USERPROFILE%\go\pkg\mod` |
| `go_build_cache` | Go Build Cache | `GOCACHE` | `%LOCALAPPDATA%\go-build` |
| `conda_pkgs` | Conda Package Cache (unused) *(cleaned with `conda clean --all`)* | `CONDA_PKGS_DIRS` | `pkgs` of Miniconda/Anaconda/Miniforge/Mambaforge, `%USERPROFILE%\.conda\pkgs` |

pnpm and conda hard-link files from their stores into your projects and environments, so deleting store files by hand could break them. For these two, CacheFlow only counts files that nothing else links to, and cleans by running the tool's own command (stopped after 15 minutes). If the tool isn't installed, the target shows as not found and is left alone.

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

## 8. Explorer (`Downloads` & Build Folders)

`sweep audit` is read-only. In the **Explorer** tab, `Downloads` is read-only too; project build folders can be moved to the Recycle Bin:

- **Downloads Triage:** Lists stale installers/archives (`.exe`, `.msi`, `.msix`, `.iso`, `.zip`, `.7z`, `.rar`, `.tar`, `.gz`, `.xz`) older than `--stale-days` (default `30`), plus the top 25 largest files in `Downloads`.
- **Validated Project Build Aggregation:** Aggregating at the folder root keeps huge build caches fast to inspect while verifying sibling marker files so unrelated user folders aren't mislabeled:
  - `target/` -> flagged **only** when a sibling `Cargo.toml` exists
  - `node_modules/` -> flagged **only** when a sibling `package.json` exists
  - `.venv/` or `venv/` -> flagged **only** when `pyvenv.cfg` exists inside it
  - `bin/` and `obj/` -> flagged **only** when a sibling `.csproj`, `.fsproj`, or `.vbproj` exists
  - `__pycache__/` and `.pytest_cache/`
- **Moving build folders to the Recycle Bin:** Tick folders and choose **Move to Recycle Bin**. Just before each one moves, CacheFlow checks it again and leaves it alone if:
  - its project (the build folder or the project's own top-level files) was used within **Only if unused for** days (default `14`);
  - it's no longer the same folder you picked, no longer next to its project file, a link to somewhere else, or outside your user folder;
  - a program has it open, or it's too big for the Recycle Bin (Windows would otherwise delete it for good).

  Every move is journaled like a Tidy run, so it's listed under **Recent runs** on the Tidy tab and can be **undone** while the folder is still in the Recycle Bin. If you've emptied the bin since, run the project's install or build command (`npm install`, `cargo build`, `pip install -r requirements.txt`, `dotnet build`) to make it again.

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

### Animations

Numbers glide to new values, charts draw in when their tab opens, table rows appear one after another and size bars grow. All of it follows Windows' **Show animations** setting (Settings → Accessibility → Visual effects): with it off, everything appears at once.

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

---

## 12. Tidy: Duplicates & Folder Sorting

Tidy has the opposite safety contract to the cleaner: **it never permanently deletes anything.**

**What to do.** Pick **Both** (the default), **Find duplicates** (extra copies go to the Recycle Bin; loose files stay put) or **Sort loose files** (files sitting directly in the folder go into category folders; no duplicate search, so it's quick and never looks outside the folder). The choice is remembered.

**What it finds.** Exact duplicates only: files are grouped by size, then by a hash of their first and last 4 KB, then by a full SHA-256. Results are cached by file ID, size and modified time in `sweep.db`, so the next scan only re-reads files that changed. With *other folders* on, Tidy walks your fixed drives with the same exclusions as the inventory sweep (Windows, Program Files, ProgramData, AppData, dev folders, OneDrive online-only files), keeping only files whose size matches one in the chosen folder.

**Which copy is kept.** A copy outside the scanned folder (you've already put it away) → a copy in a subfolder rather than loose → the original name rather than `(1)`, ` - Copy` or `Copy of` → the least nested → the oldest. The reason is shown for every set, and you can pick another copy.

**What gets recycled.** Only the other copies *inside the scanned folder*, unless you tick one elsewhere. Files are sent to the Recycle Bin with `SHFileOperationW` (`FOF_ALLOWUNDO`); Tidy first skips files the bin can't take (removable/network drives, a bin set to delete immediately, files bigger than the bin, paths over 259 characters), and Windows is told to ask rather than silently delete if anything else goes wrong.

**What gets sorted.** Only files sitting directly in the chosen folder, by extension, into `Documents`, `Images`, `Installers`, `Archives`, `Media` and `Code & Data` inside it. Existing subfolders are never touched. Name clashes become `name (1).ext`; nothing is overwritten.

**Never touched.** Hidden and system files, empty files, downloads still in progress (`.crdownload`, `.part`, `.partial`, `.download`, `.tmp`), shortcuts/symlinks/junctions, online-only cloud files, and hard links of the same file. Tidy refuses drive roots, your whole user folder, and Windows/app folders.

**Before every change** Tidy re-checks the file's size, modified time and file ID against the scan, and that the kept copy is still there and unchanged. Anything that changed is left alone and listed.

**Undo.** Every run is written to `sweep.db` before anything changes, and each step is committed as it finishes. Undo moves sorted files back and restores recycled copies by reading the Recycle Bin's own index (`$I` files). If the bin was emptied, the copy is re-created from the kept file — only after re-hashing it and confirming it still matches. A file that comes back to a spot now taken gets `(restored)` added. If CacheFlow stops mid-run, the next launch offers **Finish** or **Put back**.

**Clean tab interaction.** While Tidy runs can still be undone, the Clean tab's **Windows Recycle Bin** target is unticked by default and explains what emptying it would mean; the API refuses to empty it without that acknowledgement.

## 13. Space Map

The **Space map** tab shows where the space on a drive or in a folder goes. It only reads folder listings and file sizes: nothing is opened, moved or changed by mapping.

- **What's counted.** The space each file takes on this drive (Explorer's "Size on disk" for sparse, compressed and partly-downloaded cloud files; the plain size for everything else). The map never leaves the drive you picked: a folder that is really another drive or a cloud drive is left out and named under the map, so map that drive on its own. Links and junctions aren't followed, so nothing is counted twice. OneDrive files that are online-only take no space on this PC, so they're listed apart. Folders Windows won't let you read (often system folders) are counted and named, and their size is missing from the map.
- **A whole drive** also gets **Used, but not readable here** (space in use that the walk couldn't see: system files, other users' folders, restore points) and, if you switch it on, **Free space**.
- **Small things are grouped.** To keep the map quick, tiles smaller than about 1/40,000 of what was mapped are grouped: a folder too small to break down shows as one tile ("Folder · 312 files, too small to break down"), and small files of one type show as "1,204 smaller files". A small folder (one project) keeps detail down to 64 KB.
- **Colours** follow file type: videos, pictures, music, documents, archives and installers, apps and games, code and build output (everything under `node_modules`, `target`, `.venv` and similar counts as build output), system and temp, other. A folder takes the colour of its largest type.
- **Recycle** appears on build folders. It uses the Explorer's move to the Recycle Bin: re-checked first (project not used in the last 14 days, not open in another program, small enough for the bin), journaled, and undoable from the Tidy tab. The folder leaves the map once it's gone.
- The map stays while you use other tabs. Mapping a new place replaces it.

## 14. Shrinking WSL and Docker Disks

WSL 2 distros and Docker Desktop keep everything in `.vhdx` disk files. They grow as you add files but never give the space back on their own, even after you delete things inside. The **WSL and Docker disks** panel on the Space map tab finds them and walks you through getting the space back. Nothing runs until you click it.

**Which disks.** WSL 2 distros come from WSL's own registry entries (WSL 1 distros have no disk file). Docker Desktop's data disk is found at `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`, the older `...\wsl\data\ext4.vhdx`, or the location set in Docker Desktop's settings. CacheFlow never takes a disk path from anywhere else.

**The steps.**
1. **Docker: free space inside.** Shows what Docker is storing (`docker system df`), then removes images no container uses and the build cache (`docker image prune --all` and `docker builder prune --all`). Containers and volumes are kept. Needs Docker Desktop running. You can skip it.
   **WSL: back up (recommended).** `wsl --export` saves the distro as a `.tar` in `Documents\CacheFlow backups`. `wsl --import` brings it back if anything ever goes wrong. You can skip it if you have a backup.
2. **Stop WSL.** Quit Docker Desktop yourself first (right-click the whale by the clock, then *Quit Docker Desktop*); CacheFlow won't close it for you. Then `wsl --shutdown` stops every distro.
3. **Compact.** Windows asks for admin permission, then `diskpart` opens the file read-only, compacts it and detaches it (`select vdisk` → `attach vdisk readonly` → `compact vdisk` → `detach vdisk`). This works on every Windows edition, including Home. The result shows the size before and after.

Each step is checked again before it runs: compacting is refused while WSL or Docker Desktop is running, or if the disk is **sparse**. A sparse disk already gives space back by itself and can't be compacted. CacheFlow won't switch a disk to sparse: WSL now puts that setting behind an `--allow-unsafe` flag because it can corrupt data.

Compacting frees only what's empty inside the disk, so delete or prune first. If a distro's disk barely shrinks, the space is still in use inside it: delete files there first (`du -sh ~/* | sort -h` in the distro shows the biggest folders).

