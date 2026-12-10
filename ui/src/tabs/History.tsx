import { Fragment, useMemo, useState } from "react";
import { BarChart, Button, StatCard } from "@lib/react";
import { useStore } from "../store";
import { formatBytes, formatCount, formatDate, formatHours, TIER_TITLES, TIER_TONE } from "../format";
import { Badge, Bytes, BytesStat, Empty, ErrorNote, Section, Skeleton } from "../components/ui";
import { IconChevron } from "../components/icons";
import { axisMB } from "../format";

export function HistoryTab() {
  const s = useStore();
  const h = s.history.data;
  const [open, setOpen] = useState<number | null>(null);

  // Last 10 runs, oldest on the left; one bar per group that has ever freed anything.
  const chart = useMemo(() => (h?.runs ?? []).slice(0, 10).reverse(), [h]);
  const tiers = useMemo(() => {
    const used = new Set<number>();
    for (const r of chart) for (const t of r.results) if (t.freed_bytes > 0) used.add(t.tier);
    return [1, 2, 3, 4].filter((t) => used.has(t));
  }, [chart]);
  const best = Math.max(0, ...(h?.runs ?? []).map((r) => r.freed_bytes));

  if (s.history.error) return <ErrorNote message={s.history.error} />;
  if (!h)
    return (
      <Section>
        <Skeleton lines={4} />
      </Section>
    );

  return (
    <div className="cf-stack">
      <div className="cf-stats cf-stats--3">
        <BytesStat label="Freed in total" bytes={h.lifetime_freed_bytes} />
        <StatCard glass label="Cleanups" value={h.total_runs} format={{ maximumFractionDigits: 0 }} />
        <BytesStat label="Biggest single cleanup" bytes={best} />
      </div>

      {chart.length > 0 && tiers.length > 0 && (
        <Section title="Space freed per cleanup" subtitle={`Last ${chart.length} runs, oldest on the left. Hover or use the arrow keys to see each group.`}>
          <div className="cf-chart">
            <BarChart
              title="Space freed per cleanup, by group"
              series={tiers.map((t) => ({ label: TIER_TITLES[t]?.title ?? `Tier ${t}`, tone: TIER_TONE[t] }))}
              data={chart.map((r) => ({
                id: String(r.id),
                label: new Date(r.executed_at).toLocaleDateString(undefined, { month: "short", day: "numeric" }),
                values: tiers.map((tier) => r.results.filter((x) => x.tier === tier).reduce((n, x) => n + x.freed_bytes, 0) / 1024 ** 2),
              }))}
              height={240}
              unit="MB"
              formatValue={(v) => formatBytes(v * 1024 ** 2)}
              formatAxis={axisMB}
            />
          </div>
        </Section>
      )}

      <Section
        title="Cleanup log"
        subtitle={
          <>
            {formatCount(h.lifetime_files_deleted)} files removed in total. Full log: <code className="cf-code">{h.jsonl_path}</code>
          </>
        }
        flush
      >
        {h.runs.length === 0 ? (
          <Empty title="No cleanups yet">Runs appear here with what each one freed.</Empty>
        ) : (
          <div className="cf-table-wrap">
            <table className="cf-table">
              <thead>
                <tr>
                  <th scope="col">When</th>
                  <th scope="col">Age limit</th>
                  <th scope="col" className="cf-num-col">Files</th>
                  <th scope="col" className="cf-num-col">Skipped</th>
                  <th scope="col" className="cf-num-col">Freed</th>
                </tr>
              </thead>
              <tbody>
                {h.runs.map((r) => {
                  const expanded = open === r.id;
                  return (
                    <Fragment key={r.id}>
                      <tr data-expanded={expanded || undefined}>
                        <td>
                          <button
                            type="button"
                            className="cf-row-toggle lk-focusable"
                            aria-expanded={expanded}
                            aria-controls={`run-${r.id}`}
                            onClick={() => setOpen(expanded ? null : r.id)}
                          >
                            <IconChevron size={14} className="cf-row-toggle__chev" />
                            {formatDate(r.executed_at)}
                          </button>
                          {r.elevated && <Badge tone="orange">Admin</Badge>}
                        </td>
                        <td className="cf-muted">{formatHours(r.cutoff_hours)}</td>
                        <td className="cf-num-col cf-num">{formatCount(r.files_deleted)}</td>
                        <td className="cf-num-col cf-num cf-muted">
                          {formatCount(r.skipped_recent + r.skipped_locked)}
                        </td>
                        <td className="cf-num-col">
                          <strong>
                            <Bytes value={r.freed_bytes} />
                          </strong>
                        </td>
                      </tr>
                      {expanded && (
                        <tr className="cf-run-detail" id={`run-${r.id}`}>
                          <td colSpan={5}>
                            <ul role="list">
                              {r.results.map((t) => (
                                <li key={t.id}>
                                  <span>{t.name}</span>
                                  <span className="cf-muted">
                                    {formatCount(t.files_deleted)} files
                                    {t.skipped_locked_files ? ` · ${formatCount(t.skipped_locked_files)} in use` : ""}
                                    {t.skipped_denied_files ? ` · ${formatCount(t.skipped_denied_files)} denied` : ""}
                                  </span>
                                  <Bytes value={t.freed_bytes} />
                                </li>
                              ))}
                            </ul>
                            {r.errors.length > 0 && (
                              <ul className="cf-result__errors" role="list">
                                {r.errors.map((e, i) => (
                                  <li key={i}>{e}</li>
                                ))}
                              </ul>
                            )}
                            <Button size="sm" variant="plain" magnetic={false} onClick={() => setOpen(null)}>
                              Close details
                            </Button>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Section>
    </div>
  );
}
