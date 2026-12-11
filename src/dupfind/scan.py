"""Find duplicate files in three passes: size -> head hash -> full hash."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import threading
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .cache import DigestCache

CHUNK = 1 << 16
HEAD_BYTES = 4096


@dataclass
class ScanStats:
    files_seen: int = 0
    bytes_hashed: int = 0
    skipped: list[tuple[Path, str]] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def add_hashed(self, n: int) -> None:
        with self._lock:
            self.bytes_hashed += n

    def skip(self, path: Path, reason: str) -> None:
        with self._lock:
            self.skipped.append((path, reason))


@dataclass(frozen=True)
class DuplicateGroup:
    size: int
    digest: str
    paths: tuple[Path, ...]

    @property
    def wasted(self) -> int:
        return self.size * (len(self.paths) - 1)


def _excluded(path: Path, root: Path | str, patterns: list[str]) -> bool:
    r"""A pattern without '/' matches the name (``*.tmp``, ``node_modules``); one with '/'
    matches the path, relative to the scanned root or as given (``build/*``, ``photos/raw``).

    >>> _excluded(Path("src/build/out/a.o"), "src", ["build/*"])
    True
    >>> _excluded(Path("src/lib/build.py"), "src", ["build/*"])
    False
    >>> _excluded(Path("src/cache"), "src", ["src/cache"])
    True
    """
    name = path.name
    full = path.as_posix()
    try:
        rel = path.relative_to(root).as_posix()
    except ValueError:
        rel = full
    for p in patterns:
        if "/" in p:
            if fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(full, p):
                return True
        elif fnmatch.fnmatch(name, p):
            return True
    return False


def iter_files(
    roots: Iterable[Path],
    *,
    min_size: int = 1,
    exclude: Iterable[str] = (),
    follow_links: bool = False,
    stats: ScanStats | None = None,
) -> Iterator[tuple[Path, int]]:
    """Yield (path, size) for regular files, de-duplicating hard links / repeated roots."""
    patterns = [p.replace("\\", "/").rstrip("/") for p in exclude]
    seen_inodes: set[tuple[int, int]] = set()
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root, followlinks=follow_links):
            dirnames[:] = sorted(d for d in dirnames if not _excluded(Path(dirpath, d), root, patterns))
            for name in sorted(filenames):
                path = Path(dirpath, name)
                if _excluded(path, root, patterns):
                    continue
                try:
                    st = path.stat() if follow_links else path.lstat()
                except OSError as exc:
                    if stats:
                        stats.skip(path, exc.strerror or str(exc))
                    continue
                if not path.is_file() or (path.is_symlink() and not follow_links):
                    continue
                key = (st.st_dev, st.st_ino)
                if st.st_ino and key in seen_inodes:
                    continue
                seen_inodes.add(key)
                if stats:
                    stats.files_seen += 1
                if st.st_size >= min_size:
                    yield path, st.st_size


def _hash(path: Path, limit: int | None, stats: ScanStats | None) -> str | None:
    h = hashlib.blake2b(digest_size=20)
    remaining = limit
    try:
        with open(path, "rb") as fh:
            while remaining is None or remaining > 0:
                chunk = fh.read(CHUNK if remaining is None else min(CHUNK, remaining))
                if not chunk:
                    break
                h.update(chunk)
                if stats:
                    stats.add_hashed(len(chunk))
                if remaining is not None:
                    remaining -= len(chunk)
    except OSError as exc:
        if stats:
            stats.skip(path, exc.strerror or str(exc))
        return None
    return h.hexdigest()


def _refine(
    groups: Iterable[list[Path]], key: Callable[[Path], str | None], pool: ThreadPoolExecutor | None
) -> list[list[Path]]:
    out: list[list[Path]] = []
    for group in groups:
        keys = pool.map(key, group) if pool else map(key, group)
        buckets: dict[str, list[Path]] = defaultdict(list)
        for p, k in zip(group, keys):
            if k is not None:
                buckets[k].append(p)
        out.extend(b for b in buckets.values() if len(b) > 1)
    return out


def _full_digest(path: Path, stats: ScanStats | None, cache: DigestCache | None) -> str | None:
    if cache is None:
        return _hash(path, None, stats)
    try:
        st = path.stat()
    except OSError as exc:
        if stats:
            stats.skip(path, exc.strerror or str(exc))
        return None
    digest = cache.get(path, st.st_size, st.st_mtime_ns)
    if digest is None:
        digest = _hash(path, None, stats)
        if digest is not None:
            cache.put(path, st.st_size, st.st_mtime_ns, digest)
    return digest


def find_duplicates(
    files: Iterable[tuple[Path, int]],
    stats: ScanStats | None = None,
    *,
    jobs: int = 1,
    cache: DigestCache | None = None,
) -> list[DuplicateGroup]:
    """Group files by identical content.

    `jobs` > 1 hashes files in a thread pool (hashlib releases the GIL on large reads, so this
    helps on SSDs and network drives). `cache` reuses full digests from earlier scans."""
    by_size: dict[int, list[Path]] = defaultdict(list)
    for path, size in files:
        by_size[size].append(path)

    pool = ThreadPoolExecutor(max_workers=jobs) if jobs > 1 else None
    try:
        result: list[DuplicateGroup] = []
        for size, paths in by_size.items():
            if len(paths) < 2:
                continue
            candidates = [paths]
            if size > HEAD_BYTES:
                candidates = _refine(candidates, lambda p: _hash(p, HEAD_BYTES, stats), pool)
            digests: dict[Path, str] = {}

            def full(p: Path) -> str | None:
                d = _full_digest(p, stats, cache)
                if d:
                    digests[p] = d  # noqa: B023 - used before the loop moves on
                return d

            for group in _refine(candidates, full, pool):
                result.append(DuplicateGroup(size, digests[group[0]], tuple(sorted(group))))
    finally:
        if pool:
            pool.shutdown()
    result.sort(key=lambda g: (-g.wasted, str(g.paths[0])))
    return result


def missing_from(
    target: Path,
    roots: Iterable[Path],
    *,
    stats: ScanStats | None = None,
    jobs: int = 1,
    cache: DigestCache | None = None,
    **walk_options: Any,
) -> list[Path]:
    """Files under `roots` with no identical copy anywhere under `target`.

    "Which photos on the phone aren't in the backup yet?" Only files whose size matches some
    other file are hashed, so a big backup costs little. A hard link into `target` counts as a
    copy (the target is walked first, so the link is recognised as a file already seen).
    """
    target_dir = Path(target).resolve()

    def inside(path: Path) -> bool:
        resolved = path.resolve()
        return resolved == target_dir or target_dir in resolved.parents

    files = list(iter_files([target, *roots], stats=stats, **walk_options))
    covered: set[Path] = set()
    for group in find_duplicates(files, stats, jobs=jobs, cache=cache):
        if any(inside(p) for p in group.paths):
            covered.update(group.paths)
    return sorted(p for p, _ in files if p not in covered and not inside(p))
