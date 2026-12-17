import type { AuditReport, CacheJob, CleanReport, History, Inventory, ScanReport, ShortcutStatus, SpaceJob, SpaceResult, SpaceRoot, SweepStatus, VDiskJob, VDiskState, VDiskStep } from "./types";
import type { Decisions, TidyJob, TidyMode, TidyRunDetail, TidyState } from "./tidy/types";

const TOKEN =
  document.querySelector<HTMLMetaElement>('meta[name="sweep-token"]')?.content ?? "";

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export interface Api {
  scan(cutoffHours: number): Promise<ScanReport>;
  audit(staleDays: number): Promise<AuditReport>;
  inventory(): Promise<Inventory>;
  sweepStatus(): Promise<{ sweep_status: SweepStatus; inventory?: Inventory }>;
  history(): Promise<History>;
  /** acknowledgeTidyUndo: the user saw that emptying the Recycle Bin affects Tidy's undo. */
  clean(targetIds: string[], cutoffHours: number, acknowledgeTidyUndo?: boolean): Promise<{ report: CleanReport; history: History }>;
  /** Background scan with live progress; replaces a scan that's still running. */
  scanStart(cutoffHours: number): Promise<{ job: CacheJob }>;
  scanCancel(): Promise<void>;
  /** Background cleanup with live progress. Same validation and Tidy guard as clean(). */
  cleanStart(targetIds: string[], cutoffHours: number, acknowledgeTidyUndo?: boolean): Promise<{ job: CacheJob }>;
  /** Current scan/clean job. `since` skips finished targets already received. */
  job(since: number): Promise<{ job: CacheJob }>;
  reveal(path: string): Promise<void>;
  startSweep(): Promise<{ started: boolean; message: string; sweep_status: SweepStatus }>;
  cancelSweep(): Promise<void>;
  shutdown(): Promise<void>;

  /** Desktop shortcut for people who unticked it during setup. */
  shortcutStatus(): Promise<ShortcutStatus>;
  addDesktopShortcut(): Promise<ShortcutStatus>;

  /** Space map: places to map, a background walk, its result, and dropping a recycled folder from it. */
  spaceRoots(): Promise<{ roots: SpaceRoot[] }>;
  spaceScan(path: string): Promise<{ job: SpaceJob }>;
  spaceStatus(): Promise<{ job: SpaceJob }>;
  spaceResult(): Promise<SpaceResult>;
  spaceCancel(): Promise<void>;
  spaceForget(path: string): Promise<void>;

  /** WSL / Docker disks: list them, run one guided step, follow it. */
  vdiskState(): Promise<VDiskState>;
  vdiskStep(diskId: string, step: VDiskStep): Promise<{ job: VDiskJob }>;
  vdiskStatus(): Promise<{ job: VDiskJob | null }>;

  tidyState(): Promise<TidyState>;
  tidyStatus(): Promise<{ job: TidyJob; state?: TidyState }>;
  tidyRun(id: number): Promise<TidyRunDetail>;
  tidyScan(folder: string, searchElsewhere: boolean, mode: TidyMode): Promise<{ job: TidyJob }>;
  tidyApply(planId: string, decisions: Decisions): Promise<{ job: TidyJob }>;
  tidyUndo(runId: number): Promise<{ job: TidyJob }>;
  /** Explorer: build folders to the Recycle Bin; the server re-checks every path. */
  tidyRecycleBuilds(paths: string[], idleDays: number): Promise<{ job: TidyJob }>;
  tidyRecover(runId: number, action: "finish" | "rollback"): Promise<{ job: TidyJob }>;
  tidyCancel(): Promise<void>;
  tidyDiscard(): Promise<void>;
  /** Opens the Windows folder picker on the PC. null = cancelled. */
  tidyPickFolder(initial?: string): Promise<{ path: string | null }>;
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Sweep-Token", TOKEN);
  if (init.body !== undefined) headers.set("Content-Type", "application/json");
  let resp: Response;
  try {
    resp = await fetch(url, { ...init, headers });
  } catch {
    throw new ApiError("Can't reach CacheFlow. It may have stopped; open it again from the Start menu.", 0);
  }
  let data: unknown = null;
  try {
    data = await resp.json();
  } catch {
    /* non-JSON error page */
  }
  if (!resp.ok) {
    const msg = (data as { error?: string; message?: string } | null);
    throw new ApiError(msg?.error ?? msg?.message ?? `Request failed (${resp.status})`, resp.status);
  }
  return data as T;
}

