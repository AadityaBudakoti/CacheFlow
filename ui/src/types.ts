// Shapes returned by web/server.py. Keep in sync with core/*.to_dict().

export type TargetStatus = "ready" | "empty" | "missing" | "partial" | "requires_elevation";

export interface TargetScan {
  id: string;
  name: string;
  tier: number;
  description: string;
  requires_admin: boolean;
  respect_age_filter: boolean;
  default_selected: boolean;
  reclaimable_bytes: number;
  reclaimable_files: number;
  skipped_recent_bytes: number;
  skipped_recent_files: number;
  skipped_system_files: number;
  access_denied_dirs: number;
  status: TargetStatus;
  size_is_partial?: boolean;
  running_app_hint: string | null;
  paths: string[];
  /** Set on the Recycle Bin target while Tidy runs that recycled files can still be undone. */
  tidy_warning?: string | null;
}

export interface ScanReport {
  cutoff_hours: number;
  generated_at: string;
  is_admin: boolean;
  total_reclaimable_bytes: number;
  total_reclaimable_files: number;
  total_skipped_recent_bytes: number;
  total_skipped_recent_files: number;
  total_elevation_bytes?: number;
  total_elevation_files?: number;
  targets: TargetScan[];
  tidy_undoable_recycled?: number;
}

export interface TargetCleanResult {
  id: string;
  name: string;
  tier: number;
  freed_bytes: number;
  files_deleted: number;
  dirs_removed: number;
  skipped_recent_files: number;
  skipped_locked_files: number;
  skipped_locked_bytes: number;
  skipped_system_files: number;
  skipped_denied_files?: number;
  skipped_denied_bytes?: number;
  errors: string[];
  lock_hint: string | null;
}

export interface CleanReport {
  executed_at: string;
  cutoff_hours: number;
  elevated: boolean;
  total_freed_bytes: number;
  total_files_deleted: number;
  total_dirs_removed: number;
  total_skipped_recent: number;
  total_skipped_locked: number;
  total_skipped_locked_bytes: number;
  total_skipped_denied?: number;
  results: TargetCleanResult[];
  errors: string[];
}

export interface HistoryRun {
  id: number;
  executed_at: string;
  elevated: boolean;
  cutoff_hours: number;
  freed_bytes: number;
  files_deleted: number;
  dirs_removed: number;
  skipped_recent: number;
  skipped_locked: number;
  skipped_locked_bytes: number;
  results: TargetCleanResult[];
  errors: string[];
}

export interface History {
  total_runs: number;
  lifetime_freed_bytes: number;
  lifetime_files_deleted: number;
  runs: HistoryRun[];
  jsonl_path: string;
}

export interface DownloadItem {
  name: string;
  path: string;
  size_bytes: number;
  modified_ts: number;
  age_days: number;
  is_installer_or_archive: boolean;
}

export interface BuildArtifact {
  kind: string;
  path: string;
  project_name: string;
  size_bytes: number;
  file_count: number;
  modified_ts: number;
  /** Newest change in the build folder or its project's own files (unix seconds). */
  last_used_ts?: number;
}

export interface AuditReport {
  generated_at: string;
  downloads_path: string;
  roots_scanned: string[];
  stale_days: number;
  downloads_total_bytes: number;
  downloads_total_files: number;
  stale_installers_bytes: number;
  stale_installers: DownloadItem[];
  largest_downloads: DownloadItem[];
  total_build_bytes: number;
  build_artifacts: BuildArtifact[];
}

export type InventoryCategory = "images" | "audio" | "video" | "documents" | "archives" | "env_files" | "other";

export interface Snapshot {
  id: number;
  swept_at: string;
  is_baseline: boolean;
  duration_sec: number;
  roots: string[];
  counts: Partial<Record<InventoryCategory, number>>;
  sizes: Partial<Record<InventoryCategory, number>>;
  cloud_placeholders_count: number;
  cloud_placeholders_bytes: number;
  total_files: number;
  total_bytes: number;
}

export interface IndexedPath {
  category: string;
  path: string;
  size_bytes: number;
  modified_ts: number;
}

