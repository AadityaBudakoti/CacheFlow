import { useMemo, useState } from "react";
import { Button, NumberField, Reveal, SegmentedControl, Stagger } from "@lib/react";
import { useStore } from "../store";
import type { BuildArtifact, DownloadItem } from "../types";
import { formatBytes, formatCount, plural } from "../format";
import { Badge, Bytes, Empty, ErrorNote, PathCell, RevealButton, Section, Skeleton } from "../components/ui";
import { IconFolder, IconRefresh, IconShield } from "../components/icons";

type DlView = "old" | "largest";

export function ExplorerTab() {
  const s = useStore();
  const a = s.audit.data;
  const [view, setView] = useState<DlView>("old");

  const kinds = useMemo(() => {
    const m = new Map<string, number>();
    for (const b of a?.build_artifacts ?? []) m.set(b.kind, (m.get(b.kind) ?? 0) + b.size_bytes);
    return [...m.entries()].sort((x, y) => y[1] - x[1]);
  }, [a]);

  return (
    <div className="cf-stack">
      <div className="cf-note" role="note">
        <IconShield size={18} />
        <p>
          <strong>Look, don't touch.</strong> Nothing on this page is ever deleted by CacheFlow. Use <em>Show</em> to open
          a folder in File Explorer and decide for yourself.
        </p>
      </div>

      <Section
        title="Project build folders"
        subtitle={
          a
            ? `${formatBytes(a.total_build_bytes)} in ${plural(a.build_artifacts.length, "folder")} under ${a.roots_scanned.join(", ") || "your user folder"}`
            : "node_modules, Rust target/, Python venvs, .NET bin/obj: only next to their project file."
        }
        flush
        actions={
          <Button
            size="sm"
            variant="tinted"
            magnetic={false}
            leadingIcon={<IconRefresh size={15} />}
            loading={s.audit.loading}
            loadingLabel="Scanning"
            onClick={() => void s.refreshAudit()}
          >
            Rescan
          </Button>
        }
      >
        {s.audit.error && (
          <div className="cf-pad">
            <ErrorNote message={s.audit.error} onRetry={s.refreshAudit} />
          </div>
        )}
        {!a && s.audit.loading && (
          <div className="cf-pad">
            <Skeleton lines={5} />
          </div>
        )}
        {a && kinds.length > 0 && (
          <div className="cf-kinds">
            {kinds.map(([k, b]) => (
              <Badge key={k} tone="gray">
                {k} <b>{formatBytes(b)}</b>
              </Badge>
            ))}
          </div>
        )}
        {a && (a.build_artifacts.length ? <BuildTable items={a.build_artifacts} onReveal={s.reveal} /> : <Empty title="No build folders found" icon={<IconFolder size={28} />}>Nothing that matches a known project layout.</Empty>)}
      </Section>

      <Section
        title="Downloads"
        subtitle={a ? `${plural(a.downloads_total_files, "file")}, ${formatBytes(a.downloads_total_bytes)} in ${a.downloads_path}` : undefined}
        flush
        actions={
          <div className="cf-toolbar">
            <SegmentedControl<DlView>
              aria-label="Downloads view"
              size="sm"
              value={view}
              onValueChange={setView}
              options={[
                { value: "old", label: "Old installers" },
                { value: "largest", label: "Largest" },
              ]}
            />
            {view === "old" && (
              <NumberField
                label="Older than"
                value={s.staleDays}
                onValueChange={s.setStaleDays}
                min={1}
                max={3650}
                unit="days"
                size={4}
              />
            )}
          </div>
        }
      >
        {!a && s.audit.loading && (
          <div className="cf-pad">
            <Skeleton lines={4} />
          </div>
        )}
        {a &&
          (view === "old" ? (
            a.stale_installers.length ? (
              <>
                <p className="cf-pad cf-pad--tight cf-muted">
                  {formatBytes(a.stale_installers_bytes)} of installers and archives untouched for {a.stale_days}+ days.
                </p>
                <DownloadTable items={a.stale_installers} onReveal={s.reveal} />
              </>
            ) : (
              <Empty title={`No installers older than ${a.stale_days} days`} />
            )
          ) : a.largest_downloads.length ? (
            <DownloadTable items={a.largest_downloads} onReveal={s.reveal} />
          ) : (
            <Empty title="Downloads is empty" />
          ))}
      </Section>
    </div>
  );
}

function BuildTable({ items, onReveal }: { items: BuildArtifact[]; onReveal: (p: string) => void }) {
  const max = Math.max(1, ...items.map((i) => i.size_bytes));
  return (
    <div className="cf-table-wrap">
      <table className="cf-table">
        <caption className="lk-sr-only">Build and dependency folders, largest first</caption>
        <thead>
          <tr>
            <th scope="col">Project</th>
            <th scope="col">Kind</th>
            <th scope="col" className="cf-num-col">Size</th>
            <th scope="col"><span className="lk-sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          <Stagger step={35} max={350}>
          {items.map((i) => (
            <Reveal as="tr" key={i.path} appear y={6} duration={380}>
              <td>
                <PathCell path={i.path} name={i.project_name} detail={`${formatCount(i.file_count)} files`} />
              </td>
              <td>
                <Badge tone="gray">{i.kind}</Badge>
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
          ))}
          </Stagger>
        </tbody>
      </table>
    </div>
  );
}

function DownloadTable({ items, onReveal }: { items: DownloadItem[]; onReveal: (p: string) => void }) {
  return (
    <div className="cf-table-wrap">
      <table className="cf-table">
        <thead>
          <tr>
            <th scope="col">File</th>
            <th scope="col" className="cf-num-col">Age</th>
            <th scope="col" className="cf-num-col">Size</th>
            <th scope="col"><span className="lk-sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          <Stagger step={35} max={350}>
          {items.map((i) => (
            <Reveal as="tr" key={i.path} appear y={6} duration={380}>
              <td>
                <PathCell path={i.path} name={i.name} />
              </td>
              <td className="cf-num-col cf-num">{i.age_days === 0 ? "Today" : `${formatCount(i.age_days)} d`}</td>
              <td className="cf-num-col">
                <Bytes value={i.size_bytes} />
              </td>
              <td className="cf-action-col">
                <RevealButton path={i.path} onReveal={onReveal} label={i.name} />
              </td>
            </Reveal>
          ))}
          </Stagger>
        </tbody>
      </table>
    </div>
  );
}
