# dupfind

[![CI](https://github.com/AlperXDD/dupfind/actions/workflows/ci.yml/badge.svg)](https://github.com/AlperXDD/dupfind/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.13-3776AB?logo=python&logoColor=white)
![Dependencies](https://img.shields.io/badge/dependencies-0-success)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
![License](https://img.shields.io/badge/license-MIT-blue)

Find duplicate files by content — fast, because it avoids reading most of your data.
Read-only by design: it reports duplicates and never deletes anything.

```text
$ dupfind ~/Pictures --min-size 100k
4.2 MiB x 3  (8.4 MiB reclaimable)
  /home/me/Pictures/2024/IMG_0412.jpg
  /home/me/Pictures/export/IMG_0412.jpg
  /home/me/Pictures/export/IMG_0412 (1).jpg

1 duplicate group(s), 8.4 MiB reclaimable; scanned 1873 files, hashed 21.3 MiB
```

## How it stays fast

Files are narrowed down in three passes; each pass only looks at files that survived the previous one:

1. **Size** — a file with a unique size can't have a duplicate. No I/O beyond `stat()`.
2. **Head hash** — hash the first 4 KiB. Different headers rule most look-alikes out cheaply.
3. **Full hash** — BLAKE2b over the whole file, only for files that still collide.

The summary line shows how many bytes were actually hashed, which is usually a small fraction of
the total.

### Parallel hashing and a digest cache

Hashing runs on a thread pool (`-j/--jobs`, default: CPU count up to 8); `hashlib` releases the
GIL while it works, so this pays off on SSDs and network shares. With `--cache FILE`, full digests
are stored in a small SQLite file keyed by path, size and modification time, and the next scan of
the same folders only re-reads files that changed:

```text
$ dupfind data --cache ~/.cache/dupfind.sqlite      # first run
50 duplicate group(s), 200.0 MiB reclaimable; scanned 150 files, hashed 300.6 MiB, 0 cached
$ dupfind data --cache ~/.cache/dupfind.sqlite      # second run
50 duplicate group(s), 200.0 MiB reclaimable; scanned 150 files, hashed 600.0 KiB, 150 cached
```

A cached digest is only trusted while the file's size and mtime are unchanged, and the cheap
4 KiB head pass still runs on every scan.

It also handles the details that make naive scripts wrong:

- **Hard links** and overlapping roots are counted once (dedup by device + inode)
- **Symlinks** are skipped unless `-L/--follow-links` is given
- `.git` is always excluded; add more with `-x node_modules -x "*.tmp"`
- Unreadable files are reported on stderr and skipped instead of crashing the scan

## Usage

```bash
dupfind                         # current directory
dupfind ~/Downloads ~/Desktop   # several roots at once
dupfind . --min-size 1M         # sizes: 10k, 1.5M, 2G
dupfind . --json | jq '.wasted_bytes'
dupfind /mnt/nas -j 16 --cache nas.sqlite   # slow disk: more threads, reuse digests
```

Exit codes: `0` no duplicates, `1` duplicates found, `2` bad path, option or cache file.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