export interface SweepStatus {
  status: "idle" | "running" | "done" | "cancelled" | "error";
  files_scanned: number;
  total_bytes: number;
  current_root: string;
  counts: Partial<Record<InventoryCategory, number>>;
  sizes: Partial<Record<InventoryCategory, number>>;
  cloud_placeholders_count: number;
  cloud_placeholders_bytes: number;
  error: string | null;
  snapshot_id: number | null;
}

export interface Inventory {
  has_baseline: boolean;
  baseline: Snapshot | null;
  latest: Snapshot | null;
  deltas: Partial<Record<InventoryCategory, { count_delta: number; bytes_delta: number }>>;
  env_files: IndexedPath[];
  large_files: IndexedPath[];
  sweep_status?: SweepStatus;
}

// ---- Background scan / cleanup jobs (/api/scan/start, /api/clean/start, /api/job) ----

export type JobPhase = "starting" | "scanning" | "cleaning" | "elevating" | "saving" | "done" | "cancelled" | "error";

export interface JobProgress<Done> {
  kind: "scan" | "clean";
  phase: JobPhase;
  /** Human message for the current phase (e.g. waiting for the admin prompt). */
  message: string;
  total_targets: number;
  done_count: number;
  /** Index of the first entry in `done` (requests pass `since` to skip what they have). */
  done_from: number;
  done: Done[];
  /** Target being worked on: running files/bytes counted (scan) or deleted/freed (clean). */
  current: { id: string; name: string; tier: number; files: number; bytes: number } | null;
  elapsed: number;
}

export interface CacheJob {
  id: number;
  kind: "scan" | "clean" | null;
  status: "idle" | "running" | "done" | "cancelled" | "error";
  error: string | null;
  result: ScanReport | { report: CleanReport; history: History } | null;
  progress?: JobProgress<TargetScan> | JobProgress<TargetCleanResult>;
  cutoff_hours?: number;
  target_ids?: string[];
}

/* ---- Space map ---- */
export interface SpaceNode {
  id: string;
  label: string;
  value?: number;
  children?: SpaceNode[];
  category?: string;
  count?: number;
  /** "dir": a folder too small to break down; "group": smaller files of one type; "free" / "unseen": rest of the drive. */
  kind?: "dir" | "group" | "free" | "unseen";
  /** Set on build folders (node_modules/, Rust target/ …) that can go to the Recycle Bin. */
  build?: string;
}

export interface SpaceResult {
  root: string;
  sep: string;
  tree: SpaceNode;
  bytes: number;
  files: number;
  dirs: number;
  unreadable: number;
  unreadable_examples: string[];
  cloud_only: { files: number; bytes: number };
  links_skipped: number;
  /** Folders that were really another drive (mounted inside this one, or a cloud drive) and were left out. */
  other_drives?: number;
  other_drive_examples?: string[];
  disk: { total: number; used: number; free: number } | null;
  categories: { id: string; label: string }[];
  seconds: number;
}

export interface SpaceJob {
  id: number;
  status: "idle" | "running" | "done" | "cancelled" | "error";
  root?: string;
  error?: string | null;
  has_result?: boolean;
  progress?: { files: number; dirs: number; bytes: number; current: string; phase: string; elapsed: number };
}

export interface SpaceRoot {
  path: string;
  label: string;
  kind: "drive" | "home";
  total?: number;
  free?: number;
}

/* ---- WSL / Docker virtual disks ---- */
export interface VDisk {
  id: string;
  kind: "wsl" | "docker";
  name: string;
  path: string;
  size: number;
  sparse: boolean;
  distro: string | null;
}

export type VDiskStep = "docker_usage" | "prune" | "export" | "shutdown" | "compact";

export interface VDiskJob {
  id: number;
  disk_id: string;
  step: VDiskStep;
  status: "running" | "done" | "error";
  log: string[];
  result: { table?: string; note?: string; backup?: string; size?: number; running?: string[]; before?: number; after?: number; saved?: number };
  error: string | null;
  elapsed: number;
}

export interface VDiskState {
  disks: VDisk[];
  wsl_available: boolean;
  docker_cli: boolean;
  docker_desktop_running: boolean;
  running_distros: string[];
  job: VDiskJob | null;
}

/** "Add shortcut to desktop": offered only in the installed app, while there's no shortcut yet. */
export interface ShortcutStatus {
  supported: boolean;
  exists: boolean;
  path: string | null;
}
