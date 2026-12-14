"""Synthetic anonymous rows only. Run the public CLI for integration assertions."""
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys

import pytest

from pilot_stats import Observation, slowdown

ROOT = Path(__file__).resolve().parents[1]
ROW = dict(source="synthetic", upstream_free="yes", crossing="unknown", offset_m=None,
           response="unknown", upstream=None, min_speed_mps=None)
RIDING = ROW | dict(response="riding", upstream=dict(method="frames", speeds_mps=[1, 4, 9]),
                    min_speed_mps=3.4)


def invoke(path, *args, code=0):
    proc = subprocess.run([sys.executable, ROOT / "pilot_stats.py", path, *args],
                          capture_output=True, timeout=10)
    assert proc.returncode == code, proc.stderr
    assert b"private" not in proc.stdout + proc.stderr
    if code:
        assert not proc.stdout and proc.stderr and b"Traceback" not in proc.stderr
        return
    assert not proc.stderr
    return json.loads(proc.stdout)


def run(tmp_path, rows, *args, code=0):
    path = tmp_path / "private.jsonl"
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return invoke(path, *args, code=code)


def test_example():
    report = invoke(ROOT / "examples/pilot-synthetic.jsonl")
    assert report["source"] == "synthetic"
    assert report["total"] == 5 and report["cohort"]["included"] == 4
    assert report["metrics"]["slowdown"]["yes"] == 3


def test_crossing_sensitivity(tmp_path):
    rows = [ROW | dict(crossing=c) for c in ["yes"] * 2 + ["no"] * 43 + ["unknown"] * 5]
    result = run(tmp_path, rows)["metrics"]["crossing"]
    assert result == dict(yes=2, no=43, unknown=5, denominator=45, rate=2/45,
                          missing_rate=0.1, missing_warning=False,
                          lower=0.04, upper=0.14, threshold_comparison="uncertain")


def test_all_unknown(tmp_path):
    metrics = run(tmp_path, [ROW])["metrics"]
    for metric in metrics.values():
        assert metric["rate"] is None and metric["denominator"] == 0
        assert metric["lower"] == 0 and metric["upper"] == 1
        assert metric["missing_warning"] and metric["missing_rate"] == 1
    assert metrics["crossing"]["threshold_comparison"] == "uncertain"


@pytest.mark.parametrize("rows", [[], [ROW | dict(upstream_free="no", crossing="yes"),
                                      ROW | dict(upstream_free="unknown")]])
def test_no_inclusion(tmp_path, rows):
    report = run(tmp_path, rows)
    assert report["cohort"]["included"] == 0
    assert report["cohort"]["unknown_free_flow"] == len(rows) // 2
    for metric in report["metrics"].values():
        for key in ("rate", "lower", "upper", "missing_rate", "missing_warning"):
            assert metric[key] is None
    assert report["metrics"]["crossing"]["threshold_comparison"] is None


def test_independent_missingness_and_boundaries(tmp_path):
    rows = [RIDING | dict(offset_m=-0.25),
            RIDING | dict(upstream=dict(method="gates", distance_m=10, elapsed_s=2.5),
                          crossing="yes"),
            RIDING | dict(min_speed_mps=4.5, offset_m=0.249),
            ROW | dict(crossing="no", offset_m=0.25),
            ROW | dict(offset_m=0)]
    result = run(tmp_path, rows)
    metrics = result["metrics"]
    assert [(metrics[k]["yes"], metrics[k]["denominator"])
            for k in ("offset", "slowdown", "crossing")] == [(2, 4), (2, 3), (1, 2)]
    assert result["speed_counts"]["frames"] == 2 and result["speed_counts"]["gates"] == 1
    assert slowdown(Observation(**rows[2]), Counter()) == -0.125


def test_stops_pushes_and_zero_baseline(tmp_path):
    rows = [ROW | dict(response="distress_stop"), ROW | dict(response="distress_push"),
            ROW | dict(response="distress_stop_and_push"),
            RIDING | dict(upstream=dict(method="frames", speeds_mps=[0, 0, 2]), crossing="yes"),
            ROW | dict(response="distress_stop", upstream_free="no")]
    result = run(tmp_path, rows, "--slowdown", "1")
    assert result["cohort"]["included"] == 4
    counts = result["speed_counts"]
    assert "zero_baseline_slowdown_unknown" in result["warnings"]
    assert counts["stops"] == counts["pushes"] == 2
    assert counts["coded_full_reduction"] == 3 and counts["zero_baseline"] == 1
    assert result["metrics"]["slowdown"]["yes"] == 3
    assert result["metrics"]["slowdown"]["unknown"] == 1
    assert result["metrics"]["crossing"]["yes"] == 1


def test_custom_thresholds_and_even_median(tmp_path):
    row = RIDING | dict(upstream=dict(method="frames", speeds_mps=[2, 6]),
                        crossing="no", offset_m=0.25)
    result = run(tmp_path, [row, ROW], "--offset-m", "0.3", "--slowdown", "0.16",
                 "--crossing-rate", "0.5", "--missing-warn", "0.6")
    assert result["metrics"]["offset"]["no"] == 1
    assert result["metrics"]["slowdown"]["no"] == 1
    assert result["metrics"]["crossing"]["threshold_comparison"] == "uncertain"
    assert not result["metrics"]["crossing"]["missing_warning"]


@pytest.mark.parametrize("bad", [
    dict(crossing="private"), dict(offset_m=float("nan")), dict(offset_m=True),
    dict(upstream=dict(method="gates", distance_m=2, elapsed_s=0)),
    dict(upstream=dict(method="frames", speeds_mps=[])),
    dict(upstream=dict(method="frames", speeds_mps=[-1])),
    dict(min_speed_mps=-1), dict(private="private"),
])
def test_invalid_is_not_a_nonevent(tmp_path, bad):
    run(tmp_path, [ROW, RIDING | bad], code=2)


def test_missing_keys_mixed_sources_and_bad_parameters(tmp_path):
    run(tmp_path, [{}], code=2)
    run(tmp_path, [ROW], "--slowdown", "nan", code=2)
    dummy = ROW | dict(source="manual")  # Synthetic format test only.
    run(tmp_path, [dummy], code=2)
    options = ("--offset-m", "0.2", "--slowdown", "0.1", "--crossing-rate", "0.2",
               "--missing-warn", "0.3")
    run(tmp_path, [dummy, ROW], *options, code=2)
    assert run(tmp_path, [dummy], *options)["source"] == "manual"
