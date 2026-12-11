/** Preview-only Space map: a made-up C: drive and user folder, walked with fake progress. */
import type { Api } from "../api";
import type { SpaceJob, SpaceNode, SpaceResult, SpaceRoot } from "../types";
import { mockBuildInfo } from "./mockTidy";

const KB = 1024;
const MB = 1024 * KB;
const GB = 1024 * MB;
const U = "C:\\Users\\you";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function rand(seed: number) {
  let x = seed;
  return () => (x = (x * 1664525 + 1013904223) % 4294967296) / 4294967296;
}

const CATS = [
  { id: "video", label: "Videos" },
  { id: "image", label: "Pictures" },
  { id: "audio", label: "Music and audio" },
  { id: "doc", label: "Documents" },
  { id: "archive", label: "Archives and installers" },
  { id: "app", label: "Apps and games" },
  { id: "code", label: "Code and build output" },
  { id: "system", label: "System and temp" },
  { id: "other", label: "Other files" },
  { id: "free", label: "Free space" },
];

function files(r: () => number, n: number, cat: string, ext: string, base: number, prefix: string): SpaceNode[] {
  return Array.from({ length: n }, (_, i) => {
    const label = `${prefix}-${String(i + 1).padStart(2, "0")}.${ext}`;
    return { id: label, label, value: Math.round(base * (0.15 + r() ** 2 * 3)), category: cat };
  });
}
function group(cat: string, count: number, size: number): SpaceNode {
  return { id: `__small_${cat}`, label: `${count.toLocaleString("en")} smaller files`, value: size, category: cat, count, kind: "group" };
}
function dir(label: string, children: SpaceNode[], extra: Partial<SpaceNode> = {}): SpaceNode {
  return { id: label, label, children, ...extra };
}
function folded(label: string, size: number, count: number, cat: string, extra: Partial<SpaceNode> = {}): SpaceNode {
  return { id: label, label, value: size, count, category: cat, kind: "dir", ...extra };
}
function countOf(n: SpaceNode): number {
  if (n.children) return n.children.reduce((s, c) => s + countOf(c), 0);
  return n.kind === "dir" || n.kind === "group" ? (n.count ?? 0) : n.kind ? 0 : 1;
}
function sizeOf(n: SpaceNode): number {
  return n.children ? n.children.reduce((s, c) => s + sizeOf(c), 0) : (n.value ?? 0);
}
function withCounts(n: SpaceNode): SpaceNode {
  if (!n.children) return n;
  const kids = n.children.map(withCounts);
  return { ...n, children: kids, count: kids.reduce((s, c) => s + countOf(c), 0) };
}

function project(r: () => number, name: string, buildKind: string, buildName: string, build: number, src: number): SpaceNode {
  const path = `${U}\\Projects\\${name}\\${buildName}`;
  mockBuildInfo.set(path, { size: build, lastUsed: Date.now() / 1000 - 86400 * (name === "game-prototype" ? 3 : 45) });
  return dir(name, [
    dir(buildName, [...files(r, 6, "code", "bin", build / 9, "chunk"), group("code", 18_420, build / 3)], { build: buildKind }),
    dir("src", [group("code", 412, src)]),
    folded("assets", src * 1.6, 88, "image"),
  ]);
}

function userFolder(r: () => number): SpaceNode {
  return dir("you", [
    dir("Videos", [dir("Holiday 2026", files(r, 12, "video", "mp4", 1.1 * GB, "clip")), ...files(r, 7, "video", "mkv", 2.2 * GB, "recording")]),
    dir("Pictures", [dir("Camera Roll", [...files(r, 6, "image", "heic", 40 * MB, "IMG"), group("image", 4_210, 9.6 * GB)]), folded("Screenshots", 820 * MB, 912, "image")]),
    dir("Music", [group("audio", 1_204, 5.4 * GB)]),
    dir("Projects", [
      project(r, "game-prototype", "Rust target/", "target", 6.8 * GB, 220 * MB),
      project(r, "ml-notebooks", "Python venv", ".venv", 3.6 * GB, 140 * MB),
      project(r, "weather-dashboard", "node_modules/", "node_modules", 1.3 * GB, 90 * MB),
      project(r, "notes-web", "node_modules/", "node_modules", 640 * MB, 40 * MB),
    ]),
    dir("Downloads", [...files(r, 8, "archive", "zip", 520 * MB, "archive"), ...files(r, 6, "archive", "exe", 180 * MB, "setup"), group("doc", 342, 1.1 * GB), group("archive", 96, 1.4 * GB)]),
    dir("Documents", [group("doc", 2_840, 3.2 * GB), folded("OneNote", 240 * MB, 31, "doc")]),
    dir("AppData", [
      dir("Local", [dir("Temp", [group("system", 9_210, 4.1 * GB)]), dir("Packages", [group("app", 30_400, 6.2 * GB)]), dir("Browser", [group("system", 4_100, 2.4 * GB)])]),
      dir("Roaming", [group("app", 8_200, 1.7 * GB)]),
    ]),
  ]);
}

