import { Button } from "@lib/react";
import { AnimatePresence, motion } from "motion/react";
import { useTidy } from "./store";
import type { ScanPhase, ScanProgress as SP } from "./types";
import { formatBytes, formatCount } from "../format";
import { Meter } from "../components/ui";
import { IconCheck } from "../components/icons";

const STEPS: { id: ScanPhase[]; label: string }[] = [
  { id: ["listing"], label: "Listing files" },
  { id: ["searching"], label: "Searching other folders" },
  { id: ["matching", "sampling"], label: "Comparing sizes" },
  { id: ["hashing"], label: "Checking contents" },
  { id: ["planning"], label: "Building the plan" },
];

function detail(p: SP, elsewhere: boolean): string {
  switch (p.phase) {
    case "listing":
      return `${formatCount(p.files_seen)} files found`;
    case "searching":
      return `${formatCount(p.files_seen)} files looked at`;
    case "matching":
      return "Grouping files by size";
    case "sampling":
      return `${formatCount(p.files_done)} of ${formatCount(p.files_total)} possible matches`;
    case "hashing":
      return p.bytes_total
        ? `${formatBytes(p.bytes_done)} of ${formatBytes(p.bytes_total)} read${p.cache_hits ? ` · ${formatCount(p.cache_hits)} remembered from last time` : ""}`
        : "Nothing new to read";
    default:
      return elsewhere ? "Choosing which copy to keep" : "Almost done";
  }
}

export function ScanProgress() {
  const t = useTidy();
  const p = t.job.progress as SP | undefined;
  const elsewhere = t.searchElsewhere;
  const steps = elsewhere ? STEPS : STEPS.filter((s) => s.id[0] !== "searching");
  const phase = p?.phase ?? "listing";
  const active = Math.max(0, steps.findIndex((s) => s.id.includes(phase)));
  const value =
    phase === "hashing" && p && p.bytes_total ? p.bytes_done / p.bytes_total : phase === "sampling" && p && p.files_total ? p.files_done / p.files_total : undefined;

  return (
    <section className="cf-card lk-glass td-progress" aria-labelledby="td-prog-h" aria-busy="true">
      <header className="cf-card__head">
        <div className="cf-card__titles">
          <h2 id="td-prog-h" className="cf-card__title">
            Scanning
          </h2>
          <p className="cf-card__subtitle">Nothing is changed while scanning. Files are only read.</p>
        </div>
        <div className="cf-card__actions">
          <Button variant="tinted" tone="gray" magnetic={false} onClick={() => void t.cancel()}>
            Cancel
          </Button>
        </div>
      </header>

      <ol className="td-steps" role="list">
        {steps.map((s, i) => {
          const state = i < active ? "done" : i === active ? "active" : "todo";
          return (
            <li key={s.label} className="td-step" data-state={state} aria-current={state === "active" ? "step" : undefined}>
              <span className="td-step__dot" aria-hidden="true">
                <AnimatePresence initial={false}>
                  {state === "done" && (
                    <motion.span
                      key="check"
                      className="td-step__check"
                      initial={{ scale: 0, rotate: -30 }}
                      animate={{ scale: 1, rotate: 0 }}
                      exit={{ scale: 0 }}
                      transition={{ type: "spring", stiffness: 520, damping: 26 }}
                    >
                      <IconCheck size={13} />
                    </motion.span>
                  )}
                </AnimatePresence>
              </span>
              <span className="td-step__label">{s.label}</span>
              {i < steps.length - 1 && (
                <span className="td-step__bar" aria-hidden="true">
                  <motion.span className="td-step__fill" initial={false} animate={{ scaleX: i < active ? 1 : 0 }} transition={{ type: "spring", stiffness: 160, damping: 24 }} />
                </span>
              )}
            </li>
          );
        })}
      </ol>

      <div className="td-progress__now" aria-live="polite">
        <Meter value={value} label="Scan progress" />
        <p className="td-progress__detail">
          <strong>{p ? detail(p, elsewhere) : "Starting…"}</strong>
          {p?.current && (phase === "listing" || phase === "searching") && (
            <span className="cf-muted td-progress__where">
              <bdi>{p.current}</bdi>
            </span>
          )}
        </p>
      </div>
    </section>
  );
}
