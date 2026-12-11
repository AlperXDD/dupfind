# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.3.0] - 2026-12-11

### Added
- `--hardlink` and `--delete` act on duplicates, keeping one file per group chosen by
  `--keep first|oldest|newest|shortest`. They preview by default; `--apply` changes files.
- Each file is compared byte for byte with the kept copy right before it is changed; files that
  changed since the scan (or are already linked) are left alone and reported.
- Hard links are swapped in atomically via a temporary link and a rename.
- `dupfind.actions.apply()` and `choose_keeper()` for library use.

## [0.2.0] - 2026-12-10

### Added
- `-j/--jobs` hashes files on a thread pool (default: CPU count, at most 8).
- `--cache FILE` keeps full digests in SQLite, keyed by path, size and mtime, so repeat
  scans only re-read changed files.
- `cache_hits` in `--json` output and a "N cached" note in the summary line.

### Changed
- Scan statistics are updated under a lock so they stay correct with parallel hashing.

## [0.1.0]

### Added
- First release: size, head-hash and full-hash passes, hard-link and symlink handling,
  JSON output.
