import { useMemo, useState } from "react";
import { Button, Checkbox, Dialog, StatCard, Tooltip } from "@lib/react";
import { AnimatePresence, motion } from "motion/react";
import { useTidy } from "./store";
import type { TidyGroup, TidyMove, TidyPlan } from "./types";
import { CATEGORIES, categoryMeta } from "./categories";
import { formatBytes, formatCount, formatDate, plural, splitPath } from "../format";
import { Badge, BytesStat, Empty, PathCell, RevealButton, Section } from "../components/ui";
import { IconArrowRight, IconCheck, IconChevron, IconCopies, IconSort, IconTrash, IconWarning } from "../components/icons";
import { useStore } from "../store";

const PAGE = 30;
const EASE = [0.22, 1, 0.36, 1] as const;

function folderName(target: string) {
  return splitPath(target).leaf || target;
}

export function PlanReview({ plan }: { plan: TidyPlan }) {
  const t = useTidy();
  const v = t.view;
  const where = folderName(plan.target);
  const nothing = plan.groups.length === 0 && plan.moves.length === 0;
  const mode = plan.mode ?? "both";
  const dups = mode !== "sort";
  const sorts = mode !== "duplicates";
  const what = dups && sorts ? `No exact duplicates${plan.searched_elsewhere ? " here or elsewhere" : ""} and no loose files to sort.` : dups ? `No exact duplicates${plan.searched_elsewhere ? " here or elsewhere" : ""}.` : "No loose files to sort.";

  return (
    <div className="cf-stack">
      <div className={`cf-stats ${dups && sorts ? "cf-stats--3" : "cf-stats--2"}`}>
        {dups && <BytesStat label="Space you'll get back" bytes={v.recycleBytes} />}
        {dups && <StatCard glass label="Duplicate copies to recycle" value={v.recycleCount} format={{ maximumFractionDigits: 0 }} />}
        {sorts && <StatCard glass label="Loose files to sort" value={v.movesActive.length} format={{ maximumFractionDigits: 0 }} />}
        {!dups && <StatCard glass label="Folders they go into" value={new Set(v.movesActive.map((m) => m.category)).size} format={{ maximumFractionDigits: 0 }} />}
      </div>

      {nothing ? (
        <Section>
          <Empty title={dups && sorts ? `${where} is already tidy` : dups ? "No duplicates here" : "Nothing loose to sort"} icon={<IconCheck size={28} />}>
            {what}
            {plan.stats.target_files > 0 && ` Looked at ${plural(plan.stats.target_files, "file")} in ${(plan.stats.duration_sec).toFixed(1)} s.`}
          </Empty>
        </Section>
      ) : (
        <>
          {dups && <DuplicateSection plan={plan} />}
          {sorts && <SortSection plan={plan} />}
        </>
      )}
      <SkippedSection plan={plan} />
      {!nothing && <ApplyBar plan={plan} />}
    </div>
  );
}

// ---- duplicates --------------------------------------------------------------
function DuplicateSection({ plan }: { plan: TidyPlan }) {
  const [shown, setShown] = useState(PAGE);
  const [open, setOpen] = useState<string | null>(plan.groups[0]?.id ?? null);
  const where = folderName(plan.target);
  if (plan.groups.length === 0) {
    return (
      <Section title="Duplicates">
        <Empty title="No exact duplicates found" icon={<IconCopies size={26} />}>
          {plan.searched_elsewhere ? `Nothing in ${where} has a byte-for-byte copy anywhere else.` : `No two files in ${where} are identical.`}
        </Empty>
      </Section>
    );
  }
  return (
    <Section
      title={
        <>
          <IconCopies size={18} className="cf-inline-icon" /> Duplicates
        </>
      }
      subtitle={`${plural(plan.groups.length, "set")} of identical files, biggest savings first. Pick which copy to keep; the others go to the Recycle Bin.`}
      flush
    >
      <ul className="td-groups" role="list">
        {plan.groups.slice(0, shown).map((g, i) => (
          <motion.li
            key={g.id}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.32, ease: EASE, delay: Math.min(i % PAGE, 10) * 0.03 }}
          >
            <GroupRow group={g} where={where} open={open === g.id} onToggle={() => setOpen(open === g.id ? null : g.id)} />
          </motion.li>
        ))}
      </ul>
      {shown < plan.groups.length && (
        <div className="td-more">
          <Button variant="plain" magnetic={false} onClick={() => setShown((n) => n + PAGE)}>
            Show {Math.min(PAGE, plan.groups.length - shown)} more of {formatCount(plan.groups.length - shown)}
          </Button>
        </div>
      )}
    </Section>
  );
}

