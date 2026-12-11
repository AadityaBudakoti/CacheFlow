// Shapes returned by the /api/tidy/* routes. Keep in sync with tidy/*.py.

export type FileAction = "keep" | "recycle" | "leave";

export interface TidyPreset {
  id: "downloads" | "desktop" | "documents";
  label: string;
  path: string;
  exists: boolean;
}

export interface TidyFile {
  path: string;
  size: number;
  mtime: number;
  in_target: boolean;
  action: FileAction;
}

export interface TidyGroup {
  id: string;
  size: number;
  sha256: string;
  keeper_reason: string;
  files: TidyFile[];
}

export interface TidyMove {
  id: string;
  src: string;
  name: string;
  category: string;
  dest_dir: string;
  dest_name: string;
  size: number;
  renamed: boolean;
}

/** What a Tidy scan does: find duplicates, sort loose files into folders, or both. */
export type TidyMode = "both" | "duplicates" | "sort";

export interface TidyPlan {
  id: string;
  mode?: TidyMode;
  target: string;
  searched_elsewhere: boolean;
  created_at: string;
  groups: TidyGroup[];
  moves: TidyMove[];
  skipped: { path: string; reason: string }[];
  skipped_total: number;
  stats: {
    target_files: number;
    other_files_seen: number;
    duplicate_groups: number;
    recycle_count: number;
    recycle_bytes: number;
    move_count: number;
    unreadable: number;
    cache_hits: number;
    duration_sec: number;
  };
}

export type ScanPhase = "listing" | "searching" | "matching" | "sampling" | "hashing" | "planning";

export interface ScanProgress {
  phase: ScanPhase;
  phases: ScanPhase[];
  target_files: number;
  files_seen: number;
  dirs_seen: number;
  current: string;
  files_total: number;
  files_done: number;
  bytes_total: number;
  bytes_done: number;
  cache_hits: number;
  elapsed: number;
}

export interface OpEvent {
  /** Position in the run: a stable key for the live feed. */
  seq: number;
  kind: "recycle" | "recycle_dir" | "mkdir" | "move";
  path: string;
  dst: string | null;
  state: string;
  note: string | null;
}

export interface ApplyProgress {
  total: number;
  done: number;
  current: string;
  kind: string;
  recycled: number;
  recycled_bytes: number;
  moved: number;
  failed: number;
  skipped: number;
  events: OpEvent[];
}

export type JobKind = "scan" | "apply" | "undo" | "recover" | "recycle_builds";
export type JobStatus = "idle" | "running" | "done" | "error" | "cancelled";

export interface TidyJob {
  kind: JobKind | null;
  status: JobStatus;
  started?: number;
  error?: string | null;
  result?: {
    plan_id?: string;
    run_id?: number;
    counts?: { restored: number; recreated: number; problems: number };
    run?: TidyRun | TidyRunDetail;
  } | null;
  folder?: string;
  progress?: ScanProgress | ApplyProgress;
}

export type RunStatus = "running" | "done" | "partial" | "cancelled" | "interrupted" | "undone" | "undo_partial";

/** plan_id of runs started from Explorer's build folders, not from a Tidy scan. */
export const BUILD_FOLDERS_PLAN = "build-folders";

export interface TidyRun {
  id: number;
  plan_id: string;
  target: string;
  started_at: string;
  finished_at: string | null;
  status: RunStatus;
  undone_at: string | null;
  can_undo?: boolean;
  summary: {
    recycled?: number;
    recycled_bytes?: number;
    moved?: number;
    folders_created?: number;
    /** Build folders sent to the Recycle Bin from Explorer. */
    build_folders?: number;
    build_folders_bytes?: number;
    skipped?: number;
    failed?: number;
    pending?: number;
  };
}

export interface TidyOp {
  id: number;
  seq: number;
  kind: "recycle" | "recycle_dir" | "mkdir" | "move";
  src: string;
  dst: string | null;
  keeper: string | null;
  size: number;
  state: "pending" | "done" | "existed" | "skipped" | "failed" | "cancelled";
  error: string | null;
  undo_state: string | null;
  undo_note: string | null;
  restored_to: string | null;
}

export interface TidyRunDetail extends TidyRun {
  ops: TidyOp[];
}

export interface TidyState {
  presets: TidyPreset[];
  bin_label: string;
  job: TidyJob;
  plan: TidyPlan | null;
  runs: TidyRun[];
  interrupted: TidyRun[];
  max_undo_runs: number;
  undoable_recycled: number;
}

export interface Decisions {
  groups: Record<string, Record<string, FileAction>>;
  skip_moves: string[];
}
