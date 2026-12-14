"""Local synthetic media only. No recordings or network requests."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import inspection

ENTRY = Path(inspection.__file__)


@pytest.fixture
def clip(tmp_path):
    path = tmp_path / "private ; %d.MP4"
    subprocess.run([
        "ffmpeg", "-v", "error", "-n", "-f", "lavfi", "-i",
        "testsrc2=size=96x64:rate=10:duration=2", "-c:v", "mpeg4",
        "-metadata", "title=private-marker", path,
    ], check=True)
    return path


def cli(path, *args, error=None, env=None):
    proc = subprocess.run([sys.executable, ENTRY, "--input", path, "--source",
                           "synthetic", *args], capture_output=True, env=env)
    assert b"private" not in proc.stdout + proc.stderr
    if error:
        assert proc.returncode == 2 and not proc.stdout
        assert error in proc.stderr and b"Traceback" not in proc.stderr
        return
    assert proc.returncode == 0 and not proc.stderr, proc.stderr
    return json.loads(proc.stdout)


def snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_probe_extract_and_repeat(tmp_path, clip):
    original = clip.read_bytes()
    info = cli(clip, "--probe-only")
    assert list(tmp_path.iterdir()) == [clip]
    assert info["video_sha256"] == hashlib.sha256(original).hexdigest()
    assert (info["width_px"], info["height_px"]) == (96, 64)
    assert info["avg_frame_rate"] == info["r_frame_rate"] == "10/1"
    assert info["duration_s"] == 2 and info["source"] == "synthetic"
    out = tmp_path / "frames %d"
    summary = cli(clip, "--output", out)
    assert summary["sample_fps"] == 2 and summary["frame_count"] == 4
    files = snapshot(out)
    assert len(files) == 5 and b"private" not in files["manifest.json"]
    manifest = json.loads(files["manifest.json"])
    rows = manifest.pop("frames")
    assert manifest == summary and info.items() <= summary.items()
    assert len(rows) == 4
    for i, row in enumerate(rows, 1):
        assert row == dict(sequence=i, file=f"frame-{i:08d}.jpg",
                           sample_time_s=(i - 1) / 2, source_pts_s=None)
        assert files[row["file"]].startswith(b"\xff\xd8")
    cli(clip, "--output", out, error=b"already exists")
    assert snapshot(out) == files
    other = tmp_path / "rerun"
    cli(clip, "--output", other)
    assert snapshot(other) == files
    assert clip.read_bytes() == original


def test_existing_targets_and_links(tmp_path, clip):
    original = clip.read_bytes()
    empty = tmp_path / "empty"
    empty.mkdir()
    link = tmp_path / "dangling"
    link.symlink_to(tmp_path / "absent")
    for target in (empty, clip, link):
        cli(clip, "--output", target, error=b"already exists")
    assert not list(empty.iterdir()) and link.is_symlink()
    assert clip.read_bytes() == original


def test_no_replace_even_if_destination_appears_late(tmp_path):
    staged = tmp_path / "stage"
    staged.mkdir()
    target = tmp_path / "late"
    target.mkdir()
    before = target.stat().st_ino
    with pytest.raises(FileExistsError):
        inspection.publish(staged, target)
    assert staged.is_dir() and target.stat().st_ino == before


def test_tools_missing_and_failed_export_clean_up(tmp_path, clip):
    from shutil import which
    env = dict(os.environ, PATH=str(tmp_path))
    out = tmp_path / "frames"
    cli(clip, "--output", out, env=env, error=b"ffprobe missing")
    (tmp_path / "ffprobe").symlink_to(which("ffprobe"))
    cli(clip, "--output", out, env=env, error=b"ffmpeg missing")
    assert not out.exists() and not list(tmp_path.glob(".inspection-*"))


def test_bad_file_and_disguised_playlist(tmp_path):
    path = tmp_path / "broken.mp4"
    out = tmp_path / "out"
    for content in (b"bad", b"#EXTM3U\n#EXTINF:2,\nhttps://example.invalid/clip.ts\n"):
        path.write_bytes(content)
        cli(path, "--output", out, error=b"ffprobe failed")
        assert path.read_bytes() == content and not out.exists()


def test_mid_export_failure_leaves_no_partial_output(monkeypatch, tmp_path, clip):
    def fail(tool, args, video, cwd):
        (cwd / "partial.jpg").write_bytes(b"partial")
        raise ValueError("decoder failed")

    out = tmp_path / "result"
    with clip.open("rb") as video:
        info = inspection.inspect(video, "synthetic")
        monkeypatch.setattr(inspection, "media", fail)
        with pytest.raises(ValueError, match="decoder failed"):
            inspection.export(video, info, out)
    assert list(tmp_path.iterdir()) == [clip]


@pytest.mark.parametrize("stream,container,expected", [
    ({"duration": "1.5"}, {"duration": "2"}, (1.5, "stream")),
    ({"duration": "N/A"}, {"duration": "2"}, (2.0, "container")),
    ({}, {"duration": 3}, (3.0, "container")),
    ({"duration": None}, {"duration": "N/A"}, (None, None)),
    ({"duration": "N/A"}, {}, (None, None)),
    ({}, {}, (None, None)),
])
def test_duration_fallback(stream, container, expected):
    assert inspection.duration(stream, container) == expected


@pytest.mark.parametrize("bad", ["NaN", "inf", 0, "-1", "bad", "", True])
def test_bad_duration_is_not_missing(bad):
    with pytest.raises(ValueError, match="invalid stream duration"):
        inspection.duration({"duration": bad}, {"duration": "2"})
    with pytest.raises(ValueError, match="invalid container duration"):
        inspection.duration({}, {"duration": bad})


def test_input_symlink_and_fifo_rejected(tmp_path, clip):
    link = tmp_path / "linked.mp4"
    link.symlink_to(clip)
    cli(link, "--probe-only", error=b"local file operation failed")
    fifo = tmp_path / "pipe.mp4"
    os.mkfifo(fifo)
    result = subprocess.run([sys.executable, ENTRY, "--input", fifo, "--source",
                             "synthetic", "--probe-only"], capture_output=True, timeout=5)
    assert result.returncode == 2 and b"regular file" in result.stderr
