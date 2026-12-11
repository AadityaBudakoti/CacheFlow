import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useToast } from "@lib/react";
import type { Api } from "../api";
import type { SpaceJob, SpaceResult, SpaceRoot } from "../types";

/** Space map state lives above the tabs, so a walk keeps going (and its map stays) while you look elsewhere. */
export interface SpaceStore {
  /** The API, for the disk-shrinking panel that shares this tab. */
  api: Api;
  roots: SpaceRoot[];
  /** Folder chosen to map: a root's path or one picked with the folder dialog. */
  target: string | null;
  setTarget: (path: string) => void;
  pickFolder: () => Promise<void>;
  job: SpaceJob;
  result: SpaceResult | null;
  start: () => Promise<void>;
  cancel: () => Promise<void>;
  /** Drop a folder from the map after it went to the Recycle Bin. */
  forget: (path: string) => Promise<void>;
}

const Ctx = createContext<SpaceStore | null>(null);

export function useSpace(): SpaceStore {
  const v = useContext(Ctx);
  if (!v) throw new Error("useSpace outside SpaceProvider");
  return v;
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

export function SpaceProvider({ api, children }: { api: Api; children: ReactNode }) {
  const { toast } = useToast();
  const [roots, setRoots] = useState<SpaceRoot[]>([]);
  const [target, setTarget] = useState<string | null>(null);
  const [job, setJob] = useState<SpaceJob>({ id: 0, status: "idle" });
  const [result, setResult] = useState<SpaceResult | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const loadResult = useCallback(async () => {
    try {
      setResult(await api.spaceResult());
    } catch (e) {
      toast({ kind: "error", title: "Couldn't load the space map", description: msg(e) });
    }
  }, [api, toast]);

  const poll = useCallback(async () => {
    window.clearTimeout(timer.current);
    try {
      const { job: j } = await api.spaceStatus();
      setJob(j);
      if (j.status === "running") {
        timer.current = window.setTimeout(() => void poll(), 300);
        return;
      }
      if (j.status === "done" && j.has_result) await loadResult();
      if (j.status === "error") toast({ kind: "error", title: "The space map stopped", description: j.error ?? undefined });
    } catch (e) {
      timer.current = window.setTimeout(() => void poll(), 1200);
    }
  }, [api, loadResult, toast]);

  useEffect(() => {
    let live = true;
    api
      .spaceRoots()
      .then(({ roots: r }) => {
        if (!live) return;
        setRoots(r);
        setTarget((t) => t ?? r[0]?.path ?? null);
      })
      .catch(() => undefined);
    // Pick up a walk or map from before a page reload.
    void poll();
    return () => {
      live = false;
      window.clearTimeout(timer.current);
    };
  }, [api, poll]);

  const start = useCallback(async () => {
    if (!target) return;
    try {
      const { job: j } = await api.spaceScan(target);
      // The server drops the old map when a new walk starts; so do we.
      setResult(null);
      setJob(j);
      void poll();
    } catch (e) {
      toast({ kind: "error", title: "Couldn't start the space map", description: msg(e) });
    }
  }, [api, poll, target, toast]);

  const cancel = useCallback(async () => {
    try {
      await api.spaceCancel();
      void poll();
    } catch (e) {
      toast({ kind: "error", title: "Couldn't stop", description: msg(e) });
    }
  }, [api, poll, toast]);

  const pickFolder = useCallback(async () => {
    try {
      const { path } = await api.tidyPickFolder(target ?? undefined);
      if (path) setTarget(path);
    } catch (e) {
      toast({ kind: "error", title: "Couldn't open the folder picker", description: msg(e) });
    }
  }, [api, target, toast]);

  const forget = useCallback(
    async (path: string) => {
      try {
        await api.spaceForget(path);
        await loadResult();
      } catch {
        /* the map just stays as it was */
      }
    },
    [api, loadResult],
  );

  const value = useMemo(
    () => ({ api, roots, target, setTarget, pickFolder, job, result, start, cancel, forget }),
    [api, roots, target, pickFolder, job, result, start, cancel, forget],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
