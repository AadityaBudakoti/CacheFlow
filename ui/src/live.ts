// Merges the last finished scan with a scan in progress, and a cleanup in progress with
// the targets it works on, so every screen shows the same per-target state.
import { useMemo } from "react";
import { useStore } from "./store";
import type { TargetCleanResult, TargetScan } from "./types";

export type ScanRowState = "idle" | "done" | "current" | "pending";
export type CleanRowState = "waiting" | "current" | "cleaned" | null;

export interface ViewTarget extends TargetScan {
  /** Where this target is in a running scan ("idle" when no scan is running). */
  rowState: ScanRowState;
  /** Cleanup state, when this target is part of a running cleanup. */
  cleanState: CleanRowState;
  /** Bytes freed so far by a running cleanup. */
  freedBytes: number;
  /** Result once a running cleanup finishes this target. */
  cleanResult?: TargetCleanResult;
}

/** Counts toward "cleanable now" exactly like the server's total_reclaimable_bytes. */
export const countsNow = (t: TargetScan) => t.status !== "missing" && t.status !== "requires_elevation";

/** Less than 1 MB anywhere (including behind the admin prompt): nothing worth a cleanup. */
export function isAllClean(targets: TargetScan[]) {
  return targets.every((t) => t.status === "missing" || t.reclaimable_bytes < 1024 * 1024) &&
    targets.reduce((n, t) => n + (t.status === "missing" ? 0 : t.reclaimable_bytes), 0) < 1024 * 1024;
}

function placeholder(id: string, name: string, tier: number): TargetScan {
  return {
    id,
    name,
    tier,
    description: "",
    requires_admin: false,
    respect_age_filter: false,
    default_selected: false,
    reclaimable_bytes: 0,
    reclaimable_files: 0,
    skipped_recent_bytes: 0,
    skipped_recent_files: 0,
    skipped_system_files: 0,
    access_denied_dirs: 0,
    status: "empty",
    running_app_hint: null,
    paths: [],
  };
}

export interface ViewState {
  targets: ViewTarget[];
  scanning: boolean;
  /** Finished / total targets in the running scan (0/0 when idle). */
  scanDone: number;
  scanTotal: number;
  currentName: string | null;
  /** Cleanable-now total, live while scanning. */
  cleanableNow: number;
  /** Extra space behind the admin prompt, live while scanning. */
  elevationBytes: number;
}

export function useViewTargets(): ViewState {
  const s = useStore();
  const base = s.scan.data?.targets ?? [];
  const live = s.scanLive;
  const cl = s.cleanLive;

  return useMemo(() => {
    let targets: ViewTarget[];
    const wrap = (t: TargetScan, rowState: ScanRowState): ViewTarget => ({ ...t, rowState, cleanState: null, freedBytes: 0 });

    if (!live) {
      targets = base.map((t) => wrap(t, "idle"));
    } else {
      const done = new Map(live.done.map((d) => [d.id, d]));
      const cur = live.current;
      const seen = new Set<string>();
      targets = base.map((b) => {
        seen.add(b.id);
        const d = done.get(b.id);
        // Keep annotations only the final report carries (Tidy's Recycle Bin note).
        if (d) return wrap({ ...d, tidy_warning: b.tidy_warning }, "done");
        if (cur && cur.id === b.id) return { ...wrap(b, "current"), reclaimable_bytes: cur.bytes, reclaimable_files: cur.files };
        return wrap(b, "pending");
      });
      for (const d of live.done) if (!seen.has(d.id)) targets.push(wrap(d, "done"));
      if (cur && !seen.has(cur.id) && !done.has(cur.id)) {
        targets.push({ ...wrap(placeholder(cur.id, cur.name, cur.tier), "current"), reclaimable_bytes: cur.bytes, reclaimable_files: cur.files });
      }
    }

    if (cl) {
      const results = new Map(cl.done.map((r) => [r.id, r]));
      targets = targets.map((t) => {
        if (!cl.ids.includes(t.id)) return t;
        const r = results.get(t.id);
        if (r) return { ...t, cleanState: "cleaned", freedBytes: r.freed_bytes, cleanResult: r };
        if (cl.current?.id === t.id) return { ...t, cleanState: "current", freedBytes: cl.current.bytes };
        return { ...t, cleanState: "waiting", freedBytes: 0 };
      });
    }

    const now = targets.filter((t) => t.rowState !== "pending" && countsNow(t)).reduce((n, t) => n + t.reclaimable_bytes, 0);
    const elev = targets.filter((t) => t.rowState !== "pending" && t.status === "requires_elevation").reduce((n, t) => n + t.reclaimable_bytes, 0);
    return {
      targets,
      scanning: !!live,
      scanDone: live?.done.length ?? 0,
      scanTotal: live?.total ?? 0,
      currentName: live?.current?.name ?? null,
      // While scanning, the finished targets plus the one being read; afterwards, the server's figure.
      cleanableNow: live || !s.scan.data ? now : s.scan.data.total_reclaimable_bytes,
      elevationBytes: live || !s.scan.data ? elev : (s.scan.data.total_elevation_bytes ?? 0),
    };
  }, [base, live, cl, s.scan.data]);
}
