import io
import json
import os

from dupfind import ScanStats, find_duplicates, iter_files
from dupfind.cache import DigestCache
from dupfind.cli import main
from dupfind.scan import HEAD_BYTES


def _tree(root, copies=6):
    data = os.urandom(HEAD_BYTES * 4)
    for i in range(copies):
        (root / f"copy{i}.bin").write_bytes(data)
    (root / "unique.bin").write_bytes(os.urandom(HEAD_BYTES * 4))
    return data


def _groups(root, **kw):
    stats = ScanStats()
    return find_duplicates(iter_files([root], stats=stats), stats, **kw), stats


def test_parallel_matches_sequential(tmp_path):
    _tree(tmp_path)
    seq, s1 = _groups(tmp_path, jobs=1)
    par, s2 = _groups(tmp_path, jobs=4)
    assert seq == par
    assert len(par) == 1 and len(par[0].paths) == 6
    assert s1.bytes_hashed == s2.bytes_hashed


def test_cache_skips_unchanged_files(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    _tree(files)
    db = tmp_path / "cache.sqlite"

    with DigestCache(db) as cache:
        first, _ = _groups(files, cache=cache)
        assert cache.misses == 6 and cache.hits == 0

    with DigestCache(db) as cache:
        second, stats = _groups(files, cache=cache)
        assert cache.hits == 6 and cache.misses == 0
    assert first == second
    # only the 4 KiB head pass reads the files again
    assert stats.bytes_hashed == 7 * HEAD_BYTES


def test_cache_invalidated_when_file_changes(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    _tree(files, copies=2)
    db = tmp_path / "cache.sqlite"
    with DigestCache(db) as cache:
        _groups(files, cache=cache)

    # same size, same head, different tail, newer mtime: must be re-hashed, not trusted
    target = files / "copy1.bin"
    data = bytearray(target.read_bytes())
    data[-1] ^= 0xFF
    target.write_bytes(bytes(data))
    st = target.stat()
    os.utime(target, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))

    with DigestCache(db) as cache:
        groups, _ = _groups(files, cache=cache)
        assert cache.misses == 1
    assert groups == []


def test_cli_cache_and_jobs(tmp_path):
    files = tmp_path / "files"
    files.mkdir()
    _tree(files)
    db = str(tmp_path / "c.sqlite")
    main([str(files), "--cache", db, "-j", "2", "--json"], out=io.StringIO())
    out = io.StringIO()
    assert main([str(files), "--cache", db, "--json"], out=out) == 1
    data = json.loads(out.getvalue())
    assert data["cache_hits"] == 6

    out = io.StringIO()
    main([str(files), "--cache", db], out=out)
    assert out.getvalue().rstrip().endswith("6 cached")


def test_cli_rejects_bad_jobs(tmp_path, capsys):
    assert main([str(tmp_path), "-j", "0"], out=io.StringIO()) == 2
    assert "--jobs" in capsys.readouterr().err
