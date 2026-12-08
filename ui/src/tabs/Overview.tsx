import { useMemo } from "react";
import { BarChart, Button, StatCard } from "@lib/react";
import { useStore } from "../store";
import { axisMB, bytesForStat, formatBytes, formatCount, formatHours, plural, timeAgo, TIER_TITLES } from "../format";
import { ErrorNote, Section, Skeleton } from "../components/ui";
import { IconBroom, IconChevron, IconFolder, IconShield } from "../components/icons";

const TIER_TONE = { 1: "blue", 2: "orange", 3: "purple", 4: "teal" } as const;

export function OverviewTab() {
  const s = useStore();
  const scan = s.scan.data;
  const hist = s.history.data;
  const inv = s.inventory.data;

  const tiers = useMemo(() => {
    const totals = new Map<number, number>();
    for (const t of scan?.targets ?? []) {
      if (t.status === "missing") continue;
      totals.set(t.tier, (totals.get(t.tier) ?? 0) + t.reclaimable_bytes);
    }
    return [1, 2, 3, 4].map((tier) => ({ tier, bytes: totals.get(tier) ?? 0 }));
  }, [scan]);
  const tiersTotal = tiers.reduce((n, t) => n + t.bytes, 0);

  const topTargets = useMemo(
    () =>
      (scan?.targets ?? [])
        .filter((t) => t.status !== "missing" && t.reclaimable_bytes > 0)
        .sort((a, b) => b.reclaimable_bytes - a.reclaimable_bytes)
        .slice(0, 6),
    [scan],
  );

  // History runs come newest first; the trend reads left → right in time.
  const trend = useMemo(() => (hist?.runs ?? []).slice(0, 12).reverse(), [hist]);

  const now = bytesForStat(scan?.total_reclaimable_bytes ?? 0);
  const admin = bytesForStat(scan?.total_elevation_bytes ?? 0);
  const lifetime = bytesForStat(hist?.lifetime_freed_bytes ?? 0);
  const recent = bytesForStat(scan?.total_skipped_recent_bytes ?? 0);

  return (
    <div className="cf-stack">
      <section className="cf-hero lk-glass" aria-labelledby="hero-h">
        <div className="cf-hero__text">
          <p className="cf-eyebrow">Ready to reclaim</p>
          <h2 id="hero-h" className="cf-hero__value" aria-live="polite">
            {scan ? formatBytes(scan.total_reclaimable_bytes) : s.scan.loading ? "Scanning…" : "—"}
          </h2>
          <p className="cf-hero__sub">
            {scan
              ? `${plural(scan.total_reclaimable_files, "file")} across ${plural(
                  scan.targets.filter((t) => t.status === "ready").length,
                  "cache",
                )} · keeping temp files newer than ${formatHours(scan.cutoff_hours)}`
              : "Looking through temp folders, browser caches and package caches. Nothing is deleted."}
          </p>
          <div className="cf-hero__actions">
            <Button size="lg" leadingIcon={<IconBroom />} onClick={() => s.setTab("clean")}>
              Review and clean
            </Button>
            <Button size="lg" variant="tinted" leadingIcon={<IconFolder />} onClick={() => s.setTab("explorer")}>
              Find big folders
            </Button>
          </div>
        </div>
        <StorageRing tiers={tiers} total={tiersTotal} />
      </section>

      {s.scan.error && <ErrorNote message={s.scan.error} onRetry={s.refreshScan} />}

      <div className="cf-stats">
        <StatCard glass label="Cleanable now" value={scan ? now.value : null} format={now.format} />
        <StatCard
          glass
          label={
            <span className="cf-inline-icon">
              <IconShield size={14} /> More with admin
            </span>
          }
          value={scan ? (scan.is_admin ? 0 : admin.value) : null}
          format={admin.format}
        />
        <StatCard
          glass
          label="Freed so far"
          value={hist ? lifetime.value : null}
          format={lifetime.format}
          trend={trend.length > 1 ? trend.map((r) => r.freed_bytes / 1024 ** 2) : undefined}
          trendLabels={trend.map((r) => new Date(r.executed_at).toLocaleDateString())}
        />
        <StatCard glass label="Recent temp files kept safe" value={scan ? recent.value : null} format={recent.format} />
      </div>

      <div className="cf-grid-2">
        <Section title="Biggest caches" subtitle="What a clean would free, largest first." flush>
          {!scan ? (
            <div className="cf-pad">
              <Skeleton lines={4} />
            </div>
          ) : topTargets.length === 0 ? (
            <p className="cf-pad cf-muted">Your caches are already clean.</p>
          ) : (
            <div className="cf-pad cf-chart">
              <BarChart
                title="Reclaimable space by cache"
                data={topTargets.map((t) => ({ label: shortName(t.name), value: t.reclaimable_bytes / 1024 ** 2 }))}
                tone="blue"
                height={240}
                unit="MB"
                formatValue={(v) => formatBytes(v * 1024 ** 2)}
                formatAxis={axisMB}
              />
            </div>
          )}
        </Section>

        <Section
          title="Your files"
          subtitle={
            inv?.latest
              ? `Last inventory ${timeAgo(inv.latest.swept_at)}`
              : "A private count of your photos, videos, documents and .env files."
          }
          actions={
            <Button size="sm" variant="plain" magnetic={false} trailingIcon={<IconChevron size={14} />} onClick={() => s.setTab("inventory")}>
              Inventory
            </Button>
          }
        >
          {s.inventory.loading && !inv ? (
            <Skeleton lines={3} />
          ) : s.sweep?.status === "running" ? (
            <p className="cf-muted">Sweep running: {formatCount(s.sweep.files_scanned)} files so far…</p>
          ) : inv?.latest ? (
            <dl className="cf-mini-stats">
              <div>
                <dt>Files</dt>
                <dd>{formatCount(inv.latest.total_files)}</dd>
              </div>
              <div>
                <dt>Size</dt>
                <dd>{formatBytes(inv.latest.total_bytes)}</dd>
              </div>
              <div>
                <dt>Large files</dt>
                <dd>{formatCount(inv.large_files.length)}</dd>
              </div>
              <div>
                <dt>.env files</dt>
                <dd>{formatCount(inv.latest.counts.env_files ?? 0)}</dd>
              </div>
            </dl>
          ) : (
            <div className="cf-callout">
              <p>Run a one-time sweep to get a baseline. Later sweeps show what grew.</p>
              <Button size="sm" magnetic={false} onClick={() => void s.startSweep()}>
                Start first sweep
              </Button>
            </div>
          )}
        </Section>
      </div>
    </div>
  );
}

