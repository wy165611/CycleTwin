from collections import Counter
import json
from pathlib import Path
import subprocess

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from agent.benchmark.run import HERE, SOURCES, questions, verify
from agent.core import Context, Turn, ask
from agent.fixtures.generate import generate
import sections


def test_frozen_cases_and_safe_report(tmp_path):
    rows = questions()
    assert Counter(r["language"] for r in rows) == {"zh": 12, "en": 18, "zh-en": 2, "none": 4}
    report = json.loads((HERE / "baseline.json").read_text())
    assert len(report["results"]) == len(rows) == len({r["id"] for r in rows})
    for row in rows:
        if row["document"]:
            assert 1 <= int(row["page"]) <= SOURCES[row["document"]]["pages"]
            assert row["anchor"] and row["reference"]
        for name, page, score in report["results"][row["id"]]["hits"]:
            assert name in {k + ".pdf" for k in SOURCES}
            assert 1 <= page <= SOURCES[Path(name).stem]["pages"]
            assert isinstance(score, (float, int))
    path = tmp_path / "wrong.pdf"
    path.write_bytes(b"unverified")
    with pytest.raises(ValueError):
        verify(path, SOURCES["uav"])


def test_synthetic_bundle(tmp_path):
    root, other = tmp_path / "one", tmp_path / "two"
    generate(root)
    generate(other)
    with pytest.raises(FileExistsError):
        generate(root)
    assert len(list(root.iterdir())) == 6
    for path in root.iterdir():
        assert path.read_bytes() == (other / path.name).read_bytes()

    def read(name):
        data = json.loads((root / (name + ".json")).read_text())
        assert data["source"] == "synthetic"
        assert (data["road_id"], data["frame_id"], data["scenario_id"]) == (
            request.road.road_id, request.road.frame_id, request.scenario_id)
        return data

    request = sections.Request.model_validate_json((root / "synthetic.road.json").read_bytes())
    assert sections.measure(request)["sections"][1]["max_clear_m"] == pytest.approx(0.9)
    track, risk, sim = read("track"), read("risk"), read("simulation")
    assert read("environment")["surface"] == "dry"
    assert risk["distress_id"] == request.distresses[0].distress_id
    assert risk["track_id"] == track["track_id"]
    samples = track["samples"]
    assert samples[0]["speed_mps"] == sim["initial_speed_mps"]
    assert samples[-1]["t_s"] == sim["duration_s"]
    for a, b in zip(samples, samples[1:]):
        dt = b["t_s"] - a["t_s"]
        assert dt == sim["step_s"] > 0
        assert 0 <= a["s_m"] < b["s_m"] <= request.road.length
        assert 0 <= b["d_m"] == a["d_m"] <= request.road.width
        assert (b["speed_mps"] - a["speed_mps"]) / dt == a["acceleration_mps2"]
        assert b["s_m"] - a["s_m"] == (a["speed_mps"] + b["speed_mps"]) * dt / 2

    ctx = Context(None, root, ("synthetic",))
    for task in ("distress", "cycling", risk["task"], sim["task"]):
        response = ask(ctx, Turn(intent=task, dataset="synthetic", question="fixture"))
        event, = response["events"]
        if task == "distress":
            assert event["data"]["records"][0]["kind"] == "pothole"
        elif task == "cycling":
            assert event["data"]["cohort"]["included"] == 4
        else:
            assert event == dict(tool=task, status="not_implemented", data={})


def test_offline_plan():
    script = HERE.parent / "a10" / "plan.sh"
    subprocess.run(["bash", "-n", script], check=True)
    subprocess.run(["bash", "-n", script.with_name("config.example.sh")], check=True)

    def run(env, *args):
        return subprocess.run(["/bin/bash", script, *args], env=env, capture_output=True, text=True)

    env = dict(CT_LOCAL_MODEL="/placeholder/model", CT_RUNTIME_VERSION="0.10.2",
               CT_PORT="9123", CT_MODEL_REVISION="0"*40, CT_CONTEXT="1024",
               CT_MEMORY_FRACTION="0.5", VLLM_API_KEY="never-print")
    result = run(env)
    assert result.returncode == 0 and "DRY RUN ONLY" in result.stdout
    assert "--host 127.0.0.1" in result.stdout and "never-print" not in result.stdout + result.stderr
    assert run({}).returncode == run(env, "--execute").returncode == 2
    for change in ({"CT_CONTEXT": "32769"}, {"CT_PORT": "90000"}, {"CT_MEMORY_FRACTION": "1"},
                   {"CT_LOCAL_MODEL": "remote/name"}, {"CT_MODEL_REVISION": "main"}):
        assert run(env | change).returncode == 2
