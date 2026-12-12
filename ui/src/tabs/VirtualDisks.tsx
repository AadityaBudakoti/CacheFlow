import { useCallback, useEffect, useRef, useState } from "react";
import { Button, Dialog } from "@lib/react";
import { useToast } from "@lib/react";
import { useSpace } from "../space/store";
import type { VDisk, VDiskJob, VDiskState, VDiskStep } from "../types";
import { formatBytes, plural } from "../format";
import { Badge, Empty, PathCell, Section } from "../components/ui";
import { IconCheck, IconPower, IconTrash, IconWarning } from "../components/icons";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

/** WSL and Docker disk files: list them and shrink one with a guided, click-each-step dialog. */
export function VirtualDisks() {
  const { api } = useSpace();
  const { toast } = useToast();
  const [state, setState] = useState<VDiskState | null>(null);
  const [open, setOpen] = useState<VDisk | null>(null);
  const [job, setJob] = useState<VDiskJob | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const refresh = useCallback(async () => {
    try {
      const s = await api.vdiskState();
      setState(s);
      return s;
    } catch (e) {
      toast({ kind: "error", title: "Couldn't look for WSL and Docker disks", description: msg(e) });
      return null;
    }
  }, [api, toast]);

  useEffect(() => {
    void refresh();
    return () => window.clearTimeout(timer.current);
  }, [refresh]);

  const follow = useCallback(async () => {
    window.clearTimeout(timer.current);
    try {
      const { job: j } = await api.vdiskStatus();
      setJob(j);
      if (j?.status === "running") {
        timer.current = window.setTimeout(() => void follow(), 500);
        return;
      }
      await refresh();
    } catch {
      timer.current = window.setTimeout(() => void follow(), 1500);
    }
  }, [api, refresh]);

  const run = useCallback(
    async (disk: VDisk, step: VDiskStep) => {
      try {
        const { job: j } = await api.vdiskStep(disk.id, step);
        setJob(j);
        void follow();
      } catch (e) {
        // A refused step (Docker still running, say) comes back as an explained error.
        setJob({ id: -1, disk_id: disk.id, step, status: "error", log: [], result: {}, error: msg(e), elapsed: 0 });
        void refresh();
      }
    },
    [api, follow, refresh],
  );

  // Keep showing the last disk while the dialog fades out, so it doesn't go blank mid-exit.
  const lastOpen = useRef<VDisk | null>(null);
  if (open) lastOpen.current = open;
  const shown = open ?? lastOpen.current;

  const disks = state?.disks ?? [];
  return (
    <Section
      title="WSL and Docker disks"
      subtitle="Their disk files grow as you use them but never shrink by themselves. Get the space back in three steps; each runs only when you click it."
    >
      {!state ? (
        <p className="cf-pad cf-muted">Looking…</p>
      ) : disks.length === 0 ? (
        <Empty title="No WSL or Docker disks on this PC" icon={<IconCheck size={22} />}>
          {state.wsl_available ? "WSL is installed, but none of its distros keep a WSL 2 disk." : "WSL isn't installed, so there's nothing to shrink."}
        </Empty>
      ) : (
        <ul className="cf-vd-list" role="list">
          {disks.map((d) => (
            <li key={d.id} className="cf-vd">
              <div className="cf-vd__main">
                <div className="cf-vd__title">
                  <b>{d.name}</b>
                  <Badge tone={d.kind === "docker" ? "blue" : "green"}>{d.kind === "docker" ? "Docker Desktop" : "WSL distro"}</Badge>
                  {d.sparse && <Badge tone="gray">Gives space back by itself</Badge>}
                </div>
                <PathCell path={d.path} />
              </div>
              <span className="cf-vd__size cf-num">{formatBytes(d.size)}</span>
              <Button
                variant="tinted"
                magnetic={false}
                disabled={d.sparse}
                onClick={() => {
                  setJob(null);
                  setOpen(d);
                }}
                aria-label={`Shrink ${d.name}`}
              >
                Shrink…
              </Button>
            </li>
          ))}
        </ul>
      )}
      {/* Kept mounted with `open` switching, so it animates out when closed. */}
      <Dialog
        open={!!open && !!state}
        onOpenChange={(o) => !o && job?.status !== "running" && setOpen(null)}
        title={shown ? `Shrink ${shown.name}` : ""}
        description={shown ? `${formatBytes(shown.size)} on disk now. Compacting doesn't change your files inside the disk; it only packs the file.` : undefined}
        width={620}
        footer={
          <Button variant={job?.step === "compact" && job.status === "done" ? "filled" : "plain"} magnetic={false} disabled={job?.status === "running"} onClick={() => setOpen(null)} data-autofocus>
            {job?.step === "compact" && job.status === "done" ? "Done" : "Close"}
          </Button>
        }
      >
        {shown && state && (
          <ShrinkSteps
            key={shown.id}
            disk={disks.find((x) => x.id === shown.id) ?? shown}
            state={state}
            job={job && job.disk_id === shown.id ? job : null}
            onRun={(step) => void run(shown, step)}
            onRecheck={() => void refresh()}
          />
        )}
      </Dialog>
    </Section>
  );
}

