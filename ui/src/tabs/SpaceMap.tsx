import { useEffect, useMemo, useRef, useState } from "react";
import { AnimatedNumber, Button, Dialog, SegmentedControl, Switch, Treemap } from "@lib/react";
import type { Tone } from "@lib/core";
import { AnimatePresence, motion } from "motion/react";
import { useStore } from "../store";
import { useSpace } from "../space/store";
import { useTidy } from "../tidy/store";
import type { SpaceNode, SpaceResult } from "../types";
import { formatBytes, formatCount, plural } from "../format";
import { Empty, Section } from "../components/ui";
import { VirtualDisks } from "./VirtualDisks";
import { IconFolder, IconInfo, IconReveal, IconSearch, IconShield, IconTrash } from "../components/icons";

/** File-type colours. Same order of importance as the backend's list. */
const TONES: Record<string, Tone> = {
  video: "purple",
  image: "pink",
  audio: "red",
  doc: "teal",
  archive: "orange",
  app: "green",
  code: "blue",
  system: "indigo",
  other: "yellow",
  free: "gray",
};

function joinPath(r: SpaceResult, keys: string[]): string {
  if (!keys.length) return r.root;
  const base = r.root.endsWith(r.sep) ? r.root : r.root + r.sep;
  return base + keys.join(r.sep);
}

export function SpaceMapTab() {
  const sp = useSpace();
  const running = sp.job.status === "running";
  const r = sp.result;
  const options = useMemo(() => {
    const o = sp.roots.map((x) => ({ value: x.path, label: x.label }));
    if (sp.target && !o.some((x) => x.value === sp.target)) o.push({ value: sp.target, label: sp.target });
    return o;
  }, [sp.roots, sp.target]);

  return (
    <div className="cf-stack">
      <div className="cf-note" role="note">
        <IconShield size={18} />
        <p>
          <strong>Looking changes nothing.</strong> The map only reads folder sizes. Build folders you send to the Recycle Bin from here
          can be undone on the Tidy tab.
        </p>
      </div>

      <Section
        title="Space map"
        subtitle="See what fills a drive or folder. Bigger tile, more space. Double-click a folder to go in."
        className="cf-space"
      >
        <div className="cf-space__pick">
          {options.length > 0 && (
            <SegmentedControl
              aria-label="What to map"
              value={sp.target ?? ""}
              onValueChange={(v) => sp.setTarget(v)}
              options={options.map((o) => ({ ...o, disabled: running }))}
            />
          )}
          <Button variant="plain" size="sm" magnetic={false} leadingIcon={<IconFolder size={15} />} disabled={running} onClick={() => void sp.pickFolder()}>
            Choose folder…
          </Button>
          <span className="cf-space__grow" />
          {running ? (
            <Button variant="tinted" magnetic={false} onClick={() => void sp.cancel()}>
              Stop mapping
            </Button>
          ) : (
            <Button variant="filled" magnetic={false} leadingIcon={<IconSearch size={16} />} disabled={!sp.target} onClick={() => void sp.start()}>
              {r && r.root === sp.target ? "Map again" : "Map it"}
            </Button>
          )}
        </div>

        <AnimatePresence initial={false} mode="popLayout">
          {running ? (
            <motion.div key="walk" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
              <Walking />
            </motion.div>
          ) : r ? (
            <motion.div key={`map-${r.root}`} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}>
              <SpaceView r={r} />
            </motion.div>
          ) : (
            <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
              <Empty title={sp.job.status === "cancelled" ? "Stopped before the map was ready" : "No map yet"} icon={<IconSearch size={22} />}>
                Pick a drive or folder and choose <em>Map it</em>. A whole drive can take a minute or two.
              </Empty>
            </motion.div>
          )}
        </AnimatePresence>
      </Section>

      <VirtualDisks />
    </div>
  );
}

function Walking() {
  const { job } = useSpace();
  const p = job.progress;
  return (
    <div className="cf-space__walk" role="status" aria-live="off">
      <div className="cf-space__walk-big">
        <AnimatedNumber value={p?.bytes ?? 0} format={formatBytes} />
        <span>found so far</span>
      </div>
      <p className="cf-space__walk-meta">
        <span className="cf-num">{formatCount(p?.files ?? 0)}</span> files · <span className="cf-num">{formatCount(p?.dirs ?? 0)}</span> folders ·{" "}
        <span className="cf-num">{Math.round(p?.elapsed ?? 0)} s</span>
        {p?.phase === "arranging" && " · arranging the map"}
      </p>
      <p className="cf-space__walk-path" title={p?.current}>
        {p?.current || "Starting…"}
      </p>
      <span className="cf-space__bar" aria-hidden="true">
        <span />
      </span>
      <p className="lk-sr-only" aria-live="polite">
        {`Mapping ${job.root ?? ""}.`}
      </p>
    </div>
  );
}

