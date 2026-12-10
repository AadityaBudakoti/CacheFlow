import { Fragment, useState } from "react";
import { Button, Dialog } from "@lib/react";
import type { Tone } from "@lib/core";
import { AnimatePresence, motion } from "motion/react";
import { useTidy } from "./store";
import { BUILD_FOLDERS_PLAN, type ApplyProgress as AP, type OpEvent, type TidyOp, type TidyRun } from "./types";
import { CATEGORIES } from "./categories";
import { formatBytes, formatCount, formatDate, plural, splitPath, timeAgo } from "../format";
import { Badge, Empty, Meter, Section, Skeleton } from "../components/ui";
import { IconArrowRight, IconCheck, IconChevron, IconSort, IconTrash, IconUndo, IconWarning } from "../components/icons";

const STATUS: Record<TidyRun["status"], { label: string; tone: Tone }> = {
  running: { label: "Running", tone: "blue" },
  done: { label: "Done", tone: "green" },
  partial: { label: "Done, some skipped", tone: "yellow" },
  cancelled: { label: "Stopped part-way", tone: "yellow" },
  interrupted: { label: "Interrupted", tone: "red" },
  undone: { label: "Undone", tone: "gray" },
  undo_partial: { label: "Partly undone", tone: "orange" },
};

function runLine(r: TidyRun): string {
  const s = r.summary;
  const parts = [];
  if (s.build_folders) parts.push(`${plural(s.build_folders, "build folder")} recycled (${formatBytes(s.build_folders_bytes)})`);
  if (s.recycled) parts.push(`${plural(s.recycled, "copy", "copies")} recycled (${formatBytes(s.recycled_bytes)})`);
  if (s.moved) parts.push(`${plural(s.moved, "file")} sorted`);
  if (!parts.length) parts.push("no changes");
  return parts.join(" · ");
}

// ---- live progress for apply / undo / recover ------------------------------------
export function WorkProgress() {
  const t = useTidy();
  const p = t.job.progress as AP | undefined;
  const kind = t.job.kind;
  const title =
    kind === "undo"
      ? "Putting things back"
      : kind === "recover"
        ? "Recovering the interrupted run"
        : kind === "recycle_builds"
          ? "Moving build folders to the Recycle Bin"
          : "Tidying up";
  const counts = new Map<string, number>();
  for (const e of p?.events ?? []) {
    if (e.kind === "move" && e.state === "done" && e.dst) {
      const cat = splitPath(splitPath(e.dst).dir).leaf;
      counts.set(cat, (counts.get(cat) ?? 0) + 1);
    }
  }
  return (
    <section className="cf-card lk-glass td-work" aria-labelledby="td-work-h" aria-busy="true">
      <header className="cf-card__head">
        <div className="cf-card__titles">
          <h2 id="td-work-h" className="cf-card__title">
            {title}
          </h2>
          <p className="cf-card__subtitle">Each step is recorded as it happens, so it can be undone even if the PC shuts down.</p>
        </div>
        {kind === "apply" && (
          <div className="cf-card__actions">
            <Button variant="tinted" tone="gray" magnetic={false} onClick={() => void t.cancel()}>
              Stop
            </Button>
          </div>
        )}
      </header>

      <div className="td-work__top">
        <div className="td-work__count">
          <motion.span key={p?.done ?? 0} className="cf-num" initial={{ y: 6, opacity: 0.4 }} animate={{ y: 0, opacity: 1 }}>
            {formatCount(p?.done ?? 0)}
          </motion.span>
          <span className="cf-muted"> of {formatCount(p?.total ?? 0)}</span>
        </div>
        {kind === "apply" && (
          <div className="td-work__chips">
            <span className="td-chip" data-tone="green">
              <IconTrash size={14} />
              <motion.span key={p?.recycled} initial={{ scale: 1.35 }} animate={{ scale: 1 }} transition={{ type: "spring", stiffness: 600, damping: 18 }} className="cf-num">
                {formatCount(p?.recycled ?? 0)}
              </motion.span>
            </span>
            {CATEGORIES.map((c) => {
              const n = counts.get(c.id);
              return n ? (
                <span key={c.id} className="td-chip" data-tone={c.tone}>
                  {c.icon(14)}
                  <motion.span key={n} initial={{ scale: 1.35 }} animate={{ scale: 1 }} transition={{ type: "spring", stiffness: 600, damping: 18 }} className="cf-num">
                    {formatCount(n)}
                  </motion.span>
                </span>
              ) : null;
            })}
          </div>
        )}
      </div>
      <Meter value={p && p.total ? p.done / p.total : undefined} label={title} tone={kind === "undo" ? "orange" : "green"} />

      <ul className="td-feed" role="list" aria-live="off">
        {[...(p?.events ?? [])].reverse().slice(0, 6).map((e, i) => (
          <motion.li
            key={e.seq}
            initial={{ opacity: 0, x: kind === "undo" ? 16 : -16 }}
            animate={{ opacity: 1 - i * 0.14, x: 0 }}
            transition={{ x: { type: "spring", stiffness: 420, damping: 34 }, opacity: { duration: 0.2 } }}
            className="td-feed__item"
            data-state={e.state}
          >
            <FeedLine e={e} undo={kind === "undo" || kind === "recover"} />
          </motion.li>
        ))}
      </ul>
    </section>
  );
}

