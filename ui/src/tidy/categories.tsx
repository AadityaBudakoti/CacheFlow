import type { ReactNode } from "react";
import type { Tone } from "@lib/core";
import { IconArchive, IconCode, IconDoc, IconImage, IconInstaller, IconMedia } from "../components/icons";

export const CATEGORIES: { id: string; tone: Tone; icon: (size?: number) => ReactNode }[] = [
  { id: "Documents", tone: "blue", icon: (s) => <IconDoc size={s} /> },
  { id: "Images", tone: "pink", icon: (s) => <IconImage size={s} /> },
  { id: "Installers", tone: "orange", icon: (s) => <IconInstaller size={s} /> },
  { id: "Archives", tone: "yellow", icon: (s) => <IconArchive size={s} /> },
  { id: "Media", tone: "purple", icon: (s) => <IconMedia size={s} /> },
  { id: "Code & Data", tone: "teal", icon: (s) => <IconCode size={s} /> },
];

export const categoryMeta = (id: string) => CATEGORIES.find((c) => c.id === id) ?? CATEGORIES[0]!;