function shortName(name: string) {
  return name.replace(/^(Google|Microsoft|Mozilla|Windows) /, "").replace(/ \(.*\)$/, "").replace(/ Caches?$/, "");
}

/** Donut of reclaimable space by tier. Static SVG: no animation needed to read it. */
function StorageRing({ tiers, total }: { tiers: { tier: number; bytes: number }[]; total: number }) {
  const R = 64;
  const C = 2 * Math.PI * R;
  let offset = 0;
  const parts = tiers.filter((t) => t.bytes > 0);
  const label = total
    ? `Reclaimable space by group: ${parts.map((p) => `${TIER_TITLES[p.tier]?.title} ${formatBytes(p.bytes)}`).join(", ")}`
    : "No reclaimable space found yet";
  return (
    <figure className="cf-ring" aria-label={label} role="img">
      <svg viewBox="0 0 160 160" aria-hidden="true">
        <circle cx="80" cy="80" r={R} className="cf-ring__track" />
        {parts.map((p) => {
          const len = (p.bytes / total) * C;
          const gap = parts.length > 1 ? Math.min(4, len / 3) : 0;
          const el = (
            <circle
              key={p.tier}
              cx="80"
              cy="80"
              r={R}
              className="cf-ring__seg"
              data-tone={TIER_TONE[p.tier as 1 | 2 | 3 | 4]}
              strokeDasharray={`${Math.max(0, len - gap)} ${C}`}
              strokeDashoffset={-offset}
            />
          );
          offset += len;
          return el;
        })}
      </svg>
      <figcaption className="cf-ring__legend">
        {tiers.map((p) => (
          <span key={p.tier} data-tone={TIER_TONE[p.tier as 1 | 2 | 3 | 4]} data-zero={p.bytes === 0 || undefined}>
            <i aria-hidden="true" />
            {TIER_TITLES[p.tier]?.title}
            <b>{formatBytes(p.bytes)}</b>
          </span>
        ))}
      </figcaption>
    </figure>
  );
}
