import { useMemo, useState } from "react";
import { AnimatedNumber, Button, Checkbox, Dialog, NumberField, SegmentedControl, Tooltip, useToast } from "@lib/react";
import { useStore } from "../store";
import type { CleanReport, TargetScan } from "../types";
import { formatBytes, formatCount, formatHours, plural, TIER_TITLES } from "../format";
import { Badge, Bytes, ErrorNote, Meter, Section, Skeleton } from "../components/ui";
import { isAllClean, useViewTargets, type ViewTarget } from "../live";
import { IconBroom, IconCheck, IconClock, IconLock, IconShield, IconWarning } from "../components/icons";

const PRESETS = [
  { value: "24", label: "24 h" },
  { value: "48", label: "48 h" },
  { value: "168", label: "7 days" },
  { value: "720", label: "30 days" },
  { value: "0", label: "No limit" },
  { value: "custom", label: "Custom" },
] as const;
type Preset = (typeof PRESETS)[number]["value"];

/** Bytes a selected target would free (admin-only ones are freed by the elevated worker). */
const cleanableBytes = (t: TargetScan) => (t.status === "missing" ? 0 : t.reclaimable_bytes);

export function CleanTab() {
  const s = useStore();
  const { toast } = useToast();
  const scan = s.scan.data;
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [customMode, setCustomMode] = useState(false);

  const preset: Preset = customMode
    ? "custom"
    : (PRESETS.find((p) => p.value === String(s.cutoffHours))?.value ?? "custom");

  const view = useViewTargets();
  const byTier = useMemo(() => {
    const m = new Map<number, ViewTarget[]>();
    for (const t of view.targets) m.set(t.tier, [...(m.get(t.tier) ?? []), t]);
    return [...m.entries()].sort((a, b) => a[0] - b[0]);
  }, [view.targets]);

  const selectedTargets = useMemo(
    () => (scan?.targets ?? []).filter((t) => s.selected.has(t.id) && t.status !== "missing"),
    [scan, s.selected],
  );
  const selectedBytes = selectedTargets.reduce((n, t) => n + cleanableBytes(t), 0);
  const needsUac = !scan?.is_admin && selectedTargets.some((t) => t.requires_admin);

  const openConfirm = () => {
    if (!selectedTargets.length) {
      toast({ kind: "info", title: "Nothing selected", description: "Tick at least one cache to clean." });
      return;
    }
    setConfirmOpen(true);
  };

  return (
    <div className="cf-stack">
      <Section className="cf-cleanbar">
        <div className="cf-cleanbar__row">
          <div className="cf-cleanbar__age">
            <span className="cf-label" id="age-label">
              <IconClock size={16} /> Keep temp files newer than
            </span>
            <div className="cf-cleanbar__age-controls">
              <SegmentedControl<Preset>
                aria-label="Keep temp files newer than"
                size="sm"
                value={preset}
                options={PRESETS.map((p) => ({ value: p.value, label: p.label }))}
                onValueChange={(v) => {
                  if (v === "custom") {
                    setCustomMode(true);
                    return;
                  }
                  setCustomMode(false);
                  s.setCutoffHours(Number(v));
                }}
              />
              {preset === "custom" && (
                <NumberField
                  aria-label="Custom age limit in hours"
                  value={s.cutoffHours}
                  onValueChange={(v) => s.setCutoffHours(v)}
                  min={0}
                  max={8760}
                  step={1}
                  unit="h"
                  size={5}
                />
              )}
            </div>
            <p className="cf-hint">
              Applies to targets marked <em>Age guard</em>. Currently: {formatHours(s.cutoffHours)}.
            </p>
          </div>

          <div className="cf-cleanbar__go">
            {s.cleanLive ? (
              <CleaningSummary />
            ) : (
              <div className="cf-cleanbar__sum">
                <span className="cf-cleanbar__sum-value">
                  <AnimatedNumber value={selectedBytes} format={formatBytes} />
                </span>
                <span className="cf-cleanbar__sum-label">
                  {plural(selectedTargets.length, "target")} selected
                  {needsUac && " · Windows will ask for admin"}
                </span>
              </div>
            )}
            <Button
              size="lg"
              leadingIcon={<IconBroom />}
              loading={s.cleaning}
              loadingLabel="Cleaning"
              onClick={openConfirm}
            >
              Clean selected
            </Button>
          </div>
        </div>
        {view.scanning && !s.cleanLive && <ScanStrip />}
      </Section>

      {s.lastClean && <CleanResult report={s.lastClean} onClose={s.dismissLastClean} />}

      {scan && !view.scanning && !s.cleanLive && !s.lastClean && isAllClean(scan.targets) && (
        <div className="cf-allclean-note" role="status">
          <IconCheck size={18} /> All clean. Nothing here is worth clearing right now.
        </div>
      )}

      {s.scan.error && <ErrorNote message={s.scan.error} onRetry={s.refreshScan} />}

      {!scan && view.targets.length === 0 && s.scan.loading && (
        <Section title="Scanning caches…">
          <Skeleton lines={5} />
        </Section>
      )}

      {byTier.map(([tier, targets]) => (
        <TierSection key={tier} tier={tier} targets={targets} isAdmin={!!scan?.is_admin} />
      ))}

      <ConfirmClean
        open={confirmOpen}
        onOpenChange={setConfirmOpen}
        targets={selectedTargets}
        bytes={selectedBytes}
        needsUac={needsUac}
        cutoffHours={s.cutoffHours}
        onConfirm={async () => {
          setConfirmOpen(false);
          await s.clean(selectedTargets.map((t) => t.id));
        }}
      />
    </div>
  );
}