function cDrive(r: () => number): SpaceNode {
  const used = withCounts(
    dir("C:", [
      dir("Users", [userFolder(r)]),
      dir("Windows", [dir("System32", [group("app", 18_400, 7.1 * GB)]), dir("WinSxS", [group("system", 61_000, 9.8 * GB)]), folded("Installer", 3.2 * GB, 410, "archive")]),
      { id: "pagefile.sys", label: "pagefile.sys", value: 12 * GB, category: "system" },
      { id: "hiberfil.sys", label: "hiberfil.sys", value: 6.4 * GB, category: "system" },
      dir("Program Files", [dir("Office", [group("app", 6_100, 3.4 * GB)]), folded("Photo Editor", 2.1 * GB, 1_810, "app"), folded("Browser", 640 * MB, 420, "app")]),
      dir("Games", [dir("Space Racer", files(r, 14, "app", "pak", 1.6 * GB, "data")), folded("Puzzle Garden", 3.8 * GB, 210, "app")]),
    ]),
  );
  return used;
}

let job: SpaceJob = { id: 0, status: "idle" };
let result: SpaceResult | null = null;
let cancelled = false;
let seq = 0;

async function walk(root: string) {
  const id = ++seq;
  cancelled = false;
  const isDrive = root === "C:\\";
  const r = rand(11);
  const tree = isDrive ? cDrive(r) : withCounts(userFolder(r));
  if (!isDrive) tree.label = tree.id = U;
  const bytes = sizeOf(tree);
  const files = countOf(tree);
  const dirs = Math.round(files / 9);
  const folders = isDrive
    ? ["C:\\Windows\\WinSxS", "C:\\Windows\\System32\\DriverStore", `${U}\\AppData\\Local\\Packages`, `${U}\\Videos\\Holiday 2026`, `${U}\\Projects\\game-prototype\\target\\debug\\deps`, "C:\\Program Files\\Office\\root"]
    : [`${U}\\AppData\\Local\\Packages`, `${U}\\Videos`, `${U}\\Projects\\weather-dashboard\\node_modules\\.pnpm`, `${U}\\Pictures\\Camera Roll`];
  const steps = 36;
  const t0 = Date.now();
  for (let i = 1; i <= steps; i++) {
    await sleep(90);
    if (id !== seq) return;
    if (cancelled) {
      job = { ...job, status: "cancelled" };
      return;
    }
    const f = i / steps;
    job = {
      id,
      status: "running",
      root,
      has_result: false,
      progress: {
        files: Math.round(files * f),
        dirs: Math.round(dirs * f),
        bytes: Math.round(bytes * f ** 1.2),
        current: folders[Math.floor(f * folders.length * 0.999)]!,
        phase: i === steps ? "arranging" : "walking",
        elapsed: (Date.now() - t0) / 1000,
      },
    };
  }
  const disk = isDrive ? { total: 476 * GB, used: bytes + 9.4 * GB, free: 476 * GB - bytes - 9.4 * GB } : null;
  if (disk) {
    tree.children!.push({ id: "__unseen", label: "Used, but not readable here", value: 9.4 * GB, category: "system", kind: "unseen" });
    tree.children!.push({ id: "__free", label: "Free space", value: disk.free, category: "free", kind: "free" });
  }
  result = {
    root,
    sep: "\\",
    tree,
    bytes,
    files,
    dirs,
    unreadable: isDrive ? 14 : 0,
    unreadable_examples: isDrive ? ["C:\\System Volume Information"] : [],
    cloud_only: { files: 312, bytes: 2.8 * GB },
    links_skipped: isDrive ? 9 : 2,
    other_drives: isDrive ? 1 : 0,
    other_drive_examples: isDrive ? [`${U}\\Google Drive`] : [],
    disk,
    categories: CATS,
    seconds: isDrive ? 38.4 : 6.2,
  };
  job = { ...job, status: "done", has_result: true };
}

function forget(path: string) {
  if (!result) return;
  const base = result.root.endsWith("\\") ? result.root : result.root + "\\";
  if (!path.startsWith(base)) return;
  const parts = path.slice(base.length).split("\\");
  const chain: SpaceNode[] = [result.tree];
  for (const p of parts) {
    const next = chain[chain.length - 1]!.children?.find((c) => c.id === p);
    if (!next) return;
    chain.push(next);
  }
  const gone = chain.pop()!;
  const parent = chain[chain.length - 1]!;
  parent.children = parent.children!.filter((c) => c !== gone);
  for (const n of chain) n.count = Math.max(0, (n.count ?? 0) - countOf(gone));
  result = { ...result, tree: { ...result.tree }, bytes: result.bytes - sizeOf(gone), files: result.files - countOf(gone) };
}

const ROOTS: SpaceRoot[] = [
  { path: "C:\\", label: "Drive C:", kind: "drive", total: 476 * GB, free: 210 * GB },
  { path: "D:\\", label: "Drive D:", kind: "drive", total: 931 * GB, free: 702 * GB },
  { path: U, label: "Your user folder", kind: "home" },
];

export const mockSpace: Pick<Api, "spaceRoots" | "spaceScan" | "spaceStatus" | "spaceResult" | "spaceCancel" | "spaceForget"> = {
  async spaceRoots() {
    return { roots: ROOTS };
  },
  async spaceScan(path) {
    if (!/^[A-Z]:\\/.test(path)) throw new Error("Choose a full folder path.");
    result = null;
    job = { id: seq + 1, status: "running", root: path, has_result: false, progress: { files: 0, dirs: 0, bytes: 0, current: path, phase: "walking", elapsed: 0 } };
    void walk(path.startsWith("D:") ? "C:\\" : path);
    return { job };
  },
  async spaceStatus() {
    return { job };
  },
  async spaceResult() {
    if (!result) throw new Error("No space map yet.");
    return result;
  },
  async spaceCancel() {
    cancelled = true;
  },
  async spaceForget(path) {
    forget(path);
  },
};
