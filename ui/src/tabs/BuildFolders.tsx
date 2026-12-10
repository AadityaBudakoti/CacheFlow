import { useMemo, useState } from "react";
import { Button, Checkbox, Dialog, NumberField, Reveal, Stagger } from "@lib/react";
import { AnimatePresence, motion } from "motion/react";
import type { BuildArtifact } from "../types";
import { useTidy } from "../tidy/store";
import { UndoDialog, WorkProgress } from "../tidy/Runs";
import { formatBytes, formatCount, plural, splitPath } from "../format";
import { Badge, Bytes, PathCell, RevealButton } from "../components/ui";
import { IconCheck, IconTrash, IconUndo, IconWarning } from "../components/icons";

const DAY = 86400;

function lastUsed(i: BuildArtifact): number {
  return i.last_used_ts || i.modified_ts;
}

function daysIdle(i: BuildArtifact, now: number): number {
  return Math.max(0, Math.floor((now - lastUsed(i)) / DAY));
}

function ago(days: number): string {
  if (days === 0) return "Today";
  if (days === 1) return "Yesterday";
  return `${formatCount(days)} days ago`;
}

/** Build-folder table with selection, the idle-days guard, and recycling via the Tidy journal. */
export function BuildFolders({ items, onReveal }: { items: BuildArtifact[]; onReveal: (p: string) => void }) {
  const t = useTidy();
  const [idleDays, setIdleDays] = useState(14);
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const [confirm, setConfirm] = useState(false);
  const now = Date.now() / 1000;

  const eligible = useMemo(() => new Set(items.filter((i) => daysIdle(i, now) >= idleDays).map((i) => i.path)), [items, idleDays, now]);
  // Only count picks that are still listed and still old enough.
  const chosen = items.filter((i) => picked.has(i.path) && eligible.has(i.path));
  const chosenBytes = chosen.reduce((n, i) => n + i.size_bytes, 0);
  const busy = t.job.status === "running";
  const working = busy && t.job.kind === "recycle_builds";
  const max = Math.max(1, ...items.map((i) => i.size_bytes));
  const recent = items.length - eligible.size;

  const allOn = eligible.size > 0 && chosen.length === eligible.size;
  const someOn = chosen.length > 0 && !allOn;

  const toggle = (path: string, on: boolean) =>
    setPicked((s) => {
      const n = new Set(s);
      if (on) n.add(path);
      else n.delete(path);
      return n;
    });

  const go = () => {
    setConfirm(false);
    const paths = chosen.map((i) => i.path);
    setPicked(new Set());
    void t.recycleBuilds(paths, idleDays);
  };

  return (
    <>
      <AnimatePresence initial={false}>
        {working && (
          <motion.div key="work" className="cf-pad" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
            <WorkProgress />
          </motion.div>
        )}
      </AnimatePresence>
      <BuildResult />

      <div className="cf-pad cf-build-bar">
        <NumberField label="Only if unused for" value={idleDays} onValueChange={setIdleDays} min={1} max={3650} unit="days" size={4} />
        <p className="cf-build-bar__sum" aria-live="polite">
          {chosen.length ? (
            <>
              <b>{plural(chosen.length, "folder")}</b> · <span className="cf-num">{formatBytes(chosenBytes)}</span>
            </>
          ) : (
            <span className="cf-muted">
              Tick the folders you're done with.{recent ? ` ${plural(recent, "folder")} used in the last ${plural(idleDays, "day")} can't be picked.` : ""}
            </span>
          )}
        </p>
        <Button
          variant="destructive"
          magnetic={false}
          leadingIcon={<IconTrash size={16} />}
          disabled={!chosen.length || busy}
          onClick={() => setConfirm(true)}
        >
          Move to Recycle Bin
        </Button>
      </div>

      <div className="cf-table-wrap">
        <table className="cf-table">
          <caption className="lk-sr-only">Build and dependency folders, largest first</caption>
          <thead>
            <tr>
              <th scope="col" className="cf-check-col">
                <Checkbox
                  aria-label="Select every folder that's old enough"
                  checked={allOn}
                  indeterminate={someOn}
                  disabled={!eligible.size || busy}
                  onCheckedChange={(on) => setPicked(on ? new Set(eligible) : new Set())}
                />
              </th>
              <th scope="col">Project</th>
              <th scope="col">Kind</th>
              <th scope="col" className="cf-num-col">Last used</th>
              <th scope="col" className="cf-num-col">Size</th>
              <th scope="col"><span className="lk-sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <Stagger step={35} max={350}>
              {items.map((i) => {
                const idle = daysIdle(i, now);
                const ok = eligible.has(i.path);
                return (
                  <Reveal as="tr" key={i.path} appear y={6} duration={380} className={ok ? undefined : "cf-row-off"}>
                    <td className="cf-check-col">
                      <Checkbox
                        aria-label={`${i.project_name} ${i.kind}${ok ? "" : `, used ${ago(idle).toLowerCase()}, too recent`}`}
                        checked={ok && picked.has(i.path)}
                        disabled={!ok || busy}
                        onCheckedChange={(on) => toggle(i.path, on)}
                      />
                    </td>
                    <td>
                      <PathCell path={i.path} name={i.project_name} detail={`${formatCount(i.file_count)} files`} />
                    </td>
                    <td>
                      <Badge tone="gray">{i.kind}</Badge>
                    </td>
                    <td className="cf-num-col">
                      <span className="cf-num">{ago(idle)}</span>
                      {!ok && <span className="cf-build-recent">In use lately</span>}
                    </td>
                    <td className="cf-num-col">
                      <Bytes value={i.size_bytes} />
                      <span className="cf-bar" aria-hidden="true">
                        <span style={{ width: `${(i.size_bytes / max) * 100}%` }} />
                      </span>
                    </td>
                    <td className="cf-action-col">
                      <RevealButton path={i.path} onReveal={onReveal} label={`${i.project_name} ${i.kind}`} />
                    </td>
                  </Reveal>
                );
              })}
            </Stagger>
          </tbody>
        </table>
      </div>

      <Dialog
        open={confirm}
        onOpenChange={setConfirm}
        title={`Move ${plural(chosen.length, "build folder")} to the Recycle Bin?`}
        description={`${formatBytes(chosenBytes)}. Your code stays put; only these rebuildable folders go.`}
        width={520}
        footer={
          <>
            <Button variant="plain" magnetic={false} data-autofocus onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button variant="destructive" magnetic={false} leadingIcon={<IconTrash size={16} />} onClick={go}>
              Move to Recycle Bin
            </Button>
          </>
        }
      >
        <ul className="cf-confirm-list" role="list">
          {chosen.map((i) => (
            <li key={i.path}>
              <span>
                {i.project_name} <span className="cf-muted">· {splitPath(i.path).leaf}</span>
              </span>
              <span className="cf-num">{formatBytes(i.size_bytes)}</span>
            </li>
          ))}
        </ul>
        <ul className="cf-confirm-notes" role="list">
          <li>
            <IconUndo size={16} /> You can undo this here or on the Tidy tab, as long as the folders are still in the Recycle Bin.
          </li>
          <li>
            <IconCheck size={16} /> No undo needed to get them back later: your project's install or build command (npm install, cargo build, pip install) makes them again.
          </li>
          <li>
            <IconWarning size={16} /> Each folder is checked again just before it moves. If its project was used in the last {plural(idleDays, "day")}, a program has it open, or it's too big for the Recycle Bin, it's left alone.
          </li>
        </ul>
      </Dialog>
    </>
  );
}

/** What happened in the last build-folder run, with Undo and the reasons anything was skipped. */
function BuildResult() {
  const t = useTidy();
  const r = t.lastBuildRun;
  const [undo, setUndo] = useState(false);
  const skipped = r?.ops.filter((o) => o.state === "skipped" || o.state === "failed") ?? [];
  const moved = r?.summary.build_folders ?? 0;
  const canUndo = !!r && !!t.state?.runs.find((x) => x.id === r.id)?.can_undo && t.job.status !== "running";
  return (
    <AnimatePresence>
      {r && (
        <motion.div
          className="cf-pad"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, height: 0, paddingTop: 0, paddingBottom: 0 }}
          transition={{ type: "spring", stiffness: 320, damping: 30 }}
        >
          <section className="cf-build-result" aria-labelledby="cf-build-result-h" data-tone={moved ? "green" : "orange"}>
            <span className="td-last__icon" aria-hidden="true">
              {moved ? <IconCheck size={20} /> : <IconWarning size={20} />}
            </span>
            <div className="td-last__text">
              <h3 id="cf-build-result-h">
                {moved ? `${plural(moved, "build folder")} in the Recycle Bin` : "Nothing was moved"}
              </h3>
              <p>
                {moved ? `${formatBytes(r.summary.build_folders_bytes ?? 0)} freed` : "Every folder you picked was left alone."}
                {moved && skipped.length ? ` · ${formatCount(skipped.length)} left alone` : ""}
              </p>
              {skipped.length > 0 && (
                <ul className="cf-build-skips" role="list">
                  {skipped.map((o) => (
                    <li key={o.id}>
                      <b>{splitPath(splitPath(o.src).dir).leaf}</b> <span className="cf-muted">{splitPath(o.src).leaf}</span>: {o.error ?? o.state}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="td-last__actions">
              {moved > 0 && (
                <Button variant="tinted" leadingIcon={<IconUndo size={16} />} disabled={!canUndo} onClick={() => setUndo(true)}>
                  Undo
                </Button>
              )}
              <Button variant="plain" magnetic={false} onClick={t.dismissLastBuildRun}>
                Close
              </Button>
            </div>
            <UndoDialog run={r} open={undo} onOpenChange={setUndo} />
          </section>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
