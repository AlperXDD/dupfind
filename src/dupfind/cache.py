"""Persistent digest cache so repeated scans skip files that have not changed."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS digests (
    path     TEXT PRIMARY KEY,
    size     INTEGER NOT NULL,
    mtime_ns INTEGER NOT NULL,
    digest   TEXT NOT NULL
)
"""


class DigestCache:
    """Maps a file path to its full-content digest, valid while size and mtime are unchanged.

    Safe to share between hashing threads. Use as a context manager, or call close()."""

    def __init__(self, location: str | Path) -> None:
        self._db = sqlite3.connect(str(location), check_same_thread=False)
        self._db.execute(_SCHEMA)
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0

    def get(self, path: Path, size: int, mtime_ns: int) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT digest FROM digests WHERE path = ? AND size = ? AND mtime_ns = ?",
                (str(path.resolve()), size, mtime_ns),
            ).fetchone()
            if row:
                self.hits += 1
                return row[0]
            self.misses += 1
            return None

    def put(self, path: Path, size: int, mtime_ns: int, digest: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO digests (path, size, mtime_ns, digest) VALUES (?, ?, ?, ?)",
                (str(path.resolve()), size, mtime_ns, digest),
            )

    def close(self) -> None:
        with self._lock:
            self._db.commit()
            self._db.close()

    def __enter__(self) -> DigestCache:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
