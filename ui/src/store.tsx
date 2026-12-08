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
import type { AuditReport, CleanReport, History, Inventory, ScanReport, SweepStatus } from "./types";
import { formatBytes } from "./format";

/** Async slot: data stays visible while a refresh is in flight. */
export interface Slot<T> {
  data: T | null;
  loading: boolean;
  error: string | null;
}
const empty = <T,>(): Slot<T> => ({ data: null, loading: false, error: null });

export type TabId = "overview" | "clean" | "tidy" | "explorer" | "inventory" | "history";

interface Store {
  tab: TabId;
  setTab: (t: TabId) => void;

  cutoffHours: number;
  setCutoffHours: (h: number) => void;
  scan: Slot<ScanReport>;
  refreshScan: () => Promise<void>;
  selected: ReadonlySet<string>;
  setSelected: (ids: Iterable<string>) => void;
  toggleSelected: (id: string, on: boolean) => void;

  cleaning: boolean;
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
  const [scan, setScan] = useState<Slot<ScanReport>>(() => ({ ...empty(), loading: true }));
  const [selected, setSelectedState] = useState<Set<string>>(new Set());
  const seededSelection = useRef(false);
  const scanSeq = useRef(0);

  const loadScan = useCallback(
    async (hours: number) => {
      const seq = ++scanSeq.current;
      setScan((s) => ({ ...s, loading: true, error: null }));
      try {
        const data = await api.scan(hours);
        if (seq !== scanSeq.current) return; // a newer cutoff superseded this request
        setScan({ data, loading: false, error: null });
        if (!seededSelection.current) {
          seededSelection.current = true;
          setSelectedState(new Set(data.targets.filter((t) => t.default_selected && t.status !== "missing").map((t) => t.id)));
        }
      } catch (e) {
        if (seq !== scanSeq.current) return;
        setScan((s) => ({ ...s, loading: false, error: msg(e) }));
      }
    },
    [api],
  );

  const setCutoffHours = useCallback(
    (h: number) => {
      const v = Math.max(0, Math.min(8760, Math.round(h)));
      setCutoffHoursState(v);
      void loadScan(v);
    },
    [loadScan],
  );
  const refreshScan = useCallback(() => loadScan(cutoffHours), [loadScan, cutoffHours]);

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
  const [lastClean, setLastClean] = useState<CleanReport | null>(null);
  const clean = useCallback(
    async (ids: string[]) => {
      if (!ids.length) return null;
      setCleaning(true);
      try {
        // The confirm dialog shows Tidy's warning whenever the Recycle Bin is included.
        const { report, history: h } = await api.clean(ids, cutoffHours, ids.includes("recycle_bin"));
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
        void loadScan(cutoffHours);
        return report;
      } catch (e) {
        toast({ kind: "error", title: "Cleanup didn't run", description: msg(e) });
        return null;
      } finally {
        setCleaning(false);
      }
    },
    [api, cutoffHours, loadScan, toast],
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
        toast({ kind: "error", title: "Inventory sweep failed", description: res.sweep_status.error ?? undefined });
      }
    } catch (e) {
      stopPolling();
      toast({ kind: "error", title: "Lost track of the sweep", description: msg(e) });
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
      toast({ kind: "error", title: "Couldn't start the sweep", description: msg(e) });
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
    void loadScan(cutoffHours);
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
      refreshScan,
      selected,
      setSelected,
      toggleSelected,
      cleaning,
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
    [tab, cutoffHours, setCutoffHours, scan, refreshScan, selected, setSelected, toggleSelected, cleaning, lastClean, clean, history, staleDays, setStaleDays, audit, refreshAudit, inventory, sweep, startSweep, cancelSweep, reveal, refreshAll, stopped, shutdown],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
