// Preview-only fake backend with made-up data. Never included in the production bundle.
import type { Api } from "../api";
import { mockBuildInfo, mockRecycledBuilds, mockTidy, mockTidyUndoable } from "./mockTidy";
import { mockSpace } from "./mockSpace";
import { mockVDisk } from "./mockVDisk";
import type { CacheJob, JobProgress, TargetCleanResult, AuditReport, CleanReport, History, HistoryRun, Inventory, ScanReport, SweepStatus, TargetScan } from "../types";

const mockShortcut = { supported: true, exists: false, path: "C:\\Users\\You\\Desktop\\CacheFlow.lnk" };

const MB = 1024 ** 2;
const GB = 1024 ** 3;
const U = "C:\\Users\\you";
const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const iso = (daysAgo: number) => new Date(Date.now() - daysAgo * 86400_000).toISOString();

type Def = Omit<TargetScan, "skipped_recent_bytes" | "skipped_system_files" | "access_denied_dirs" | "status" | "paths" | "running_app_hint" | "size_is_partial"> &
  Partial<TargetScan> & { base: number; files: number };

const DEFS: Def[] = [
  { id: "user_temp", name: "User Temp (%TEMP%)", tier: 1, description: "Temporary installer extracts and app scratch files older than your age cutoff.", requires_admin: false, respect_age_filter: true, default_selected: true, base: 2.4 * GB, files: 18342, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\Temp`] },
  { id: "recycle_bin", name: "Windows Recycle Bin", tier: 1, description: "Deleted items currently waiting in the Recycle Bin across local drives.", requires_admin: false, respect_age_filter: false, default_selected: true, base: 1.1 * GB, files: 214, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["$Recycle.Bin (Windows Shell API)"] },
  { id: "user_crash_dumps", name: "User Crash Dumps", tier: 1, description: "Local application crash dump files in %LOCALAPPDATA%\\CrashDumps.", requires_admin: false, respect_age_filter: true, default_selected: true, base: 312 * MB, files: 9, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\CrashDumps`] },
  { id: "win_thumb_cache", name: "Windows Thumbnail & Icon Cache", tier: 2, description: "Unlocked Explorer thumbnail and icon cache databases (rebuilt automatically).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 184 * MB, files: 14, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\Microsoft\\Windows\\Explorer`] },
  { id: "win_temp", name: "Windows System Temp", tier: 2, description: "System-wide installer and service temp leftovers in C:\\Windows\\Temp.", requires_admin: true, respect_age_filter: true, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, size_is_partial: true, paths: ["C:\\Windows\\Temp"] },
  { id: "windows_update_dl", name: "Windows Update Download Cache", tier: 2, description: "Superseded Windows Update downloads in SoftwareDistribution\\Download.", requires_admin: true, respect_age_filter: false, default_selected: false, base: 3.6 * GB, files: 402, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Windows\\SoftwareDistribution\\Download"] },
  { id: "delivery_opt_cache", name: "Delivery Optimization Cache", tier: 2, description: "Windows P2P update cache inside NetworkService DeliveryOptimization.", requires_admin: true, respect_age_filter: false, default_selected: false, base: 860 * MB, files: 37, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, size_is_partial: true, paths: ["C:\\Windows\\ServiceProfiles\\NetworkService\\AppData\\Local\\Microsoft\\Windows\\DeliveryOptimization\\Cache"] },
  { id: "wer_reports", name: "Windows Error Reporting Archives", tier: 2, description: "Archived Windows Error Reporting crash logs in ProgramData.", requires_admin: true, respect_age_filter: false, default_selected: false, base: 96 * MB, files: 61, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\ProgramData\\Microsoft\\Windows\\WER\\ReportArchive"] },
  { id: "chrome_cache", name: "Google Chrome Cache", tier: 3, description: "Web, Code, and GPU caches across all Chrome profiles (keeps cookies & logins).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 1.8 * GB, files: 9210, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, running_app_hint: "Chrome is open — some cache files may be locked until closed.", paths: [`${U}\\AppData\\Local\\Google\\Chrome\\User Data\\Default\\Cache`, `${U}\\AppData\\Local\\Google\\Chrome\\User Data\\Profile 1\\Cache`] },
  { id: "edge_cache", name: "Microsoft Edge Cache", tier: 3, description: "Web, Code, and GPU caches across all Edge profiles (keeps cookies & logins).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 420 * MB, files: 2104, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\Microsoft\\Edge\\User Data\\Default\\Cache`] },
  { id: "brave_cache", name: "Brave Browser Cache", tier: 3, description: "Web, Code, and GPU caches across all Brave profiles (keeps cookies & logins).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "firefox_cache", name: "Mozilla Firefox Cache", tier: 3, description: "Disk cache across all Firefox profiles (keeps bookmarks & logins).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "vscode_cache", name: "VS Code Caches", tier: 3, description: "VS Code Cache, CachedData, and CachedExtensionVSIXs.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 690 * MB, files: 1320, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Roaming\\Code\\CachedData`] },
  { id: "discord_cache", name: "Discord Cache", tier: 3, description: "Discord Cache, Code Cache, and GPUCache.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 238 * MB, files: 1890, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Roaming\\discord\\Cache`] },
  { id: "gpu_shader_cache", name: "GPU & DirectX Shader Caches", tier: 3, description: "DirectX, NVIDIA, and AMD compiled shader caches (regenerated when needed).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 512 * MB, files: 640, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\D3DSCache`, `${U}\\AppData\\Local\\NVIDIA\\DXCache`] },
  { id: "pip_cache", name: "Python pip Cache", tier: 4, description: "Downloaded Python wheel and sdist cache (PIP_CACHE_DIR or default).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 1.3 * GB, files: 812, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\pip\\Cache`] },
  { id: "uv_cache", name: "Python uv Cache", tier: 4, description: "uv package cache (UV_CACHE_DIR or default).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "cargo_cache", name: "Rust Cargo Registry Cache", tier: 4, description: "Downloaded .crate tarballs in CARGO_HOME\\registry\\cache.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 640 * MB, files: 1488, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\.cargo\\registry\\cache`] },
  { id: "npm_cache", name: "Node npm Cache", tier: 4, description: "npm package tarball cache (NPM_CONFIG_CACHE or default).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 2.1 * GB, files: 30122, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: [`${U}\\AppData\\Local\\npm-cache`] },
  { id: "yarn_cache", name: "Yarn Cache", tier: 4, description: "Yarn package cache, Classic and Berry (YARN_CACHE_FOLDER or default). Projects re-download on next install.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 1.4 * GB, files: 21403, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Users\\you\\AppData\\Local\\Yarn\\Cache", "C:\\Users\\you\\AppData\\Local\\Yarn\\Berry\\cache"] },
  { id: "pnpm_store", name: "pnpm Store (unused packages)", tier: 4, description: "Packages no project links to any more. Cleaned with pnpm's own “pnpm store prune”, so projects keep working.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 3.2 * GB, files: 88012, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Users\\you\\AppData\\Local\\pnpm\\store", "D:\\.pnpm-store"] },
  { id: "gradle_cache", name: "Gradle Caches", tier: 4, description: "Downloaded dependencies and build caches in GRADLE_USER_HOME\\caches. Gradle re-downloads what it needs.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 2.6 * GB, files: 14220, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Users\\you\\.gradle\\caches"] },
  { id: "maven_repo", name: "Maven Local Repository", tier: 4, description: "Downloaded artifacts in .m2\\repository. Anything you installed yourself with “mvn install” is here too and needs rebuilding.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "nuget_cache", name: "NuGet Package Caches", tier: 4, description: "Global NuGet packages plus HTTP and plugin caches (same as “dotnet nuget locals all --clear”).", requires_admin: false, respect_age_filter: false, default_selected: false, base: 910 * MB, files: 6630, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Users\\you\\.nuget\\packages", "C:\\Users\\you\\AppData\\Local\\NuGet\\v3-cache"] },
  { id: "go_mod_cache", name: "Go Module Cache", tier: 4, description: "Downloaded Go modules in GOMODCACHE (same as “go clean -modcache”). Re-downloaded on next build.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "go_build_cache", name: "Go Build Cache", tier: 4, description: "Compiled build outputs in GOCACHE (same as “go clean -cache”). The next build is slower once.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 0, files: 0, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, status: "missing", paths: [] },
  { id: "conda_pkgs", name: "Conda Package Cache (unused)", tier: 4, description: "Downloaded package archives and packages no environment uses. Cleaned with “conda clean --all --yes”, so environments keep working.", requires_admin: false, respect_age_filter: false, default_selected: false, base: 1.8 * GB, files: 9120, reclaimable_bytes: 0, reclaimable_files: 0, skipped_recent_files: 0, paths: ["C:\\Users\\you\\miniconda3\\pkgs", "C:\\Users\\you\\anaconda3\\pkgs"] },
];

const cleaned = new Set<string>();
// ?allClean=1 previews the "All clean" state: every cache is nearly empty.
const ALL_CLEAN = new URLSearchParams(location.search).get("allClean") === "1";

function buildScan(cutoffHours: number): ScanReport {
  // Temp-like targets keep a share of files depending on the age guard.
  const keepShare = cutoffHours === 0 ? 0 : Math.min(0.6, 0.12 + Math.log10(1 + cutoffHours) * 0.12);
  const targets: TargetScan[] = DEFS.map((d) => {
    const gone = cleaned.has(d.id);
    let bytes = gone ? 0 : ALL_CLEAN ? Math.min(d.base, 40_000) : d.base;
    let files = gone ? 0 : ALL_CLEAN ? Math.min(d.files, 3) : d.files;
    let keptBytes = 0;
    let keptFiles = 0;
    if (d.respect_age_filter && !gone && bytes > 0) {
      keptBytes = Math.round(bytes * keepShare);
      keptFiles = Math.round(files * keepShare);
      bytes -= keptBytes;
      files -= keptFiles;
    }
    const status: TargetScan["status"] =
      d.status === "missing" ? "missing" : d.requires_admin ? "requires_elevation" : files > 0 ? "ready" : "empty";
    return {
      id: d.id,
      name: d.name,
      tier: d.tier,
      description: d.description,
      requires_admin: d.requires_admin,
      respect_age_filter: d.respect_age_filter,
      reclaimable_bytes: Math.round(bytes),
      reclaimable_files: files,
      skipped_recent_bytes: keptBytes,
      skipped_recent_files: keptFiles,
      skipped_system_files: 0,
      access_denied_dirs: d.size_is_partial ? 1 : 0,
      status,
      size_is_partial: !!d.size_is_partial,
      running_app_hint: gone ? null : (d.running_app_hint ?? null),
      paths: d.paths ?? [],
      tidy_warning:
        d.id === "recycle_bin" && mockTidyUndoable() > 0
          ? `Tidy recently moved ${mockTidyUndoable()} duplicate files to the Recycle Bin. Emptying it means undo has to re-create them from the copies you kept, which only works while those copies are unchanged.`
          : null,
      default_selected: d.id === "recycle_bin" && mockTidyUndoable() > 0 ? false : d.default_selected,
    };
  });
  const user = targets.filter((t) => t.status !== "requires_elevation" && t.status !== "missing");
  const elev = targets.filter((t) => t.status === "requires_elevation");
  return {
    cutoff_hours: cutoffHours,
    generated_at: new Date().toISOString(),
    is_admin: false,
    total_reclaimable_bytes: user.reduce((n, t) => n + t.reclaimable_bytes, 0),
    total_reclaimable_files: user.reduce((n, t) => n + t.reclaimable_files, 0),
    total_skipped_recent_bytes: targets.reduce((n, t) => n + t.skipped_recent_bytes, 0),
    total_skipped_recent_files: targets.reduce((n, t) => n + t.skipped_recent_files, 0),
    total_elevation_bytes: elev.reduce((n, t) => n + t.reclaimable_bytes, 0),
    total_elevation_files: elev.reduce((n, t) => n + t.reclaimable_files, 0),
    targets,
  };
}

const runs: HistoryRun[] = [
  [1.9, 2], [0.42, 6], [3.1, 13], [0.88, 20], [1.25, 27], [0.31, 34], [2.6, 41], [0.7, 55],
].map(([gb, days], i) => ({
  id: 8 - i,
  executed_at: iso(days!),
  elevated: i === 2,
  cutoff_hours: i % 3 === 0 ? 48 : 24,
  freed_bytes: Math.round(gb! * GB),
  files_deleted: Math.round(gb! * 5200),
  dirs_removed: Math.round(gb! * 90),
  skipped_recent: 120 + i * 13,
  skipped_locked: i % 2 ? 41 : 0,
  skipped_locked_bytes: i % 2 ? 96 * MB : 0,
  results: [
    { id: "user_temp", name: "User Temp (%TEMP%)", tier: 1, freed_bytes: Math.round(gb! * GB * 0.6), files_deleted: Math.round(gb! * 4000), dirs_removed: 40, skipped_recent_files: 120, skipped_locked_files: 0, skipped_locked_bytes: 0, skipped_system_files: 2, skipped_denied_files: 3, errors: [], lock_hint: null },
    { id: "recycle_bin", name: "Windows Recycle Bin", tier: 1, freed_bytes: Math.round(gb! * GB * 0.4), files_deleted: Math.round(gb! * 1200), dirs_removed: 0, skipped_recent_files: 0, skipped_locked_files: 0, skipped_locked_bytes: 0, skipped_system_files: 0, errors: [], lock_hint: null },
  ],
  errors: [],
}));

function history(): History {
  return {
    total_runs: runs.length,
    lifetime_freed_bytes: runs.reduce((n, r) => n + r.freed_bytes, 0),
    lifetime_files_deleted: runs.reduce((n, r) => n + r.files_deleted, 0),
    runs,
    jsonl_path: `${U}\\AppData\\Local\\CacheFlow\\history.jsonl`,
  };
}

function audit(staleDays: number): AuditReport {
  const dl = [
    ["vm-image-ubuntu-24.04.iso", 5.8 * GB, 210],
    ["game-installer-setup.exe", 2.3 * GB, 96],
    ["dataset-archive-2025.zip", 1.4 * GB, 140],
    ["screen-recording-final.mp4", 920 * MB, 12],
    ["design-assets.7z", 610 * MB, 61],
    ["ide-installer-x64.exe", 480 * MB, 44],
    ["project-photos.zip", 350 * MB, 3],
    ["driver-package-v31.msi", 290 * MB, 180],
    ["lecture-notes-unit-4.pdf", 42 * MB, 8],
  ] as const;
  const items = dl.map(([name, size, age]) => ({
    name,
    path: `${U}\\Downloads\\${name}`,
    size_bytes: Math.round(size),
    modified_ts: Date.now() / 1000 - age * 86400,
    age_days: age,
    is_installer_or_archive: /\.(iso|exe|zip|7z|msi)$/.test(name),
  }));
  const stale = items.filter((i) => i.is_installer_or_archive && i.age_days >= staleDays);
  const builds = [
    ["node_modules/", "weather-dashboard", 1.2 * GB, 48211, 63],
    ["Rust target/", "game-prototype", 3.4 * GB, 9120, 2],
    ["node_modules/", "notes-web", 640 * MB, 30110, 41],
    ["Python venv", "ml-notebooks", 2.1 * GB, 41002, 120],
    ["Rust target/", "cli-tools", 880 * MB, 2210, 19],
    ["Python __pycache__", "ml-notebooks", 18 * MB, 220, 120],
    [".NET bin/", "lab-assignment", 74 * MB, 310, 210],
  ] as const;
  const artifacts = builds
    .map(([kind, project, size, files, idle]) => ({
      last_used_ts: Date.now() / 1000 - 86400 * idle - 3600,
      kind,
      project_name: project,
      path: `${U}\\Projects\\${project}\\${kind.includes("node") ? "node_modules" : kind.includes("Rust") ? "target" : kind.includes("venv") ? ".venv" : kind.includes("pycache") ? "__pycache__" : "bin"}`,
      size_bytes: Math.round(size),
      file_count: files,
      modified_ts: Date.now() / 1000 - 86400 * 9,
    }))
    .filter((a) => !mockRecycledBuilds.has(a.path))
    .sort((a, b) => b.size_bytes - a.size_bytes);
  for (const a of artifacts) mockBuildInfo.set(a.path, { size: a.size_bytes, lastUsed: a.last_used_ts });
  return {
    generated_at: new Date().toISOString(),
    downloads_path: `${U}\\Downloads`,
    roots_scanned: [U],
    stale_days: staleDays,
    downloads_total_bytes: items.reduce((n, i) => n + i.size_bytes, 0),
    downloads_total_files: 186,
    stale_installers_bytes: stale.reduce((n, i) => n + i.size_bytes, 0),
    stale_installers: stale.sort((a, b) => b.size_bytes - a.size_bytes),
    largest_downloads: [...items].sort((a, b) => b.size_bytes - a.size_bytes),
    total_build_bytes: artifacts.reduce((n, a) => n + a.size_bytes, 0),
    build_artifacts: artifacts,
  };
}

const COUNTS = { images: 24311, video: 612, audio: 1840, documents: 5320, archives: 418, env_files: 23, other: 90231 };
const SIZES = { images: 38.2 * GB, video: 96.4 * GB, audio: 7.1 * GB, documents: 4.3 * GB, archives: 31.7 * GB, env_files: 42_000, other: 61 * GB };
let hasSnapshot = new URLSearchParams(location.search).get("firstRun") !== "1";
let sweep: SweepStatus = { status: "idle", files_scanned: 0, total_bytes: 0, current_root: "", counts: {}, sizes: {}, cloud_placeholders_count: 0, cloud_placeholders_bytes: 0, error: null, snapshot_id: null };
let sweepStart = 0;

function inventory(): Inventory {
  if (!hasSnapshot) return { has_baseline: false, baseline: null, latest: null, deltas: {}, env_files: [], large_files: [], sweep_status: sweep };
  const latest = {
    id: 3, swept_at: iso(1), is_baseline: false, duration_sec: 214.6, roots: ["C:\\", "D:\\"],
    counts: COUNTS, sizes: SIZES, cloud_placeholders_count: 1204, cloud_placeholders_bytes: 12 * GB,
    total_files: Object.values(COUNTS).reduce((a, b) => a + b, 0), total_bytes: Object.values(SIZES).reduce((a, b) => a + b, 0),
  };
  const envs = ["weather-dashboard", "notes-web", "game-prototype\\server", "ml-notebooks", "inventory-api"].flatMap((p, i) =>
    [".env", i % 2 ? ".env.local" : ".env.production"].map((f) => ({ category: "env_file", path: `${U}\\Projects\\${p}\\${f}`, size_bytes: 180 + i * 37, modified_ts: Date.now() / 1000 - i * 86400 * 6 })),
  );
  const large = [
    ["D:\\Media\\Recordings\\semester-project-demo-4k.mkv", 14.2], ["D:\\VMs\\dev-box\\dev-box-disk1.vmdk", 22.6], [`${U}\\Downloads\\vm-image-ubuntu-24.04.iso`, 5.8],
    ["D:\\Games\\Library\\open-world-pack.dat", 9.4], [`${U}\\Videos\\trip-footage-raw.mov`, 3.1], [`${U}\\Documents\\Backups\\phone-backup-2026.zip`, 7.7],
    [`${U}\\Pictures\\Exports\\panorama-stitched.tiff`, 0.41],
  ].map(([path, gb]) => ({ category: "large_file", path: path as string, size_bytes: Math.round((gb as number) * GB), modified_ts: Date.now() / 1000 - 86400 * 20 }))
    .sort((a, b) => b.size_bytes - a.size_bytes);
  return {
    has_baseline: true,
    baseline: { ...latest, id: 1, swept_at: iso(30), is_baseline: true },
    latest,
    deltas: { images: { count_delta: 812, bytes_delta: 1.9 * GB }, video: { count_delta: 14, bytes_delta: 6.2 * GB }, audio: { count_delta: 0, bytes_delta: 0 }, documents: { count_delta: 96, bytes_delta: 180 * MB }, archives: { count_delta: -22, bytes_delta: -3.4 * GB }, env_files: { count_delta: 3, bytes_delta: 640 } },
    env_files: envs,
    large_files: large,
    sweep_status: sweep,
  };
}

function tickSweep() {
  if (sweep.status !== "running") return;
  const t = (Date.now() - sweepStart) / 1000;
  const f = Math.min(1, t / 9);
  sweep = {
    ...sweep,
    files_scanned: Math.round(122_000 * f),
    total_bytes: Math.round(240 * GB * f),
    current_root: f < 0.7 ? "C:\\" : "D:\\",
    counts: Object.fromEntries(Object.entries(COUNTS).map(([k, v]) => [k, Math.round(v * f)])),
  };
  if (f >= 1) {
    sweep = { ...sweep, status: "done", snapshot_id: 3 };
    hasSnapshot = true;
  }
}

// ---- Simulated background jobs: targets finish one after another over time. ----
interface MockJob {
  job: CacheJob;
  t0: number;
  /** Seconds at which each target finishes, and its result. */
  steps: { at: number; dur: number; id: string; name: string; tier: number; bytes: number; files: number; result: unknown }[];
  elevateAt?: number;
  finalize: () => unknown;
  finished: boolean;
}
let jobSeq = 0;
let current: MockJob | null = null;

function snapshot(m: MockJob, since: number): CacheJob {
  const t = (Date.now() - m.t0) / 1000;
  const doneSteps = m.steps.filter((x) => x.at <= t);
  const next = m.steps.find((x) => x.at > t);
  const running = !!next || (m.elevateAt !== undefined && t < m.elevateAt);
  if (!running && !m.finished) {
    m.finished = true;
    m.job = { ...m.job, status: "done", result: m.finalize() as CacheJob["result"] };
  }
  // The 1.6 s before the first admin target is the simulated UAC prompt.
  const elevating = m.elevateAt !== undefined && t >= m.elevateAt - 1.6 && t < m.elevateAt;
  const frac = next ? Math.max(0, Math.min(1, 1 - (next.at - t) / next.dur)) : 0;
  const progress: JobProgress<unknown> = {
    kind: m.job.kind!,
    phase: m.finished ? "done" : elevating ? "elevating" : m.job.kind === "scan" ? "scanning" : "cleaning",
    message: elevating ? "Waiting for Windows to approve admin access for Windows Update Download Cache." : "",
    total_targets: m.steps.length,
    done_count: doneSteps.length,
    done_from: since,
    done: doneSteps.slice(since).map((x) => x.result),
    current: next && !elevating ? { id: next.id, name: next.name, tier: next.tier, files: Math.round(next.files * frac), bytes: Math.round(next.bytes * frac) } : null,
    elapsed: t,
  };
  return { ...m.job, progress: progress as CacheJob["progress"] };
}

export const mockApi: Api = {
  async scanStart(h) {
    await wait(80);
    const rep = buildScan(h);
    let at = 0;
    const steps = rep.targets.map((tg) => {
      const dur = tg.status === "missing" ? 0.05 : 0.18 + Math.min(0.9, tg.reclaimable_bytes / (3 * 1024 ** 3));
      at += dur;
      return { at, dur, id: tg.id, name: tg.name, tier: tg.tier, bytes: tg.reclaimable_bytes, files: tg.reclaimable_files, result: tg };
    });
    current = { job: { id: ++jobSeq, kind: "scan", status: "running", error: null, result: null, cutoff_hours: h }, t0: Date.now(), steps, finalize: () => rep, finished: false };
    return { job: snapshot(current, 0) };
  },
  async scanCancel() {
    if (current && !current.finished && current.job.kind === "scan") {
      current.finished = true;
      current.job = { ...current.job, status: "cancelled" };
    }
  },
  async cleanStart(ids, cutoff) {
    await wait(80);
    const before = buildScan(cutoff);
    const chosen = before.targets.filter((t) => ids.includes(t.id) && t.status !== "missing");
    // Standard targets first, then the admin ones after a pause for the UAC prompt.
    const order = [...chosen.filter((t) => !t.requires_admin), ...chosen.filter((t) => t.requires_admin)];
    let finalReport: { report: CleanReport; history: History } | null = null;
    const finalize = () => finalReport;
    // Reuse the one-shot clean simulation for the numbers.
    finalReport = await mockApi.clean(ids, cutoff);
    const byId = new Map(finalReport.report.results.map((r) => [r.id, r as TargetCleanResult]));
    let at = 0;
    let elevateAt: number | undefined;
    const steps = order.map((t) => {
      if (t.requires_admin && elevateAt === undefined) {
        at += 1.6;
        elevateAt = at;
      }
      const dur = 0.35 + Math.min(1.4, t.reclaimable_bytes / (2 * 1024 ** 3));
      at += dur;
      const r = byId.get(t.id)!;
      return { at, dur, id: t.id, name: t.name, tier: t.tier, bytes: r.freed_bytes, files: r.files_deleted, result: r };
    });
    current = { job: { id: ++jobSeq, kind: "clean", status: "running", error: null, result: null, target_ids: ids, cutoff_hours: cutoff }, t0: Date.now(), steps, elevateAt, finalize, finished: false };
    return { job: snapshot(current, 0) };
  },
  async job(since) {
    await wait(30);
    if (!current) return { job: { id: 0, kind: null, status: "idle", error: null, result: null } };
    return { job: snapshot(current, since) };
  },
  async scan(h) {
    await wait(700);
    return buildScan(h);
  },
  async audit(d) {
    await wait(900);
    return audit(d);
  },
  async inventory() {
    await wait(300);
    tickSweep();
    return inventory();
  },
  async sweepStatus() {
    await wait(120);
    tickSweep();
    return sweep.status === "running" ? { sweep_status: sweep } : { sweep_status: sweep, inventory: inventory() };
  },
  async history() {
    await wait(250);
    return history();
  },
  async clean(ids, cutoff) {
    const before = buildScan(cutoff);
    const chosen = before.targets.filter((t) => ids.includes(t.id) && t.status !== "missing");
    for (const t of chosen) if (!t.respect_age_filter) cleaned.add(t.id);
    const results = chosen.map((t) => {
      const locked = t.id === "chrome_cache" ? Math.round(t.reclaimable_bytes * 0.18) : 0;
      return {
        id: t.id, name: t.name, tier: t.tier, freed_bytes: t.reclaimable_bytes - locked, files_deleted: Math.round(t.reclaimable_files * (locked ? 0.82 : 1)),
        dirs_removed: Math.round(t.reclaimable_files / 40), skipped_recent_files: t.skipped_recent_files, skipped_locked_files: locked ? 214 : 0,
        skipped_locked_bytes: locked, skipped_system_files: 0, skipped_denied_files: t.id === "user_temp" ? 7 : 0, skipped_denied_bytes: t.id === "user_temp" ? 3 * MB : 0,
        errors: t.id === "user_temp" ? [`${U}\\AppData\\Local\\Temp\\setup-helper.exe: [WinError 5] Access is denied`, "Access denied on 6 more file(s) (running programs or files you don't own)."] : [],
        lock_hint: locked ? `Close Chrome and re-run to reclaim an extra ${(locked / MB).toFixed(0)} MB.` : null,
      };
    });
    const report: CleanReport = {
      executed_at: new Date().toISOString(), cutoff_hours: cutoff, elevated: chosen.some((t) => t.requires_admin),
      total_freed_bytes: results.reduce((n, r) => n + r.freed_bytes, 0), total_files_deleted: results.reduce((n, r) => n + r.files_deleted, 0),
      total_dirs_removed: results.reduce((n, r) => n + r.dirs_removed, 0), total_skipped_recent: results.reduce((n, r) => n + r.skipped_recent_files, 0),
      total_skipped_locked: results.reduce((n, r) => n + r.skipped_locked_files, 0), total_skipped_locked_bytes: results.reduce((n, r) => n + r.skipped_locked_bytes, 0),
      total_skipped_denied: results.reduce((n, r) => n + (r.skipped_denied_files ?? 0), 0), results, errors: [],
    };
    runs.unshift({
      id: runs.length + 1, executed_at: report.executed_at, elevated: report.elevated, cutoff_hours: cutoff, freed_bytes: report.total_freed_bytes,
      files_deleted: report.total_files_deleted, dirs_removed: report.total_dirs_removed, skipped_recent: report.total_skipped_recent,
      skipped_locked: report.total_skipped_locked, skipped_locked_bytes: report.total_skipped_locked_bytes, results, errors: [],
    });
    return { report, history: history() };
  },
  async reveal() {
    await wait(100);
  },
  async startSweep() {
    await wait(200);
    sweepStart = Date.now();
    sweep = { ...sweep, status: "running", files_scanned: 0, total_bytes: 0, current_root: "C:\\", counts: {} };
    return { started: true, message: "Machine sweep started.", sweep_status: sweep };
  },
  async cancelSweep() {
    sweep = { ...sweep, status: "cancelled" };
  },
  async shortcutStatus() {
    await wait(120);
    return { ...mockShortcut };
  },
  async addDesktopShortcut() {
    await wait(500);
    mockShortcut.exists = true;
    return { ...mockShortcut };
  },
  async shutdown() {
    await wait(200);
  },
  ...mockTidy,
  ...mockSpace,
  ...mockVDisk,
};
