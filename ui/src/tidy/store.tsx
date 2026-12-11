import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useToast } from "@lib/react";
import type { Api } from "../api";
import { useStore } from "../store";
import { formatBytes, formatCount, plural } from "../format";
import { BUILD_FOLDERS_PLAN, type Decisions, type FileAction, type TidyGroup, type TidyJob, type TidyMove, type TidyPlan, type TidyRun, type TidyRunDetail, type TidyState, type TidyMode } from "./types";

type Overrides = Record<string, Record<string, FileAction>>;

export interface TidyView {
  /** Effective action for every file, after the user's changes. */
  actionOf: (g: TidyGroup, path: string) => FileAction;
  recycleCount: number;
  recycleBytes: number;
  outsideTicked: number;
  movesActive: TidyMove[];
  /** Loose files that won't move because they're going to the Recycle Bin. */
  recycledSrcs: ReadonlySet<string>;
  changed: boolean;
}

interface TidyStore {
  state: TidyState | null;
  loading: boolean;
  error: string | null;
  folder: string;
  setFolder: (path: string) => void;
  pickFolder: () => Promise<void>;
  searchElsewhere: boolean;
  setSearchElsewhere: (on: boolean) => void;
  /** Duplicates, sorting loose files, or both. Remembered on this PC. */
  mode: TidyMode;
  setMode: (m: TidyMode) => void;

  job: TidyJob;
  plan: TidyPlan | null;
  scan: () => Promise<void>;
  cancel: () => Promise<void>;
  discard: () => Promise<void>;

  view: TidyView;
  setKeeper: (groupId: string, path: string) => void;
  setRecycle: (groupId: string, path: string, on: boolean) => void;
  setMove: (moveId: string, on: boolean) => void;
  setCategory: (category: string, on: boolean) => void;
  skipMoves: ReadonlySet<string>;
  resetChoices: () => void;
  apply: () => Promise<void>;

  lastRun: TidyRun | null;
  dismissLastRun: () => void;
  undo: (runId: number) => Promise<void>;
  /** Explorer: send build folders to the Recycle Bin (one undoable run). */
  recycleBuilds: (paths: string[], idleDays: number) => Promise<void>;
  /** The last build-folder run from Explorer, for its result card and Undo. */
  lastBuildRun: TidyRunDetail | null;
  dismissLastBuildRun: () => void;
  recover: (runId: number, action: "finish" | "rollback") => Promise<void>;
  runDetail: Record<number, TidyRunDetail | undefined>;
  loadRun: (id: number) => Promise<void>;
  refresh: () => Promise<void>;
}

const Ctx = createContext<TidyStore | null>(null);

export function useTidy(): TidyStore {
  const s = useContext(Ctx);
  if (!s) throw new Error("useTidy outside <TidyProvider>");
  return s;
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));
const IDLE: TidyJob = { kind: null, status: "idle" };

function effectiveActions(g: TidyGroup, over: Record<string, FileAction> | undefined): Map<string, FileAction> {
  const m = new Map<string, FileAction>();
  for (const f of g.files) m.set(f.path, over?.[f.path] ?? f.action);
  return m;
}

