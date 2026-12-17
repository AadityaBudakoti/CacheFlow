# CacheFlow user guide

This guide goes through each part of CacheFlow, lists every location it can clean, and explains the checks it makes before changing anything. For a short overview, see the [README](README.md).

1. [Installing and uninstalling](#1-installing-and-uninstalling)
2. [The window](#2-the-window)
3. [Overview](#3-overview)
4. [Clean](#4-clean)
5. [Tidy](#5-tidy)
6. [Explorer](#6-explorer)
7. [Space map](#7-space-map)
8. [WSL and Docker disks](#8-wsl-and-docker-disks)
9. [Inventory](#9-inventory)
10. [History and your data folder](#10-history-and-your-data-folder)
11. [Safety checks](#11-safety-checks)
12. [How the app talks to itself](#12-how-the-app-talks-to-itself)
13. [Troubleshooting](#13-troubleshooting)

---

## 1. Installing and uninstalling

Download `CacheFlow-Setup-<version>.exe` from the [latest release](https://github.com/AadityaBudakoti/CacheFlow/releases/latest) and run it. You need Windows 10 or 11.

- By default it installs for your account only, into `%LOCALAPPDATA%\Programs\CacheFlow`, without asking for admin rights.
- You can pick any other folder on any drive. Choosing *for all users* installs into Program Files and asks for admin rights once.
- It adds **CacheFlow** and **Uninstall CacheFlow** to the Start menu. An **Uninstall CacheFlow** shortcut is also placed in the install folder.
- **Create a desktop shortcut** is ticked by default. If you untick it, you can add one later with **Add to desktop** at the top of the CacheFlow window. That button disappears once the shortcut is there, and comes back if you delete the shortcut.

The installer isn't code-signed yet, so SmartScreen may show "Windows protected your PC". Click **More info**, then **Run anyway**.

To uninstall, use either **Uninstall CacheFlow** shortcut, or Settings > Apps > Installed apps. Windows asks once to confirm and closes CacheFlow if it's running. The desktop shortcut is removed too, whether setup or the **Add to desktop** button made it.

At the end you're asked **Also delete CacheFlow's data?** This is your cleaning history, Tidy's undo history and the window's settings in `%LOCALAPPDATA%\CacheFlow`.
- **No** (the default) keeps it, so a reinstall picks up where you left off.
- **Yes** deletes it. Files Tidy moved stay where they are, but those moves can't be undone any more.

A silent uninstall (`/VERYSILENT`) keeps the data unless you add `/DELETEDATA`.

Installing a newer version over an older one keeps everything.

## 2. The window

CacheFlow opens in its own window, using Microsoft Edge WebView2. WebView2 ships with Windows 11 and nearly every Windows 10 PC. If it isn't available, CacheFlow opens in your default browser instead and works the same way.

The top bar shows:
- how much space CacheFlow has freed so far
- whether CacheFlow is running as Standard or Admin
- the appearance switch: match Windows, light or dark
- **Rescan** (↻), which checks every cache, your inventory and history again
- **Stop** (⏻), which shuts CacheFlow down

Closing the window also stops CacheFlow. If a clean, a Tidy run, a space map or a disk step is still running, it asks first. Opening CacheFlow while it's already running opens another window onto the same copy.

Numbers count to their new values, charts draw in and rows slide into place. All of it follows Windows' **Animation effects** setting (Settings > Accessibility > Visual effects); with it off, everything appears at once.

## 3. Overview

The first tab answers "how much can I get back right now?"

- A total of what can be cleaned, a ring split into Temp & Trash, Windows caches, Browser & app caches and Developer caches, and a bar chart of the biggest caches. Hover over a ring segment, or focus the ring and use the arrow keys, to see its size and share.
- While the scan runs, the total climbs as each cache is read ("Checking Chrome · 7 of 27"), and the ring fills in group by group. Scanning never deletes anything.
- Cards for space cleanable now, extra space that needs admin rights, space freed so far, and recent temp files being kept safe.
- A summary of your inventory, or a button to make the first one.

When less than 1 MB is left to clean, the top card says **All clean**.

## 4. Clean

### Choosing what to clean

- **Keep temp files newer than** (24 hours by default; also 48 hours, 7 days, 30 days, no limit, or a custom number of hours). This applies to targets marked **Age guard**. Changing it rescans in the background.
- Targets are grouped by tier, with **Select all** for each group. Badges show **Needs admin**, **Age guard**, how many recent files are being kept, and when an app is open, which means some of its files may be in use.
- Hover over or focus a size to see the folders it covers.
- Apps and tools that aren't installed are collapsed into one "Not on this PC" line per group.
- Admin-only targets are measured too, as far as a normal account can see. A size starting with **≥** means "at least this much". **Hidden** means Windows won't show the folder without admin rights.

### Cleaning

**Clean selected** opens a confirmation that lists:
- every target and its size
- the age rule
- whether the Recycle Bin will be emptied
- whether Windows will ask for admin rights

After you confirm:
- Each target counts down as its files are deleted and is ticked when done.
- If system caches are included, CacheFlow waits for the Windows admin prompt and says so.
- A clean can't be stopped part-way, because deleted files can't come back.

The result shows:
- space freed
- files kept because they were recent
- files that were in use, with a hint about which app to close
- files Windows wouldn't let CacheFlow delete

### Everything CacheFlow can clean

**Tier 1: temp files and trash** (selected by default)

| Target | Where |
| --- | --- |
| Your temp folder | `%TEMP%`, `%TMP%`, `%LOCALAPPDATA%\Temp` (age guard) |
| Recycle Bin | Emptied through Windows itself |
| Crash dumps | `%LOCALAPPDATA%\CrashDumps` (age guard) |

**Tier 2: Windows caches** (opt in)

| Target | Where | Admin |
| --- | --- | --- |
| Thumbnail and icon cache | `%LOCALAPPDATA%\Microsoft\Windows\Explorer\thumbcache_*.db`, `iconcache_*.db` | No |
| Windows temp | `C:\Windows\Temp` (age guard) | Yes |
| Windows Update downloads | `C:\Windows\SoftwareDistribution\Download` | Yes |
| Delivery Optimization | `...\ServiceProfiles\NetworkService\...\DeliveryOptimization\Cache` | Yes |
| Error reports | `%ProgramData%\Microsoft\Windows\WER\ReportArchive`, `ReportQueue` | Yes |

**Tier 3: browser, app and GPU caches** (opt in). Only cache folders, in every browser profile. Cookies, history, bookmarks, saved logins, local storage and IndexedDB are never touched.

| Target | Where |
| --- | --- |
| Chrome, Edge, Brave | `User Data\<each profile>\Cache`, `Code Cache`, `GPUCache` |
| Firefox | `Mozilla\Firefox\Profiles\*\cache2` |
| VS Code | `%APPDATA%\Code\Cache`, `CachedData`, `CachedExtensionVSIXs` |
| Discord | `%APPDATA%\discord\Cache`, `Code Cache`, `GPUCache` |
| GPU shader caches | `D3DSCache`, `NVIDIA\DXCache`, `NVIDIA\GLCache`, `AMD\DxCache` |

**Tier 4: developer caches** (opt in). If you've moved a cache with the tool's own setting, CacheFlow reads that setting first.

| Target | Setting checked first | Usual location |
| --- | --- | --- |
| pip | `PIP_CACHE_DIR` | `%LOCALAPPDATA%\pip\Cache` |
| uv | `UV_CACHE_DIR` | `%LOCALAPPDATA%\uv\cache` |
| Cargo registry | `CARGO_HOME` | `%USERPROFILE%\.cargo\registry\cache` |
| npm | `NPM_CONFIG_CACHE` | `%LOCALAPPDATA%\npm-cache`, `%APPDATA%\npm-cache` |
| Yarn | `YARN_CACHE_FOLDER` | `%LOCALAPPDATA%\Yarn\Cache`, `%LOCALAPPDATA%\Yarn\Berry\cache` |
| pnpm store (unused packages) | `NPM_CONFIG_STORE_DIR` | `%LOCALAPPDATA%\pnpm\store`, `.pnpm-store` at the root of each drive |
| Gradle | `GRADLE_USER_HOME` | `%USERPROFILE%\.gradle\caches` |
| Maven | — | `%USERPROFILE%\.m2\repository` (also holds anything you `mvn install`ed yourself) |
| NuGet | `NUGET_PACKAGES` | `%USERPROFILE%\.nuget\packages`, `%LOCALAPPDATA%\NuGet\v3-cache`, `plugins-cache` |
| Go modules | `GOMODCACHE`, then `GOPATH` | `%USERPROFILE%\go\pkg\mod` |
| Go build cache | `GOCACHE` | `%LOCALAPPDATA%\go-build` |
| conda packages (unused) | `CONDA_PKGS_DIRS` | `pkgs` in Miniconda, Anaconda, Miniforge or Mambaforge, and `%USERPROFILE%\.conda\pkgs` |

pnpm and conda link files from their stores into your projects and environments, so deleting store files by hand could break them. For these two, CacheFlow only counts files nothing else uses, and cleans by running the tool's own command (`pnpm store prune`, `conda clean --all`). If the tool isn't installed, the cache is left alone.

### Admin rights

CacheFlow itself always runs as you. When you clean a Windows cache that needs admin rights, Windows asks once, and a small helper does just that part. The helper is told only which targets to clean and the age rule, never file paths. It checks each target against CacheFlow's built-in list before touching anything, reports back, and exits.

## 5. Tidy

Tidy cleans up a folder like Downloads or Desktop. It never deletes: extra copies go to the Recycle Bin and sorted files are moved, and you can undo either.

### Choosing what it does

Pick a folder (**Downloads**, **Desktop**, **Documents** or **Choose folder…**), then **What to do**:

- **Both** (the default) finds duplicates, then sorts the loose files.
- **Find duplicates** sends the extra copies to the Recycle Bin and leaves loose files where they are.
- **Sort loose files** moves files sitting directly in the folder into Documents, Images, Installers, Archives, Media and Code & Data. It doesn't search for duplicates, so it's quick, and it never looks outside the folder.

CacheFlow remembers your choice. **Also find copies in my other folders** (on by default) checks your other folders for copies of files in this one.

### What counts as a duplicate

Only exact copies. Files are grouped by size, then by a hash of their first and last few KB, then by a full SHA-256 of the whole file. Results are cached, so a second scan only rereads files that changed.

### Reviewing and applying

The plan shows how much space comes back, each set of identical files with the copy being kept and why, and which folder each loose file will go into. You can keep a different copy, untick anything to leave it alone, or tick a copy outside the folder to recycle that too.

**Apply…** asks once more, then shows progress live.

### Undo

Every run is written down before anything changes, and each step is recorded as it finishes. Undo moves sorted files back and restores recycled copies from the Recycle Bin. If you've emptied the bin since, the copy is recreated from the identical one that was kept. The last 10 runs can be undone, from the result card or from **Recent runs**; expand a run to see what happened to each file.

If CacheFlow was closed partway through a run, it offers to **Finish** or **Put back** the next time it starts.

## 6. Explorer

Explorer loads when you first open it.

### Build folders

Project build folders are listed with their size, a size bar, and when the project was last used. A folder only counts if its project is really there:
- `node_modules` next to a `package.json`
- Rust `target` next to a `Cargo.toml`
- `.venv` or `venv` containing `pyvenv.cfg`
- .NET `bin` and `obj` next to a `.csproj`, `.fsproj` or `.vbproj`
- `__pycache__` and `.pytest_cache`

Tick the ones you're done with and choose **Move to Recycle Bin**. **Only if unused for** (14 days by default) greys out projects you've used recently. Just before each folder moves, it's checked again and left alone if:
- its project was used within that time
- it isn't the same folder you picked, its project file has gone, it's a link to somewhere else, or it's outside your user folder
- a program has it open, or it's too big for the Recycle Bin (Windows would otherwise delete it permanently)

The result card has **Undo** and the reason for anything left alone. The run also appears under **Recent runs** on the Tidy tab. If you've emptied the Recycle Bin since, run the project's install or build command to make the folder again, for example `npm install`, `cargo build` or `dotnet build`.

### Downloads

**Downloads** lists old installers and archives (`.exe`, `.msi`, `.msix`, `.iso`, `.zip`, `.7z`, `.rar`, `.tar`, `.gz`, `.xz`), older than 30 days by default, and the largest files. These are listed only. **Show** opens any of them in File Explorer.

## 7. Space map

The Space map shows where the space on a drive or folder goes. It only reads folder listings and file sizes; mapping never changes anything.

### Making a map

Pick a drive, your user folder, or **Choose folder…**, then **Map it**. While it reads, you see:
- the size found so far
- the file and folder counts
- the folder being read

**Stop mapping** ends it. A whole drive can take a minute or two.

### Reading the map

- The bigger the tile, the more space it takes. Each folder shows what's inside it.
- Double-click a folder (or press Enter, or click **Open**) to go into it. Use the breadcrumb or ← to come back out.
- Colours follow file type: videos, pictures, music, documents, archives and installers, apps and games, code and build output, system and temp, and other. Everything inside `node_modules`, `target`, `.venv` and similar folders counts as build output. A folder takes the colour of its largest type.
- Click a colour in the legend to pick out that type.
- Click a tile to see its size and share. **Show** opens it in File Explorer. Build folders also offer **Recycle**, with the same checks and undo as Explorer.

### What's counted

- Each file counts the space it actually takes on the drive. This matters for files that aren't fully stored there: online-only OneDrive and Google Drive files count as nothing, and sparse or compressed files count only what they use.
- The map never leaves the drive you picked. A folder that is really another drive, or a cloud drive, is left out and named under the map. Map that drive separately.
- Links and junctions aren't followed, so nothing is counted twice.
- Folders Windows won't let you read are counted and named, but their size is missing from the map.
- On a whole drive you also get a usage bar, a **Used, but not readable here** tile (system files, other users' folders, restore points) and, if you switch it on, **Free space**.

### Small items

To keep the map quick, small things are grouped:
- a folder too small to break down shows as one tile ("Folder · 312 files")
- small files of one type show as "1,204 smaller files"

A small folder, such as a single project, keeps detail down to 64 KB.

The map stays while you use other tabs. Mapping somewhere new replaces it.

## 8. WSL and Docker disks

WSL 2 distros and Docker Desktop keep everything in `.vhdx` disk files. These grow as you add files but never give the space back on their own, even after you delete things inside them. The panel under the Space map finds them and walks you through getting the space back. Nothing runs until you click it.

### Which disks

- **WSL distros:** read from WSL's own list of installed distros. WSL 1 distros have no disk file.
- **Docker Desktop:** found in `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`, the older `...\wsl\data\ext4.vhdx`, or wherever Docker Desktop's settings have moved it.

### The steps

1. **Free space inside.** This step depends on the disk:
   - **Docker:** shows what Docker is storing, then removes images no container uses, and the build cache. Containers and volumes are kept. Docker Desktop has to be running for this step.
   - **WSL:** offers a backup first (recommended). It saves the distro as a `.tar` in `Documents\CacheFlow backups`; `wsl --import` restores it if anything goes wrong.

   Either can be skipped.
2. **Stop WSL.** First quit Docker Desktop yourself: right-click the whale icon by the clock and choose **Quit Docker Desktop**. CacheFlow won't close it for you. Then this step stops every WSL distro.
3. **Compact.** Windows asks for admin rights. Then diskpart opens the file read-only, compacts it and closes it again. The result shows the size before and after. This works on every edition of Windows, Home included.

Each step is checked again before it runs. Compacting is refused while WSL or Docker Desktop is running, and for disks in "sparse" mode, which already give space back on their own. CacheFlow never switches a disk to sparse mode, because WSL now marks that setting unsafe.

Compacting only frees space that's already empty inside the disk. If a distro's disk barely shrinks, the space is still in use inside it; `du -sh ~/* | sort -h` in the distro shows the biggest folders.

## 9. Inventory

The inventory is an optional count of what you've saved, so you can see how it changes over time. Before the first one, CacheFlow explains what will be counted and asks you to start it.

### What's counted

Every fixed drive is checked for:
- images, video, audio, documents, and archives and installers
- `.env` files, except examples such as `.env.example`, `.env.sample`, `.env.template` and `.env.dist`

These folders are skipped so the numbers reflect your own files:
- system and program folders: `Windows`, `Program Files`, `ProgramData`, `AppData`, `$Recycle.Bin`, `System Volume Information`, `Recovery`, `PerfLogs`
- developer folders: `.git`, `node_modules`, `target`, `.venv`, `__pycache__`, `.cargo`, `.nuget`, `.gradle`

Online-only OneDrive files are counted separately and never downloaded. `.env` files are never opened: only their count, size, date and location are recorded.

### Viewing it

Afterwards you see each kind with its count, size and change since your first inventory. There's also a list of files over 100 MB and a list of `.env` files, each with a filter and **Show** buttons.

## 10. History and your data folder

The **History** tab shows:
- total space freed, the number of cleanups and the biggest single cleanup
- a chart of the last 10 runs
- a log of every cleanup

Click a run to see what each target freed.

Everything CacheFlow keeps is in `%LOCALAPPDATA%\CacheFlow`:
- a SQLite database with your cleanup history, the inventory, Tidy's journal and its file-hash cache
- `history.jsonl`, a plain-text log of every cleanup
- a small lock file while CacheFlow is running
- the window's own settings

Nothing is sent anywhere. If you used CacheFlow under its old name, DiskSweep, the old `%LOCALAPPDATA%\DiskSweep` folder is moved over on first run.

## 11. Safety checks

- **Recently extracted files stay.** Files unzipped into Temp often carry an old "modified" date. CacheFlow uses whichever is later, the modified or the created date, so those files stay protected by the age rule.
- **Files Windows marks as system files** inside Temp are skipped.
- **Files in use are skipped,** never forced. CacheFlow doesn't close apps or stop services such as Windows Update.
- **Read-only files:** if a cache file is marked read-only, CacheFlow clears that flag and tries once more.
- **Long paths, links and junctions:** paths longer than 260 characters are handled, and links and junctions are never followed.
- **Folders are kept:** cache root folders like Temp are never removed. Empty folders inside Temp are removed only when they're older than the age rule.
- **Never cleaned:** `WinSxS`, `Prefetch`, browser profiles and cookies, Downloads and your personal folders.
- **Locked folders:** a cache Windows won't let CacheFlow see shows as locked; it never stops the rest of the scan.

## 12. How the app talks to itself

The window shows a page served by CacheFlow on your own PC, at `127.0.0.1` only, so nothing on your network can reach it.
- A new random token is made each time CacheFlow starts, and every request that changes something must include it.
- Requests from any other address or website are refused.
- If CacheFlow was closed unexpectedly, for example by a power cut, the leftover lock file is detected and cleared the next time it starts.

## 13. Troubleshooting

**Chrome, Edge or VS Code freed less than expected.**
Open apps lock their cache files. CacheFlow skips locked files and tells you how much more you'd get by closing the app and cleaning again.

**Do I need admin rights?**
No. Everything except the four Windows caches marked **Needs admin** works without them, and compacting a WSL or Docker disk asks only for that step.

**SmartScreen blocks the installer.**
The installer isn't signed yet. Click **More info**, then **Run anyway**.

**CacheFlow opened in my browser instead of its own window.**
WebView2 is missing or broken. Install the Evergreen WebView2 Runtime from Microsoft, or keep using CacheFlow in the browser; it works the same.

**The Space map total looks too big.**
Map one drive at a time. If a drive's total is still bigger than its used space, look at the notes under the map for folders that belong to another drive, and please report it.