function GroupRow({ group: g, where, open, onToggle }: { group: TidyGroup; where: string; open: boolean; onToggle: () => void }) {
  const t = useTidy();
  const s = useStore();
  const keeper = g.files.find((f) => t.view.actionOf(g, f.path) === "keep") ?? g.files[0]!;
  const recycling = g.files.filter((f) => t.view.actionOf(g, f.path) === "recycle");
  const elsewhere = g.files.some((f) => !f.in_target);
  const userPickedKeeper = g.files.find((f) => f.action === "keep")?.path !== keeper.path;
  const id = `td-g-${g.id}`;

  return (
    <div className="td-group" data-open={open || undefined}>
      <button type="button" className="td-group__head lk-focusable" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        <IconChevron size={14} className="td-chev" />
        <span className="td-group__name">
          <span className="td-group__leaf">{splitPath(keeper.path).leaf}</span>
          <span className="cf-muted">
            {plural(g.files.length, "copy", "copies")} · {formatBytes(g.size)} each
          </span>
        </span>
        <span className="td-group__badges">
          {elsewhere && <Badge tone="blue">Also elsewhere</Badge>}
          {recycling.length > 0 ? (
            <Badge tone="green">
              <motion.span key={recycling.length} initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }}>
                frees {formatBytes(g.size * recycling.length)}
              </motion.span>
            </Badge>
          ) : (
            <Badge tone="gray">nothing recycled</Badge>
          )}
        </span>
      </button>

      <AnimatePresence initial={false}>
        {open && (
          <motion.div
            id={id}
            className="td-group__body"
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: "auto", opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ height: { type: "spring", stiffness: 380, damping: 36 }, opacity: { duration: 0.18 } }}
          >
            <div role="radiogroup" aria-label={`Which copy of ${splitPath(keeper.path).leaf} to keep`} className="td-files">
              {g.files.map((f) => {
                const action = t.view.actionOf(g, f.path);
                const isKeep = action === "keep";
                return (
                  <div key={f.path} className="td-file" data-action={action}>
                    <label className="td-keep">
                      <input
                        type="radio"
                        className="td-keep__input"
                        name={`keep-${g.id}`}
                        checked={isKeep}
                        onChange={() => t.setKeeper(g.id, f.path)}
                        aria-label={`Keep ${f.path}`}
                      />
                      <span className="td-keep__ring" aria-hidden="true">
                        {isKeep && <motion.span layoutId={`keep-dot-${g.id}`} className="td-keep__dot" transition={{ type: "spring", stiffness: 520, damping: 34 }} />}
                      </span>
                    </label>
                    <PathCell
                      path={f.path}
                      detail={
                        <>
                          <Badge tone={f.in_target ? "gray" : "blue"}>{f.in_target ? `In ${where}` : "Elsewhere"}</Badge>
                          <span className="cf-muted">Modified {formatDate(f.mtime)}</span>
                        </>
                      }
                    />
                    <div className="td-file__action">
                      {isKeep ? (
                        <Tooltip label={userPickedKeeper ? "You chose this copy." : g.keeper_reason}>
                          <span className="td-kept" tabIndex={0}>
                            <IconCheck size={14} /> Keeping
                          </span>
                        </Tooltip>
                      ) : (
                        <Checkbox checked={action === "recycle"} onCheckedChange={(on) => t.setRecycle(g.id, f.path, on)} tone={f.in_target ? "blue" : "orange"}>
                          {f.in_target ? "Recycle" : "Recycle too"}
                        </Checkbox>
                      )}
                      <RevealButton path={f.path} label={splitPath(f.path).leaf} onReveal={s.reveal} />
                    </div>
                  </div>
                );
              })}
            </div>
            {!userPickedKeeper && <p className="td-why">Keeping the marked copy because: {g.keeper_reason}</p>}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