function FeedLine({ e, undo }: { e: OpEvent; undo: boolean }) {
  const name = splitPath(e.path).leaf;
  if (!["done", "existed", "restored", "recreated", "removed", "kept"].includes(e.state)) {
    return (
      <>
        <IconWarning size={14} /> <span>{name}</span> <span className="cf-muted">{e.note ?? e.state}</span>
      </>
    );
  }
  if (undo) {
    return (
      <>
        <IconUndo size={14} /> <span>{name}</span> <span className="cf-muted">{e.state === "recreated" ? "re-created from the kept copy" : "put back"}</span>
      </>
    );
  }
  if (e.kind === "recycle" || e.kind === "recycle_dir") {
    return (
      <>
        <IconTrash size={14} /> <span>{name}</span> <span className="cf-muted">to the Recycle Bin</span>
      </>
    );
  }
  if (e.kind === "mkdir") {
    return (
      <>
        <IconSort size={14} /> <span>{name}</span> <span className="cf-muted">folder ready</span>
      </>
    );
  }
  return (
    <>
      <IconArrowRight size={14} /> <span>{name}</span> <span className="cf-muted">into {splitPath(splitPath(e.dst ?? "").dir).leaf}</span>
    </>
  );
}

// ---- result of the last apply ------------------------------------------------------
export function LastRunCard() {
  const t = useTidy();
  const r = t.lastRun;
  const [confirm, setConfirm] = useState(false);
  return (
    <AnimatePresence>
      {r && (
        <motion.section
          className="cf-card lk-glass td-last"
          aria-labelledby="td-last-h"
          initial={{ opacity: 0, y: 16, scale: 0.98 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -8 }}
          transition={{ type: "spring", stiffness: 320, damping: 28 }}
        >
          <motion.span className="td-last__icon" initial={{ scale: 0, rotate: -40 }} animate={{ scale: 1, rotate: 0 }} transition={{ delay: 0.12, type: "spring", stiffness: 500, damping: 20 }}>
            <IconCheck size={22} />
          </motion.span>
          <div className="td-last__text">
            <h2 id="td-last-h">{r.status === "done" ? "All tidy" : STATUS[r.status].label}</h2>
            <p>
              {runLine(r)}
              {r.summary.skipped ? ` · ${formatCount(r.summary.skipped)} left alone (changed or in use)` : ""}
              {r.summary.failed ? ` · ${formatCount(r.summary.failed)} failed` : ""}
            </p>
          </div>
          <div className="td-last__actions">
            <Button variant="tinted" leadingIcon={<IconUndo size={16} />} onClick={() => setConfirm(true)} disabled={!t.state?.runs.find((x) => x.id === r.id)?.can_undo}>
              Undo
            </Button>
            <Button variant="plain" magnetic={false} onClick={t.dismissLastRun}>
              Close
            </Button>
          </div>
          <UndoDialog run={r} open={confirm} onOpenChange={setConfirm} />
        </motion.section>
      )}
    </AnimatePresence>
  );
}

