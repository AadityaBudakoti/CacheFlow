// Preview-only fake Tidy backend with made-up files. Never in the production bundle.
import type { Api } from "../api";
import { BUILD_FOLDERS_PLAN } from "../tidy/types";
import type {
  TidyMode,
  ApplyProgress,
  Decisions,
  FileAction,
  OpEvent,
  ScanPhase,
  ScanProgress,
  TidyGroup,
  TidyJob,
  TidyMove,
  TidyOp,
  TidyPlan,
  TidyRun,
  TidyRunDetail,
  TidyState,
} from "../tidy/types";

const KB = 1024;
const MB = 1024 ** 2;
const U = "C:\\Users\\you";
const DL = `${U}\\Downloads`;
const now = () => Date.now() / 1000;
const days = (n: number) => now() - n * 86400;
const iso = (daysAgo: number) => new Date(Date.now() - daysAgo * 86400_000).toISOString();
const id = () => Math.random().toString(16).slice(2, 12);

type GroupDef = { name: string; size: number; copies: { path: string; inTarget: boolean; age: number }[]; reason: string };

const GROUPS: GroupDef[] = [
  {
    name: "Ubuntu-24.04-desktop-amd64.iso",
    size: 5.7 * 1024 * MB,
    reason: "It's outside Downloads, where you've already put it away.",
    copies: [
      { path: `D:\\ISOs\\Ubuntu-24.04-desktop-amd64.iso`, inTarget: false, age: 120 },
      { path: `${DL}\\Ubuntu-24.04-desktop-amd64.iso`, inTarget: true, age: 40 },
      { path: `${DL}\\Ubuntu-24.04-desktop-amd64 (1).iso`, inTarget: true, age: 39 },
    ],
  },
  {
    name: "Semester4_Lectures.zip",
    size: 812 * MB,
    reason: "It has the original name; the others look like browser copies, e.g. “(1)”.",
    copies: [
      { path: `${DL}\\Semester4_Lectures.zip`, inTarget: true, age: 60 },
      { path: `${DL}\\Semester4_Lectures (1).zip`, inTarget: true, age: 58 },
      { path: `${DL}\\Semester4_Lectures (2).zip`, inTarget: true, age: 21 },
    ],
  },
  {
    name: "screen-recording-demo.mp4",
    size: 386 * MB,
    reason: "It's outside Downloads, where you've already put it away.",
    copies: [
      { path: `${U}\\Videos\\Projects\\screen-recording-demo.mp4`, inTarget: false, age: 14 },
      { path: `${DL}\\screen-recording-demo.mp4`, inTarget: true, age: 14 },
    ],
  },
  {
    name: "VSCodeUserSetup-x64-1.96.2.exe",
    size: 98 * MB,
    reason: "It has the original name; the others look like browser copies, e.g. “(1)”.",
    copies: [
      { path: `${DL}\\VSCodeUserSetup-x64-1.96.2.exe`, inTarget: true, age: 30 },
      { path: `${DL}\\VSCodeUserSetup-x64-1.96.2 (1).exe`, inTarget: true, age: 12 },
    ],
  },
  {
    name: "Tax_Return_2025.pdf",
    size: 2.4 * MB,
    reason: "It's outside Downloads, where you've already put it away.",
    copies: [
      { path: `${U}\\Documents\\Taxes\\Tax_Return_2025.pdf`, inTarget: false, age: 200 },
      { path: `${U}\\OneDrive\\Backup\\Tax_Return_2025.pdf`, inTarget: false, age: 190 },
      { path: `${DL}\\Tax_Return_2025.pdf`, inTarget: true, age: 5 },
    ],
  },
  {
    name: "IMG_20261104_181522.jpg",
    size: 4.1 * MB,
    reason: "It's outside Downloads, where you've already put it away.",
    copies: [
      { path: `${U}\\Pictures\\Dehradun trip\\IMG_20261104_181522.jpg`, inTarget: false, age: 34 },
      { path: `${DL}\\IMG_20261104_181522.jpg`, inTarget: true, age: 33 },
    ],
  },
  {
    name: "OOPS_Lab_Manual.docx",
    size: 640 * KB,
    reason: "It's already in a subfolder; the other copy is loose in Downloads.",
    copies: [
      { path: `${DL}\\College\\OOPS_Lab_Manual.docx`, inTarget: true, age: 45 },
      { path: `${DL}\\OOPS_Lab_Manual - Copy.docx`, inTarget: true, age: 44 },
    ],
  },
  {
    name: "resume_final.pdf",
    size: 210 * KB,
    reason: "It has the original name; the others look like browser copies, e.g. “(1)”.",
    copies: [
      { path: `${DL}\\resume_final.pdf`, inTarget: true, age: 70 },
      { path: `${DL}\\resume_final (1).pdf`, inTarget: true, age: 69 },
      { path: `${DL}\\resume_final (2).pdf`, inTarget: true, age: 20 },
      { path: `${DL}\\resume_final (3).pdf`, inTarget: true, age: 2 },
    ],
  },
];

