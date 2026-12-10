"""Strictly read-only scanner for Downloads and developer build folders."""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from core.config import (
    APP_INTERNAL_EXCLUDED_DIRS,
    INSTALLER_ARCHIVE_EXTENSIONS,
    SYSTEM_EXCLUDED_DIRS,
)
from core.fs_utils import (
    effective_timestamp,
    is_cloud_placeholder,
    is_reparse_or_symlink,
    to_display_path,
    to_long_path,
)

DEFAULT_STALE_DAYS = 30

AUDIT_SKIP_SUBDIRS: frozenset[str] = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".cargo",
        ".rustup",
        ".vscode",
        ".vscode-insiders",
        ".nuget",
        ".gradle",
        ".m2",
        ".cache",
        ".npm",
        ".pnpm-store",
        ".conda",
        "pictures",
        "music",
        "videos",
        "saved games",
        "contacts",
        "favorites",
        "links",
        "searches",
    }
)


@dataclass
class DownloadItem:
    """Metadata for a notable file inside Downloads."""

    name: str
    path: str
    size_bytes: int
    modified_ts: float
    age_days: int
    is_installer_or_archive: bool


@dataclass
class BuildArtifactItem:
    """Aggregated size summary for a validated project build/dependency folder."""

    kind: str
    path: str
    project_name: str
    size_bytes: int
    file_count: int
    modified_ts: float
    # Newest change in the build folder or its project's top-level files.
    last_used_ts: float = 0.0


