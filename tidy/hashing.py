"""Exact duplicate detection: size -> 8 KB head/tail sample -> full SHA-256.

Files are only ever opened read-only. Results are cached by (volume, file id) together with
size and modification time, so a later scan only re-reads files that changed.
"""

from __future__ import annotations

import hashlib
import os
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field

from core.fs_utils import to_long_path
from tidy.journal import TidyStore
from tidy.model import Fingerprint
from tidy.walker import Cancelled, LightFile

SAMPLE_BYTES = 4096
CHUNK = 1024 * 1024


def fingerprint(path: str) -> Fingerprint:
    """Full identity of a file: on Windows os.stat fills the NTFS file index and volume serial."""
    st = os.stat(to_long_path(path), follow_symlinks=False)
    return Fingerprint(int(st.st_size), int(st.st_mtime_ns), int(st.st_ino), int(st.st_dev))


def sample_hash(path: str, size: int) -> str:
    h = hashlib.blake2b(digest_size=16)
    h.update(size.to_bytes(8, "little"))
    with open(to_long_path(path), "rb") as f:
        h.update(f.read(SAMPLE_BYTES))
        if size > SAMPLE_BYTES:
            f.seek(max(SAMPLE_BYTES, size - SAMPLE_BYTES))
            h.update(f.read(SAMPLE_BYTES))
    return h.hexdigest()


def full_hash(
    path: str,
    cancel: threading.Event | None = None,
    on_bytes: Callable[[int], None] | None = None,
) -> str:
    h = hashlib.sha256()
    with open(to_long_path(path), "rb") as f:
        while True:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            chunk = f.read(CHUNK)
            if not chunk:
                break
            h.update(chunk)
            if on_bytes:
                on_bytes(len(chunk))
    return h.hexdigest()


@dataclass
class Candidate:
    file: LightFile
    fp: Fingerprint
    sample: str | None = None
    sha256: str | None = None


@dataclass
class HashProgress:
    phase: str = "matching"
    files_total: int = 0
    files_done: int = 0
    bytes_total: int = 0
    bytes_done: int = 0
    cache_hits: int = 0
    unreadable: list[tuple[str, str]] = field(default_factory=list)


def find_duplicate_sets(
    files: list[LightFile],
    store: TidyStore,
    progress: HashProgress,
    cancel: threading.Event | None = None,
    on_progress: Callable[[], None] | None = None,
) -> list[list[Candidate]]:
    """Groups of byte-identical files where at least one copy is inside the target."""

    # 1. Size groups that include a target file.
    by_size: dict[int, list[LightFile]] = defaultdict(list)
    for f in files:
        by_size[f.size].append(f)
    sized = [g for g in by_size.values() if len(g) > 1 and any(f.in_target for f in g)]

    # 2. Real identity, so hard links of one file (same id) aren't counted as copies.
    progress.phase = "matching"
    cands: list[Candidate] = []
    for group in sized:
        seen: set[tuple[int, int]] = set()
        # Target copies first so a hard link pair keeps the in-target name.
        for f in sorted(group, key=lambda x: not x.in_target):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            try:
                fp = fingerprint(f.path)
            except OSError as exc:
                progress.unreadable.append((f.path, _why(exc)))
                continue
            key = (fp.volume, fp.file_id)
            if fp.file_id and key in seen:
                continue
            seen.add(key)
            cands.append(Candidate(f, fp))

    cached = store.cached_hashes(c.fp for c in cands)
    for c in cands:
        hit = cached.get(c.fp)
        if hit:
            c.sample, c.sha256 = hit

    # 3. Head/tail sample for anything not cached.
    progress.phase = "sampling"
    need_sample = [c for c in cands if c.sample is None]
    progress.files_total = len(need_sample)
    progress.files_done = 0
    fresh_samples: list[tuple[Fingerprint, str | None, str | None]] = []
    for c in need_sample:
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        try:
            c.sample = sample_hash(c.file.path, c.file.size)
            fresh_samples.append((c.fp, c.sample, None))
        except OSError as exc:
            progress.unreadable.append((c.file.path, _why(exc)))
        progress.files_done += 1
        if on_progress and progress.files_done % 50 == 0:
            on_progress()
    store.store_hashes(fresh_samples)

    by_sample: dict[tuple[int, str], list[Candidate]] = defaultdict(list)
    for c in cands:
        if c.sample is not None:
            by_sample[(c.file.size, c.sample)].append(c)
    sampled = [g for g in by_sample.values() if len(g) > 1 and any(c.file.in_target for c in g)]

    # 4. Full SHA-256 where still needed.
    progress.phase = "hashing"
    need_full = [c for g in sampled for c in g if c.sha256 is None]
    progress.cache_hits = sum(1 for g in sampled for c in g if c.sha256 is not None)
    progress.files_total = len(need_full)
    progress.files_done = 0
    progress.bytes_total = sum(c.file.size for c in need_full)
    progress.bytes_done = 0

    def tick(n: int) -> None:
        progress.bytes_done += n
        if on_progress and progress.bytes_done % (64 * CHUNK) < n:
            on_progress()

    fresh_full: list[tuple[Fingerprint, str | None, str | None]] = []
    for c in need_full:
        try:
            c.sha256 = full_hash(c.file.path, cancel, tick)
            # Re-stat: a file that changed while being read gets no cached hash and no match.
            if fingerprint(c.file.path) != c.fp:
                c.sha256 = None
                progress.unreadable.append((c.file.path, "changed while being read"))
            else:
                fresh_full.append((c.fp, c.sample, c.sha256))
        except OSError as exc:
            progress.unreadable.append((c.file.path, _why(exc)))
        progress.files_done += 1
        if on_progress:
            on_progress()
    store.store_hashes(fresh_full)

    by_sha: dict[str, list[Candidate]] = defaultdict(list)
    for g in sampled:
        for c in g:
            if c.sha256:
                by_sha[c.sha256].append(c)
    return [g for g in by_sha.values() if len(g) > 1 and any(c.file.in_target for c in g)]


def _why(exc: OSError) -> str:
    if isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33):
        return "in use or access denied"
    if isinstance(exc, FileNotFoundError):
        return "disappeared during the scan"
    return f"unreadable ({exc.strerror or exc.__class__.__name__})"
