import argparse
import json
import os

import pytest

from dupfind.cli import main, parse_size
from dupfind.scan import ScanStats, missing_from


@pytest.fixture
def tree(tmp_path):
    backup, phone = tmp_path / "backup", tmp_path / "phone"
    (backup / "2024").mkdir(parents=True)
    phone.mkdir()
    (backup / "2024" / "renamed.jpg").write_bytes(b"A" * 100)
    (backup / "other.jpg").write_bytes(b"B" * 100)
    (phone / "a.jpg").write_bytes(b"A" * 100)  # backed up under another name
    (phone / "b.jpg").write_bytes(b"C" * 100)  # same size as backup files, different bytes
    (phone / "c.jpg").write_bytes(b"D" * 7)  # unique size: never hashed
    (phone / "d1.jpg").write_bytes(b"E" * 50)  # duplicated on the phone only
    (phone / "d2.jpg").write_bytes(b"E" * 50)
    return tmp_path


def names(paths):
    return sorted(p.name for p in paths)


def test_missing_from(tree):
    stats = ScanStats()
    lonely = missing_from(tree / "backup", [tree / "phone"], stats=stats)
    assert names(lonely) == ["b.jpg", "c.jpg", "d1.jpg", "d2.jpg"]
    assert stats.bytes_hashed == 4 * 100 + 2 * 50  # c.jpg has a size nobody else has


def test_hard_link_into_target_counts_as_a_copy(tree):
    try:
        os.link(tree / "backup" / "other.jpg", tree / "phone" / "linked.jpg")
    except OSError:
        pytest.skip("hard links not supported here")
    assert "linked.jpg" not in names(missing_from(tree / "backup", [tree / "phone"]))


def test_target_inside_scanned_root_is_not_reported(tree):
    lonely = missing_from(tree / "backup", [tree])
    assert all("backup" not in p.parts for p in lonely)
    assert names(lonely) == ["b.jpg", "c.jpg", "d1.jpg", "d2.jpg"]


def test_cli_not_in(tree, capsys):
    assert main([str(tree / "phone"), "--not-in", str(tree / "backup")]) == 1
    out = capsys.readouterr().out
    assert "a.jpg" not in out
    assert out.rstrip().endswith(f"4 file(s) with no copy in {tree / 'backup'}; hashed 500 B")


def test_cli_not_in_json_and_all_backed_up(tree, capsys):
    for name in ("b.jpg", "c.jpg", "d1.jpg", "d2.jpg"):
        (tree / "phone" / name).unlink()
    assert main([str(tree / "phone"), "--not-in", str(tree / "backup"), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["paths"] == []


def test_cli_not_in_errors(tree, capsys):
    assert main([str(tree / "phone"), "--not-in", str(tree / "nope")]) == 2
    with pytest.raises(SystemExit):
        main([str(tree / "phone"), "--not-in", str(tree / "backup"), "--delete"])
    assert "can't be combined" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["inf", "-1", "-2k", "nan", ""])
def test_bad_sizes(text):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_size(text)