/** Progress line under the clean bar while a scan runs. */
function ScanStrip() {
  const v = useViewTargets();
  const frac = v.scanTotal ? v.scanDone / v.scanTotal : undefined;
  return (
    <div className="cf-scanstrip" role="status" aria-live="polite">
      <div className="cf-scanstrip__text">
        <span className="cf-pulse-dot" aria-hidden="true" />
        <span>
          {v.currentName ? <>Checking <strong>{v.currentName}</strong></> : "Starting the scan"}
          {v.scanTotal > 0 && <span className="cf-muted"> · {v.scanDone} of {v.scanTotal}</span>}
        </span>
      </div>
      <Meter value={frac} label="Scan progress" />
    </div>
  );
}

/** Replaces the "selected" total while a cleanup runs: freed so far, live. */
function CleaningSummary() {
  const s = useStore();
  const v = useViewTargets();
  const cl = s.cleanLive!;
  const rows = v.targets.filter((t) => cl.ids.includes(t.id));
  const planned = rows.reduce((n, t) => n + t.reclaimable_bytes, 0);
  const freed = rows.reduce((n, t) => n + t.freedBytes, 0);
  const done = cl.done.length;
  const frac = planned > 0 ? Math.min(1, freed / planned) : cl.total ? done / cl.total : undefined;
  return (
    <div className="cf-cleanbar__sum cf-cleanbar__sum--live" role="status" aria-live="polite">
      <span className="cf-cleanbar__sum-value">
        <AnimatedNumber value={freed} format={formatBytes} stiffness={220} />
      </span>
      <span className="cf-cleanbar__sum-label">
        {cl.phase === "elevating"
          ? "Waiting for the admin prompt…"
          : cl.phase === "saving"
            ? "Saving the log…"
            : `freed · ${done} of ${cl.total} done`}
      </span>
      <Meter value={cl.phase === "elevating" ? undefined : frac} label="Cleanup progress" tone="green" />
    </div>
  );
}

function TierSection({ tier, targets, isAdmin }: { tier: number; targets: ViewTarget[]; isAdmin: boolean }) {
  const s = useStore();
  const meta = TIER_TITLES[tier] ?? { title: `Tier ${tier}`, blurb: "" };
  const selectable = targets.filter((t) => t.status !== "missing");
  const missing = targets.filter((t) => t.status === "missing");
  const nSel = selectable.filter((t) => s.selected.has(t.id)).length;
  const total = targets.reduce((n, t) => n + (t.status === "missing" ? 0 : t.reclaimable_bytes), 0);
  const anyPartial = targets.some((t) => t.size_is_partial && t.status === "requires_elevation");
  const cleaning = !!s.cleanLive;

  return (
    <Section
      id={`tier-${tier}`}
      title={
        <>
          {meta.title}
          <span className="cf-card__title-meta">
            {anyPartial ? "at least " : ""}
            <AnimatedNumber value={total} format={formatBytes} />
          </span>
        </>
      }
      subtitle={meta.blurb}
      flush
      actions={
        selectable.length > 1 ? (
          <Checkbox
            checked={nSel === selectable.length}
            indeterminate={nSel > 0 && nSel < selectable.length}
            disabled={cleaning}
            onCheckedChange={(on) => {
              const ids = new Set(s.selected);
              for (const t of selectable) {
                if (on) ids.add(t.id);
                else ids.delete(t.id);
              }
              s.setSelected(ids);
            }}
          >
            Select all
          </Checkbox>
        ) : undefined
      }
    >
      {selectable.length > 0 && (
        <ul className="cf-targets" role="list">
          {selectable.map((t) => (
            <TargetRow key={t.id} t={t} isAdmin={isAdmin} />
          ))}
        </ul>
      )}
      {missing.length > 0 && (
        <p className="cf-missing">
          Not on this PC: {missing.map((t) => t.name).join(", ")}
        </p>
      )}
    </Section>
  );
}

