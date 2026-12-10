import { useDeferredValue, useMemo, useState } from "react";
import { AnimatedNumber, Button, Reveal, SegmentedControl, Stagger } from "@lib/react";
import { useStore } from "../store";
import type { IndexedPath, InventoryCategory } from "../types";
import { formatBytes, formatCount, formatDate, plural, timeAgo } from "../format";
import { Bytes, Empty, ErrorNote, Meter, PathCell, RevealButton, Section, Skeleton } from "../components/ui";
import { IconSearch, IconShield } from "../components/icons";

const CATS: { key: InventoryCategory; label: string; tone: string }[] = [
  { key: "images", label: "Images", tone: "blue" },
  { key: "video", label: "Video", tone: "purple" },
  { key: "audio", label: "Audio", tone: "pink" },
  { key: "documents", label: "Documents", tone: "teal" },
  { key: "archives", label: "Archives & installers", tone: "orange" },
  { key: "env_files", label: ".env files", tone: "green" },
];

type ListView = "large" | "env";
const LIST_LIMIT = 100;

export function InventoryTab() {
  const s = useStore();
  const inv = s.inventory.data;
  const running = s.sweep?.status === "running";

  return (
    <div className="cf-stack">
      {running && s.sweep && <SweepProgress />}

      {!running && inv && !inv.latest && (
        <section className="cf-hero cf-hero--compact lk-glass" aria-labelledby="first-h">
          <div className="cf-hero__text">
            <p className="cf-eyebrow">First run</p>
            <h2 id="first-h" className="cf-hero__title">Take a private snapshot of your files</h2>
            <p className="cf-hero__sub">
              CacheFlow counts your photos, videos, audio, documents, archives and <code>.env</code> files on every fixed
              drive. It reads names and sizes only, never contents. Windows, Program Files, AppData, code dependency
              folders and OneDrive online-only files are skipped. Everything stays on this PC.
            </p>
            <div className="cf-hero__actions">
              <Button size="lg" onClick={() => void s.startSweep()}>
                Start sweep
              </Button>
            </div>
          </div>
        </section>
      )}

      {s.inventory.error && <ErrorNote message={s.inventory.error} />}
      {!inv && s.inventory.loading && (
        <Section>
          <Skeleton lines={4} />
        </Section>
      )}

      {inv?.latest && (
        <>
          <Section
            title="Your files"
            subtitle={
              <>
                Swept {timeAgo(inv.latest.swept_at)} ({formatDate(inv.latest.swept_at)}) in {Math.round(inv.latest.duration_sec)} s ·{" "}
                {plural(inv.latest.total_files, "file")}, {formatBytes(inv.latest.total_bytes)}
                {inv.latest.cloud_placeholders_count > 0 &&
                  ` · ${formatCount(inv.latest.cloud_placeholders_count)} online-only cloud files skipped`}
              </>
            }
            actions={
              <Button size="sm" variant="tinted" magnetic={false} disabled={running} onClick={() => void s.startSweep()}>
                Sweep again
              </Button>
            }
          >
            <ul className="cf-cats" role="list">
              {CATS.map((c) => {
                const count = inv.latest!.counts[c.key] ?? 0;
                const size = inv.latest!.sizes[c.key] ?? 0;
                const d = inv.deltas[c.key];
                const isBaseline = inv.latest!.is_baseline;
                return (
                  <li key={c.key} className="cf-cat" data-tone={c.tone}>
                    <span className="cf-cat__label">{c.label}</span>
                    <span className="cf-cat__count">
                      <AnimatedNumber value={count} format={formatCount} animateOnMount />
                    </span>
                    <span className="cf-cat__size">
                      <AnimatedNumber value={size} format={formatBytes} animateOnMount />
                    </span>
                    <span className="cf-cat__delta">
                      {isBaseline || !d || (d.count_delta === 0 && d.bytes_delta === 0) ? (
                        isBaseline ? "Baseline" : "No change"
                      ) : (
                        <span data-dir={d.bytes_delta >= 0 ? "up" : "down"}>
                          {d.count_delta >= 0 ? "+" : "−"}
                          {formatCount(Math.abs(d.count_delta))} · {d.bytes_delta >= 0 ? "+" : "−"}
                          {formatBytes(Math.abs(d.bytes_delta))}
                          <span className="lk-sr-only"> since baseline</span>
                        </span>
                      )}
                    </span>
                  </li>
                );
              })}
            </ul>
          </Section>

          <PathLists large={inv.large_files} env={inv.env_files} onReveal={s.reveal} />
        </>
      )}
    </div>
  );
}

