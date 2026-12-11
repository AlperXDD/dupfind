# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.5.0] - 2026-12-12

### Added
- `--not-in DIR`: list files with no identical copy under `DIR` ("what isn't backed up yet?"),
  regardless of names or layout. Files with a size nothing else has are never read; hard links
  into `DIR` count as copies. Exit code 1 when something is missing. Also `missing_from()`.

### Fixed
- `--min-size inf` crashed with a traceback, and negative sizes were accepted.

## [0.4.0] - 2026-12-12

### Added
- `--prefer DIR` (repeatable, also `prefer=` in `choose_keeper`/`apply`): keep the copy inside
  that folder, so `--delete --prefer Photos` cleans Downloads instead of the photo library.

### Fixed
- `-x 'build/*'` or `-x photos/raw` silently excluded nothing, because patterns were only
  matched against bare names. A pattern with `/` (or `\`) now matches the path, relative to
  the scanned root or as given.
- `--keep oldest/newest` crashed with a traceback if a file vanished after the scan.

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