// ---- sorting -------------------------------------------------------------------
function SortSection({ plan }: { plan: TidyPlan }) {
  const t = useTidy();
  const [open, setOpen] = useState<string | null>(null);
  const where = folderName(plan.target);
  const byCat = useMemo(() => {
    const m = new Map<string, TidyMove[]>();
    for (const mv of plan.moves) {
      if (t.view.recycledSrcs.has(mv.src)) continue;
      const arr = m.get(mv.category) ?? [];
      arr.push(mv);
      m.set(mv.category, arr);
    }
    return m;
  }, [plan.moves, t.view.recycledSrcs]);

  if (byCat.size === 0) {
    return (
      <Section title="Sort loose files">
        <Empty title="No loose files to sort" icon={<IconSort size={26} />}>
          Files already in subfolders of {where} are never moved.
        </Empty>
      </Section>
    );
  }
  const openMoves = open ? byCat.get(open) ?? [] : [];

  return (
    <Section
      title={
        <>
          <IconSort size={18} className="cf-inline-icon" /> Sort loose files
        </>
      }
      subtitle={`Files sitting directly in ${where} go into these folders inside it. Your existing subfolders stay as they are.`}
    >
      <div className="td-cats">
        {CATEGORIES.filter((c) => byCat.has(c.id)).map((c, i) => {
          const items = byCat.get(c.id)!;
          const on = items.filter((m) => !t.skipMoves.has(m.id)).length;
          const bytes = items.reduce((a, m) => a + (t.skipMoves.has(m.id) ? 0 : m.size), 0);
          return (
            <motion.button
              key={c.id}
              type="button"
              className="td-cat lk-focusable"
              data-tone={c.tone}
              data-open={open === c.id || undefined}
              aria-expanded={open === c.id}
              onClick={() => setOpen(open === c.id ? null : c.id)}
              initial={{ opacity: 0, scale: 0.96 }}
              animate={{ opacity: 1, scale: 1 }}
              transition={{ delay: i * 0.04, type: "spring", stiffness: 420, damping: 30 }}
              whileHover={{ y: -2 }}
            >
              <span className="td-cat__icon">{c.icon(20)}</span>
              <span className="td-cat__label">{c.id}</span>
              <span className="td-cat__count cf-num">
                {on === items.length ? formatCount(on) : `${formatCount(on)} of ${formatCount(items.length)}`}
              </span>
              <span className="td-cat__size cf-muted">{formatBytes(bytes)}</span>
            </motion.button>
          );
        })}
      </div>

      <AnimatePresence initial={false} mode="wait">
        {open && (
          <motion.div
            key={open}
            className="td-moves"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ height: { type: "spring", stiffness: 380, damping: 38 }, opacity: { duration: 0.15 } }}
          >
            <div className="td-moves__head">
              <Checkbox
                checked={openMoves.every((m) => !t.skipMoves.has(m.id))}
                indeterminate={openMoves.some((m) => t.skipMoves.has(m.id)) && openMoves.some((m) => !t.skipMoves.has(m.id))}
                onCheckedChange={(on) => t.setCategory(open, on)}
              >
                Move all {formatCount(openMoves.length)} into <strong>{open}</strong>
              </Checkbox>
            </div>
            <ul className="td-moves__list" role="list">
              {openMoves.map((m) => (
                <li key={m.id} className="td-move" data-off={t.skipMoves.has(m.id) || undefined}>
                  <Checkbox checked={!t.skipMoves.has(m.id)} onCheckedChange={(on) => t.setMove(m.id, on)} aria-label={`Move ${m.name}`}>
                    <span className="td-move__name">{m.name}</span>
                  </Checkbox>
                  <span className="td-move__to cf-muted">
                    <IconArrowRight size={14} /> {categoryMeta(m.category).id}
                    {m.renamed && (
                      <Tooltip label={`A file called “${m.name}” is already there, so this one becomes “${m.dest_name}”.`}>
                        <span tabIndex={0}>
                          <Badge tone="yellow">as {m.dest_name}</Badge>
                        </span>
                      </Tooltip>
                    )}
                  </span>
                  <span className="cf-num cf-muted">{formatBytes(m.size)}</span>
                </li>
              ))}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </Section>
  );
}

