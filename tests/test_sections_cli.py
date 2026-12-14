"""Subprocess tests with synthetic JSON only."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
CENTRAL = ROOT / "examples/central.json"


def run(path, expected=0):
    proc = subprocess.run([sys.executable, ROOT / "sections.py", path], capture_output=True)
    assert proc.returncode == expected, proc.stderr
    if expected:
        assert not proc.stdout and b"error:" in proc.stderr
        assert b"Traceback" not in proc.stderr
        return proc.stderr
    assert not proc.stderr
    return proc.stdout


@pytest.fixture
def request_data():
    return json.loads(CENTRAL.read_text(encoding="utf-8"))


def save(tmp_path, data):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize("name,clear,loss", [("central", 0.9, 0.64), ("curb", 1.8, 0.28)])
def test_examples_are_repeatable(name, clear, loss):
    path = ROOT / "examples" / f"{name}.json"
    raw = run(path)
    assert run(path) == raw
    output = json.loads(raw)
    assert output["schema_version"] == "0.1"
    assert output["scenario_id"] == f"synthetic-{name}"
    assert output["scope"] == "independent_static_sections"
    for record in [output["road"], *output["distresses"]]:
        assert record["source"] == "synthetic" and record["grade"] == "B"
        assert record["source_id"] == f"synthetic-{name}"
    assert output["distresses"][0]["shape"] == "contour"
    rows = output["sections"]
    assert [r["s_m"] for r in rows] == [0, 3, 6]
    assert [r["max_clear_m"] for r in rows] == pytest.approx([2.5, clear, 2.5])
    assert rows[1]["total_free_m"] == pytest.approx(1.8)
    assert rows[1]["loss_ratio"] == pytest.approx(loss)


def test_empty_road_preserves_station_order_and_duplicates(tmp_path, request_data):
    request_data.update(stations_m=[6, 0, 6], distresses=[])
    result = json.loads(run(save(tmp_path, request_data)))
    assert [r["s_m"] for r in result["sections"]] == [6, 0, 6]
    assert all(r["max_clear_m"] == 2.5 for r in result["sections"])


@pytest.mark.parametrize("changes", [
    {"schema_version": "0.2"}, {"stations_m": []}, {"stations_m": [0, 7]},
    {"stations_m": [True]}, {"stations_m": ["3"]}, {"scenario_id": None},
])
def test_invalid_batch_has_no_partial_output(tmp_path, request_data, changes):
    run(save(tmp_path, request_data | changes), 2)


def test_nonmetric_even_with_scenario(tmp_path, request_data):
    request_data["distresses"][0]["scale"] = dict(grade="C", unit="px")
    assert b"nonmetric" in run(save(tmp_path, request_data), 2)


def test_proxy_needs_scenario_independently_of_grade_b(tmp_path, request_data):
    item = request_data["distresses"][0]
    # Simulate A declarations with dummy references, never actual observations.
    for record in (request_data["road"], item):
        record["source"] = "manual"
        record["scale"].update(grade="A", independent_check_id="synthetic-check")
    del item["contour"]
    item["bbox_proxy"] = [2, 0, 4, 1]
    assert json.loads(run(save(tmp_path, request_data)))["distresses"][0]["shape"] == "bbox_proxy"
    del request_data["scenario_id"]
    assert b"box proxy" in run(save(tmp_path, request_data), 2)


def test_file_and_syntax_errors(tmp_path):
    path = tmp_path / "missing.json"
    run(path, 2)
    for raw in (b"{", b"\xff", b'{"road":1,"road":2}'):
        path.write_bytes(raw)
        run(path, 2)
