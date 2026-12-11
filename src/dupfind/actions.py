"""Act on duplicate groups: replace copies with hard links, or delete them.

Every action re-compares the file byte for byte with the kept copy right before touching it,
so a file that changed after the scan is left alone.
"""

from __future__ import annotations

import filecmp
import os
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .scan import DuplicateGroup

KEEP_RULES = ("first", "oldest", "newest", "shortest")


@dataclass(frozen=True)
class Outcome:
    path: Path
    kept: Path
    action: str  # "link" | "delete"
    done: bool
    error: str | None = None
    size: int = 0


def choose_keeper(group: DuplicateGroup, keep: str = "first") -> Path:
    """Which copy survives: first by path, oldest/newest by mtime, or the shortest path."""
    if keep == "first":
        return group.paths[0]
    if keep == "shortest":
        return min(group.paths, key=lambda p: (len(str(p)), str(p)))
    if keep in ("oldest", "newest"):
        # paths are sorted, and min/max return the first of equal items: ties go to the first path
        pick = min if keep == "oldest" else max
        return pick(group.paths, key=lambda p: p.stat().st_mtime_ns)
    raise ValueError(f"keep must be one of {', '.join(KEEP_RULES)}")


def _same(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    if (sa.st_dev, sa.st_ino) == (sb.st_dev, sb.st_ino):
        return False  # already one file; nothing to reclaim
    return sa.st_size == sb.st_size and filecmp.cmp(a, b, shallow=False)


def _link(dup: Path, keeper: Path) -> None:
    tmp = dup.with_name(f".{dup.name}.dupfind-tmp")
    os.link(keeper, tmp)
    try:
        os.replace(tmp, dup)  # atomic: the duplicate is never missing
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def apply(
    groups: Iterable[DuplicateGroup], action: str, keep: str = "first", *, dry_run: bool = True
) -> list[Outcome]:
    """Replace (``"link"``) or remove (``"delete"``) every copy except the keeper.

    With `dry_run` (the default) nothing is changed and each outcome says what would happen.
    """
    if action not in ("link", "delete"):
        raise ValueError("action must be 'link' or 'delete'")
    outcomes: list[Outcome] = []
    for group in groups:
        keeper = choose_keeper(group, keep)
        for dup in group.paths:
            if dup == keeper:
                continue
            if not _same(dup, keeper):
                outcomes.append(
                    Outcome(dup, keeper, action, False, "changed since the scan or already linked")
                )
                continue
            if dry_run:
                outcomes.append(Outcome(dup, keeper, action, False, size=group.size))
                continue
            try:
                if action == "link":
                    _link(dup, keeper)
                else:
                    dup.unlink()
            except OSError as exc:
                outcomes.append(Outcome(dup, keeper, action, False, exc.strerror or str(exc)))
                continue
            outcomes.append(Outcome(dup, keeper, action, True, size=group.size))
    return outcomes
