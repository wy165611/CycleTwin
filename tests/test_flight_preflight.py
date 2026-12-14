"""Temporary, invented cues only. No DJI format or measurements asserted."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

import flight_preflight as flight

TIMING = "00:00:01,012 --> 00:00:02,345"
FIRST = f"1\n{TIMING}\nsynthetic"


def run(*args, status=0):
    proc = subprocess.run([sys.executable, flight.__file__, *args],
                          capture_output=True, timeout=5)
    assert proc.returncode == status and not proc.stderr
    for marker in (b"private", b"77.12345", b"88.98765", b"synthetic",
                   b"example.invalid", b"latitude", b"GPS"):
        assert marker not in proc.stdout
    return json.loads(proc.stdout)


def test_optional_and_absent(tmp_path):
    assert all(v["status"] == "not_supplied" for v in run().values())
    result = run("--srt", tmp_path / "private.SRT", "--log", tmp_path / "private.dat")
    assert result["srt"]["status"] == result["log"]["status"] == "missing"
    assert not list(tmp_path.iterdir())


def test_structure_and_unit_summary_without_values(tmp_path):
    path = tmp_path / "private.SRT"
    text = f"""1
{TIMING}
[latitude: 77.12345] [rel_alt: -88.98765 m] [focal_length: 77.12345]
GPS: private
https://example.invalid/private

2
00:00:02,345 --> 01:02:03,004
相对高度: 88.98765 ft
焦距: 77.12345毫米
[relative height: 7 unknown] [focal_length: private]
"""
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))
    before = path.read_bytes()
    data = run("--srt", path)["srt"]
    assert data["status"] == "parsed" and data["cue_count"] == 2
    assert (data["first_start_ms"], data["last_end_ms"]) == (1012, 3723004)
    fields = data["fields"]
    assert fields["relative_altitude"] == dict(
        status="recognized_key", occurrences=3, explicit_units=["ft", "m"],
        unit_missing=0, unsupported=1)
    assert fields["focal_length"] == dict(
        status="recognized_key", occurrences=3, explicit_units=["毫米"],
        unit_missing=1, unsupported=1)
    assert path.read_bytes() == before


def test_ambiguous_keys_not_inferred(tmp_path):
    path = tmp_path / "private.srt"
    path.write_text(FIRST + "\n[alt: 77.12345 m] [focal: 9] [35mm equivalent: 7 mm]")
    fields = run("--srt", path)["srt"]["fields"]
    assert all(v["status"] == "not_recognized" for v in fields.values())


@pytest.mark.parametrize("text,reason", [
    ("", "empty"),
    ("private", "unsupported_structure"),
    (FIRST.replace("01,012", "61,000"), "unsupported_timing"),
    (FIRST.replace("01,012", "02,345"), "invalid_range"),
    (FIRST.replace("01,012", "03,000"), "invalid_range"),
    (FIRST + "\n\n" + FIRST, "invalid_sequence"),
    (FIRST + "\n\n3\n" + TIMING + "\nprivate", "invalid_sequence"),
    (FIRST + "\n\n2\n" + TIMING + "\nprivate", "overlap_or_out_of_order"),
    (FIRST + "\n\n2\n00:00:00,001 --> 00:00:00,012\nprivate", "overlap_or_out_of_order"),
    (FIRST + "\n2\n" + TIMING + "\nprivate", "missing_separator"),
])
def test_bad_srt(tmp_path, text, reason):
    path = tmp_path / "private.srt"
    path.write_text(text, encoding="utf-8")
    data = run("--srt", path, status=1)["srt"]
    assert data["status"] == reason and "fields" not in data


def test_log_and_video_stat_only(tmp_path, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("companion file was opened")

    paths = {kind: tmp_path / f"private.{kind}" for kind in ("log", "mp4")}
    for path in paths.values():
        path.touch()
    monkeypatch.setattr(os, "open", unexpected)
    monkeypatch.setattr("builtins.open", unexpected)
    monkeypatch.setattr(Path, "open", unexpected)
    for kind, path in paths.items():
        assert flight.check(str(path), kind) == {"status": "present"}


def test_reject_links_fifo_encoding_and_url(tmp_path):
    bad = tmp_path / "private.srt"
    bad.write_bytes(b"\xff")
    assert run("--srt", bad, status=1)["srt"]["status"] == "unsupported_encoding"
    link = tmp_path / "alias.srt"
    link.symlink_to(bad)
    fifo = tmp_path / "pipe.mp4"
    os.mkfifo(fifo)
    result = run("--srt", link, "--log", link, "--mp4", fifo, status=1)
    assert all(v["status"] == "not_regular" for v in result.values())
    result = run("--srt", "https://example.invalid/private.srt", status=1)
    assert result["srt"]["status"] == "unsupported_path"
