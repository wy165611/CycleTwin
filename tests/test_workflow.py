"""CLI integration tests using temporary synthetic material only."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ENTRY = Path(__file__).resolve().parents[1] / "workflow.py"


def invoke(*args, code=0, env=None):
    proc = subprocess.run([sys.executable, ENTRY, *args], capture_output=True,
                          timeout=30, env=env)
    assert proc.returncode == code, proc.stderr
    assert b"private" not in proc.stdout + proc.stderr
    if code == 2:
        assert not proc.stdout and proc.stderr
        return
    assert not proc.stderr
    report = json.loads(proc.stdout)
    assert (report["status"] == "failed") == (code == 1)
    return report


def test_demo(tmp_path):
    result = invoke("--demo", env=dict(os.environ, TMPDIR=str(tmp_path)))
    assert not list(tmp_path.iterdir())
    assert result["mode"] == "synthetic" and result["status"] == "passed"
    steps = result["steps"]
    assert all(item["status"] == "passed" for item in steps.values())
    assert steps["probe"]["source"] == "synthetic"
    assert steps["frames"]["frame_count"] == steps["labels"]["counts"]["pairs"] == 4
    assert steps["srt"]["cue_count"] == 1 and steps["log"]["check"] == "present"
    geometry = steps["geometry_demo"]
    assert geometry["source"] == "synthetic"
    assert geometry["examples"]["central"][1]["max_clear_m"] == pytest.approx(0.9)
    assert geometry["examples"]["curb"][1]["max_clear_m"] == pytest.approx(1.8)


def test_optional_inputs_and_no_fallback(tmp_path):
    result = invoke("--srt", tmp_path / "private.srt")
    assert result["mode"] == "operator" and result["status"] == "skipped"
    assert all(item["status"] == "skipped" for item in result["steps"].values())
    assert result["steps"]["srt"]["reason"] == "missing"
    assert invoke()["status"] == "skipped"
    invoke("--demo", "--dataset", tmp_path, "--classes", "1", code=2)
    invoke("--frames", tmp_path / "out", code=2)
    invoke("--dataset", tmp_path, code=2)
    invoke("--dataset", "", "--classes", "1", code=2)
    assert not list(tmp_path.iterdir())


def test_independent_failures_cannot_be_masked(tmp_path):
    clip = tmp_path / "private.mp4"
    clip.write_bytes(b"not a video")
    srt = tmp_path / "private.srt"
    srt.write_text("private content")
    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    (tmp_path / "images/private.jpg").touch()
    out = tmp_path / "frames"
    steps = invoke("--mp4", clip, "--source", "synthetic", "--frames", out,
                   "--dataset", tmp_path, "--classes", "1", "--srt", srt,
                   "--geometry-demo", code=1)["steps"]
    assert steps["probe"]["status"] == steps["srt"]["status"] == "failed"
    assert steps["frames"]["status"] == "skipped" and not out.exists()
    assert steps["labels"]["status"] == "failed"
    assert steps["labels"]["by_code"] == {"missing_label": 1}
    assert steps["geometry_demo"]["source"] == "synthetic"
    assert steps["geometry_demo"]["status"] == "passed"


def test_operator_paths_and_no_overwrite(tmp_path):
    clip = tmp_path / "private.mp4"
    subprocess.run(["ffmpeg", "-n", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=96x64:rate=10:duration=1", "-c:v", "mpeg4", clip],
                   check=True)
    args = ["--mp4", clip, "--source", "synthetic"]
    assert invoke(*args)["steps"]["frames"]["status"] == "skipped"
    out = tmp_path / "frames"
    result = invoke(*args, "--frames", out)
    assert result["steps"]["frames"]["frame_count"] == 2
    assert result["steps"]["labels"]["status"] == "skipped"
    before = (out / "manifest.json").read_bytes()
    steps = invoke(*args, "--frames", out, code=1)["steps"]
    assert steps["probe"]["status"] == "passed"
    assert steps["frames"]["reason"] == "output_exists"
    assert (out / "manifest.json").read_bytes() == before


def test_missing_demo_tool(tmp_path):
    steps = invoke("--demo", env=dict(os.environ, PATH=str(tmp_path)), code=1)["steps"]
    assert steps["setup"]["status"] == "failed"
    assert steps["frames"]["status"] == "skipped"