const LOOSE: [string, number][] = [
  ["Bus_Pass_Receipt.pdf", 180 * KB], ["Internship_Offer_Letter.pdf", 420 * KB], ["notes.txt", 3 * KB], ["Budget 2027.xlsx", 64 * KB],
  ["Project_Report_Final.docx", 2.2 * MB], ["Screenshot 2026-12-01 214455.png", 1.2 * MB], ["Screenshot 2026-12-03 101210.png", 880 * KB],
  ["wallpaper-mountains.webp", 3.4 * MB], ["logo.svg", 12 * KB], ["node-v22.12.0-x64.msi", 31 * MB], ["Discord Setup.exe", 104 * MB],
  ["python-3.13.1-amd64.exe", 27 * MB], ["backup_logs.zip", 48 * MB], ["fonts.7z", 9 * MB], ["podcast_ep12.mp3", 61 * MB],
  ["lecture-recording.mkv", 702 * MB], ["config.json", 2 * KB], ["schema.sql", 18 * KB], ["notebook.ipynb", 340 * KB],
  ["random-file.xyz", 40 * KB],
];
const CATEGORY_OF: Record<string, string> = {
  pdf: "Documents", txt: "Documents", xlsx: "Documents", docx: "Documents", png: "Images", jpg: "Images", webp: "Images", svg: "Images",
  msi: "Installers", exe: "Installers", zip: "Archives", "7z": "Archives", iso: "Archives", mp3: "Media", mkv: "Media", mp4: "Media",
  json: "Code & Data", sql: "Code & Data", ipynb: "Code & Data",
};

function buildPlan(target: string, elsewhere: boolean): TidyPlan {
  const groups: TidyGroup[] = [];
  for (const d of GROUPS) {
    let copies = d.copies;
    if (!elsewhere) copies = copies.filter((c) => c.inTarget);
    if (copies.length < 2) continue;
    const keeperIdx = 0;
    groups.push({
      id: id(),
      size: Math.round(d.size),
      sha256: id() + id(),
      keeper_reason: elsewhere || d.copies[0]!.inTarget ? d.reason : "It has the original name; the others look like browser copies, e.g. “(1)”.",
      files: copies.map((c, i) => ({
        path: c.path.replace(DL, target),
        size: Math.round(d.size),
        mtime: days(c.age),
        in_target: c.inTarget,
        action: (i === keeperIdx ? "keep" : c.inTarget ? "recycle" : "leave") as FileAction,
      })),
    });
  }
  groups.sort((a, b) => b.size * (b.files.length - 1) - a.size * (a.files.length - 1));

  const moves: TidyMove[] = [];
  const loose: [string, number][] = [...LOOSE];
  for (const g of groups) for (const f of g.files) if (f.in_target && !f.path.slice(target.length + 1).includes("\\")) loose.push([f.path.slice(target.length + 1), f.size]);
  for (const [name, size] of loose) {
    const ext = name.split(".").pop()!.toLowerCase();
    const cat = CATEGORY_OF[ext];
    if (!cat) continue;
    const renamed = name === "notes.txt";
    moves.push({ id: id(), src: `${target}\\${name}`, name, category: cat, dest_dir: `${target}\\${cat}`, dest_name: renamed ? "notes (1).txt" : name, size: Math.round(size), renamed });
  }

  const skipped = [
    { path: `${target}\\GTA-V-patch.zip.crdownload`, reason: "download still in progress" },
    { path: `${target}\\desktop.ini`, reason: "hidden file" },
    { path: `${target}\\Shared Notes.docx`, reason: "online-only cloud file (not downloaded)" },
    { path: `${target}\\empty.txt`, reason: "empty file" },
    { path: `${target}\\meeting.ics.tmp`, reason: "download still in progress" },
    { path: `${target}\\Steam Library`, reason: "shortcut, link or junction" },
  ];
  const recycled = new Set(groups.flatMap((g) => g.files.filter((f) => f.action === "recycle").map((f) => f.path)));
  return {
    id: id(),
    target,
    searched_elsewhere: elsewhere,
    created_at: new Date().toISOString(),
    groups,
    moves,
    skipped,
    skipped_total: skipped.length,
    stats: {
      target_files: 214,
      other_files_seen: elsewhere ? 286_412 : 0,
      duplicate_groups: groups.length,
      recycle_count: recycled.size,
      recycle_bytes: groups.reduce((a, g) => a + g.size * g.files.filter((f) => f.action === "recycle").length, 0),
      move_count: moves.filter((m) => !recycled.has(m.src)).length,
      unreadable: 0,
      cache_hits: 0,
      duration_sec: elsewhere ? 41.2 : 2.3,
    },
  };
}

