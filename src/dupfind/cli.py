"""dupfind command line. Read-only: it reports, it never deletes."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from . import __version__
from .actions import KEEP_RULES, apply
from .cache import DigestCache
from .scan import ScanStats, find_duplicates, iter_files, missing_from

_UNITS = ("B", "KiB", "MiB", "GiB", "TiB")


def human(n: float) -> str:
    for unit in _UNITS:
        if n < 1024 or unit == _UNITS[-1]:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"  # pragma: no cover


def parse_size(text: str) -> int:
    text = text.strip().upper().removesuffix("B").removesuffix("I")
    mult = {"K": 1024, "M": 1024**2, "G": 1024**3}.get(text[-1:], 1)
    number = text[:-1] if text[-1:] in "KMG" else text
    try:
        size = int(float(number) * mult)
    except (ValueError, OverflowError):  # "abc", "nan", "inf"
        raise argparse.ArgumentTypeError(f"invalid size {text!r}") from None
    if size < 0:
        raise argparse.ArgumentTypeError(f"size can't be negative: {text!r}")
    return size


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    out = out or sys.stdout
    p = argparse.ArgumentParser(prog="dupfind", description="Find duplicate files by content (read-only).")
    p.add_argument("paths", nargs="*", default=["."])
    p.add_argument(
        "--min-size", type=parse_size, default=1, help="ignore smaller files, e.g. 10k, 1M (default: 1)"
    )
    p.add_argument(
        "-x",
        "--exclude",
        action="append",
        default=[],
        help="skip names matching a glob, or paths if it has a '/': '*.tmp', 'build/*' (repeatable)",
    )
    p.add_argument("-L", "--follow-links", action="store_true")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=min(8, os.cpu_count() or 1),
        help="files to hash in parallel (default: CPU count, max 8)",
    )
    p.add_argument("--cache", metavar="FILE", help="SQLite file to reuse digests between runs")
    p.add_argument(
        "--not-in",
        metavar="DIR",
        type=Path,
        help="instead of duplicates, list files with no identical copy under DIR (e.g. not backed up)",
    )
    act = p.add_mutually_exclusive_group()
    act.add_argument(
        "--hardlink", action="store_true", help="replace copies with hard links to the kept file"
    )
    act.add_argument("--delete", action="store_true", help="delete copies, keeping one file per group")
    p.add_argument("--keep", choices=KEEP_RULES, default="first", help="which copy to keep (default: first)")
    p.add_argument(
        "--prefer",
        metavar="DIR",
        action="append",
        default=[],
        type=Path,
        help="keep the copy inside this folder when there is one; --keep picks among them (repeatable)",
    )
    p.add_argument(
        "--apply",
        action="store_true",
        help="really change files; without it --hardlink/--delete only preview",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = p.parse_args(argv)

    roots = [Path(x) for x in args.paths]
    if args.not_in is not None and (args.hardlink or args.delete):
        p.error("--not-in only lists files; it can't be combined with --hardlink or --delete")
    missing = [r for r in roots + ([args.not_in] if args.not_in is not None else []) if not r.exists()]
    if missing:
        print(f"dupfind: no such path: {missing[0]}", file=sys.stderr)
        return 2

    stats = ScanStats()
    files = iter_files(
        roots,
        min_size=args.min_size,
        exclude=[".git", *args.exclude],
        follow_links=args.follow_links,
        stats=stats,
    )
    if args.jobs < 1:
        print("dupfind: --jobs must be at least 1", file=sys.stderr)
        return 2
    try:
        cache = DigestCache(args.cache) if args.cache else None
    except Exception as exc:  # sqlite3.Error or OSError, with a readable message
        print(f"dupfind: cannot open cache {args.cache}: {exc}", file=sys.stderr)
        return 2
    if args.not_in is not None:
        try:
            return _not_in(args, roots, stats, cache, out)
        finally:
            if cache:
                cache.close()
    try:
        groups = find_duplicates(files, stats, jobs=args.jobs, cache=cache)
    finally:
        if cache:
            cache.close()
    wasted = sum(g.wasted for g in groups)

    if args.json:
        json.dump(
            {
                "groups": [
                    {"size": g.size, "digest": g.digest, "paths": [str(p) for p in g.paths]} for g in groups
                ],
                "wasted_bytes": wasted,
                "files_scanned": stats.files_seen,
                "bytes_hashed": stats.bytes_hashed,
                "cache_hits": cache.hits if cache else None,
            },
            out,
            indent=2,
        )
        out.write("\n")
    else:
        for g in groups:
            print(f"{human(g.size)} x {len(g.paths)}  ({human(g.wasted)} reclaimable)", file=out)
            for path in g.paths:
                print(f"  {path}", file=out)
            print(file=out)
        print(
            f"{len(groups)} duplicate group(s), {human(wasted)} reclaimable; "
            f"scanned {stats.files_seen} files, hashed {human(stats.bytes_hashed)}"
            + (f", {cache.hits} cached" if cache else ""),
            file=out,
        )
    for path, reason in stats.skipped:
        print(f"dupfind: skipped {path}: {reason}", file=sys.stderr)
    if args.hardlink or args.delete:
        return _act(groups, "link" if args.hardlink else "delete", args, out)
    return 1 if groups else 0


def _not_in(args, roots: list[Path], stats: ScanStats, cache, out: TextIO) -> int:
    lonely = missing_from(
        args.not_in,
        roots,
        stats=stats,
        jobs=args.jobs,
        cache=cache,
        min_size=args.min_size,
        exclude=[".git", *args.exclude],
        follow_links=args.follow_links,
    )
    if args.json:
        json.dump({"not_in": str(args.not_in), "paths": [str(p) for p in lonely]}, out, indent=2)
        out.write("\n")
    else:
        for path in lonely:
            print(path, file=out)
        print(
            f"{len(lonely)} file(s) with no copy in {args.not_in}; hashed {human(stats.bytes_hashed)}",
            file=out,
        )
    for path, reason in stats.skipped:
        print(f"dupfind: skipped {path}: {reason}", file=sys.stderr)
    return 1 if lonely else 0


def _act(groups, action: str, args, out: TextIO) -> int:
    outcomes = apply(groups, action, args.keep, dry_run=not args.apply, prefer=args.prefer)
    verb = {"link": ("would link", "linked"), "delete": ("would delete", "deleted")}[action]
    reclaimed = 0
    failed = 0
    for o in outcomes:
        if o.error:
            failed += 1
            print(f"dupfind: left {o.path}: {o.error}", file=sys.stderr)
            continue
        reclaimed += o.size
        arrow = f" -> {o.kept}" if action == "link" else f"  (kept {o.kept})"
        print(f"{verb[1] if o.done else verb[0]} {o.path}{arrow}", file=out)
    if args.apply:
        print(
            f"reclaimed {human(reclaimed)}" + (f", {failed} file(s) left alone" if failed else ""), file=out
        )
    else:
        print(f"dry run: {human(reclaimed)} would be reclaimed; add --apply to do it", file=out)
    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
