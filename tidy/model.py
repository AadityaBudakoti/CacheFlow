"""Plain data types shared by the Tidy scanner, planner, executor and API."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class Fingerprint:
    """What a file looked like when scanned. Re-checked before every change."""

    size: int
    mtime_ns: int
    file_id: int
    volume: int

    def to_dict(self) -> dict[str, int]:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Fingerprint":
        return Fingerprint(int(d["size"]), int(d["mtime_ns"]), int(d["file_id"]), int(d["volume"]))


@dataclass
class FileRec:
    path: str
    name: str
    fp: Fingerprint
    in_target: bool
    # Folder depth below the scanned folder (0 = loose file in its root); -1 outside it.
    depth: int


@dataclass
class DupFile:
    path: str
    size: int
    mtime: float
    fp: Fingerprint
    in_target: bool
    # "keep" or "recycle" or "leave" (an outside copy left alone unless the user ticks it).
    action: Literal["keep", "recycle", "leave"]


@dataclass
class DupGroup:
    id: str
    size: int
    sha256: str
    files: list[DupFile]
    keeper_reason: str

    @property
    def recyclable_bytes(self) -> int:
        return self.size * sum(1 for f in self.files if f.action == "recycle")


@dataclass
class MoveItem:
    id: str
    src: str
    name: str
    category: str
    dest_dir: str
    dest_name: str
    size: int
    fp: Fingerprint
    renamed: bool


@dataclass
class Skipped:
    path: str
    reason: str


TIDY_MODES = ("both", "duplicates", "sort")


@dataclass
class Plan:
    id: str
    target: str
    searched_elsewhere: bool
    created_at: str
    groups: list[DupGroup] = field(default_factory=list)
    moves: list[MoveItem] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    # What the scan was asked to do: "both", "duplicates" (no sorting) or "sort" (no duplicate search).
    mode: str = "both"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "mode": self.mode,
            "target": self.target,
            "searched_elsewhere": self.searched_elsewhere,
            "created_at": self.created_at,
            "groups": [
                {
                    "id": g.id,
                    "size": g.size,
                    "sha256": g.sha256,
                    "keeper_reason": g.keeper_reason,
                    "files": [
                        {
                            "path": f.path,
                            "size": f.size,
                            "mtime": f.mtime,
                            "in_target": f.in_target,
                            "action": f.action,
                        }
                        for f in g.files
                    ],
                }
                for g in self.groups
            ],
            "moves": [
                {
                    "id": m.id,
                    "src": m.src,
                    "name": m.name,
                    "category": m.category,
                    "dest_dir": m.dest_dir,
                    "dest_name": m.dest_name,
                    "size": m.size,
                    "renamed": m.renamed,
                }
                for m in self.moves
            ],
            "skipped": [asdict(s) for s in self.skipped[:500]],
            "skipped_total": len(self.skipped),
            "stats": self.stats,
        }
