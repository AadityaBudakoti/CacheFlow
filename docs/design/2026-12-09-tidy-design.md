# Tidy (CleanDesk) inside CacheFlow — design

Date: 2026-12-09 · Status: approved in chat (Aaditya), building

## Why

CleanDesk is part of the Offline Trust Suite: an open-source, portfolio-grade, Windows-first
utility. It ships as a **Tidy** tab inside CacheFlow instead of a separate app, so it reuses
CacheFlow's local server, Windows helpers, SQLite storage and React UI (built on
`AadityaBudakoti/react`).

## What it does

1. **Exact duplicates.** The user picks a folder (Downloads / Desktop / Documents presets, or
   "Choose folder…" which opens the native Windows folder picker). Tidy finds byte-identical
   copies of that folder's files inside it **and across the user's other folders** (same roots
   and exclusions as CacheFlow's inventory sweep: all fixed drives minus Windows, Program Files,
   ProgramData, AppData, dev internals, cloud placeholders).
2. **Sort loose files.** Loose files in the *root* of the chosen folder are moved into category
   folders (Documents, Images, Installers, Archives, Media, Code & Data). Existing subfolders
   are never touched.
3. **Undo.** Every run is journaled; any of the last 10 runs can be undone.

## Decisions (from the conversation)

| Decision | Choice |
| --- | --- |
| Where it lives | Tab inside CacheFlow (option A) |
| Duplicate scope | Scanned folder **and** all other user folders |
| Scan strategy | Fresh walk every scan + SHA-256 cache keyed by (volume, file id, size, mtime) |
| Platform | Windows first |
| UI | `AadityaBudakoti/react` components (vendored), animated where it helps, off under Reduce Motion |

## Decisions made (correct if wrong)

- **Only copies inside the scanned folder are recycled by default.** Copies elsewhere are shown,
  usually pre-chosen as the keeper, and recycling one needs an explicit per-file tick.
- **No hidden backup store.** A recycled file is an exact duplicate of a kept file. If the
  Recycle Bin was emptied, undo re-creates it by copying the keeper back — after re-hashing the
  keeper and checking it still matches the recorded SHA-256. Space is freed immediately.
- **Tidy can never permanently delete.** Tidy code may not import CacheFlow's cleaner or call
  delete APIs; a test parses every Tidy module and fails the build otherwise. The only removals
  allowed are: `os.rmdir` on empty category folders Tidy itself created, Tidy's own
  `.cf-*.part` temp files, and the `$I` index file of an entry Tidy just restored.
- **Recycle Bin safety on Windows.** `SHFileOperationW` with `FOF_ALLOWUNDO` +
  `FOF_WANTNUKEWARNING` (Windows asks instead of silently deleting if it can't recycle), and a
  preflight that skips files bigger than the drive's Recycle Bin capacity or on drives without a
  bin. Even if Windows still deleted one, the keeper copy makes it recoverable.
- **CacheFlow's "Empty Recycle Bin" target** warns how many Tidy-recycled files would lose undo,
  and is unticked by default while any exist.
- **Re-checks before every action:** size, mtime and file id of the file and of its keeper must
  match the scan; otherwise that item is skipped with a reason.
- **No-overwrite moves.** Name clashes get ` (1)`, ` (2)` …; existing files are never replaced.
- **Journal in CacheFlow's SQLite DB** (`tidy_runs`, `tidy_ops`), intent written before any
  change, each op committed as it finishes. A run left "running" after a crash is offered as
  **Finish** or **Roll back** on next launch.
- **Undo restores from the Recycle Bin** by reading the bin's `$I` index files (original path,
  size, deletion time) and moving the matching `$R` file back; falls back to the keeper copy.
  If the original path is now taken, the file comes back as `name (restored).ext`.
- **Skipped always:** hidden/system files, zero-byte files, partial downloads (`.crdownload`,
  `.part`, `.tmp`, `.download`, `.partial`), symlinks/junctions, cloud-only placeholders,
  hard links of the same file (recycling one frees nothing).
- **Refused targets:** drive roots, the Windows folder, Program Files, ProgramData, AppData.
- **Quick (partial-hash) scan is not offered** — it contradicts "exact duplicates only".
- **Wording:** "no outbound connections" (the app runs a local server, so not "zero sockets").

## Out of v1

Paranoid per-file confirm mode, scheduled scans, custom category rules editor,
`.cleandeskignore`, macOS/Linux trash backends.

## Architecture

```
tidy/                     # new top-level package (never imports core.cleaner)
  model.py                # dataclasses: FileRec, DupGroup, MovePlan, Plan, Op
  walker.py               # target + reference walks, skip rules
  hashing.py              # size -> head/tail sample -> SHA-256, with cache
  categorize.py           # extension map, collision-free destination names
  planner.py              # scan pipeline -> Plan (keeper choice + reasons)
  fsops.py                # no-replace move, keeper copy with verify, own-temp cleanup
  recyclebin.py           # Windows recycle + $I/$R reader/restore; folder backend for tests
  journal.py              # SQLite runs/ops, recovery
  executor.py             # apply, undo, finish/rollback
  jobs.py                 # one background job at a time, progress + cancel
  folders.py              # known folders, folder picker, refused-target checks
```

API (token + Host/Origin checked like the rest of CacheFlow): `GET /api/tidy/state`,
`GET /api/tidy/status`, `GET /api/tidy/run?id=`, `POST /api/tidy/scan|apply|undo|recover|cancel|pick-folder`.

CLI: `sweep tidy [--folder PATH] [--here-only] [--apply] [--undo RUN_ID] [--runs]`.
