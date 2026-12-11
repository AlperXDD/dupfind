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
dupfind . -x '*.tmp' -x 'build/*'   # skip by name, or by path when the glob has a '/'
dupfind . --json | jq '.wasted_bytes'
dupfind /mnt/nas -j 16 --cache nas.sqlite   # slow disk: more threads, reuse digests
```

Exit codes: `0` no duplicates, `1` duplicates found, `2` bad path, option or cache file.

## Reclaiming the space

`--hardlink` replaces every copy with a hard link to one kept file (all paths keep working, the
data is stored once); `--delete` removes the copies. Both only **preview** until you add
`--apply`, and every file is compared byte for byte with the kept copy right before it is
touched, so anything that changed after the scan is left alone:

```text
$ dupfind --hardlink --keep shortest
would link backup\2024\IMG_0042 (1).jpg -> backup\IMG_0042.jpg
would link photos\IMG_0042.jpg -> backup\IMG_0042.jpg
would link photos\clip.mp4 -> backup\clip.mp4
dry run: 7.8 MiB would be reclaimed; add --apply to do it
$ dupfind --hardlink --keep shortest --apply
linked backup\2024\IMG_0042 (1).jpg -> backup\IMG_0042.jpg
linked photos\IMG_0042.jpg -> backup\IMG_0042.jpg
linked photos\clip.mp4 -> backup\clip.mp4
reclaimed 7.8 MiB
```

`--keep` picks the survivor: `first` (by path, default), `oldest`, `newest` or `shortest` path.
`--prefer DIR` (repeatable) goes first: when a group has a copy inside that folder, that copy is
kept and `--keep` only chooses among those. That is the usual "my Photos folder is the
original, clean up Downloads" case:

```text
$ dupfind . -x 'build/*' --delete --prefer Photos
5.0 KiB x 2  (5.0 KiB reclaimable)
  Downloads/IMG_0001.jpg
  Photos/2024/sunset.jpg

1.2 KiB x 2  (1.2 KiB reclaimable)
  Downloads/report (1).pdf
  Downloads/report.pdf

2 duplicate group(s), 6.2 KiB reclaimable; scanned 4 files, hashed 20.3 KiB
would delete Downloads/IMG_0001.jpg  (kept Photos/2024/sunset.jpg)
would delete Downloads/report.pdf  (kept Downloads/report (1).pdf)
dry run: 6.2 KiB would be reclaimed; add --apply to do it
```

Links are swapped in atomically (a temporary link, then a rename), so a duplicate is never
missing even if the process is interrupted. Hard links need both paths on the same drive;
files that can't be linked are reported and left as they are.

## What isn't backed up yet? `--not-in`

The reverse question: which files have **no** copy in another folder? `--not-in DIR` lists
files under the given paths with no identical copy anywhere under `DIR`, whatever their names
or folder layout there. Exit code `1` means something is missing, `0` that every file is safe:

```text
$ dupfind phone --not-in backup
phone\DCIM\IMG_0003.jpg
phone\DCIM\VID_0004.mp4
2 file(s) with no copy in backup; hashed 199.7 KiB
```

Only files whose size matches another file are hashed (`IMG_0003.jpg` has a size nothing in the
backup has, so it is listed without reading it), which keeps a check against a large backup
cheap. A hard link into `DIR` counts as a copy, and `DIR` may sit inside a scanned folder.
`--json` gives `{"not_in": ..., "paths": [...]}`; in Python, `missing_from(target, roots)`.

## Development

```bash
pip install -e ".[dev]"
pytest
```

## License

MIT