export function TidyProvider({ api, children }: { api: Api; children: ReactNode }) {
  const { toast } = useToast();
  const main = useStore();
  const [state, setState] = useState<TidyState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [folder, setFolderState] = useState("");
  const [searchElsewhere, setSearchElsewhere] = useState(true);
  const [mode, setModeState] = useState<TidyMode>(() => {
    try {
      const v = localStorage.getItem("cacheflow.tidyMode");
      return v === "duplicates" || v === "sort" ? v : "both";
    } catch {
      return "both";
    }
  });
  const setMode = useCallback((m: TidyMode) => {
    setModeState(m);
    try {
      localStorage.setItem("cacheflow.tidyMode", m);
    } catch {
      /* private window: just for this visit */
    }
  }, []);
  const [job, setJob] = useState<TidyJob>(IDLE);
  const [overrides, setOverrides] = useState<Overrides>({});
  const [skipMoves, setSkipMoves] = useState<Set<string>>(new Set());
  const [lastRun, setLastRun] = useState<TidyRun | null>(null);
  const [lastBuildRun, setLastBuildRun] = useState<TidyRunDetail | null>(null);
  const [runDetail, setRunDetail] = useState<Record<number, TidyRunDetail | undefined>>({});
  const timer = useRef<number | null>(null);
  const plan = state?.plan ?? null;

  const stopPolling = () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  };

  const adoptState = useCallback((s: TidyState) => {
    setState(s);
    setFolderState((cur) => cur || s.presets.find((p) => p.exists)?.path || s.presets[0]?.path || "");
  }, []);

  const onJobFinished = useCallback(
    (j: TidyJob) => {
      if (j.status === "error") {
        toast({ kind: "error", title: "Tidy couldn't finish", description: j.error ?? undefined });
        return;
      }
      if (j.status === "cancelled") {
        toast({ kind: "info", title: j.kind === "scan" ? "Scan cancelled" : "Stopped", description: j.kind === "scan" ? undefined : "Everything done so far is recorded and can be undone." });
      }
      if (j.kind === "scan" && j.status === "done") {
        setOverrides({});
        setSkipMoves(new Set());
      }
      const run = j.result?.run;
      if (j.kind === "recycle_builds" && run) {
        setLastBuildRun(run as TidyRunDetail);
        const s = run.summary;
        toast({
          kind: s.build_folders ? "success" : "info",
          title: s.build_folders ? `${plural(s.build_folders, "build folder")} recycled` : "Nothing was moved",
          description: s.build_folders
            ? `${formatBytes(s.build_folders_bytes ?? 0)} freed.` + (s.skipped ? ` ${formatCount(s.skipped)} skipped.` : "")
            : "Every folder you chose was skipped. Explorer shows why.",
        });
        main.toggleSelected("recycle_bin", false);
        void main.refreshAudit();
        void main.refreshScan();
      }
      if ((j.kind === "apply" || j.kind === "recover") && run) {
        setLastRun(run);
        main.toggleSelected("recycle_bin", false);
        void main.refreshScan();
      }
      if (j.kind === "undo" && j.result?.counts) {
        const c = j.result.counts;
        const builds = j.result.run?.plan_id === BUILD_FOLDERS_PLAN;
        setLastRun(null);
        if (builds) {
          setLastBuildRun(null);
          void main.refreshAudit();
        }
        toast({
          kind: c.problems ? "warning" : "success",
          title: c.problems ? "Undo finished with problems" : "Undone",
          description:
            `${plural(c.restored + c.recreated, builds ? "folder" : "file")} put back` +
            (c.recreated ? `, ${formatCount(c.recreated)} re-created from kept copies` : "") +
            (c.problems ? `. ${plural(c.problems, "file")} couldn't be restored; see the run's details.` : "."),
        });
        void main.refreshScan();
      }
      if (run) setRunDetail((d) => ({ ...d, [run.id]: undefined }));
    },
    [main, toast],
  );

  const poll = useCallback(async () => {
    try {
      const res = await api.tidyStatus();
      setJob(res.job);
      if (res.job.status === "running") {
        timer.current = window.setTimeout(poll, res.job.kind === "scan" ? 300 : 150);
        return;
      }
      stopPolling();
      if (res.state) adoptState(res.state);
      onJobFinished(res.job);
    } catch (e) {
      stopPolling();
      toast({ kind: "error", title: "Lost track of Tidy", description: msg(e) });
    }
  }, [adoptState, api, onJobFinished, toast]);

  const startPolling = useCallback(() => {
    stopPolling();
    timer.current = window.setTimeout(poll, 120);
  }, [poll]);

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const s = await api.tidyState();
      adoptState(s);
      setJob(s.job);
      if (s.job.status === "running") startPolling();
    } catch (e) {
      setError(msg(e));
    } finally {
      setLoading(false);
    }
  }, [adoptState, api, startPolling]);

  useEffect(() => {
    void refresh();
    return stopPolling;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const run = useCallback(
    async (fn: () => Promise<{ job: TidyJob }>, failTitle: string) => {
      try {
        const { job: j } = await fn();
        setJob(j);
        startPolling();
      } catch (e) {
        toast({ kind: "error", title: failTitle, description: msg(e) });
      }
    },
    [startPolling, toast],
  );

  const setFolder = useCallback((p: string) => setFolderState(p), []);
  const pickFolder = useCallback(async () => {
    try {
      const { path } = await api.tidyPickFolder(folder);
      if (path) setFolderState(path);
    } catch (e) {
      toast({ kind: "error", title: "Couldn't open the folder picker", description: msg(e) });
    }
  }, [api, folder, toast]);

  const scan = useCallback(
    () => run(() => api.tidyScan(folder, mode !== "sort" && searchElsewhere, mode), "Couldn't start the scan"),
    [api, folder, run, searchElsewhere, mode],
  );
  const cancel = useCallback(async () => {
    try {
      await api.tidyCancel();
    } catch (e) {
      toast({ kind: "error", title: "Couldn't cancel", description: msg(e) });
    }
  }, [api, toast]);
  const discard = useCallback(async () => {
    try {
      await api.tidyDiscard();
      setState((s) => (s ? { ...s, plan: null } : s));
      setOverrides({});
      setSkipMoves(new Set());
    } catch (e) {
      toast({ kind: "error", title: "Couldn't discard the plan", description: msg(e) });
    }
  }, [api, toast]);

  // ---- choices -------------------------------------------------------------
  const groupById = useMemo(() => new Map((plan?.groups ?? []).map((g) => [g.id, g])), [plan]);

  const setKeeper = useCallback(
    (groupId: string, path: string) => {
      const g = groupById.get(groupId);
      if (!g) return;
      setOverrides((o) => {
        const cur = effectiveActions(g, o[groupId]);
        const next: Record<string, FileAction> = {};
        for (const f of g.files) {
          const a = cur.get(f.path)!;
          if (f.path === path) next[f.path] = "keep";
          else if (a === "keep") next[f.path] = f.in_target ? "recycle" : "leave";
          else next[f.path] = a;
        }
        return { ...o, [groupId]: next };
      });
    },
    [groupById],
  );

  const setRecycle = useCallback(
    (groupId: string, path: string, on: boolean) => {
      const g = groupById.get(groupId);
      if (!g) return;
      setOverrides((o) => {
        const cur = effectiveActions(g, o[groupId]);
        if (cur.get(path) === "keep") return o;
        const next = Object.fromEntries(cur);
        next[path] = on ? "recycle" : "leave";
        return { ...o, [groupId]: next };
      });
    },
    [groupById],
  );

  const setMove = useCallback((id: string, on: boolean) => {
    setSkipMoves((s) => {
      const n = new Set(s);
      if (on) n.delete(id);
      else n.add(id);
      return n;
    });
  }, []);

  const setCategory = useCallback(
    (category: string, on: boolean) => {
      const ids = (plan?.moves ?? []).filter((m) => m.category === category).map((m) => m.id);
      setSkipMoves((s) => {
        const n = new Set(s);
        for (const id of ids) {
          if (on) n.delete(id);
          else n.add(id);
        }
        return n;
      });
    },
    [plan],
  );

  const resetChoices = useCallback(() => {
    setOverrides({});
    setSkipMoves(new Set());
  }, []);

  const view = useMemo<TidyView>(() => {
    const eff = new Map<string, Map<string, FileAction>>();
    let recycleCount = 0;
    let recycleBytes = 0;
    let outsideTicked = 0;
    const recycledSrcs = new Set<string>();
    for (const g of plan?.groups ?? []) {
      const m = effectiveActions(g, overrides[g.id]);
      eff.set(g.id, m);
      for (const f of g.files) {
        if (m.get(f.path) !== "recycle") continue;
        recycleCount++;
        recycleBytes += f.size;
        recycledSrcs.add(f.path);
        if (!f.in_target) outsideTicked++;
      }
    }
    const movesActive = (plan?.moves ?? []).filter((mv) => !skipMoves.has(mv.id) && !recycledSrcs.has(mv.src));
    return {
      actionOf: (g, path) => eff.get(g.id)?.get(path) ?? "leave",
      recycleCount,
      recycleBytes,
      outsideTicked,
      movesActive,
      recycledSrcs,
      changed: Object.keys(overrides).length > 0 || skipMoves.size > 0,
    };
  }, [overrides, plan, skipMoves]);

  const apply = useCallback(async () => {
    if (!plan) return;
    const decisions: Decisions = { groups: overrides, skip_moves: [...skipMoves] };
    await run(() => api.tidyApply(plan.id, decisions), "Couldn't apply the plan");
  }, [api, overrides, plan, run, skipMoves]);

  const undo = useCallback((runId: number) => run(() => api.tidyUndo(runId), "Couldn't start undo"), [api, run]);
  const recycleBuilds = useCallback(
    (paths: string[], idleDays: number) =>
      run(() => api.tidyRecycleBuilds(paths, idleDays), "Couldn't move the build folders"),
    [api, run],
  );
  const recover = useCallback(
    (runId: number, action: "finish" | "rollback") => run(() => api.tidyRecover(runId, action), "Couldn't recover that run"),
    [api, run],
  );

  const loadRun = useCallback(
    async (id: number) => {
      try {
        const d = await api.tidyRun(id);
        setRunDetail((r) => ({ ...r, [id]: d }));
      } catch (e) {
        toast({ kind: "error", title: "Couldn't load that run", description: msg(e) });
      }
    },
    [api, toast],
  );

  const value = useMemo<TidyStore>(
    () => ({
      state,
      loading,
      error,
      folder,
      setFolder,
      pickFolder,
      searchElsewhere,
      setSearchElsewhere,
      mode,
      setMode,
      job,
      plan,
      scan,
      cancel,
      discard,
      view,
      setKeeper,
      setRecycle,
      setMove,
      setCategory,
      skipMoves,
      resetChoices,
      apply,
      lastRun,
      dismissLastRun: () => setLastRun(null),
      undo,
      recycleBuilds,
      lastBuildRun,
      dismissLastBuildRun: () => setLastBuildRun(null),
      recover,
      runDetail,
      loadRun,
      refresh,
    }),
    [state, loading, error, folder, setFolder, pickFolder, searchElsewhere, mode, setMode, job, plan, scan, cancel, discard, view, setKeeper, setRecycle, setMove, setCategory, skipMoves, resetChoices, apply, lastRun, undo, recycleBuilds, lastBuildRun, recover, runDetail, loadRun, refresh],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