@dataclass
class ReadOnlyAuditReport:
    """Read-only triage report for Downloads and developer build folders."""

    generated_at: str
    downloads_path: str
    roots_scanned: list[str]
    stale_days: int
    downloads_total_bytes: int = 0
    downloads_total_files: int = 0
    stale_installers_bytes: int = 0
    stale_installers: list[DownloadItem] = field(default_factory=list)
    largest_downloads: list[DownloadItem] = field(default_factory=list)
    total_build_bytes: int = 0
    build_artifacts: list[BuildArtifactItem] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Return a JSON-serializable dictionary representation."""
        return {
            "generated_at": self.generated_at,
            "downloads_path": self.downloads_path,
            "roots_scanned": list(self.roots_scanned),
            "stale_days": self.stale_days,
            "downloads_total_bytes": self.downloads_total_bytes,
            "downloads_total_files": self.downloads_total_files,
            "stale_installers_bytes": self.stale_installers_bytes,
            "stale_installers": [asdict(item) for item in self.stale_installers],
            "largest_downloads": [asdict(item) for item in self.largest_downloads],
            "total_build_bytes": self.total_build_bytes,
            "build_artifacts": [asdict(item) for item in self.build_artifacts],
        }


def _measure_subtree(root_long: str) -> tuple[int, int, float]:
    """Sum (total_bytes, file_count, latest_mtime) beneath root without following symlinks."""
    total_bytes = 0
    file_count = 0
    latest_ts = 0.0
    stack = [root_long]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_reparse_or_symlink(entry, st):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(to_long_path(entry.path))
                        else:
                            if not is_cloud_placeholder(st):
                                total_bytes += max(0, int(st.st_size))
                                file_count += 1
                                latest_ts = max(latest_ts, effective_timestamp(st))
                    except OSError:
                        continue
        except OSError:
            continue
    return (total_bytes, file_count, latest_ts)


def project_last_used(build_dir: Path, build_latest_ts: float) -> float:
    """Newest change across the build folder and its project's own top-level entries.

    node_modules changes on every install and a project's files on every edit; either
    means the project is in use.
    """
    latest = build_latest_ts
    try:
        with os.scandir(to_long_path(build_dir.parent)) as it:
            for entry in it:
                if os.path.normcase(entry.name) == os.path.normcase(build_dir.name):
                    continue
                try:
                    latest = max(latest, effective_timestamp(entry.stat(follow_symlinks=False)))
                except OSError:
                    continue
    except OSError:
        pass
    return latest


def _classify_build_dir(name: str, parent_dir: Path, entry_path: Path) -> str | None:
    """Validate sibling project markers before classifying a build/cache directory."""
    lower = name.lower()
    if lower == "target" and (parent_dir / "Cargo.toml").is_file():
        return "Rust target/"
    if lower == "node_modules" and (parent_dir / "package.json").is_file():
        return "node_modules/"
    if lower in (".venv", "venv") and (entry_path / "pyvenv.cfg").is_file():
        return "Python venv"
    if lower == "__pycache__":
        return "Python __pycache__"
    if lower == ".pytest_cache":
        return "pytest cache"
    if lower in ("bin", "obj"):
        try:
            if any(
                child.name.lower().endswith((".csproj", ".fsproj", ".vbproj"))
                for child in os.scandir(to_long_path(parent_dir))
                if child.is_file(follow_symlinks=False)
            ):
                return f".NET {lower}/"
        except OSError:
            return None
    return None


def scan_downloads_readonly(
    downloads_dir: Path,
    stale_days: int = DEFAULT_STALE_DAYS,
    top_n: int = 25,
    now_ts: float | None = None,
) -> tuple[int, int, int, list[DownloadItem], list[DownloadItem]]:
    """Inspect Downloads strictly read-only for old installers and largest files."""
    if not downloads_dir.is_dir():
        return (0, 0, 0, [], [])
    now = time.time() if now_ts is None else float(now_ts)
    stale_days = max(0, int(stale_days))
    total_bytes = 0
    total_files = 0
    items: list[DownloadItem] = []

    stack = [to_long_path(downloads_dir)]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as it:
                for entry in it:
                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_reparse_or_symlink(entry, st):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(to_long_path(entry.path))
                            continue
                    except OSError:
                        continue
                    if is_cloud_placeholder(st):
                        continue
                    size = max(0, int(st.st_size))
                    ts = effective_timestamp(st)
                    age_days = max(0, int((now - ts) // 86400))
                    ext = Path(entry.name).suffix.lower()
                    is_inst = ext in INSTALLER_ARCHIVE_EXTENSIONS
                    total_bytes += size
                    total_files += 1
                    items.append(
                        DownloadItem(
                            name=entry.name,
                            path=to_display_path(entry.path),
                            size_bytes=size,
                            modified_ts=ts,
                            age_days=age_days,
                            is_installer_or_archive=is_inst,
                        )
                    )
        except OSError:
            continue

    stale_installers = sorted(
        (i for i in items if i.is_installer_or_archive and i.age_days >= stale_days),
        key=lambda x: x.size_bytes,
        reverse=True,
    )
    stale_bytes = sum(i.size_bytes for i in stale_installers)
    largest = sorted(items, key=lambda x: x.size_bytes, reverse=True)[:top_n]
    return (total_bytes, total_files, stale_bytes, stale_installers[:top_n], largest)


def scan_build_artifacts_readonly(
    roots: list[Path],
    max_artifacts: int = 100,
) -> list[BuildArtifactItem]:
    """Scan workspace roots read-only for validated build/dependency directories."""
    artifacts: list[BuildArtifactItem] = []
    seen_roots: set[str] = set()

    for root in roots:
        if not root.is_dir():
            continue
        norm_root = os.path.normcase(os.path.abspath(str(root)))
        if norm_root in seen_roots:
            continue
        seen_roots.add(norm_root)

        stack = [to_long_path(root)]
        while stack:
            current = stack.pop()
            parent_display = Path(to_display_path(current))
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        try:
                            st = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if is_reparse_or_symlink(entry, st):
                            continue
                        try:
                            if not entry.is_dir(follow_symlinks=False):
                                continue
                        except OSError:
                            continue

                        lower = entry.name.lower()
                        if lower in SYSTEM_EXCLUDED_DIRS or lower in APP_INTERNAL_EXCLUDED_DIRS:
                            continue
                        if lower in AUDIT_SKIP_SUBDIRS:
                            continue

                        entry_display = Path(to_display_path(entry.path))
                        kind = _classify_build_dir(entry.name, parent_display, entry_display)
                        if kind is not None:
                            size_bytes, file_count, latest_ts = _measure_subtree(
                                to_long_path(entry.path)
                            )
                            artifacts.append(
                                BuildArtifactItem(
                                    kind=kind,
                                    path=str(entry_display),
                                    project_name=parent_display.name or str(parent_display),
                                    size_bytes=size_bytes,
                                    file_count=file_count,
                                    modified_ts=latest_ts or effective_timestamp(st),
                                    last_used_ts=project_last_used(
                                        entry_display, latest_ts or effective_timestamp(st)
                                    ),
                                )
                            )
                            # Stop descending inside already-aggregated build folders.
                            continue

                        stack.append(to_long_path(entry.path))
            except OSError:
                continue

    artifacts.sort(key=lambda item: item.size_bytes, reverse=True)
    return artifacts[:max_artifacts]


def run_readonly_audit(
    roots: list[Path] | None = None,
    downloads_dir: Path | None = None,
    stale_days: int = DEFAULT_STALE_DAYS,
    env: Mapping[str, str] | None = None,
    now_ts: float | None = None,
) -> ReadOnlyAuditReport:
    """Run the combined read-only Downloads and build-artifact audit."""
    environ = env if env is not None else os.environ
    user_profile = Path(environ.get("USERPROFILE") or str(Path.home()))
    dl_dir = downloads_dir if downloads_dir is not None else (user_profile / "Downloads")
    scan_roots = roots if roots is not None else [user_profile]

    dl_bytes, dl_files, stale_bytes, stale_list, largest_list = scan_downloads_readonly(
        dl_dir, stale_days=stale_days, now_ts=now_ts
    )
    artifacts = scan_build_artifacts_readonly(scan_roots)

    return ReadOnlyAuditReport(
        generated_at=datetime.now(timezone.utc).isoformat(),
        downloads_path=str(dl_dir),
        roots_scanned=[str(r) for r in scan_roots if r.exists()],
        stale_days=stale_days,
        downloads_total_bytes=dl_bytes,
        downloads_total_files=dl_files,
        stale_installers_bytes=stale_bytes,
        stale_installers=stale_list,
        largest_downloads=largest_list,
        total_build_bytes=sum(a.size_bytes for a in artifacts),
        build_artifacts=artifacts,
    )