function TargetRow({ t, isAdmin }: { t: ViewTarget; isAdmin: boolean }) {
  const s = useStore();
  const missing = t.status === "missing";
  const elevation = t.status === "requires_elevation" || (t.requires_admin && !isAdmin);
  const cleaning = !!s.cleanLive;

  // What the size column shows: a number (animated) or a word.
  let sizeValue: number | null = t.reclaimable_bytes;
  let sizeWord: string | null = null;
  let sizePrefix = t.size_is_partial ? "≥ " : "";
  let sizeSub: string;
  if (missing) {
    sizeValue = null;
    sizeWord = "—";
    sizeSub = "Not on this PC";
  } else if (t.cleanState === "cleaned") {
    sizeValue = Math.max(0, t.reclaimable_bytes - t.freedBytes);
    sizePrefix = "";
    sizeSub = `Freed ${formatBytes(t.freedBytes)}`;
  } else if (t.cleanState === "current") {
    sizeValue = Math.max(0, t.reclaimable_bytes - t.freedBytes);
    sizePrefix = "";
    sizeSub = `Deleting… ${formatBytes(t.freedBytes)} freed`;
  } else if (t.cleanState === "waiting") {
    sizeSub = elevation ? "Waiting for admin" : "Waiting";
  } else if (t.rowState === "current") {
    sizeSub = t.reclaimable_files ? `Scanning… ${plural(t.reclaimable_files, "file")}` : "Scanning…";
  } else if (t.rowState === "pending") {
    sizeSub = "Up next";
  } else if (elevation && t.size_is_partial && t.reclaimable_bytes === 0) {
    sizeValue = null;
    sizeWord = "Hidden";
    sizeSub = "Needs admin to measure";
  } else {
    sizeSub = t.reclaimable_files ? plural(t.reclaimable_files, "file") : "Empty";
  }
  const sizeText = sizeWord ?? `${sizePrefix}${formatBytes(sizeValue ?? 0)}`;
  const sizeNode =
    sizeValue === null ? (
      sizeWord
    ) : (
      <>
        {sizePrefix}
        <AnimatedNumber value={sizeValue} format={formatBytes} stiffness={t.cleanState ? 220 : 140} />
      </>
    );

  return (
    <li
      className="cf-target"
      data-missing={missing || undefined}
      data-checked={(!cleaning && s.selected.has(t.id)) || undefined}
      data-scan={t.rowState !== "idle" ? t.rowState : undefined}
      data-clean={t.cleanState ?? (cleaning ? "idle" : undefined)}
    >
      <Checkbox
        className="cf-target__check"
        checked={s.selected.has(t.id)}
        disabled={missing || cleaning}
        onCheckedChange={(on) => s.toggleSelected(t.id, on)}
        description={
          <>
            {t.description}
            {t.tidy_warning && (
              <span className="cf-target__tidy" role="note">
                <IconWarning size={14} /> {t.tidy_warning}
              </span>
            )}
            {(t.requires_admin || t.respect_age_filter || t.running_app_hint || t.skipped_recent_files > 0) && (
              <span className="cf-target__badges">
                {t.requires_admin && (
                  <Badge tone="orange" icon={<IconShield size={13} />}>
                    {isAdmin ? "Admin" : "Needs admin"}
                  </Badge>
                )}
                {t.respect_age_filter && (
                  <Badge tone="blue" icon={<IconClock size={13} />}>
                    Age guard
                  </Badge>
                )}
                {t.skipped_recent_files > 0 && (
                  <Badge tone="green" icon={<IconCheck size={13} />}>
                    {formatCount(t.skipped_recent_files)} recent kept
                  </Badge>
                )}
                {t.running_app_hint && (
                  <Badge tone="yellow" icon={<IconLock size={13} />}>
                    {t.running_app_hint}
                  </Badge>
                )}
              </span>
            )}
          </>
        }
      >
        {t.name}
      </Checkbox>
      <div className="cf-target__size">
        {t.cleanState === "cleaned" && (
          <span className="cf-target__done" aria-hidden="true">
            <svg viewBox="0 0 20 20" width="18" height="18">
              <path d="m4.5 10.5 3.5 3.5 7.5-8" pathLength={1} />
            </svg>
          </span>
        )}
        {t.paths.length > 0 ? (
          <Tooltip label={<span className="cf-tip-paths">{t.paths.join("\n")}</span>} side="left">
            <span className="cf-target__bytes" tabIndex={0} aria-label={`${sizeText}, ${sizeSub}. Folders: ${t.paths.join(", ")}`}>
              {sizeNode}
            </span>
          </Tooltip>
        ) : (
          <span className="cf-target__bytes">{sizeNode}</span>
        )}
        <span className="cf-target__files">{sizeSub}</span>
      </div>
    </li>
  );
}

