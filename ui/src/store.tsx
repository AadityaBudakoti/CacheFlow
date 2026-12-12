import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useToast } from "@lib/react";
import type { Api } from "./api";
import type { AuditReport, CacheJob, CleanReport, History, Inventory, JobPhase, JobProgress, ScanReport, SweepStatus, TargetCleanResult, TargetScan } from "./types";
import { formatBytes } from "./format";

/** Async slot: data stays visible while a refresh is in flight. */
export interface Slot<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}
const empty = <T,>(): Slot<T> => ({ data: null, loading: false, error: null });

type Current = JobProgress<unknown>["current"];

/** A scan in progress: targets arrive one by one. */
export interface LiveScan {
  cutoffHours: number;
  total: number;
  done: TargetScan[];
  current: Current;
}

/** A cleanup in progress. */
export interface LiveClean {
  ids: string[];
  total: number;
  done: TargetCleanResult[];
  current: Current;
  phase: JobPhase;
  message: string;
}

const POLL_MS = 160;
const sleep = (ms: number) => new Promise((r) => window.setTimeout(r, ms));

/**
 * Start a background job and poll it to the end, handing each update to `onProgress`
 * with every finished target so far. Returns the final job, or null if `stale()` says a
 * newer request took over (its own poll loop then owns the UI).
 */
async function followJob<D>(
  api: Api,
  started: CacheJob,
  onProgress: (p: JobProgress<D>, done: D[]) => void,
  stale: () => boolean,
): Promise<CacheJob | null> {
  const done: D[] = [];
  const merge = (p: JobProgress<D> | undefined) => {
    if (!p) return;
    // Only append what follows what we have; a repeat or gap (shouldn't happen) is ignored.
    if (p.done_from <= done.length) done.push(...p.done.slice(done.length - p.done_from));
    onProgress(p, done);
  };
  let job = started;
  merge(job.progress as JobProgress<D> | undefined);
  while (job.status === "running") {
    await sleep(POLL_MS);
    if (stale()) return null;
    const res = await api.job(done.length);
    if (res.job.id !== started.id) return stale() ? null : { ...started, status: "cancelled" };
    job = res.job;
    merge(job.progress as JobProgress<D> | undefined);
  }
  return stale() ? null : job;
}

export type TabId = "overview" | "clean" | "tidy" | "explorer" | "space" | "inventory" | "history";

interface Store {
  tab: TabId;
  setTab: (t: TabId) => void;

  cutoffHours: number;
  setCutoffHours: (h: number) => void;
  scan: Slot<ScanReport>;
  /** Set while a scan is running: targets as they finish, and the one being read. */
  scanLive: LiveScan | null;
  refreshScan: () => Promise<void>;
  selected: ReadonlySet<string>;
  setSelected: (ids: Iterable<string>) => void;
  toggleSelected: (id: string, on: boolean) => void;

  cleaning: boolean;
  cleanLive: LiveClean | null;
  lastClean: CleanReport | null;
  dismissLastClean: () => void;
  clean: (ids: string[]) => Promise<CleanReport | null>;

  history: Slot<History>;

  staleDays: number;
  setStaleDays: (d: number) => void;
  audit: Slot<AuditReport>;
  refreshAudit: () => Promise<void>;

  inventory: Slot<Inventory>;
  sweep: SweepStatus | null;
  startSweep: () => Promise<void>;
  cancelSweep: () => Promise<void>;

  reveal: (path: string) => Promise<void>;
  refreshAll: () => void;
  stopped: boolean;
  shutdown: () => Promise<void>;
}

const Ctx = createContext<Store | null>(null);

