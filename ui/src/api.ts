import type { AuditReport, CleanReport, History, Inventory, ScanReport, SweepStatus } from "./types";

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
  clean(targetIds: string[], cutoffHours: number): Promise<{ report: CleanReport; history: History }>;
  reveal(path: string): Promise<void>;
  startSweep(): Promise<{ started: boolean; message: string; sweep_status: SweepStatus }>;
  cancelSweep(): Promise<void>;
  shutdown(): Promise<void>;
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Sweep-Token", TOKEN);
  if (init.body !== undefined) headers.set("Content-Type", "application/json");
  let resp: Response;
  try {
    resp = await fetch(url, { ...init, headers });
  } catch {
    throw new ApiError("Can't reach CacheFlow. The server may have stopped; run sweep again.", 0);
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
  clean: (target_ids, cutoff_hours) => post("/api/clean", { target_ids, cutoff_hours }),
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
  shutdown: async () => {
    await post("/api/shutdown");
  },
};
