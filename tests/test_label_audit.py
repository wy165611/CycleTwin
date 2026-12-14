"""Synthetic placeholder images and YOLO rows. No real data."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ENTRY = Path(__file__).resolve().parents[1] / "label_audit.py"


@pytest.fixture
def root(tmp_path):
    folder = tmp_path / "private-root"
    for name in ("images", "labels"):
        (folder / name).mkdir(parents=True)
    return folder


def put(root, path, data=""):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(data, encoding="utf-8")
    return file


def run(root, expected=1, classes=2):
    result = subprocess.run([sys.executable, ENTRY, "--root", root, "--classes", str(classes)],
                            capture_output=True, timeout=5)
    assert result.returncode == expected, result.stderr
    assert b"private-root" not in result.stdout + result.stderr
    assert b"Traceback" not in result.stderr
    if expected == 2:
        assert result.stderr and not result.stdout
    else:
        assert not result.stderr
        return result.stdout


def test_mirror_and_negative(root):
    put(root, "images/a/one.JPG")
    put(root, "images/b/one.png")
    put(root, "labels/a/one.txt", "1 0.5 0.5 1 1\n0 .1 .1 .2 .2")
    put(root, "labels/b/one.txt")
    report = json.loads(run(root, 0))
    assert report["negatives"] == ["images/b/one.png"]
    assert report["counts"] == dict(images=2, labels=2, pairs=2, negatives=1,
                                    rows=2, unique_valid_boxes=2, issues=0)


def test_ambiguous_missing_orphan_and_determinism(root):
    for name in ("z.jpg", "a.png", "a.JPG", "b.jpg", "blank.png"):
        put(root, "images/" + name)
    for name in ("a.txt", "b.txt", "b.TXT", "other/z.txt"):
        put(root, "labels/" + name)
    put(root, "labels/blank.txt", " \n ")
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    raw = run(root)
    assert raw == run(root)
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    report = json.loads(raw)
    assert report["negatives"] == []
    assert report["by_code"] == dict(ambiguous_pair=2, missing_label=1,
                                     orphan_label=1, whitespace_only=1)
    paths = [row["path"] for row in report["issues"]]
    assert paths == sorted(paths)
    assert report["issues"][0]["candidates"] == ["images/a.JPG", "images/a.png", "labels/a.txt"]


def test_row_errors_and_numeric_duplicates(root):
    put(root, "images/item.jpg")
    put(root, "labels/item.txt", """0 .5 .5 .2 .2

0 0.50 5e-1 0.20 0.2
1 .5 .5 .2 .2
2 .5 .5 .2 .2
-1 .5 .5 .2 .2
1.0 .5 .5 .2 .2
0 NaN 0 .1 .1
0 .5 .5 inf .2
0 .5 .5 0 .1
0 .5 .5 .2 0
0 .95 .5 .2 .2
1 .5 .5 -.2 .1
1 .5 .5 x .1
1 .5 .5 .1
""")
    report = json.loads(run(root))
    assert report["counts"]["unique_valid_boxes"] == 2
    assert report["issues"][0]["first_line"] == 1
    assert [(i["line"], i["code"]) for i in report["issues"]] == [
        (3, "duplicate_box"), (5, "invalid_class"), (6, "invalid_class"),
        (7, "invalid_class"), (8, "non_finite"), (9, "non_finite"),
        (10, "zero_size"), (11, "zero_size"), (12, "out_of_bounds"),
        (13, "out_of_bounds"), (14, "invalid_number"), (15, "field_count"),
    ]


def test_unsafe_entries_never_read(root, tmp_path):
    outside = put(tmp_path, "external/secret.txt", "invalid\n")
    put(root, "images/one.jpg")
    (root / "labels/one.txt").symlink_to(outside)
    (root / "labels/alias").symlink_to(outside.parent)
    (root / "labels/hard.txt").hardlink_to(outside)
    os.mkfifo(root / "labels/fifo.txt")
    report = json.loads(run(root))
    assert report["by_code"] == dict(unsafe_entry=4, missing_label=1)
    assert report["counts"]["labels"] == 0
    assert "secret" not in str(report)


def test_no_symlink_in_root_or_required_folders(root, tmp_path):
    (tmp_path / "alias").symlink_to(root)
    run(tmp_path / "alias", 2)
    (tmp_path / "parent").symlink_to(tmp_path)
    run(tmp_path / "parent" / root.name, 2)
    (root / "labels").rename(root / "original")
    (root / "labels").symlink_to(root / "original")
    run(root, 2)


def test_empty_and_invalid_inputs(root):
    run(root, 2, classes=0)
    assert json.loads(run(root))["by_code"] == {"no_images": 1}
    put(root, "images/x.jpg")
    (root / "labels/x.txt").write_bytes(b"\xff\n")
    report = json.loads(run(root))
    assert report["by_code"] == {"invalid_utf8": 1}
    assert not report["negatives"]