// ---- skipped -----------------------------------------------------------------------
function SkippedSection({ plan }: { plan: TidyPlan }) {
  const [open, setOpen] = useState(false);
  const counts = useMemo(() => {
    const m = new Map<string, number>();
    for (const s of plan.skipped) m.set(s.reason, (m.get(s.reason) ?? 0) + 1);
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [plan.skipped]);
  if (!plan.skipped_total) return null;
  return (
    <div className="td-skipped">
      <button type="button" className="cf-row-toggle lk-focusable" aria-expanded={open} onClick={() => setOpen(!open)}>
        <IconChevron size={14} className="cf-row-toggle__chev" />
        {plural(plan.skipped_total, "file")} left alone on purpose
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.ul role="list" className="td-skipped__list" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
            {counts.map(([reason, n]) => (
              <li key={reason}>
                <span className="cf-num">{formatCount(n)}</span> {reason}
              </li>
            ))}
            {plan.skipped_total > plan.skipped.length && <li className="cf-muted">Showing reasons for the first {formatCount(plan.skipped.length)}.</li>}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}

// ---- apply ---------------------------------------------------------------------------
function ApplyBar({ plan }: { plan: TidyPlan }) {
  const t = useTidy();
  const v = t.view;
  const [confirm, setConfirm] = useState(false);
  const nothing = v.recycleCount === 0 && v.movesActive.length === 0;
  const binLabel = t.state?.bin_label ?? "Recycle Bin";

  return (
    <>
      <motion.div className="cf-card lk-glass td-applybar" initial={{ y: 24, opacity: 0 }} animate={{ y: 0, opacity: 1 }} transition={{ type: "spring", stiffness: 300, damping: 30 }}>
        <div className="td-applybar__sum" aria-live="polite">
          {plan.mode !== "sort" && (
            <span>
              <IconTrash size={16} /> <strong className="cf-num">{formatCount(v.recycleCount)}</strong> to the {binLabel}
              <span className="cf-muted"> · {formatBytes(v.recycleBytes)}</span>
            </span>
          )}
          {plan.mode !== "duplicates" && (
            <span>
              <IconSort size={16} /> <strong className="cf-num">{formatCount(v.movesActive.length)}</strong> to sort
            </span>
          )}
          {v.outsideTicked > 0 && (
            <Badge tone="orange" icon={<IconWarning size={13} />}>
              {plural(v.outsideTicked, "copy", "copies")} outside {folderName(plan.target)}
            </Badge>
          )}
        </div>
        <div className="td-applybar__actions">
          {v.changed && (
            <Button variant="plain" magnetic={false} onClick={t.resetChoices}>
              Reset choices
            </Button>
          )}
          <Button variant="tinted" tone="gray" magnetic={false} onClick={() => void t.discard()}>
            Discard
          </Button>
          <Button variant="filled" disabled={nothing} onClick={() => setConfirm(true)}>
            Apply…
          </Button>
        </div>
      </motion.div>

      <Dialog
        open={confirm}
        onOpenChange={setConfirm}
        title="Apply this tidy-up?"
        description="You can undo it later from Recent runs on this tab."
        width={500}
        footer={
          <>
            <Button variant="plain" magnetic={false} data-autofocus onClick={() => setConfirm(false)}>
              Cancel
            </Button>
            <Button
              variant="filled"
              magnetic={false}
              onClick={() => {
                setConfirm(false);
                void t.apply();
              }}
            >
              Apply
            </Button>
          </>
        }
      >
        <ul className="cf-confirm-list" role="list">
          <li>
            <span>Duplicate copies to the {binLabel}</span>
            <span className="cf-num">
              {formatCount(v.recycleCount)} · {formatBytes(v.recycleBytes)}
            </span>
          </li>
          <li>
            <span>Loose files sorted into folders</span>
            <span className="cf-num">{formatCount(v.movesActive.length)}</span>
          </li>
        </ul>
        <ul className="cf-confirm-notes" role="list">
          <li>
            <IconCheck size={16} /> Each file is checked again first. Anything that changed since the scan is left alone.
          </li>
          {v.outsideTicked > 0 && (
            <li>
              <IconWarning size={16} /> You ticked {plural(v.outsideTicked, "copy", "copies")} outside {folderName(plan.target)}. They'll go to the {binLabel} too.
            </li>
          )}
          <li>
            <IconSort size={16} /> Name clashes get a number, like “notes (1).txt”. Nothing is overwritten.
          </li>
        </ul>
      </Dialog>
    </>
  );
}