export function UndoDialog({ run, open, onOpenChange }: { run: TidyRun; open: boolean; onOpenChange: (o: boolean) => void }) {
  const t = useTidy();
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="Undo this run?"
      description={`Puts everything from ${formatDate(run.started_at)} back where it was.`}
      width={460}
      footer={
        <>
          <Button variant="plain" magnetic={false} data-autofocus onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="filled"
            magnetic={false}
            leadingIcon={<IconUndo size={16} />}
            onClick={() => {
              onOpenChange(false);
              void t.undo(run.id);
            }}
          >
            Undo
          </Button>
        </>
      }
    >
      {run.plan_id === BUILD_FOLDERS_PLAN ? (
        <ul className="cf-confirm-notes" role="list">
          <li>
            <IconTrash size={16} /> Build folders come back from the Recycle Bin. Any you've emptied from it since are gone for good, but your project's own install or build command makes them again.
          </li>
          <li>
            <IconSort size={16} /> If a new folder with the same name has appeared, the returning one gets “(restored)” added. Nothing is overwritten.
          </li>
        </ul>
      ) : (
      <ul className="cf-confirm-notes" role="list">
        <li>
          <IconTrash size={16} /> Recycled copies come back from the Recycle Bin. If it was emptied, they're re-created from the copy you kept, as long as that copy hasn't changed.
        </li>
        <li>
          <IconSort size={16} /> Sorted files move back. If something new now has the same name, the returning file gets “(restored)” added. Nothing is overwritten.
        </li>
      </ul>
      )}
    </Dialog>
  );
}

// ---- interrupted runs ---------------------------------------------------------------
export function InterruptedBanner() {
  const t = useTidy();
  const runs = t.state?.interrupted ?? [];
  const busy = t.job.status === "running";
  if (!runs.length) return null;
  return (
    <>
      {runs.map((r) => (
        <motion.section key={r.id} className="cf-card lk-glass td-interrupted" role="alert" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }}>
          <IconWarning size={20} />
          <div>
            <strong>A tidy-up of {splitPath(r.target).leaf || r.target} was interrupted {timeAgo(r.started_at)}.</strong>
            <p className="cf-muted">Everything that happened was recorded. Finish the rest, or put back what was done.</p>
          </div>
          <div className="td-interrupted__actions">
            <Button variant="tinted" magnetic={false} disabled={busy} onClick={() => void t.recover(r.id, "rollback")}>
              Put back
            </Button>
            <Button variant="filled" magnetic={false} disabled={busy} onClick={() => void t.recover(r.id, "finish")}>
              Finish
            </Button>
          </div>
        </motion.section>
      ))}
    </>
  );
}

// ---- history ----------------------------------------------------------------------------
const OP_STATE: Record<string, { label: string; tone: Tone }> = {
  done: { label: "Done", tone: "green" },
  existed: { label: "Already there", tone: "gray" },
  skipped: { label: "Left alone", tone: "yellow" },
  failed: { label: "Failed", tone: "red" },
  cancelled: { label: "Not run", tone: "gray" },
  pending: { label: "Pending", tone: "blue" },
  restored: { label: "Put back", tone: "green" },
  recreated: { label: "Re-created", tone: "teal" },
  removed: { label: "Removed", tone: "gray" },
  kept: { label: "Folder kept", tone: "gray" },
  missing: { label: "Not found", tone: "orange" },
  lost: { label: "Couldn't restore", tone: "red" },
};

