import { useMemo } from "react";
import { AnimatedNumber, BarChart, Button, DonutChart } from "@lib/react";
import { useStore } from "../store";
import { axisMB, formatBytes, formatCount, formatHours, plural, timeAgo, TIER_TITLES, TIER_TONE } from "../format";
import { BytesStat, ErrorNote, Meter, Section, Skeleton } from "../components/ui";
import { isAllClean, useViewTargets } from "../live";
import { IconBroom, IconChevron, IconFolder, IconShield, LogoMark } from "../components/icons";


export function OverviewTab() {
  const s = useStore();
  const scan = s.scan.data;
  const hist = s.history.data;
  const inv = s.inventory.data;

  const view = useViewTargets();
  // Pending targets (not re-read yet in a running scan) keep their last numbers in the
  // ring, so it changes only where something new is known.
  const tiers = useMemo(() => {
    const totals = new Map<number, number>();
    for (const t of view.targets) {
      if (t.status === "missing") continue;
      totals.set(t.tier, (totals.get(t.tier) ?? 0) + t.reclaimable_bytes);
    }
    return [1, 2, 3, 4].map((tier) => ({ tier, bytes: totals.get(tier) ?? 0 }));
  }, [view.targets]);

  const topTargets = useMemo(
    () =>
      view.targets
        .filter((t) => t.status !== "missing" && t.reclaimable_bytes > 0 && (t.rowState === "idle" || t.rowState === "done"))
        .sort((a, b) => b.reclaimable_bytes - a.reclaimable_bytes)
        .slice(0, 6),
    [view.targets],
  );
  const allClean = !!scan && !view.scanning && isAllClean(scan.targets);

  // History runs come newest first; the trend reads left → right in time.
  const trend = useMemo(() => (hist?.runs ?? []).slice(0, 12).reverse(), [hist]);


  return (
    <div className="cf-stack">
      <section className="cf-hero lk-glass" aria-labelledby="hero-h" data-state={view.scanning ? "scanning" : allClean ? "clean" : undefined}>
        <div className="cf-hero__text">
          {allClean ? (
            <>
              <div className="cf-allclean-mark" aria-hidden="true">
                <LogoMark size={56} />
              </div>
              <h2 id="hero-h" className="cf-hero__title">All clean</h2>
              <p className="cf-hero__sub">
                Less than 1 MB of caches anywhere. Nothing is worth clearing right now
                {scan ? ` · checked ${timeAgo(scan.generated_at)}` : ""}.
              </p>
            </>
          ) : (
            <>
              <p className="cf-eyebrow">{view.scanning ? "Scanning your caches" : "Ready to reclaim"}</p>
              <h2 id="hero-h" className="cf-hero__value">
                {scan || view.scanning ? <AnimatedNumber value={view.cleanableNow} format={formatBytes} /> : "—"}
              </h2>
              {view.scanning ? (
                <div className="cf-hero__progress" role="status" aria-live="polite">
                  <p className="cf-hero__sub">
                    {view.currentName ? <>Checking <strong>{view.currentName}</strong></> : "Starting…"}
                    {view.scanTotal > 0 && ` · ${view.scanDone} of ${view.scanTotal}`}. Nothing is deleted.
                  </p>
                  <Meter value={view.scanTotal ? view.scanDone / view.scanTotal : undefined} label="Scan progress" />
                </div>
              ) : (
                <p className="cf-hero__sub">
                  {scan
                    ? `${plural(scan.total_reclaimable_files, "file")} across ${plural(
                        scan.targets.filter((t) => t.status === "ready").length,
                        "cache",
                      )} · keeping temp files newer than ${formatHours(scan.cutoff_hours)}`
                    : "Looking through temp folders, browser caches and package caches. Nothing is deleted."}
                </p>
              )}
            </>
          )}
          <div className="cf-hero__actions">
            <Button size="lg" leadingIcon={<IconBroom />} onClick={() => s.setTab("clean")}>
              {allClean ? "See every cache" : "Review and clean"}
            </Button>
            <Button size="lg" variant="tinted" leadingIcon={<IconFolder />} onClick={() => s.setTab("explorer")}>
              Find big folders
            </Button>
          </div>
        </div>
        {!allClean && (scan || view.targets.length > 0) && (
          <DonutChart
            className="cf-hero__ring"
            title="Reclaimable space by group"
            centerLabel="All groups"
            data={tiers.map((t) => ({ id: `tier-${t.tier}`, label: TIER_TITLES[t.tier]?.title ?? `Tier ${t.tier}`, value: t.bytes, tone: TIER_TONE[t.tier] }))}
            formatValue={formatBytes}
            size={176}
            thickness={16}
            gap={5}
          />
        )}
      </section>

      {s.scan.error && <ErrorNote message={s.scan.error} onRetry={s.refreshScan} />}

      <div className="cf-stats">
        <BytesStat label="Cleanable now" bytes={scan || view.scanning ? view.cleanableNow : null} />
        <BytesStat
          label={
            <span className="cf-inline-icon">
              <IconShield size={14} /> More with admin
            </span>
          }
          bytes={scan || view.scanning ? (scan?.is_admin ? 0 : view.elevationBytes) : null}
        />
        <BytesStat
          label="Freed so far"
          bytes={hist ? hist.lifetime_freed_bytes : null}
          trend={trend.length > 1 ? trend.map((r) => r.freed_bytes) : undefined}
          trendLabels={trend.map((r) => new Date(r.executed_at).toLocaleDateString())}
        />
        <BytesStat label="Recent temp files kept safe" bytes={scan ? scan.total_skipped_recent_bytes : null} />
      </div>

      <div className="cf-grid-2">
        <Section title="Biggest caches" subtitle="What a clean would free, largest first." flush>
          {!scan ? (
            <div className="cf-pad">
              <Skeleton lines={4} />
            </div>
          ) : topTargets.length === 0 || allClean ? (
            <p className="cf-pad cf-muted">Your caches are already clean.</p>
          ) : (
            <div className="cf-pad cf-chart">
              <BarChart
                title="Reclaimable space by cache"
                data={topTargets.map((t) => ({ id: t.id, label: shortName(t.name), value: t.reclaimable_bytes / 1024 ** 2 }))}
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
            <p className="cf-muted">Counting: {formatCount(s.sweep.files_scanned)} files so far…</p>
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
              <p>Count your files once to get a baseline. Later counts show what grew.</p>
              <Button size="sm" magnetic={false} onClick={() => void s.startSweep()}>
                Start first inventory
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