function SpaceView({ r }: { r: SpaceResult }) {
  const s = useStore();
  const sp = useSpace();
  const t = useTidy();
  const [confirm, setConfirm] = useState<{ path: string; node: SpaceNode } | null>(null);
  // Free space usually dwarfs everything else, so it's off the map unless asked for.
  const [showFree, setShowFree] = useState(false);
  const hasFree = !!r.tree.children?.some((c) => c.kind === "free");
  const data = useMemo(
    () => (showFree || !hasFree ? r.tree : { ...r.tree, children: r.tree.children?.filter((c) => c.kind !== "free") }),
    [r.tree, showFree, hasFree],
  );
  const pending = useRef<string | null>(null);

  const categories = useMemo(
    () => r.categories.map((c) => ({ id: c.id, label: c.label, tone: TONES[c.id] ?? ("gray" as Tone) })),
    [r.categories],
  );

  // When the Recycle Bin run that we started finishes, drop the folder from the map if it went.
  useEffect(() => {
    const run = t.lastBuildRun;
    const want = pending.current;
    if (!run || !want) return;
    const op = run.ops.find((o) => o.src === want);
    if (!op) return;
    pending.current = null;
    if (op.state === "done") void sp.forget(want);
  }, [t.lastBuildRun, sp]);

  const busy = t.job.status === "running";
  const notes: string[] = [];
  if (r.unreadable) notes.push(`${plural(r.unreadable, "folder")} couldn't be read (often system folders): their size isn't counted.`);
  if (r.cloud_only.files) notes.push(`${plural(r.cloud_only.files, "cloud-only file")} (${formatBytes(r.cloud_only.bytes)}) aren't on this PC and take no space here.`);
  if (r.other_drives)
    notes.push(
      `${plural(r.other_drives, "folder")} that ${r.other_drives === 1 ? "is" : "are"} really another drive ${r.other_drives === 1 ? "was" : "were"} left out${r.other_drive_examples?.length ? ` (${r.other_drive_examples.slice(0, 2).join(", ")})` : ""}. Map that drive on its own.`,
    );
  if (r.links_skipped) notes.push(`${plural(r.links_skipped, "link")} to other places were skipped so nothing is counted twice.`);

  return (
    <div className="cf-space__view">
      <div className="cf-space__head">
      {r.disk && <DiskBar disk={r.disk} />}
      <p className="cf-space__summary">
        <b className="cf-num">{formatBytes(r.bytes)}</b> in <span className="cf-num">{formatCount(r.files)}</span> files
        {r.disk && (
          <>
            {" "}
            · <span className="cf-num">{formatBytes(r.disk.free)}</span> free of <span className="cf-num">{formatBytes(r.disk.total)}</span>
          </>
        )}{" "}
        · mapped in <span className="cf-num">{r.seconds < 1 ? "under a second" : `${Math.round(r.seconds)} s`}</span>
      </p>
      {hasFree && <Switch checked={showFree} onCheckedChange={setShowFree}>Show free space</Switch>}
      </div>

      <Treemap
        key={r.root}
        title={`Space used in ${r.root}`}
        data={data}
        categories={categories}
        formatValue={formatBytes}
        height={460}
        renderDetail={(node, keys) => {
          const n = node as SpaceNode;
          if (n.id.startsWith("__")) return null;
          const path = joinPath(r, keys);
          return (
            <>
              {n.kind === "dir" && <span className="cf-space__hint">Folder · {plural(n.count ?? 0, "file")}, too small to break down</span>}
              {n.build && (
                <Button
                  size="sm"
                  variant="tinted"
                  tone="red"
                  magnetic={false}
                  leadingIcon={<IconTrash size={15} />}
                  disabled={busy}
                  onClick={() => setConfirm({ path, node: n })}
                >
                  Recycle
                </Button>
              )}
              <Button size="sm" variant="tinted" magnetic={false} leadingIcon={<IconReveal size={15} />} onClick={() => void s.reveal(path)} aria-label={`Show ${n.label} in File Explorer`}>
                Show
              </Button>
            </>
          );
        }}
      />

      {notes.length > 0 && (
        <ul className="cf-space__notes" role="list">
          {notes.map((x) => (
            <li key={x}>
              <IconInfo size={15} /> {x}
            </li>
          ))}
        </ul>
      )}

      <Dialog
        open={!!confirm}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={confirm ? `Move ${confirm.node.label} to the Recycle Bin?` : ""}
        description={confirm ? `${confirm.node.build} · ${formatBytes(sizeOf(confirm.node))}. Your project's own install or build command makes it again.` : undefined}
        width={480}
        footer={
          <>
            <Button variant="plain" magnetic={false} data-autofocus onClick={() => setConfirm(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              magnetic={false}
              leadingIcon={<IconTrash size={16} />}
              onClick={() => {
                if (!confirm) return;
                pending.current = confirm.path;
                setConfirm(null);
                void t.recycleBuilds([confirm.path], 14);
              }}
            >
              Move to Recycle Bin
            </Button>
          </>
        }
      >
        <p className="cf-space__confirm-path">{confirm?.path}</p>
        <p className="cf-muted">
          It's checked again first: if its project was used in the last 14 days or a program has it open, it's left alone. Undo is on the
          Tidy tab while it's in the Recycle Bin.
        </p>
      </Dialog>
    </div>
  );
}

/** Used vs free on the whole drive, with the mapped part of "used" marked. */
function DiskBar({ disk }: { disk: NonNullable<SpaceResult["disk"]> }) {
  const used = Math.min(1, disk.used / Math.max(1, disk.total));
  return (
    <div className="cf-space__disk">
      <span className="cf-space__disk-track" role="img" aria-label={`${formatBytes(disk.used)} used, ${formatBytes(disk.free)} free of ${formatBytes(disk.total)}`}>
        <span style={{ width: `${used * 100}%` }} />
      </span>
    </div>
  );
}

function sizeOf(n: SpaceNode): number {
  if (n.children) return n.children.reduce((s, c) => s + sizeOf(c), 0);
  return n.value ?? 0;
}
