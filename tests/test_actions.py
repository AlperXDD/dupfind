import io
import os
import time

import pytest

from dupfind.actions import apply, choose_keeper
from dupfind.cli import main
from dupfind.scan import find_duplicates, iter_files


@pytest.fixture
def tree(tmp_path):
    (tmp_path / "photos").mkdir()
    (tmp_path / "backup" / "old").mkdir(parents=True)
    data = os.urandom(20_000)
    for rel in ("photos/a.jpg", "backup/a.jpg", "backup/old/a-copy.jpg"):
        (tmp_path / rel).write_bytes(data)
    (tmp_path / "photos" / "unique.jpg").write_bytes(os.urandom(5000))
    # make backup/old the oldest and photos the newest
    base = time.time() - 1000
    os.utime(tmp_path / "backup/old/a-copy.jpg", (base, base))
    os.utime(tmp_path / "backup/a.jpg", (base + 10, base + 10))
    os.utime(tmp_path / "photos/a.jpg", (base + 20, base + 20))
    return tmp_path


def groups_of(root):
    return find_duplicates(iter_files([root]))


@pytest.mark.parametrize(
    "keep, expected",
    [
        ("first", "backup/a.jpg"),
        ("oldest", "backup/old/a-copy.jpg"),
        ("newest", "photos/a.jpg"),
        ("shortest", "backup/a.jpg"),
    ],
)
def test_choose_keeper(tree, keep, expected):
    (group,) = groups_of(tree)
    assert choose_keeper(group, keep) == tree / expected


def test_dry_run_changes_nothing(tree):
    (group,) = groups_of(tree)
    outcomes = apply([group], "delete")
    assert len(outcomes) == 2 and not any(o.done for o in outcomes)
    assert all(p.exists() for p in group.paths)


def test_hardlink_reclaims_space_and_keeps_paths(tree):
    (group,) = groups_of(tree)
    outcomes = apply([group], "link", "oldest", dry_run=False)
    assert all(o.done for o in outcomes)
    inodes = {(p.stat().st_dev, p.stat().st_ino) for p in group.paths}
    assert len(inodes) == 1  # one file on disk, three names
    assert groups_of(tree) == []  # hard links are not reported as duplicates any more
    assert not list(tree.rglob("*.dupfind-tmp"))


def test_delete_keeps_one(tree):
    (group,) = groups_of(tree)
    apply([group], "delete", "newest", dry_run=False)
    assert [p.relative_to(tree).as_posix() for p in sorted(tree.rglob("a*.jpg"))] == ["photos/a.jpg"]


def test_file_changed_after_scan_is_left_alone(tree):
    (group,) = groups_of(tree)
    (tree / "backup/a.jpg").write_bytes(b"edited meanwhile" + bytes(19_984))
    outcomes = apply([group], "delete", "oldest", dry_run=False)
    left = [o for o in outcomes if o.error]
    assert [o.path for o in left] == [tree / "backup/a.jpg"]
    assert (tree / "backup/a.jpg").exists() and not (tree / "photos/a.jpg").exists()


def run(*argv):
    out = io.StringIO()
    return main([str(a) for a in argv], out=out), out.getvalue().splitlines()


def test_cli_preview_then_apply(tree):
    code, lines = run(tree, "--hardlink", "--keep", "oldest")
    assert code == 0
    assert sum(line.startswith("would link ") for line in lines) == 2
    assert lines[-1] == "dry run: 39.1 KiB would be reclaimed; add --apply to do it"
    code, lines = run(tree, "--hardlink", "--keep", "oldest", "--apply")
    assert code == 0 and lines[-1] == "reclaimed 39.1 KiB"
    assert run(tree)[0] == 0  # nothing left to report


def test_cli_actions_are_exclusive(tree):
    with pytest.raises(SystemExit):
        run(tree, "--hardlink", "--delete")