// ---- state ------------------------------------------------------------------------------
const presets: TidyState["presets"] = [
  { id: "downloads", label: "Downloads", path: DL, exists: true },
  { id: "desktop", label: "Desktop", path: `${U}\\Desktop`, exists: true },
  { id: "documents", label: "Documents", path: `${U}\\Documents`, exists: true },
];

let plan: TidyPlan | null = null;
let job: TidyJob = { kind: null, status: "idle" };
let cancelFlag = false;
let runSeq = 3;
const opsByRun = new Map<number, TidyOp[]>();
const interrupted: TidyRun[] = [];
const runs: TidyRun[] = [
  { id: 2, plan_id: "p2", target: `${U}\\Desktop`, started_at: iso(3), finished_at: iso(3), status: "done", undone_at: null, can_undo: true, summary: { recycled: 3, recycled_bytes: 41 * MB, moved: 17, skipped: 0, failed: 0 } },
  { id: 1, plan_id: "p1", target: DL, started_at: iso(12), finished_at: iso(12), status: "partial", undone_at: null, can_undo: true, summary: { recycled: 9, recycled_bytes: 1.3 * 1024 * MB, moved: 42, skipped: 2, failed: 0 } },
];
opsByRun.set(2, [
  { id: 21, seq: 0, kind: "recycle", src: `${U}\\Desktop\\poster (1).png`, dst: null, keeper: `${U}\\Desktop\\poster.png`, size: 3 * MB, state: "done", error: null, undo_state: null, undo_note: null, restored_to: null },
  { id: 22, seq: 1, kind: "move", src: `${U}\\Desktop\\essay.docx`, dst: `${U}\\Desktop\\Documents\\essay.docx`, keeper: null, size: 30 * KB, state: "done", error: null, undo_state: null, undo_note: null, restored_to: null },
  { id: 23, seq: 2, kind: "move", src: `${U}\\Desktop\\Spotify.lnk`, dst: null, keeper: null, size: 2 * KB, state: "skipped", error: "in use by another program", undo_state: null, undo_note: null, restored_to: null },
]);
opsByRun.set(1, [
  { id: 11, seq: 0, kind: "recycle", src: `${DL}\\movie (1).mkv`, dst: null, keeper: `${U}\\Videos\\movie.mkv`, size: 1.1 * 1024 * MB, state: "done", error: null, undo_state: null, undo_note: null, restored_to: null },
  { id: 12, seq: 1, kind: "recycle", src: `${DL}\\setup (1).exe`, dst: null, keeper: `${DL}\\setup.exe`, size: 80 * MB, state: "skipped", error: "changed or moved since the scan", undo_state: null, undo_note: null, restored_to: null },
]);

if (typeof location !== "undefined" && new URLSearchParams(location.search).get("tidy") === "interrupted") {
  interrupted.push({ id: 9, plan_id: "p9", target: DL, started_at: iso(0.02), finished_at: null, status: "interrupted", undone_at: null, summary: {} });
}

export const mockTidyUndoable = () => undoableRecycled();
const undoableRecycled = () => runs.filter((r) => r.can_undo).reduce((a, r) => a + (r.summary.recycled ?? 0), 0);