const post = <T,>(url: string, body: unknown = {}) =>
  request<T>(url, { method: "POST", body: JSON.stringify(body) });

export const httpApi: Api = {
  scan: (h) => request(`/api/scan?cutoff_hours=${encodeURIComponent(h)}`),
  audit: (d) => request(`/api/readonly?stale_days=${encodeURIComponent(d)}`),
  inventory: () => request("/api/inventory"),
  sweepStatus: () => request("/api/sweep/status"),
  history: () => request("/api/history"),
  clean: (target_ids, cutoff_hours, acknowledge_tidy_undo = false) =>
    post("/api/clean", { target_ids, cutoff_hours, acknowledge_tidy_undo }),
  scanStart: (cutoff_hours) => post("/api/scan/start", { cutoff_hours }),
  scanCancel: async () => {
    await post("/api/scan/cancel");
  },
  cleanStart: (target_ids, cutoff_hours, acknowledge_tidy_undo = false) =>
    post("/api/clean/start", { target_ids, cutoff_hours, acknowledge_tidy_undo }),
  job: (since) => request(`/api/job?since=${encodeURIComponent(since)}`),
  reveal: async (path) => {
    await post("/api/reveal", { path });
  },
  startSweep: async () => {
    // 409 means a sweep is already running: treat as success and show its progress.
    try {
      return await post("/api/sweep/start");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        const s = await request<{ sweep_status: SweepStatus }>("/api/sweep/status");
        return { started: false, message: "A sweep is already running.", sweep_status: s.sweep_status };
      }
      throw err;
    }
  },
  cancelSweep: async () => {
    await post("/api/sweep/cancel");
  },
  shortcutStatus: () => request("/api/shortcut"),
  addDesktopShortcut: () => post("/api/shortcut/desktop"),
  shutdown: async () => {
    await post("/api/shutdown");
  },

  spaceRoots: () => request("/api/space/roots"),
  spaceScan: (path) => post("/api/space/scan", { path }),
  spaceStatus: () => request("/api/space/status"),
  spaceResult: () => request("/api/space/result"),
  spaceCancel: async () => {
    await post("/api/space/cancel");
  },
  spaceForget: async (path) => {
    await post("/api/space/forget", { path });
  },

  vdiskState: () => request("/api/vdisk/state"),
  vdiskStep: (diskId, step) => post("/api/vdisk/step", { disk_id: diskId, step }),
  vdiskStatus: () => request("/api/vdisk/status"),

  tidyState: () => request("/api/tidy/state"),
  tidyStatus: () => request("/api/tidy/status"),
  tidyRun: (id) => request(`/api/tidy/run?id=${encodeURIComponent(id)}`),
  tidyScan: (folder, search_elsewhere, mode) => post("/api/tidy/scan", { folder, search_elsewhere, mode }),
  tidyApply: (plan_id, decisions) => post("/api/tidy/apply", { plan_id, decisions }),
  tidyRecycleBuilds: (paths, idle_days) => post("/api/tidy/recycle-builds", { paths, idle_days }),
  tidyUndo: (run_id) => post("/api/tidy/undo", { run_id }),
  tidyRecover: (run_id, action) => post("/api/tidy/recover", { run_id, action }),
  tidyCancel: async () => {
    await post("/api/tidy/cancel");
  },
  tidyDiscard: async () => {
    await post("/api/tidy/discard");
  },
  tidyPickFolder: (initial) => post("/api/tidy/pick-folder", { initial: initial ?? null }),
};
