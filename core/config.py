"""Configuration constants, tier metadata, exclusions, and data schemas."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

# "tool_prune": a hard-linked package store cleaned by its own tool (see core/tools.py).
TargetKind = Literal["directory", "recycle_bin", "glob_files", "tool_prune"]

DEFAULT_AGE_HOURS = 24
AGE_PRESETS_HOURS: tuple[int, ...] = (24, 48, 168, 720, 0)

TIER_LABELS: dict[int, str] = {
    1: "Tier 1 — Core Temp & Trash",
    2: "Tier 2 — Windows & System Caches",
    3: "Tier 3 — Browser, App & GPU Caches",
    4: "Tier 4 — Developer & Package Caches",
}

# Directories pruned during the user-data machine sweep so OS/app assets never inflate counts.
SYSTEM_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        "windows",
        "program files",
        "program files (x86)",
        "programdata",
        "$recycle.bin",
        "system volume information",
        "recovery",
        "perflogs",
        "msocache",
        "config.msi",
        "documents and settings",
        "onedrivetemp",
        "$windows.~bt",
        "$windows.~ws",
    }
)

APP_INTERNAL_EXCLUDED_DIRS: frozenset[str] = frozenset({"appdata"})

DEV_INTERNAL_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {
        ".git",
        "node_modules",
        "target",
        ".venv",
        "venv",
        "__pycache__",
        ".cargo",
        ".nuget",
        ".gradle",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".tox",
    }
)

# Extensions classified in the user-data baseline sweep.
MEDIA_EXTENSIONS: dict[str, str] = {
    # Images
    ".jpg": "images",
    ".jpeg": "images",
    ".png": "images",
    ".webp": "images",
    ".gif": "images",
    ".bmp": "images",
    ".heic": "images",
    ".heif": "images",
    ".svg": "images",
    ".tiff": "images",
    ".tif": "images",
    ".raw": "images",
    ".cr2": "images",
    ".nef": "images",
    ".arw": "images",
    ".avif": "images",
    ".ico": "images",
    # Audio
    ".mp3": "audio",
    ".wav": "audio",
    ".flac": "audio",
    ".aac": "audio",
    ".ogg": "audio",
    ".m4a": "audio",
    ".wma": "audio",
    ".opus": "audio",
    # Video
    ".mp4": "video",
    ".mkv": "video",
    ".mov": "video",
    ".avi": "video",
    ".webm": "video",
    ".wmv": "video",
    ".flv": "video",
    ".m4v": "video",
    # Documents
    ".pdf": "documents",
    ".doc": "documents",
    ".docx": "documents",
    ".xls": "documents",
    ".xlsx": "documents",
    ".ppt": "documents",
    ".pptx": "documents",
    ".txt": "documents",
    ".md": "documents",
    ".csv": "documents",
    # Archives & Installers
    ".zip": "archives",
    ".7z": "archives",
    ".rar": "archives",
    ".tar": "archives",
    ".gz": "archives",
    ".iso": "archives",
    ".exe": "archives",
    ".msi": "archives",
}

INSTALLER_ARCHIVE_EXTENSIONS: frozenset[str] = frozenset(
    {".exe", ".msi", ".msix", ".iso", ".zip", ".7z", ".rar", ".tar", ".gz", ".xz"}
)

ENV_SAMPLE_SUFFIXES: frozenset[str] = frozenset({".example", ".sample", ".template", ".dist"})

LARGE_FILE_THRESHOLD_BYTES = 100 * 1024 * 1024  # 100 MB


@dataclass(frozen=True)
class TargetDefinition:
    """Immutable allowlisted definition for a cleanable cache or temp target."""

    id: str
    name: str
    tier: int
    description: str
    kind: TargetKind
    paths: tuple[Path, ...] = field(default_factory=tuple)
    file_globs: tuple[str, ...] = field(default_factory=tuple)
    requires_admin: bool = False
    respect_age_filter: bool = False
    default_selected: bool = False
    app_label: str | None = None
    process_names: tuple[str, ...] = field(default_factory=tuple)
    # tool_prune only: executable name, fixed arguments, and fallback install locations.
    tool: str | None = None
    tool_args: tuple[str, ...] = field(default_factory=tuple)
    tool_candidates: tuple[Path, ...] = field(default_factory=tuple)
    # Run the tool once per store, from that store's drive (pnpm resolves its store from
    # the working directory's drive).
    tool_per_path: bool = False


def is_real_env_filename(filename: str) -> bool:
    """Return True for `.env` or `.env.<name>` files excluding example templates."""
    lower = filename.lower()
    if lower == ".env":
        return True
    if not lower.startswith(".env."):
        return False
    return not any(lower.endswith(suffix) for suffix in ENV_SAMPLE_SUFFIXES)