function state(): TidyState {
  return {
    presets,
    bin_label: "Recycle Bin",
    job: { ...job },
    plan,
    runs: runs.map((r) => ({ ...r })),
    interrupted: [...interrupted],
    max_undo_runs: 10,
    undoable_recycled: undoableRecycled(),
  };
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

// ---- jobs -----------------------------------------------------------------------------------
async function runScan(target: string, elsewhere: boolean, mode: TidyMode = "both") {
  const phases: [ScanPhase, number][] =
    mode === "sort"
      ? [["listing", 700], ["planning", 350]]
      : [["listing", 700], ...(elsewhere ? ([["searching", 1500]] as [ScanPhase, number][]) : []), ["matching", 300], ["sampling", 500], ["hashing", 1300], ["planning", 350]];
  const p: ScanProgress = { phase: "listing", phases: phases.map((x) => x[0]), target_files: 0, files_seen: 0, dirs_seen: 0, current: target, files_total: 0, files_done: 0, bytes_total: 0, bytes_done: 0, cache_hits: 0, elapsed: 0 };
  job = { kind: "scan", status: "running", folder: target, progress: p };
  const t0 = Date.now();
  const dirs = [`${target}\\College`, `${target}\\Projects`, "C:\\Users\\you\\Documents\\Taxes", "C:\\Users\\you\\Pictures\\Dehradun trip", "D:\\ISOs", "D:\\Games\\Saves", "C:\\Users\\you\\Videos\\Projects"];
  for (const [phase, ms] of phases) {
    p.phase = phase;
    const steps = Math.max(1, Math.round(ms / 100));
    for (let i = 1; i <= steps; i++) {
      if (cancelFlag) {
        job = { ...job, status: "cancelled", progress: { ...p } };
        return;
      }
      await sleep(100);
      if (phase === "listing") { p.files_seen += 31; p.target_files = p.files_seen; p.current = dirs[i % 2]!; }
      if (phase === "searching") { p.files_seen += 19_000; p.current = dirs[2 + (i % 5)]!; }
      if (phase === "sampling") { p.files_total = 64; p.files_done = Math.round((64 * i) / steps); }
      if (phase === "hashing") { p.files_total = 21; p.bytes_total = 7.4 * 1024 * MB; p.bytes_done = (p.bytes_total * i) / steps; p.cache_hits = 6; }
      p.elapsed = (Date.now() - t0) / 1000;
      job = { ...job, progress: { ...p } };
    }
  }
  const full = buildPlan(target, elsewhere);
  plan =
    mode === "both"
      ? { ...full, mode }
      : mode === "sort"
        ? { ...full, mode, groups: [], stats: { ...full.stats, duplicate_groups: 0, recycle_count: 0, recycle_bytes: 0 } }
        : { ...full, mode, moves: [], stats: { ...full.stats, move_count: 0 } };
  job = { kind: "scan", status: "done", folder: target, progress: { ...p }, result: { plan_id: plan.id } };
}

function opsFromPlan(pl: TidyPlan, d: Decisions): Omit<TidyOp, "id" | "seq">[] {
  const recycled = new Set<string>();
  const out: Omit<TidyOp, "id" | "seq">[] = [];
  for (const g of pl.groups) {
    const keep = g.files.find((f) => (d.groups[g.id]?.[f.path] ?? f.action) === "keep")!;
    for (const f of g.files) {
      if ((d.groups[g.id]?.[f.path] ?? f.action) !== "recycle") continue;
      recycled.add(f.path);
      out.push({ kind: "recycle", src: f.path, dst: null, keeper: keep.path, size: f.size, state: "pending", error: null, undo_state: null, undo_note: null, restored_to: null });
    }
  }
  const skip = new Set(d.skip_moves);
  for (const m of pl.moves) {
    if (skip.has(m.id) || recycled.has(m.src)) continue;
    out.push({ kind: "move", src: m.src, dst: `${m.dest_dir}\\${m.dest_name}`, keeper: null, size: m.size, state: "pending", error: null, undo_state: null, undo_note: null, restored_to: null });
  }
  return out;
}

async function runApply(pl: TidyPlan, d: Decisions) {
  const ops = opsFromPlan(pl, d).map((o, i) => ({ ...o, id: runSeq * 100 + i, seq: i }));
  const p: ApplyProgress = { total: ops.length, done: 0, current: "", kind: "", recycled: 0, recycled_bytes: 0, moved: 0, failed: 0, skipped: 0, events: [] };
  job = { kind: "apply", status: "running", progress: p };
  let stopped = false;
  for (const op of ops) {
    if (cancelFlag) { stopped = true; op.state = "cancelled"; continue; }
    await sleep(op.kind === "recycle" ? 140 : 70);
    if (op.src.endsWith("Discord Setup.exe")) {
      op.state = "skipped";
      op.error = "in use by another program";
      p.skipped++;
    } else {
      op.state = "done";
      if (op.kind === "recycle") { p.recycled++; p.recycled_bytes += op.size; } else p.moved++;
    }
    p.done++;
    p.current = op.src;
    p.kind = op.kind;
    p.events = [...p.events, { seq: p.done - 1, kind: op.kind, path: op.src, dst: op.dst, state: op.state, note: op.error } as OpEvent].slice(-12);
    job = { ...job, progress: { ...p } };
  }
  const run: TidyRun = {
    id: runSeq++,
    plan_id: pl.id,
    target: pl.target,
    started_at: new Date().toISOString(),
    finished_at: new Date().toISOString(),
    status: stopped ? "cancelled" : p.skipped ? "partial" : "done",
    undone_at: null,
    can_undo: true,
    summary: { recycled: p.recycled, recycled_bytes: p.recycled_bytes, moved: p.moved, skipped: p.skipped, failed: 0 },
  };
  opsByRun.set(run.id, ops);
  runs.unshift(run);
  plan = null;
  job = { kind: "apply", status: "done", progress: { ...p }, result: { run_id: run.id, run } };
}

async function runUndo(runId: number) {
  const run = runs.find((r) => r.id === runId)!;
  const ops = (opsByRun.get(runId) ?? []).filter((o) => o.state === "done").reverse();
  const p: ApplyProgress = { total: ops.length, done: 0, current: "", kind: "", recycled: 0, recycled_bytes: 0, moved: 0, failed: 0, skipped: 0, events: [] };
  job = { kind: "undo", status: "running", progress: p };
  let recreated = 0;
  for (const op of ops) {
    await sleep(60);
    op.undo_state = op.kind === "recycle" && op.size > 1024 * MB ? "recreated" : "restored";
    if (op.kind === "recycle_dir") mockRecycledBuilds.delete(op.src);
    if (op.undo_state === "recreated") { recreated++; op.undo_note = "Re-created from the kept copy (the Recycle Bin had been emptied)."; }
    p.done++;
    p.events = [...p.events, { seq: p.done - 1, kind: op.kind, path: op.dst ?? op.src, dst: op.src, state: op.undo_state, note: op.undo_note } as OpEvent].slice(-12);
    job = { ...job, progress: { ...p } };
  }
  run.status = "undone";
  run.undone_at = new Date().toISOString();
  run.can_undo = false;
  job = { kind: "undo", status: "done", progress: { ...p }, result: { run_id: runId, counts: { restored: ops.length - recreated, recreated, problems: 0 }, run: { ...run } } };
}

async function runRecover(runId: number, action: "finish" | "rollback") {
  const p: ApplyProgress = { total: 6, done: 0, current: "", kind: "", recycled: 0, recycled_bytes: 0, moved: 0, failed: 0, skipped: 0, events: [] };
  job = { kind: "recover", status: "running", progress: p };
  for (let i = 0; i < 6; i++) {
    await sleep(120);
    p.done++;
    p.events = [...p.events, { seq: i, kind: "move", path: `${DL}\\file-${i}.pdf`, dst: `${DL}\\Documents\\file-${i}.pdf`, state: action === "finish" ? "done" : "restored", note: null } as OpEvent];
    job = { ...job, progress: { ...p } };
  }
  const idx = interrupted.findIndex((r) => r.id === runId);
  const [r] = interrupted.splice(idx, 1);
  const done: TidyRun = { ...r!, status: action === "finish" ? "done" : "undone", finished_at: new Date().toISOString(), can_undo: action === "finish", summary: { recycled: 2, recycled_bytes: 30 * MB, moved: 4 } };
  runs.unshift(done);
  job = { kind: "recover", status: "done", progress: { ...p }, result: { run_id: runId, run: done } };
}

/** Build folders the fake Recycle Bin is holding, so the fake audit can hide them. */
export const mockRecycledBuilds = new Set<string>();
/** Size and last-used time of each build folder the fake audit listed. */
export const mockBuildInfo = new Map<string, { size: number; lastUsed: number }>();

async function runRecycleBuilds(paths: string[], idleDays: number) {
  const uniq = [...new Set(paths)];
  const ops: TidyOp[] = uniq.map((src, i) => ({
    id: runSeq * 100 + i, seq: i, kind: "recycle_dir", src, dst: null, keeper: null,
    size: mockBuildInfo.get(src)?.size ?? 0, state: "pending", error: null, undo_state: null, undo_note: null, restored_to: null,
  }));
  const p: ApplyProgress = { total: ops.length, done: 0, current: "", kind: "", recycled: 0, recycled_bytes: 0, moved: 0, failed: 0, skipped: 0, events: [] };
  job = { kind: "recycle_builds", status: "running", progress: p };
  let stopped = false;
  let folders = 0;
  let bytes = 0;
  for (const op of ops) {
    if (cancelFlag) { stopped = true; op.state = "cancelled"; continue; }
    await sleep(Math.min(900, 250 + op.size / (8 * MB)));
    const info = mockBuildInfo.get(op.src);
    const age = info ? Math.floor((now() - info.lastUsed) / 86400) : 999;
    if (!info || mockRecycledBuilds.has(op.src)) {
      op.state = "skipped";
      op.error = "it's gone already";
    } else if (age < idleDays) {
      op.state = "skipped";
      op.error = age === 0 ? `its project was used today (limit: ${idleDays} days)` : `its project was used ${age} day${age === 1 ? "" : "s"} ago (limit: ${idleDays} days)`;
    } else if (op.src.includes("lab-assignment")) {
      op.state = "skipped";
      op.error = "in use by another program";
    } else {
      op.state = "done";
      folders++;
      bytes += op.size;
      mockRecycledBuilds.add(op.src);
    }
    if (op.state === "skipped") p.skipped++;
    p.done++;
    p.current = op.src;
    p.kind = op.kind;
    p.events = [...p.events, { seq: p.done - 1, kind: op.kind, path: op.src, dst: null, state: op.state, note: op.error } as OpEvent].slice(-12);
    job = { ...job, progress: { ...p } };
  }
  const parent = (x: string) => x.slice(0, x.lastIndexOf("\\"));
  const run: TidyRun = {
    id: runSeq++,
    plan_id: BUILD_FOLDERS_PLAN,
    target: uniq.length === 1 ? parent(uniq[0]!) : `${U}\\Projects`,
    started_at: new Date().toISOString(),
    finished_at: new Date().toISOString(),
    status: stopped ? "cancelled" : p.skipped ? (folders ? "partial" : "done") : "done",
    undone_at: null,
    can_undo: folders > 0,
    summary: { recycled: 0, recycled_bytes: 0, moved: 0, build_folders: folders, build_folders_bytes: bytes, skipped: p.skipped, failed: 0 },
  };
  opsByRun.set(run.id, ops);
  runs.unshift(run);
  job = { kind: "recycle_builds", status: "done", progress: { ...p }, result: { run_id: run.id, run: { ...run, ops: ops.map((o) => ({ ...o })) } } };
}

function start(fn: () => Promise<void>): { job: TidyJob } {
  if (job.status === "running") throw new Error("Tidy is already busy.");
  cancelFlag = false;
  void fn();
  return { job: { ...job } };
}

export const mockTidy: Pick<Api, "tidyState" | "tidyStatus" | "tidyRun" | "tidyScan" | "tidyApply" | "tidyUndo" | "tidyRecover" | "tidyCancel" | "tidyDiscard" | "tidyPickFolder" | "tidyRecycleBuilds"> = {
  async tidyState() {
    await sleep(120);
    return state();
  },
  async tidyStatus() {
    return job.status === "running" ? { job: { ...job } } : { job: { ...job }, state: state() };
  },
  async tidyRun(runId) {
    await sleep(150);
    const r = runs.find((x) => x.id === runId);
    if (!r) throw new Error("No such Tidy run.");
    return { ...r, ops: (opsByRun.get(runId) ?? []).map((o) => ({ ...o })) } as TidyRunDetail;
  },
  async tidyScan(folder, elsewhere, mode) {
    return start(() => runScan(folder, elsewhere, mode));
  },
  async tidyApply(planId, decisions) {
    if (!plan || plan.id !== planId) throw new Error("That scan is out of date. Scan again before applying.");
    const pl = plan;
    return start(() => runApply(pl, decisions));
  },
  async tidyUndo(runId) {
    return start(() => runUndo(runId));
  },
  async tidyRecover(runId, action) {
    return start(() => runRecover(runId, action));
  },
  async tidyCancel() {
    cancelFlag = true;
  },
  async tidyDiscard() {
    plan = null;
  },
  async tidyRecycleBuilds(paths, idleDays) {
    if (!paths.length) throw new Error("Choose at least one build folder.");
    return start(() => runRecycleBuilds(paths, idleDays));
  },
  async tidyPickFolder() {
    await sleep(500);
    return { path: `${U}\\Desktop\\College stuff` };
  },
};
