// Original line icons, 20px grid, 1.6 stroke. Decorative unless given a label.
import { useId, type SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };
const base = (size = 18): SVGProps<SVGSVGElement> => ({
  width: size,
  height: size,
  viewBox: "0 0 20 20",
  fill: "none",
  stroke: "currentColor",
  strokeWidth: 1.6,
  strokeLinecap: "round",
  strokeLinejoin: "round",
  "aria-hidden": true,
  focusable: false,
});

export function LogoMark({ size = 30 }: { size?: number }) {
  const gid = "cf-logo" + useId().replace(/[^a-zA-Z0-9_-]/g, "");
  return (
  <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
    <defs>
      <linearGradient id={gid} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor="#38b6ff" />
        <stop offset="1" stopColor="#0a5cff" />
      </linearGradient>
    </defs>
    <rect width="32" height="32" rx="8" fill={`url(#${gid})`} />
    <g stroke="#fff" strokeWidth="2.4" fill="none" strokeLinecap="round">
      <path d="M9 12c3-3 11-3 14 0" />
      <path d="M8 17c4-3 12-3 16 0" />
      <path d="M10 22c3-2 9-2 12 0" />
    </g>
  </svg>
  );
}

export const IconRefresh = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M16 10a6 6 0 1 1-1.8-4.3" /><path d="M16 3.5v3.2h-3.2" /></svg>
);
export const IconDesktop = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="3.5" width="14" height="9.5" rx="1.6" /><path d="M7.5 16.5h5" /><path d="M10 13v3.5" /></svg>
);
export const IconPower = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M10 3v6.5" /><path d="M6.2 5.6a6 6 0 1 0 7.6 0" /></svg>
);
export const IconBroom = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M13.5 3 9.2 9.6" /><path d="M6.4 9.2l5.3 3.3-1.6 4.5c-2.6-.4-5-2-6.5-4.2z" /><path d="M7.4 14.6l1.2-2.2" /></svg>
);
export const IconShield = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M10 2.8 4.5 5v4.6c0 3.4 2.3 6.2 5.5 7.6 3.2-1.4 5.5-4.2 5.5-7.6V5z" /><path d="m7.6 10 1.7 1.7 3.2-3.3" /></svg>
);
export const IconLock = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="4.5" y="9" width="11" height="8" rx="2" /><path d="M7 9V6.8a3 3 0 0 1 6 0V9" /></svg>
);
export const IconClock = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="10" cy="10" r="7" /><path d="M10 6.2V10l2.6 1.6" /></svg>
);
export const IconFolder = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M2.8 6.2c0-1 .8-1.7 1.7-1.7h3.2l1.6 1.8h6.2c1 0 1.7.7 1.7 1.7v6.6c0 1-.8 1.7-1.7 1.7H4.5c-1 0-1.7-.8-1.7-1.7z" /></svg>
);
export const IconReveal = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M11 4h5v5" /><path d="M16 4l-7 7" /><path d="M14 11.5V15a1.5 1.5 0 0 1-1.5 1.5H5A1.5 1.5 0 0 1 3.5 15V7.5A1.5 1.5 0 0 1 5 6h3.5" /></svg>
);
export const IconWarning = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M10 3.2 2.8 16h14.4z" /><path d="M10 8v3.6" /><path d="M10 13.9v.1" /></svg>
);
export const IconCheck = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="m4.5 10.5 3.5 3.5 7.5-8" /></svg>
);
export const IconSearch = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="9" cy="9" r="5.2" /><path d="m13 13 3.5 3.5" /></svg>
);
export const IconSun = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="10" cy="10" r="3.2" /><path d="M10 2.5v1.6M10 15.9v1.6M2.5 10h1.6M15.9 10h1.6M4.7 4.7l1.1 1.1M14.2 14.2l1.1 1.1M4.7 15.3l1.1-1.1M14.2 5.8l1.1-1.1" /></svg>
);
export const IconMoon = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M15.8 12.3A6.5 6.5 0 0 1 7.7 4.2a6.5 6.5 0 1 0 8.1 8.1z" /></svg>
);
export const IconAuto = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="10" cy="10" r="6.5" /><path d="M10 3.5v13" /><path d="M10 3.5a6.5 6.5 0 0 1 0 13z" fill="currentColor" stroke="none" /></svg>
);
export const IconChevron = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="m7.5 5 5 5-5 5" /></svg>
);
export const IconTrash = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M4 5.5h12" /><path d="M8 5.5V4h4v1.5" /><path d="M5.5 5.5l.8 10.2c.1.8.7 1.3 1.5 1.3h4.4c.8 0 1.4-.5 1.5-1.3l.8-10.2" /><path d="M8.5 8.5v5.5M11.5 8.5v5.5" /></svg>
);
export const IconUndo = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M7 5 3.5 8.5 7 12" /><path d="M3.5 8.5H12a4.5 4.5 0 0 1 0 9H9" /></svg>
);
export const IconCopies = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="6.5" y="6.5" width="9.5" height="10.5" rx="2" /><path d="M13.5 6.5V5a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v7a2 2 0 0 0 2 2h.5" /></svg>
);
export const IconSort = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M3 6.5h5.5l1.5 2H17v7.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 3 16z" /><path d="M10 3v6.5M7.8 7.3 10 9.5l2.2-2.2" /></svg>
);
export const IconDoc = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M5.5 2.8h6l3.5 3.5v10a1.5 1.5 0 0 1-1.5 1.5h-8A1.5 1.5 0 0 1 4 16.3V4.3a1.5 1.5 0 0 1 1.5-1.5z" /><path d="M11.5 2.8v3.5H15M7 10.5h6M7 13.5h4" /></svg>
);
export const IconImage = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="4" width="14" height="12" rx="2" /><circle cx="7.5" cy="8.3" r="1.4" /><path d="m3.5 14 4-3.8 3 2.8 2.3-2 3.7 3.3" /></svg>
);
export const IconInstaller = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="11.5" width="14" height="5" rx="1.5" /><path d="M10 3v7.5M7 7.8l3 2.9 3-2.9" /><path d="M13.5 14h.01" /></svg>
);
export const IconArchive = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="3.5" width="14" height="4" rx="1.2" /><path d="M4.5 7.5V15a1.5 1.5 0 0 0 1.5 1.5h8a1.5 1.5 0 0 0 1.5-1.5V7.5" /><path d="M8.5 10.5h3" /></svg>
);
export const IconMedia = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="4" width="14" height="12" rx="2" /><path d="m8.5 7.5 4 2.5-4 2.5z" /></svg>
);
export const IconCode = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M7 6 3 10l4 4M13 6l4 4-4 4M11 4.5 9 15.5" /></svg>
);
export const IconArrowRight = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M4 10h12M11.5 5.5 16 10l-4.5 4.5" /></svg>
);
export const IconInfo = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="10" cy="10" r="7" /><path d="M10 9v4.5" /><path d="M10 6.4v.1" /></svg>
);