function SweepProgress() {
  const s = useStore();
  const st = s.sweep!;
  return (
    <Section
      className="cf-sweep"
      title="Sweeping your drives…"
      subtitle={st.current_root ? `Now in ${st.current_root}` : "Starting…"}
      actions={
        <Button size="sm" variant="plain" magnetic={false} onClick={() => void s.cancelSweep()}>
          Cancel
        </Button>
      }
    >
      <Meter label="Inventory sweep progress" />
      <p className="cf-sweep__counts">
        <strong>
          <AnimatedNumber value={st.files_scanned} format={formatCount} stiffness={260} />
        </strong>{" "}
        files · <AnimatedNumber value={st.total_bytes} format={formatBytes} stiffness={260} />
      </p>
      {/* Live tallies per kind. Screen readers get the totals via the line above, not every tick. */}
      <ul className="cf-sweep__cats" role="list" aria-hidden="true">
        {CATS.map((c) => (
          <li key={c.key} data-tone={c.tone}>
            <span>{c.label}</span>
            <b>
              <AnimatedNumber value={st.counts[c.key] ?? 0} format={formatCount} stiffness={260} />
            </b>
          </li>
        ))}
      </ul>
    </Section>
  );
}

function PathLists({ large, env, onReveal }: { large: IndexedPath[]; env: IndexedPath[]; onReveal: (p: string) => void }) {
  const [view, setView] = useState<ListView>("large");
  const [query, setQuery] = useState("");
  const q = useDeferredValue(query.trim().toLowerCase());
  const source = view === "large" ? large : env;
  const rows = useMemo(() => (q ? source.filter((r) => r.path.toLowerCase().includes(q)) : source), [source, q]);

  return (
    <Section
      title={view === "large" ? "Large files (100 MB and up)" : ".env files"}
      subtitle={
        view === "env" ? (
          <span className="cf-inline-icon">
            <IconShield size={14} /> Paths only. CacheFlow never opens these files.
          </span>
        ) : (
          "Largest first. Nothing here is deleted."
        )
      }
      flush
      actions={
        <div className="cf-toolbar">
          <SegmentedControl<ListView>
            aria-label="Which list"
            size="sm"
            value={view}
            onValueChange={setView}
            options={[
              { value: "large", label: `Large (${formatCount(large.length)})` },
              { value: "env", label: `.env (${formatCount(env.length)})` },
            ]}
          />
          <label className="cf-search">
            <IconSearch size={15} />
            <span className="lk-sr-only">Filter by path</span>
            <input type="search" placeholder="Filter paths" value={query} onChange={(e) => setQuery(e.target.value)} />
          </label>
        </div>
      }
    >
      {rows.length === 0 ? (
        <Empty title={q ? "No paths match that filter" : view === "large" ? "No files over 100 MB" : "No .env files found"} />
      ) : (
        <div className="cf-table-wrap">
          <table className="cf-table">
            <thead>
              <tr>
                <th scope="col">Path</th>
                <th scope="col" className="cf-num-col">Modified</th>
                <th scope="col" className="cf-num-col">Size</th>
                <th scope="col"><span className="lk-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              <Stagger step={30} max={300}>
              {rows.slice(0, LIST_LIMIT).map((r) => (
                <Reveal as="tr" key={r.path} appear y={6} duration={380}>
                  <td>
                    <PathCell path={r.path} />
                  </td>
                  <td className="cf-num-col cf-muted">{new Date(r.modified_ts * 1000).toLocaleDateString()}</td>
                  <td className="cf-num-col">
                    <Bytes value={r.size_bytes} />
                  </td>
                  <td className="cf-action-col">
                    <RevealButton path={r.path} onReveal={onReveal} label={r.path} />
                  </td>
                </Reveal>
              ))}
              </Stagger>
            </tbody>
          </table>
          {rows.length > LIST_LIMIT && (
            <p className="cf-pad cf-muted">
              Showing {LIST_LIMIT} of {formatCount(rows.length)}. Filter to narrow it down.
            </p>
          )}
        </div>
      )}
    </Section>
  );
}
