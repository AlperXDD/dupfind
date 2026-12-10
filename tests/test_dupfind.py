import io
import json
import os

import pytest

from dupfind import ScanStats, find_duplicates, iter_files
from dupfind.cli import human, main, parse_size
from dupfind.scan import HEAD_BYTES


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.fixture
def tree(tmp_path):
    big = os.urandom(HEAD_BYTES * 3)
    write(tmp_path / "a" / "photo.jpg", big)
    write(tmp_path / "b" / "photo copy.jpg", big)
    write(tmp_path / "b" / "deep" / "photo.jpg", big)
    # same size and same head, different tail -> must not match
    write(tmp_path / "c" / "almost.jpg", big[:-1] + bytes([big[-1] ^ 0xFF]))
    write(tmp_path / "notes.txt", b"hello")
    write(tmp_path / "notes-backup.txt", b"hello")
    write(tmp_path / "other.txt", b"world")  # same size as notes, different content
    write(tmp_path / "empty1", b"")
    write(tmp_path / "empty2", b"")
    write(tmp_path / ".git" / "objects" / "x", b"hello")
    return tmp_path


def scan(root, **kw):
    stats = ScanStats()
    groups = find_duplicates(iter_files([root], exclude=[".git"], stats=stats, **kw), stats)
    return groups, stats


def names(group, root):
    return sorted(p.relative_to(root).as_posix() for p in group.paths)


def test_finds_groups_sorted_by_waste(tree):
    groups, _ = scan(tree)
    assert [names(g, tree) for g in groups] == [
        ["a/photo.jpg", "b/deep/photo.jpg", "b/photo copy.jpg"],
        ["notes-backup.txt", "notes.txt"],
    ]
    assert groups[0].wasted == 2 * HEAD_BYTES * 3


def test_head_hash_avoids_reading_unique_files(tmp_path):
    a = write(tmp_path / "a.bin", b"A" * HEAD_BYTES * 10)
    write(tmp_path / "b.bin", b"B" * HEAD_BYTES * 10)
    groups, stats = scan(tmp_path)
    assert groups == []
    assert stats.bytes_hashed == 2 * HEAD_BYTES  # only the heads were read
    assert a.stat().st_size == HEAD_BYTES * 10


def test_min_size_and_empty_files(tree):
    groups, _ = scan(tree, min_size=0)
    assert ["empty1", "empty2"] in [names(g, tree) for g in groups]
    groups, _ = scan(tree, min_size=100)
    assert len(groups) == 1


def test_hard_links_are_not_duplicates(tmp_path):
    a = write(tmp_path / "a.txt", b"same")
    try:
        os.link(a, tmp_path / "b.txt")
    except (OSError, NotImplementedError):
        pytest.skip("hard links not supported here")
    groups, _ = scan(tmp_path)
    assert groups == []


def test_repeated_roots_do_not_double_count(tree):
    stats = ScanStats()
    groups = find_duplicates(iter_files([tree, tree / "a"], exclude=[".git"], stats=stats), stats)
    assert len(groups[0].paths) == 3


@pytest.mark.parametrize("text, value", [("10", 10), ("1k", 1024), ("1.5M", 1572864), ("2GiB", 2 * 1024**3)])
def test_parse_size(text, value):
    assert parse_size(text) == value


def test_human():
    assert human(512) == "512 B"
    assert human(1536) == "1.5 KiB"
    assert human(5 * 1024**3) == "5.0 GiB"


def test_cli_text_and_json(tree):
    out = io.StringIO()
    assert main([str(tree)], out=out) == 1
    text = out.getvalue()
    assert "2 duplicate group(s)" in text and "photo copy.jpg" in text

    out = io.StringIO()
    main([str(tree), "--json", "-x", "*.txt"], out=out)
    data = json.loads(out.getvalue())
    assert len(data["groups"]) == 1
    assert data["wasted_bytes"] == 2 * HEAD_BYTES * 3


def test_cli_clean_and_missing(tmp_path):
    write(tmp_path / "only.txt", b"x")
    assert main([str(tmp_path)], out=io.StringIO()) == 0
    assert main([str(tmp_path / "nope")], out=io.StringIO()) == 2
