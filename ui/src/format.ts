// Byte formatting matches core/fs_utils.format_bytes (1024-based, "GB" labels).

const UNITS = ["B", "KB", "MB", "GB", "TB"] as const;

export function formatBytes(bytes: number | null | undefined): string {
  let v = Math.max(0, Number(bytes) || 0);
  for (const unit of UNITS) {
    if (v < 1024 || unit === "TB") return unit === "B" ? `${Math.round(v)} B` : `${v.toFixed(v >= 100 ? 0 : v >= 10 ? 1 : 2)} ${unit}`;
    v /= 1024;
  }
  return "0 B";
}

const INTL_UNIT = { B: "byte", KB: "kilobyte", MB: "megabyte", GB: "gigabyte", TB: "terabyte" } as const;

/** Value + Intl options for StatCard so a byte count animates in a sensible unit. */
export function bytesForStat(bytes: number): { value: number; format: Intl.NumberFormatOptions } {
  let v = Math.max(0, bytes || 0);
  let i = 0;
  while (v >= 1024 && i < UNITS.length - 1) {
    v /= 1024;
    i++;
  }
  const unit = UNITS[i] ?? "B";
  return {
    value: v,
    format: {
      style: "unit",
      unit: INTL_UNIT[unit],
      unitDisplay: "short",
      maximumFractionDigits: unit === "B" ? 0 : v >= 100 ? 0 : v >= 10 ? 1 : 2,
    },
  };
}

const nf = new Intl.NumberFormat();
export const formatCount = (n: number | null | undefined) => nf.format(Math.max(0, Number(n) || 0));

export function plural(n: number, one: string, many = one + "s") {
  return `${formatCount(n)} ${n === 1 ? one : many}`;
}

export function formatHours(h: number): string {
  if (h === 0) return "no age limit";
  if (h % 24 === 0) {
    const d = h / 24;
    return d === 1 ? "24 hours" : `${d} days`;
  }
  return `${h} hours`;
}

const dtf = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
export function formatDate(iso: string | number): string {
  const d = typeof iso === "number" ? new Date(iso * 1000) : new Date(iso);
  return Number.isNaN(d.getTime()) ? "—" : dtf.format(d);
}

const rtf = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
export function timeAgo(iso: string): string {
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const s = Math.round((t - Date.now()) / 1000);
  const abs = Math.abs(s);
  if (abs < 60) return rtf.format(s, "second");
  if (abs < 3600) return rtf.format(Math.round(s / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(s / 3600), "hour");
  return rtf.format(Math.round(s / 86400), "day");
}

/** Split a Windows/posix path into folder + leaf for two-line path cells. */
export function splitPath(p: string): { dir: string; leaf: string } {
  const i = Math.max(p.lastIndexOf("\\"), p.lastIndexOf("/"));
  return i < 0 ? { dir: "", leaf: p } : { dir: p.slice(0, i), leaf: p.slice(i + 1) };
}

/** One colour per cleanup group, shared by the Overview ring and the History chart. */
export const TIER_TONE: Record<number, "blue" | "orange" | "purple" | "teal"> = { 1: "blue", 2: "orange", 3: "purple", 4: "teal" };

export const TIER_TITLES: Record<number, { title: string; blurb: string }> = {
  1: { title: "Temp & Trash", blurb: "Safe to clear any time." },
  2: { title: "Windows caches", blurb: "System folders. Windows asks for permission." },
  3: { title: "Browser & app caches", blurb: "Logins and bookmarks stay. Close the app for the most space." },
  4: { title: "Developer caches", blurb: "Package downloads that tools fetch again when needed." },
};

/** Chart axis labels for values in MB: switch to GB from 1000 MB so "1000 MB" never shows. */
export function axisMB(v: number): string {
  if (v > 0 && v < 1) return `${Math.round(v * 1024)} KB`;
  if (v >= 1000) {
    const gb = v / 1024;
    return `${gb >= 10 ? Math.round(gb) : gb.toFixed(1)} GB`;
  }
  return `${Math.round(v)} MB`;
}