type StepState = "todo" | "running" | "done" | "skipped" | "error";

function ShrinkSteps({
  disk,
  state,
  job,
  onRun,
  onRecheck,
}: {
  disk: VDisk;
  state: VDiskState;
  job: VDiskJob | null;
  onRun: (step: VDiskStep) => void;
  onRecheck: () => void;
}) {
  const docker = disk.kind === "docker";
  const [done, setDone] = useState<Record<string, StepState>>({});
  const [results, setResults] = useState<Record<string, VDiskJob>>({});
  const busy = job?.status === "running";

  // Record each step's outcome when its job ends.
  useEffect(() => {
    if (!job || job.status === "running") return;
    const key = job.step === "docker_usage" ? "usage" : job.step;
    setResults((r) => ({ ...r, [key]: job }));
    if (job.step !== "docker_usage") setDone((d) => ({ ...d, [job.step]: job.status === "done" ? "done" : "error" }));
  }, [job]);

  // Docker: show what's inside as soon as the dialog opens (read-only).
  const askedUsage = useRef(false);
  useEffect(() => {
    if (docker && state.docker_desktop_running && state.docker_cli && !askedUsage.current) {
      askedUsage.current = true;
      onRun("docker_usage");
    }
  }, [docker, state.docker_desktop_running, state.docker_cli, onRun]);

  const first: VDiskStep = docker ? "prune" : "export";
  const firstDone = done[first] === "done" || done[first] === "skipped";
  const stopped = done.shutdown === "done" || done.shutdown === "skipped";
  const wslUp = state.running_distros.length > 0;
  const statusOf = (s: VDiskStep): StepState => (busy && job?.step === s ? "running" : (done[s] ?? "todo"));
  const err = (s: VDiskStep) => (results[s]?.status === "error" ? results[s]?.error : null);
  const compact = results.compact?.status === "done" ? results.compact.result : null;

  return (
    <>
      <ol className="cf-steps" role="list">
        <Step n={1} state={statusOf(first)} title={docker ? "Free space inside" : "Back up (recommended)"} error={err(first)}>
          {docker ? (
            <>
              <p>
                Removes images no container uses and the build cache. <b>Containers and volumes are kept.</b> Removed images download again
                when you next need them.
              </p>
              {!state.docker_desktop_running && !firstDone && <p className="cf-steps__warn">Start Docker Desktop for this step, or skip it.</p>}
              {results.usage?.result.table && <pre className="cf-steps__pre" tabIndex={0} aria-label="What Docker is storing">{results.usage.result.table}</pre>}
              <div className="cf-steps__actions">
                <Button size="sm" variant="tinted" tone="red" magnetic={false} leadingIcon={<IconTrash size={15} />} disabled={busy || firstDone || !state.docker_desktop_running} onClick={() => onRun("prune")}>
                  Remove unused images and build cache
                </Button>
                <Button size="sm" variant="plain" magnetic={false} disabled={busy || firstDone} onClick={() => setDone((d) => ({ ...d, prune: "skipped" }))}>
                  Skip
                </Button>
              </div>
            </>
          ) : (
            <>
              <p>
                Saves {disk.distro} as a <code>.tar</code> in <b>Documents\CacheFlow backups</b>. Needs about {formatBytes(disk.size)} free
                and can take a while. If something goes wrong, <code>wsl --import</code> brings it back.
              </p>
              {results.export?.result.backup && <p className="cf-steps__ok">Saved {results.export.result.backup}</p>}
              <div className="cf-steps__actions">
                <Button size="sm" variant="tinted" magnetic={false} disabled={busy || firstDone} onClick={() => onRun("export")}>
                  Back up now
                </Button>
                <Button size="sm" variant="plain" magnetic={false} disabled={busy || firstDone} onClick={() => setDone((d) => ({ ...d, export: "skipped" }))}>
                  Skip, I have a backup
                </Button>
              </div>
            </>
          )}
        </Step>

        <Step n={2} state={statusOf("shutdown")} title="Stop WSL" error={err("shutdown")} locked={!firstDone}>
          <p>Compacting needs the disk closed. This stops every WSL distro and anything running in them.</p>
          {state.docker_desktop_running && !stopped && (
            <p className="cf-steps__warn">
              <IconWarning size={15} /> Quit Docker Desktop first: right-click the whale by the clock, then <b>Quit Docker Desktop</b>.
            </p>
          )}
          {wslUp && <p className="cf-muted">Running now: {state.running_distros.join(", ")}</p>}
          <div className="cf-steps__actions">
            <Button size="sm" variant="tinted" magnetic={false} leadingIcon={<IconPower size={15} />} disabled={busy || !firstDone || stopped || state.docker_desktop_running} onClick={() => onRun("shutdown")}>
              Stop WSL
            </Button>
            {state.docker_desktop_running && (
              <Button size="sm" variant="plain" magnetic={false} disabled={busy} onClick={onRecheck}>
                I've quit it, check again
              </Button>
            )}
            {!wslUp && !state.docker_desktop_running && !stopped && firstDone && (
              <Button size="sm" variant="plain" magnetic={false} disabled={busy} onClick={() => setDone((d) => ({ ...d, shutdown: "skipped" }))}>
                It's already stopped
              </Button>
            )}
          </div>
        </Step>

        <Step n={3} state={statusOf("compact")} title="Compact the disk file" error={err("compact")} locked={!stopped}>
          <p>Windows asks for admin permission, then diskpart opens the file read-only and packs it. Big disks can take several minutes.</p>
          {compact ? (
            <p className="cf-steps__win" role="status">
              <span className="cf-num">{formatBytes(compact.before ?? 0)}</span> → <span className="cf-num">{formatBytes(compact.after ?? 0)}</span> ·{" "}
              <b>{compact.saved ? `${formatBytes(compact.saved)} back` : "it was already as small as it gets"}</b>
            </p>
          ) : (
            <div className="cf-steps__actions">
              <Button size="sm" variant="filled" magnetic={false} disabled={busy || !stopped || state.docker_desktop_running} onClick={() => onRun("compact")}>
                Compact now
              </Button>
            </div>
          )}
        </Step>
      </ol>

      {job && job.log.length > 0 && (
        <details className="cf-steps__log">
          <summary>
            Output{busy ? " (running…)" : ""} · {plural(job.log.length, "line")}
          </summary>
          <pre tabIndex={0} aria-label="Step output">{job.log.join("\n")}</pre>
        </details>
      )}
      <p className="lk-sr-only" aria-live="polite">
        {busy ? "Working…" : job?.status === "error" ? `Didn't work: ${job.error}` : job?.status === "done" && job.step !== "docker_usage" ? "Step done." : ""}
      </p>
    </>
  );
}

function Step({
  n,
  state,
  title,
  error,
  locked,
  children,
}: {
  n: number;
  state: StepState;
  title: string;
  error?: string | null;
  locked?: boolean;
  children: React.ReactNode;
}) {
  const label = { todo: "", running: "Working…", done: "Done", skipped: "Skipped", error: "Didn't work" }[state];
  return (
    <li className="cf-steps__item" data-state={state} data-locked={locked || undefined}>
      <span className="cf-steps__n" aria-hidden="true">
        {state === "done" ? <IconCheck size={14} /> : n}
      </span>
      <div className="cf-steps__body">
        <h3>
          {title}
          {label && <span className="cf-steps__state">{label}</span>}
        </h3>
        {children}
        {error && (
          <p className="cf-steps__err" role="alert">
            {error}
          </p>
        )}
      </div>
    </li>
  );
}
