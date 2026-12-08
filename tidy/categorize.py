"""Which category folder a loose file belongs in, and a destination name that never clashes."""

from __future__ import annotations

import os
from pathlib import Path

CATEGORY_ORDER: tuple[str, ...] = ("Documents", "Images", "Installers", "Archives", "Media", "Code & Data")

_EXT_GROUPS: dict[str, tuple[str, ...]] = {
    "Documents": (
        ".pdf", ".doc", ".docx", ".txt", ".rtf", ".odt", ".ods", ".odp", ".xls", ".xlsx",
        ".csv", ".ppt", ".pptx", ".md", ".epub", ".pages", ".numbers", ".key",
    ),
    "Images": (
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg", ".heic", ".heif",
        ".tif", ".tiff", ".ico", ".avif",
    ),
    "Installers": (".exe", ".msi", ".msix", ".msixbundle", ".appx", ".appxbundle", ".dmg", ".pkg", ".deb", ".rpm", ".appimage"),
    "Archives": (".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".iso"),
    "Media": (".mp4", ".mkv", ".mov", ".avi", ".webm", ".wmv", ".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".opus"),
    "Code & Data": (".json", ".xml", ".yaml", ".yml", ".sql", ".py", ".js", ".ts", ".html", ".css", ".ipynb"),
}

EXTENSION_MAP: dict[str, str] = {ext: cat for cat, exts in _EXT_GROUPS.items() for ext in exts}


def category_for(name: str) -> str | None:
    return EXTENSION_MAP.get(os.path.splitext(name)[1].lower())


def numbered(name: str, n: int) -> str:
    stem, ext = os.path.splitext(name)
    return f"{stem} ({n}){ext}"


def existing_names(dest_dir: Path) -> set[str]:
    """Lower-cased names already in a folder (Windows names are case-insensitive)."""
    try:
        return {e.lower() for e in os.listdir(dest_dir)} if dest_dir.is_dir() else set()
    except OSError:
        return set()


def free_name(name: str, existing: set[str], taken: set[str]) -> tuple[str, bool]:
    """First of name, name (1), name (2)… not on disk (`existing`) and not already planned
    (`taken`, updated in place). Returns (name, renamed)."""
    candidate, n = name, 0
    while candidate.lower() in existing or candidate.lower() in taken:
        n += 1
        candidate = numbered(name, n)
    taken.add(candidate.lower())
    return candidate, n > 0