function OpRow({ op }: { op: TidyOp }) {
  const st = OP_STATE[op.undo_state ?? op.state] ?? { label: op.undo_state ?? op.state, tone: "gray" as Tone };
  const note = op.undo_note ?? op.error;
  const verb = op.kind === "recycle" ? "Recycled" : op.kind === "recycle_dir" ? "Build folder" : op.kind === "move" ? "Moved" : "Folder";
  return (
    <li className="td-op">
      <span className="td-op__kind cf-muted">{verb}</span>
      <span className="td-op__path">
        <bdi title={op.src}>{splitPath(op.src).leaf}</bdi>
        {op.kind === "move" && op.dst && (
          <span className="cf-muted">
            {" "}
            <IconArrowRight size={12} /> {splitPath(splitPath(op.dst).dir).leaf}
          </span>
        )}
        {note && <span className="td-op__note cf-muted">{note}</span>}
      </span>
      <Badge tone={st.tone}>{st.label}</Badge>
    </li>
  );
}

export function RunsSection() {
  const t = useTidy();
  const [open, setOpen] = useState<number | null>(null);
  const [undoRun, setUndoRun] = useState<TidyRun | null>(null);
  const runs = (t.state?.runs ?? []).filter((r) => r.status !== "interrupted" && r.status !== "running");
  const busy = t.job.status === "running";

  if (t.loading && !t.state) return <Section title="Recent runs"><Skeleton lines={3} /></Section>;

  return (
    <Section
      title={
        <>
          <IconUndo size={18} className="cf-inline-icon" /> Recent runs
        </>
      }
      subtitle={`The last ${t.state?.max_undo_runs ?? 10} runs can each be undone once.`}
      flush
    >
      {runs.length === 0 ? (
        <Empty title="Nothing tidied yet">After you apply a plan, it shows up here with an Undo button.</Empty>
      ) : (
        <ul className="td-runs" role="list">
          {runs.map((r) => {
            const expanded = open === r.id;
            const detail = t.runDetail[r.id];
            return (
              <Fragment key={r.id}>
                <li className="td-run" data-expanded={expanded || undefined}>
                  <button
                    type="button"
                    className="cf-row-toggle lk-focusable td-run__toggle"
                    aria-expanded={expanded}
                    onClick={() => {
                      setOpen(expanded ? null : r.id);
                      if (!expanded) void t.loadRun(r.id);
                    }}
                  >
                    <IconChevron size={14} className="cf-row-toggle__chev" />
                    <span className="td-run__main">
                      <span>
                        <strong>{splitPath(r.target).leaf || r.target}</strong> <span className="cf-muted">· {formatDate(r.started_at)}</span>
                      </span>
                      <span className="cf-muted">{runLine(r)}</span>
                    </span>
                  </button>
                  <Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>
                  {r.can_undo ? (
                    <Button size="sm" variant="tinted" magnetic={false} leadingIcon={<IconUndo size={15} />} disabled={busy} onClick={() => setUndoRun(r)}>
                      Undo
                    </Button>
                  ) : (
                    <span className="td-run__spacer" />
                  )}
                </li>
                <AnimatePresence initial={false}>
                  {expanded && (
                    <motion.li className="td-run__detail" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
                      {detail ? (
                        <ul role="list" className="td-ops">
                          {detail.ops.filter((o) => o.kind !== "mkdir" || o.state === "failed").map((o) => (
                            <OpRow key={o.id} op={o} />
                          ))}
                        </ul>
                      ) : (
                        <Skeleton lines={3} />
                      )}
                    </motion.li>
                  )}
                </AnimatePresence>
              </Fragment>
            );
          })}
        </ul>
      )}
      {undoRun && <UndoDialog run={undoRun} open onOpenChange={(o) => !o && setUndoRun(null)} />}
    </Section>
  );
}
