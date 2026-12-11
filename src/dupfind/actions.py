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


def _inside(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
    except ValueError:
        return False
    return True


def _mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None


def choose_keeper(group: DuplicateGroup, keep: str = "first", prefer: Iterable[Path] = ()) -> Path:
    """Which copy survives: first by path, oldest/newest by mtime, or the shortest path.

    Copies inside a `prefer` folder win over all others; `keep` then picks among them, so
    ``prefer=[Path("Photos")]`` keeps the copy in Photos and lets the one in Downloads go.
    """
    if keep not in KEEP_RULES:
        raise ValueError(f"keep must be one of {', '.join(KEEP_RULES)}")
    folders = [Path(f) for f in prefer]
    paths = [p for p in group.paths if any(_inside(p, f) for f in folders)] or list(group.paths)
    if keep == "first":
        return paths[0]
    if keep == "shortest":
        return min(paths, key=lambda p: (len(str(p)), str(p)))
    # paths are sorted, and min/max return the first of equal items: ties go to the first path.
    # A file that vanished since the scan can't be the keeper.
    dated = [(m, p) for p in paths if (m := _mtime(p)) is not None] or [(0, p) for p in paths]
    pick = min if keep == "oldest" else max
    return pick(dated, key=lambda mp: mp[0])[1]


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
    groups: Iterable[DuplicateGroup],
    action: str,
    keep: str = "first",
    *,
    dry_run: bool = True,
    prefer: Iterable[Path] = (),
) -> list[Outcome]:
    """Replace (``"link"``) or remove (``"delete"``) every copy except the keeper.

    With `dry_run` (the default) nothing is changed and each outcome says what would happen.
    """
    if action not in ("link", "delete"):
        raise ValueError("action must be 'link' or 'delete'")
    outcomes: list[Outcome] = []
    folders = list(prefer)
    for group in groups:
        keeper = choose_keeper(group, keep, folders)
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
