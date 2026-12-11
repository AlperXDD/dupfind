import os
from pathlib import Path

from dupfind.actions import apply, choose_keeper
from dupfind.cli import main
from dupfind.scan import DuplicateGroup, find_duplicates, iter_files


def _tree(tmp_path: Path) -> Path:
    for rel in ("Downloads/IMG_0001.jpg", "Photos/2024/sunset.jpg"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"jpeg" * 500)
    for rel in ("Downloads/report.pdf", "build/out/r.pdf"):
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"pdf" * 300)
    return tmp_path


def _names(root, exclude):
    return sorted(p.relative_to(root).as_posix() for p, _ in iter_files([root], exclude=exclude))


def test_exclude_with_slash_matches_paths(tmp_path):
    root = _tree(tmp_path)
    assert "build/out/r.pdf" not in _names(root, ["build/*"])
    assert "build/out/r.pdf" not in _names(root, ["build"])  # a bare name still works
    assert "build/out/r.pdf" not in _names(root, [(root / "build").as_posix()])


def test_exclude_accepts_backslashes(tmp_path):
    root = _tree(tmp_path)
    assert "Photos/2024/sunset.jpg" not in _names(root, ["Photos\\2024"])


def test_name_pattern_does_not_match_a_path_part(tmp_path):
    root = _tree(tmp_path)
    assert "Photos/2024/sunset.jpg" in _names(root, ["2024/x*"])


def _groups(root):
    return find_duplicates(iter_files([root]))


def test_prefer_keeps_the_copy_in_that_folder(tmp_path):
    root = _tree(tmp_path)
    jpg = next(g for g in _groups(root) if g.size == 2000)
    assert choose_keeper(jpg).parent.name == "Downloads"
    assert choose_keeper(jpg, prefer=[root / "Photos"]).name == "sunset.jpg"


def test_prefer_without_a_copy_falls_back_to_keep(tmp_path):
    root = _tree(tmp_path)
    pdf = next(g for g in _groups(root) if g.size == 900)
    assert choose_keeper(pdf, "first", prefer=[root / "Photos"]) == pdf.paths[0]


def test_apply_with_prefer_deletes_the_other_copy(tmp_path):
    root = _tree(tmp_path)
    jpg = [g for g in _groups(root) if g.size == 2000]
    outcomes = apply(jpg, "delete", dry_run=False, prefer=[root / "Photos"])
    assert [o.path.name for o in outcomes if o.done] == ["IMG_0001.jpg"]
    assert (root / "Photos/2024/sunset.jpg").exists()


def test_keeper_skips_files_that_vanished(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    b.write_bytes(b"x")
    group = DuplicateGroup(1, "d", (a, b))
    assert choose_keeper(group, "newest") == b


def test_cli_prefer(tmp_path, capsys):
    root = _tree(tmp_path)
    os.chdir(root)
    assert main([".", "--delete", "--prefer", "Photos", "-x", "build/*"]) == 0
    out = capsys.readouterr().out
    assert "would delete Downloads" in out.replace("\\", "/")
    assert "r.pdf" not in out