function ConfirmClean({
  open,
  onOpenChange,
  targets,
  bytes,
  needsUac,
  cutoffHours,
  onConfirm,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  targets: TargetScan[];
  bytes: number;
  needsUac: boolean;
  cutoffHours: number;
  onConfirm: () => void;
}) {
  const ageGuarded = targets.some((t) => t.respect_age_filter);
  const hasBin = targets.some((t) => t.id === "recycle_bin");
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Permanently delete ${formatBytes(bytes)}?`}
      description="Files are deleted directly, not moved to the Recycle Bin. Files that are open in other apps are skipped."
      width={520}
      footer={
        <>
          <Button variant="plain" magnetic={false} data-autofocus onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="destructive" magnetic={false} leadingIcon={<IconBroom />} onClick={onConfirm}>
            Delete {plural(targets.length, "target")}
          </Button>
        </>
      }
    >
      <ul className="cf-confirm-list" role="list">
        {targets.map((t) => (
          <li key={t.id}>
            <span>{t.name}</span>
            <Bytes value={t.reclaimable_bytes} prefix={t.size_is_partial ? "≥ " : undefined} />
          </li>
        ))}
      </ul>
      <ul className="cf-confirm-notes" role="list">
        {ageGuarded && (
          <li>
            <IconClock size={16} /> Temp files changed in the last {formatHours(cutoffHours)} are kept.
            {cutoffHours === 0 && " (No age limit is set: every unlocked temp file goes.)"}
          </li>
        )}
        {hasBin && (
          <li>
            <IconWarning size={16} /> Emptying the Recycle Bin can't be undone.
            {targets.find((t) => t.id === "recycle_bin")?.tidy_warning && (
              <> {targets.find((t) => t.id === "recycle_bin")!.tidy_warning}</>
            )}
          </li>
        )}
        {needsUac && (
          <li>
            <IconShield size={16} /> Windows will show an admin prompt for the system caches.
          </li>
        )}
      </ul>
    </Dialog>
  );
}

function CleanResult({ report, onClose }: { report: CleanReport; onClose: () => void }) {
  const [showDetails, setShowDetails] = useState(false);
  const denied = report.total_skipped_denied ?? 0;
  const hints = report.results.map((r) => r.lock_hint).filter((h): h is string => !!h);
  const issues = [
    ...report.errors,
    ...report.results.flatMap((r) => r.errors.map((e) => `${r.name}: ${e}`)),
  ];
  return (
    <Section
      className="cf-result"
      title={
        <>
          <span className="cf-result__icon" aria-hidden="true">
            <svg viewBox="0 0 20 20" width="18" height="18">
              <path d="m4.5 10.5 3.5 3.5 7.5-8" pathLength={1} />
            </svg>
          </span>
          <span>
            Freed <AnimatedNumber value={report.total_freed_bytes} format={formatBytes} animateOnMount stiffness={90} />
          </span>
        </>
      }
      subtitle={`${plural(report.total_files_deleted, "file")} and ${plural(report.total_dirs_removed, "empty folder")} removed${report.elevated ? " (with admin)" : ""}.`}
      actions={
        <Button size="sm" variant="plain" magnetic={false} onClick={onClose}>
          Dismiss
        </Button>
      }
    >
      <div className="cf-result__chips">
        {report.total_skipped_recent > 0 && <Badge tone="green">{formatCount(report.total_skipped_recent)} recent files kept</Badge>}
        {report.total_skipped_locked > 0 && (
          <Badge tone="yellow">
            {formatCount(report.total_skipped_locked)} in use ({formatBytes(report.total_skipped_locked_bytes)})
          </Badge>
        )}
        {denied > 0 && <Badge tone="orange">{formatCount(denied)} access denied</Badge>}
      </div>
      {hints.length > 0 && (
        <ul className="cf-result__hints" role="list">
          {hints.map((h) => (
            <li key={h}>
              <IconLock size={15} /> {h}
            </li>
          ))}
        </ul>
      )}
      {issues.length > 0 && (
        <div className="cf-result__issues">
          <Button size="sm" variant="plain" magnetic={false} aria-expanded={showDetails} onClick={() => setShowDetails((v) => !v)}>
            {showDetails ? "Hide" : "Show"} {plural(issues.length, "message")}
          </Button>
          {showDetails && (
            <ul className="cf-result__errors" role="list">
              {issues.map((e, i) => (
                <li key={i}>{e}</li>
              ))}
            </ul>
          )}
        </div>
      )}
    </Section>
  );
}