export function useStore(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("useStore outside <StoreProvider>");
  return s;
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function StoreProvider({ api, children }: { api: Api; children: ReactNode }) {
  const { toast } = useToast();
  const [tab, setTab] = useState<TabId>("overview");

  // ---- Scan ---------------------------------------------------------------
  const [cutoffHours, setCutoffHoursState] = useState(24);
  const cutoffRef = useRef(24);
  const [scan, setScan] = useState<Slot<ScanReport>>(() => ({ ...empty(), loading: true }));
  const [scanLive, setScanLive] = useState<LiveScan | null>(null);
  const [selected, setSelectedState] = useState<Set<string>>(new Set());
  const seededSelection = useRef(false);
  const scanSeq = useRef(0);
  const cleaningRef = useRef(false);

  const loadScan = useCallback(
    async (hours: number) => {
      const seq = ++scanSeq.current;
      const stale = () => seq !== scanSeq.current;
      setScan((s) => ({ ...s, loading: true, error: null }));
      setScanLive({ cutoffHours: hours, total: 0, done: [], current: null });
      try {
        const { job } = await api.scanStart(hours);
        if (stale()) return;
        const end = await followJob<TargetScan>(
          api,
          job,
          (p, done) => setScanLive({ cutoffHours: hours, total: p.total_targets, done: [...done], current: p.current }),
          stale,
        );
        if (!end) return; // a newer scan took over
        setScanLive(null);
        if (end.status === "done" && end.result) {
          const data = end.result as ScanReport;
          setScan({ data, loading: false, error: null });
          if (!seededSelection.current) {
            seededSelection.current = true;
            setSelectedState(new Set(data.targets.filter((t) => t.default_selected && t.status !== "missing").map((t) => t.id)));
          }
        } else {
          setScan((s) => ({ ...s, loading: false, error: end.status === "error" ? end.error ?? "The scan failed." : null }));
        }
      } catch (e) {
        if (stale()) return;
        setScanLive(null);
        setScan((s) => ({ ...s, loading: false, error: msg(e) }));
      }
    },
    [api],
  );

  const setCutoffHours = useCallback(
    (h: number) => {
      const v = Math.max(0, Math.min(8760, Math.round(h)));
      setCutoffHoursState(v);
      cutoffRef.current = v;
      // During a cleanup the rescan that follows it picks up the new limit.
      if (!cleaningRef.current) void loadScan(v);
    },
    [loadScan],
  );
  const refreshScan = useCallback(() => loadScan(cutoffRef.current), [loadScan]);

  const setSelected = useCallback((ids: Iterable<string>) => setSelectedState(new Set(ids)), []);
  const toggleSelected = useCallback((id: string, on: boolean) => {
    setSelectedState((prev) => {
      const next = new Set(prev);
      if (on) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  // ---- History ------------------------------------------------------------
  const [history, setHistory] = useState<Slot<History>>(() => ({ ...empty(), loading: true }));
  const loadHistory = useCallback(async () => {
    setHistory((s) => ({ ...s, loading: true, error: null }));
    try {
      setHistory({ data: await api.history(), loading: false, error: null });
    } catch (e) {
      setHistory((s) => ({ ...s, loading: false, error: msg(e) }));
    }
  }, [api]);

  // ---- Clean --------------------------------------------------------------
  const [cleaning, setCleaning] = useState(false);
  const [cleanLive, setCleanLive] = useState<LiveClean | null>(null);
  const [lastClean, setLastClean] = useState<CleanReport | null>(null);
  const clean = useCallback(
    async (ids: string[]) => {
      if (!ids.length || cleaningRef.current) return null;
      cleaningRef.current = true;
      setCleaning(true);
      setLastClean(null);
      // Stop showing a half-finished scan; the cleanup replaces it server-side anyway.
      scanSeq.current++;
      setScanLive(null);
      setScan((s) => ({ ...s, loading: false }));
      setCleanLive({ ids, total: ids.length, done: [], current: null, phase: "starting", message: "" });
      try {
        // The confirm dialog shows Tidy's warning whenever the Recycle Bin is included.
        const { job } = await api.cleanStart(ids, cutoffRef.current, ids.includes("recycle_bin"));
        const end = await followJob<TargetCleanResult>(
          api,
          job,
          (p, done) =>
            setCleanLive({ ids, total: p.total_targets || ids.length, done: [...done], current: p.current, phase: p.phase, message: p.message }),
          () => false,
        );
        if (!end || end.status !== "done" || !end.result) {
          throw new Error(end?.error ?? "The cleanup stopped before it finished.");
        }
        const { report, history: h } = end.result as { report: CleanReport; history: History };
        setLastClean(report);
        setHistory({ data: h, loading: false, error: null });
        const skipped = report.total_skipped_locked + (report.total_skipped_denied ?? 0);
        toast({
          kind: report.errors.length && report.total_freed_bytes === 0 ? "warning" : "success",
          title: `Freed ${formatBytes(report.total_freed_bytes)}`,
          description: skipped
            ? `${skipped.toLocaleString()} file(s) were in use or protected and were left alone.`
            : `${report.total_files_deleted.toLocaleString()} files removed.`,
        });
        return report;
      } catch (e) {
        toast({ kind: "error", title: "Cleanup didn't finish", description: msg(e) });
        void loadHistory(); // whatever did run is in the log
        return null;
      } finally {
        cleaningRef.current = false;
        setCleaning(false);
        setCleanLive(null);
        void loadScan(cutoffRef.current);
      }
    },
    [api, loadHistory, loadScan, toast],
  );

  // ---- Read-only audit (lazy: first opened from the Explorer tab) ----------
  const [staleDays, setStaleDaysState] = useState(30);
  const [audit, setAudit] = useState<Slot<AuditReport>>(empty);
  const auditSeq = useRef(0);
  const loadAudit = useCallback(
    async (days: number) => {
      const seq = ++auditSeq.current;
      setAudit((s) => ({ ...s, loading: true, error: null }));
      try {
        const data = await api.audit(days);
        if (seq === auditSeq.current) setAudit({ data, loading: false, error: null });
      } catch (e) {
        if (seq === auditSeq.current) setAudit((s) => ({ ...s, loading: false, error: msg(e) }));
      }
    },
    [api],
  );
  const setStaleDays = useCallback(
    (d: number) => {
      const v = Math.max(1, Math.min(3650, Math.round(d)));
      setStaleDaysState(v);
      void loadAudit(v);
    },
    [loadAudit],
  );
  const refreshAudit = useCallback(() => loadAudit(staleDays), [loadAudit, staleDays]);
  useEffect(() => {
    if (tab === "explorer" && !audit.data && !audit.loading && !audit.error) void loadAudit(staleDays);
  }, [tab, audit, loadAudit, staleDays]);

  // ---- Inventory + background sweep ---------------------------------------
  const [inventory, setInventory] = useState<Slot<Inventory>>(() => ({ ...empty(), loading: true }));
  const [sweep, setSweep] = useState<SweepStatus | null>(null);
  const pollTimer = useRef<number | null>(null);

  const stopPolling = () => {
    if (pollTimer.current !== null) window.clearTimeout(pollTimer.current);
    pollTimer.current = null;
  };

  const poll = useCallback(async () => {
    try {
      const res = await api.sweepStatus();
      setSweep(res.sweep_status);
      if (res.sweep_status.status === "running") {
        pollTimer.current = window.setTimeout(poll, 700);
        return;
      }
      stopPolling();
      if (res.inventory) setInventory({ data: res.inventory, loading: false, error: null });
      else setInventory({ data: await api.inventory(), loading: false, error: null });
      if (res.sweep_status.status === "done") {
        toast({ kind: "success", title: "Inventory updated", description: `${res.sweep_status.files_scanned.toLocaleString()} of your files indexed.` });
      } else if (res.sweep_status.status === "error") {
        toast({ kind: "error", title: "The inventory stopped", description: res.sweep_status.error ?? undefined });
      }
    } catch (e) {
      stopPolling();
      toast({ kind: "error", title: "Lost track of the inventory", description: msg(e) });
    }
  }, [api, toast]);

  const loadInventory = useCallback(async () => {
    setInventory((s) => ({ ...s, loading: true, error: null }));
    try {
      const data = await api.inventory();
      setInventory({ data, loading: false, error: null });
      if (data.sweep_status) setSweep(data.sweep_status);
      if (data.sweep_status?.status === "running" && pollTimer.current === null) void poll();
    } catch (e) {
      setInventory((s) => ({ ...s, loading: false, error: msg(e) }));
    }
  }, [api, poll]);

  const startSweep = useCallback(async () => {
    try {
      const res = await api.startSweep();
      setSweep(res.sweep_status);
      stopPolling();
      pollTimer.current = window.setTimeout(poll, 400);
    } catch (e) {
      toast({ kind: "error", title: "Couldn't start the inventory", description: msg(e) });
    }
  }, [api, poll, toast]);

  const cancelSweep = useCallback(async () => {
    try {
      await api.cancelSweep();
    } catch (e) {
      toast({ kind: "error", title: "Couldn't cancel", description: msg(e) });
    }
  }, [api, toast]);

  useEffect(() => stopPolling, []);

  // ---- Misc ---------------------------------------------------------------
  const reveal = useCallback(
    async (path: string) => {
      try {
        await api.reveal(path);
      } catch (e) {
        toast({ kind: "error", title: "Couldn't open File Explorer", description: msg(e) });
      }
    },
    [api, toast],
  );

  const refreshAll = useCallback(() => {
    if (!cleaningRef.current) void loadScan(cutoffRef.current);
    void loadHistory();
    void loadInventory();
    if (audit.data) void loadAudit(staleDays);
  }, [audit.data, cutoffHours, loadAudit, loadHistory, loadInventory, loadScan, staleDays]);

  const [stopped, setStopped] = useState(false);
  const shutdown = useCallback(async () => {
    try {
      await api.shutdown();
      stopPolling();
      setStopped(true);
    } catch (e) {
      toast({ kind: "error", title: "Couldn't stop the server", description: msg(e) });
    }
  }, [api, toast]);

  // First load.
  useEffect(() => {
    void loadScan(24);
    void loadHistory();
    void loadInventory();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const value = useMemo<Store>(
    () => ({
      tab,
      setTab,
      cutoffHours,
      setCutoffHours,
      scan,
      scanLive,
      refreshScan,
      selected,
      setSelected,
      toggleSelected,
      cleaning,
      cleanLive,
      lastClean,
      dismissLastClean: () => setLastClean(null),
      clean,
      history,
      staleDays,
      setStaleDays,
      audit,
      refreshAudit,
      inventory,
      sweep,
      startSweep,
      cancelSweep,
      reveal,
      refreshAll,
      stopped,
      shutdown,
    }),
    [tab, cutoffHours, setCutoffHours, scan, scanLive, refreshScan, selected, setSelected, toggleSelected, cleaning, cleanLive, lastClean, clean, history, staleDays, setStaleDays, audit, refreshAudit, inventory, sweep, startSweep, cancelSweep, reveal, refreshAll, stopped, shutdown],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
