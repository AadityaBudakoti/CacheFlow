# CacheFlow

CacheFlow is a Windows app for getting disk space back. It clears temp files and app caches, finds duplicate files, shows what's filling a drive, and shrinks WSL and Docker disk files. It runs entirely on your PC: no account, no network calls, no telemetry.

Anything that isn't a cache goes to the Recycle Bin, and those changes can be undone from the app.

## Download

Download `CacheFlow-Setup-<version>.exe` from the [latest release](https://github.com/AadityaBudakoti/CacheFlow/releases/latest) and run it. It installs for your Windows account only, so no admin prompt, into `%LOCALAPPDATA%\Programs\CacheFlow`. You can choose another folder or drive during setup, or install for all users.

The installer isn't code-signed yet. The first time you run it, Windows SmartScreen may say "Windows protected your PC". Click **More info**, then **Run anyway**.

CacheFlow opens in its own window. It needs Microsoft Edge WebView2, which comes with Windows 11 and almost every Windows 10 PC; if it's missing, CacheFlow opens in your browser instead.

Setup can put a shortcut on your desktop. If you skip it, **Add to desktop** at the top of the window adds one later.

To uninstall, click **Uninstall CacheFlow** in the Start menu or in the folder you installed to. You can also use Settings > Apps > Installed apps. You'll be asked whether to keep your history (`%LOCALAPPDATA%\CacheFlow`) in case you reinstall.

## What it does

**Clean.** Measures and clears temp folders, the Recycle Bin, crash dumps, Windows caches (thumbnails, Windows Update downloads, Delivery Optimization, error reports), browser and app caches (Chrome, Edge, Brave, Firefox, VS Code, Discord, GPU shader caches) and developer caches (pip, uv, Cargo, npm, Yarn, pnpm, Gradle, Maven, NuGet, Go, conda).
- You see every target and its size before anything is deleted.
- Temp files newer than 24 hours are kept by default.
- Files an open app is using are skipped, with a note on which app to close.
- Windows system caches need admin rights. Windows asks once, and only when you've picked one.

**Tidy.** Pick a folder such as Downloads and choose what to do:
- **Find duplicates.** Finds exact copies, optionally across your other folders too, and sends the extras to the Recycle Bin.
- **Sort loose files.** Moves the files sitting in the folder into Documents, Images, Installers, Archives, Media and Code & Data.
- **Both.** Does the two together.

You review the plan before it runs, and each of the last 10 runs can be undone.

**Explorer.** Lists project build folders (`node_modules`, Rust `target`, Python `.venv`, .NET `bin`/`obj`, `__pycache__`) with their size and when the project was last used. Tick the ones you're done with to send them to the Recycle Bin. Projects used in the last 14 days are left alone. It also lists old installers and the largest files in Downloads.

**Space map.** A treemap of any drive or folder: the bigger the tile, the more space it takes. Tiles are coloured by file type, and you double-click a folder to go into it.
- It counts the space files actually take on disk, so online-only OneDrive files count as nothing.
- It stays on the drive you picked; a folder that's really another drive is skipped and named under the map.
- From any tile you can open the folder in File Explorer, or recycle a build folder.

**WSL and Docker disks.** WSL distros and Docker Desktop keep their files in `.vhdx` disk files that grow but never shrink by themselves. CacheFlow finds them and walks you through getting the space back, one click per step:
1. Remove unused Docker images and build cache, or back up a WSL distro.
2. Stop WSL.
3. Compact the file with diskpart, after a Windows admin prompt.

This works on Windows Home and Pro.

**Inventory and history.** An optional count of your pictures, videos, music, documents, archives and `.env` files across your drives, compared over time. `.env` files are counted, never opened. There's also a log of every cleanup and how much it freed.

## What it won't do

- Close your apps or stop Windows services.
- Follow links or junctions into other folders.
- Touch browser cookies, history, saved passwords or bookmarks; only cache folders.
- Delete anything outside the cache targets. Tidy, Explorer and the Space map only use the Recycle Bin.
- Turn on WSL's "sparse" disk mode, which can corrupt data.

The [user guide](GUIDE.md) covers each tab, the full list of cache locations, and how the safety checks work.

## Building from source

You need Windows 10 or 11 and Python 3.11 or newer. The backend only uses Python's standard library; the app window adds `pywebview`.

```powershell
git clone https://github.com/AadityaBudakoti/CacheFlow.git
cd CacheFlow
pip install "pywebview>=5,<7"     # optional: without it CacheFlow opens in your browser
python cacheflow_app.py
```

To build the installer you also need [Inno Setup](https://jrsoftware.org/isdl.php) 6.3 or newer:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

The setup file is written to `dist\`. GitHub Actions builds one on every push, installs it into two different folders (once with the desktop shortcut, once adding it afterwards), runs a self-test, and uninstalls it again (once keeping the data, once deleting it).

To publish a release, set the version in `pyproject.toml`, then push a tag with the same number:

```powershell
git tag v0.1.0
git push origin v0.1.0
```

The release workflow builds the installer and attaches it to a new GitHub Release.

### The interface

The UI is a React app in `ui/`, built with components from [AadityaBudakoti/react](https://github.com/AadityaBudakoti/react), which are copied into `ui/vendor/lib`. The built files are committed to `web/static/`, so you only need Node 20+ if you change the UI.

```powershell
cd ui
npm ci
npm run build                    # type-check, then write web/static/
npx vite build --mode preview    # ui/dist-preview/index.html: the whole app with made-up data, no backend
```

### Tests

```powershell
python -m unittest discover -s tests
```
