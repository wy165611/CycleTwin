"""Offline synthetic-only regression tests for repair_priority.py."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from repair_priority import BatchInput, agent_read_only_view, evaluate

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/repair-priority-synthetic.json"
SCALE = {
    "grade": "B", "unit": "m", "calibration_id": "synthetic-map",
    "basis": "synthetic planar fixture", "error_bound_m": 0.1,
}
WEIGHTS = {"crossing": 0.4, "offset": 0.3, "slowdown": 0.3}


def call(path, *args, code=0):
    proc = subprocess.run(
        [sys.executable, ROOT / "repair_priority.py", str(path), *args],
        capture_output=True, timeout=15,
    )
    assert proc.returncode == code, proc.stderr
    if code:
        assert not proc.stdout and proc.stderr and b"Traceback" not in proc.stderr
        return proc.stderr
    assert not proc.stderr
    return proc.stdout


def invoke(path, *args, code=0):
    raw = call(path, *args, code=code)
    return raw if code else json.loads(raw)


def run(tmp_path, data, *args, code=0):
    path = tmp_path / "synthetic-repair.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return invoke(path, *args, code=code)


def record(source_id, **extra):
    return {
        "schema_version": "0.1",
        "road_id": "synthetic-road",
        "frame_id": "synthetic-frame",
        "axes": "s_forward_d_to_curb",
        "source": "synthetic",
        "source_id": source_id,
        "scale": dict(SCALE),
        **extra,
    }


def geometry(kind, source_id):
    low, high = (0.9, 1.6) if kind == "center" else (1.8, 2.5)
    road = record(source_id, length=6, width=2.5)
    distress = record(
        source_id, distress_id="synthetic-d1",
        contour=[[2, low], [4, low], [4, high], [2, high]],
    )
    return road, distress


def row(offset=0.0, crossing="no", response="riding", slow=False, upstream_free="yes"):
    if response != "riding":
        return {
            "source": "synthetic", "upstream_free": upstream_free, "offset_m": offset,
            "crossing": crossing, "response": response, "upstream": None,
            "min_speed_mps": None,
        }
    return {
        "source": "synthetic", "upstream_free": upstream_free, "offset_m": offset,
        "crossing": crossing, "response": "riding",
        "upstream": {"method": "frames", "speeds_mps": [5, 5, 5]},
        "min_speed_mps": 4.0 if slow else 4.8,
    }


UNKNOWN = {
    "source": "synthetic", "upstream_free": "yes", "offset_m": None,
    "crossing": "unknown", "response": "unknown", "upstream": None,
    "min_speed_mps": None,
}


def candidate(cid="synthetic-a", kind="center", observations=(), **changes):
    road, distress = geometry(kind, cid)
    data = {
        "candidate_id": cid,
        "source": "synthetic",
        "scenario_id": f"{cid}-section",
        "road": road,
        "distresses": [distress],
        "station_m": 3,
        "observations": list(observations),
    }
    return data | changes


def batch(candidates, weights=None):
    return {
        "schema_version": "0.1",
        "source": "synthetic",
        "weights": weights or dict(WEIGHTS),
        "candidates": candidates,
    }


def low_rows(n=20):
    return [row(offset=0.0, crossing="no", slow=False) for _ in range(n)]


def high_rows(n=20):
    return [
        row(offset=0.3, crossing="yes" if index == 0 else "no", slow=True)
        for index in range(n)
    ]


def metrics_by_id(output):
    return {item["candidate_id"]: item for item in output["candidates"]}


def group_ids(ranking):
    return [group["candidate_ids"] for group in ranking["groups"]]


def test_example_ranking_reversal_and_fields():
    output = invoke(EXAMPLE)
    assert output["source"] == "synthetic" and output["experimental"] is True
    assert output["thresholds"] == {
        "offset_m": 0.25, "slowdown": 0.15, "crossing_rate": 0.05, "missing_warn": 0.1,
    }
    assert output["weights"]["crossing"] == pytest.approx(0.4)
    assert output["weights"]["normalized"] == pytest.approx(WEIGHTS)
    candidates = metrics_by_id(output)
    center = candidates["synthetic-center"]
    curb = candidates["synthetic-curb"]
    assert center["width_loss"]["loss_ratio"] == pytest.approx(0.64)
    assert center["width_loss"]["loss_m"] == pytest.approx(1.6)
    assert curb["width_loss"]["loss_ratio"] == pytest.approx(0.28)
    assert curb["width_loss"]["max_clear_m"] == pytest.approx(1.8)

    width = output["rankings"]["width_loss"]
    behavior = output["rankings"]["behavior_risk"]
    assert group_ids(width) == [["synthetic-center"], ["synthetic-curb"]]
    assert behavior["status"] == "ranked" and behavior["label"] == "可排序"
    assert group_ids(behavior) == [["synthetic-curb"], ["synthetic-center"]]

    center_crossing = center["behavior"]["metrics"]["crossing"]
    assert center_crossing == center_crossing | {
        "numerator": 0, "no": 10, "unknown": 0, "denominator": 10, "included": 10,
        "rate": 0.0, "lower": 0.0, "upper": 0.0, "threshold_comparison": "below",
    }
    center_offset = center["behavior"]["metrics"]["offset"]
    assert (center_offset["numerator"], center_offset["denominator"]) == (2, 10)
    assert center_offset["criterion_m"] == 0.25
    assert center["behavior"]["metrics"]["slowdown"]["numerator"] == 1
    assert center["behavior"]["metrics"]["slowdown"]["criterion"] == 0.15
    assert center["behavior"]["speed_counts"]["pushes"] == 1
    assert center["behavior"]["speed_counts"]["stops"] == 0

    curb_crossing = curb["behavior"]["metrics"]["crossing"]
    assert curb_crossing["criterion"] == 0.05
    assert curb_crossing["threshold_comparison"] == "at_or_above"
    assert curb_crossing["rate"] == pytest.approx(0.2)
    assert curb["behavior"]["speed_counts"]["stops"] == 2
    assert curb["behavior"]["speed_counts"]["pushes"] == 1
    assert curb["behavior"]["speed_counts"]["coded_full_reduction"] == 3
    assert curb["behavior"]["metrics"]["slowdown"]["numerator"] == 6

    for item in output["candidates"]:
        metrics = item["behavior"]["metrics"]
        assert sum(metric["score_contribution"] for metric in metrics.values()) == pytest.approx(
            item["behavior"]["score"]
        )
    assert center["behavior"]["score"] == pytest.approx(0.09)
    assert curb["behavior"]["score"] == pytest.approx(0.44)
    assert center["behavior"]["score_sensitivity"] == pytest.approx(
        {"lower": 0.09, "upper": 0.09}
    )
    assert output["limitations"]


@pytest.mark.parametrize("first_kind,first_rows,expected_width,expected_behavior", [
    ("center", "low", ["synthetic-a", "synthetic-b"], ["synthetic-b", "synthetic-a"]),
    ("curb", "high", ["synthetic-b", "synthetic-a"], ["synthetic-a", "synthetic-b"]),
])
def test_two_ranking_reversals_both_directions(
    tmp_path, first_kind, first_rows, expected_width, expected_behavior
):
    first_obs = low_rows() if first_rows == "low" else high_rows()
    second_obs = high_rows() if first_rows == "low" else low_rows()
    second_kind = "curb" if first_kind == "center" else "center"
    data = batch([
        candidate("synthetic-a", first_kind, first_obs),
        candidate("synthetic-b", second_kind, second_obs),
    ])
    output = run(tmp_path, data)
    assert group_ids(output["rankings"]["width_loss"]) == [
        [expected_width[0]], [expected_width[1]],
    ]
    behavior = output["rankings"]["behavior_risk"]
    assert behavior["status"] == "ranked"
    assert group_ids(behavior) == [[expected_behavior[0]], [expected_behavior[1]]]


def test_partial_missing_counts_bounds_and_contributions(tmp_path):
    observations = (
        [row(offset=0.3, crossing="no", slow=True) for _ in range(4)]
        + [row(offset=0.0, crossing="no", slow=True) for _ in range(3)]
        + [row(offset=0.0, crossing="no", slow=False) for _ in range(11)]
        + [UNKNOWN | {"crossing": "no"} for _ in range(2)]
    )
    output = run(tmp_path, batch([candidate(observations=observations)]))
    behavior = output["candidates"][0]["behavior"]
    assert behavior["included"] == 20
    assert behavior["cohort"]["included"] == 20
    offset = behavior["metrics"]["offset"]
    assert (offset["numerator"], offset["no"], offset["unknown"]) == (4, 14, 2)
    assert offset["denominator"] == 18
    assert offset["rate"] == pytest.approx(4 / 18)
    assert offset["lower"] == pytest.approx(0.2)
    assert offset["upper"] == pytest.approx(0.3)
    assert offset["missing_rate"] == pytest.approx(0.1)
    assert offset["missing_warning"] is False
    slowdown = behavior["metrics"]["slowdown"]
    assert slowdown["denominator"] == 18 and slowdown["unknown"] == 2
    assert slowdown["rate"] == pytest.approx(7 / 18)
    assert slowdown["lower"] == pytest.approx(0.35)
    assert slowdown["upper"] == pytest.approx(0.45)
    crossing = behavior["metrics"]["crossing"]
    assert crossing["threshold_comparison"] == "below"
    assert sum(metric["score_contribution"] for metric in behavior["metrics"].values()) == pytest.approx(
        behavior["score"]
    )
    assert behavior["score"] == pytest.approx(11 / 60)
    assert behavior["score_sensitivity"] == pytest.approx({"lower": 0.165, "upper": 0.225})
    assert behavior["rankable"] is True
    assert output["rankings"]["behavior_risk"]["status"] == "ranked"


def test_partial_missing_overlap_holds_ranking(tmp_path):
    partial = (
        [row(offset=0.3, crossing="no", slow=True) for _ in range(4)]
        + [row(offset=0.0, crossing="no", slow=True) for _ in range(3)]
        + [row(offset=0.0, crossing="no", slow=False) for _ in range(11)]
        + [UNKNOWN | {"crossing": "no"} for _ in range(2)]
    )
    overlapping = (
        [row(offset=0.3, crossing="no", slow=True) for _ in range(4)]
        + [row(offset=0.0, crossing="no", slow=True) for _ in range(6)]
        + [row(offset=0.0, crossing="no", slow=False) for _ in range(10)]
    )
    output = run(tmp_path, batch([
        candidate("synthetic-a", observations=partial),
        candidate("synthetic-b", observations=overlapping),
    ]))
    candidates = metrics_by_id(output)
    assert candidates["synthetic-a"]["behavior"]["score"] == pytest.approx(11 / 60)
    assert candidates["synthetic-b"]["behavior"]["score"] == pytest.approx(0.21)
    assert candidates["synthetic-a"]["behavior"]["score_sensitivity"]["upper"] >= 0.21
    ranking = output["rankings"]["behavior_risk"]
    assert ranking["status"] == "hold" and ranking["label"] == "暂不能排序"
    assert ranking["groups"] == []
    assert ranking["hold_reasons"] == [
        "synthetic-a/synthetic-b:score_sensitivity_interval_overlap"
    ]


def test_crossing_sensitivity_interval_across_5pct_holds(tmp_path):
    observations = (
        [row(offset=0.0, crossing="yes", slow=False) for _ in range(2)]
        + [row(offset=0.0, crossing="no", slow=False) for _ in range(43)]
        + [UNKNOWN for _ in range(5)]
    )
    output = run(tmp_path, batch([candidate(observations=observations)]))
    crossing = output["candidates"][0]["behavior"]["metrics"]["crossing"]
    assert (crossing["numerator"], crossing["denominator"], crossing["unknown"]) == (2, 45, 5)
    assert crossing["rate"] == pytest.approx(2 / 45)
    assert crossing["lower"] == pytest.approx(0.04)
    assert crossing["upper"] == pytest.approx(0.14)
    assert crossing["threshold_comparison"] == "uncertain"
    ranking = output["rankings"]["behavior_risk"]
    assert ranking["status"] == "hold" and ranking["label"] == "暂不能排序"
    assert ranking["groups"] == []
    assert "synthetic-a:crossing_rate_sensitivity_straddles_5pct" in ranking["hold_reasons"]


def test_all_undeterminable_holds(tmp_path):
    output = run(tmp_path, batch([candidate("synthetic-a", observations=[UNKNOWN] * 3)]))
    behavior = output["candidates"][0]["behavior"]
    for metric in behavior["metrics"].values():
        assert metric["numerator"] == 0 and metric["denominator"] == 0
        assert metric["rate"] is None
        assert metric["lower"] == 0.0 and metric["upper"] == 1.0
        assert metric["missing_warning"] is True
    assert behavior["score"] is None
    assert behavior["score_sensitivity"] == {"lower": None, "upper": None}
    assert "all_undeterminable" in behavior["hold_reasons"]
    ranking = output["rankings"]["behavior_risk"]
    assert ranking["status"] == "hold" and ranking["label"] == "暂不能排序"
    assert ranking["groups"] == []
    assert output["rankings"]["width_loss"]["status"] == "ranked"


def test_no_data_and_no_included_rows_hold(tmp_path):
    empty = run(tmp_path, batch([candidate("synthetic-empty", observations=[])]))
    empty_behavior = empty["candidates"][0]["behavior"]
    assert empty_behavior["total"] == 0 and empty_behavior["included"] == 0
    for metric in empty_behavior["metrics"].values():
        assert metric["denominator"] == 0 and metric["rate"] is None
        assert metric["lower"] is None and metric["upper"] is None
        assert metric["missing_warning"] is None
    assert empty_behavior["hold_reasons"] == ["no_observations"]
    assert empty_behavior["score"] is None
    assert empty["rankings"]["behavior_risk"]["label"] == "暂不能排序"

    excluded = run(tmp_path, batch([candidate("synthetic-excluded", observations=[
        row(crossing="yes", upstream_free="no"),
        UNKNOWN | {"upstream_free": "unknown"},
    ])]))
    behavior = excluded["candidates"][0]["behavior"]
    assert behavior["cohort"] == {
        "included": 0, "excluded_nonfree": 1, "unknown_free_flow": 1,
    }
    assert behavior["hold_reasons"] == ["no_included_observations"]
    assert excluded["rankings"]["behavior_risk"]["label"] == "暂不能排序"


def test_tie_output_is_stable_by_candidate_id(tmp_path):
    data_a = batch([
        candidate("synthetic-a", "center", low_rows(10)),
        candidate("synthetic-b", "center", low_rows(10)),
    ])
    data_b = batch(list(reversed(data_a["candidates"])))
    path_a = tmp_path / "a.json"
    path_b = tmp_path / "b.json"
    path_a.write_text(json.dumps(data_a), encoding="utf-8")
    path_b.write_text(json.dumps(data_b), encoding="utf-8")
    raw_a = call(path_a)
    raw_b = call(path_b)
    assert raw_a == raw_b
    output = json.loads(raw_a)
    width_group = output["rankings"]["width_loss"]["groups"][0]
    assert width_group == {
        "rank": 1, "value": pytest.approx(0.64), "tied": True,
        "candidate_ids": ["synthetic-a", "synthetic-b"],
    }
    behavior_group = output["rankings"]["behavior_risk"]["groups"][0]
    assert behavior_group["tied"] is True
    assert behavior_group["candidate_ids"] == ["synthetic-a", "synthetic-b"]
    assert behavior_group["value"] == pytest.approx(0.0)


def test_weight_sensitivity_and_cli_overrides_flip_ranking(tmp_path):
    crossing_heavy = [row(offset=0.0, crossing="yes", slow=False) for _ in range(20)]
    avoidance_heavy = [row(offset=0.3, crossing="no", slow=True) for _ in range(20)]
    data = batch([
        candidate("synthetic-a", "center", crossing_heavy),
        candidate("synthetic-b", "curb", avoidance_heavy),
    ], weights={"crossing": 0.8, "offset": 0.1, "slowdown": 0.1})
    first = run(tmp_path, data)
    assert group_ids(first["rankings"]["behavior_risk"]) == [["synthetic-a"], ["synthetic-b"]]
    assert first["candidates"][0]["behavior"]["score"] == pytest.approx(0.8)
    assert first["candidates"][1]["behavior"]["score"] == pytest.approx(0.2)

    path = tmp_path / "weights.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    second = invoke(
        path,
        "--weight-crossing", "0.1",
        "--weight-offset", "0.45",
        "--weight-slowdown", "0.45",
    )
    assert second["weights"]["normalized"] == pytest.approx(
        {"crossing": 0.1, "offset": 0.45, "slowdown": 0.45}
    )
    assert group_ids(second["rankings"]["behavior_risk"]) == [["synthetic-b"], ["synthetic-a"]]
    assert second["candidates"][0]["behavior"]["score"] == pytest.approx(0.1)
    assert second["candidates"][1]["behavior"]["score"] == pytest.approx(0.9)

    third = invoke(path, "--weight-crossing", "8", "--weight-offset", "1",
                   "--weight-slowdown", "1")
    assert third["weights"]["normalized"] == pytest.approx(
        {"crossing": 0.8, "offset": 0.1, "slowdown": 0.1}
    )
    assert group_ids(third["rankings"]["behavior_risk"]) == [["synthetic-a"], ["synthetic-b"]]


def test_stops_and_pushes_counted_in_slowdown_and_listed_separately(tmp_path):
    observations = [
        row(offset=0.0, crossing="no", response="distress_stop"),
        row(offset=0.0, crossing="no", response="distress_push"),
        row(offset=0.0, crossing="no", response="distress_stop_and_push"),
        row(offset=0.0, crossing="no", slow=False),
    ]
    output = run(tmp_path, batch([candidate("synthetic-a", observations=observations)]))
    behavior = output["candidates"][0]["behavior"]
    slowdown = behavior["metrics"]["slowdown"]
    assert slowdown["numerator"] == 3 and slowdown["denominator"] == 4
    assert slowdown["rate"] == pytest.approx(0.75)
    speed = behavior["speed_counts"]
    assert speed["stops"] == 2 and speed["pushes"] == 2
    assert speed["coded_full_reduction"] == 3


@pytest.mark.parametrize("change,needle", [
    ({"root_source": "manual"}, b"source"),
    ({"candidate_source": "measured"}, b"source"),
    ({"observation_source": "manual"}, b"synthetic observations required"),
    ({"road_source": "manual"}, b"synthetic geometry required for road"),
    ({"distress_source": "scenario"}, b"synthetic geometry required for distresses"),
])
def test_rejects_non_synthetic_sources(tmp_path, change, needle):
    data = batch([candidate("synthetic-a", observations=[row()])])
    if change.get("root_source"):
        data["source"] = change["root_source"]
    elif change.get("candidate_source"):
        data["candidates"][0]["source"] = change["candidate_source"]
    elif change.get("observation_source"):
        data["candidates"][0]["observations"][0]["source"] = change["observation_source"]
    elif change.get("road_source"):
        road = data["candidates"][0]["road"]
        road["source"] = change["road_source"]
        road["scale"].update(grade="A", independent_check_id="synthetic-check")
        data["candidates"][0]["distresses"][0]["source"] = "manual"
        data["candidates"][0]["distresses"][0]["scale"].update(
            grade="A", independent_check_id="synthetic-check"
        )
    else:
        data["candidates"][0]["distresses"][0]["source"] = change["distress_source"]
    stderr = run(tmp_path, data, code=2)
    assert needle in stderr


@pytest.mark.parametrize("change", [
    {"scale_grade_c": True},
    {"scale_grade_a": True},
    {"station_m": 7},
    {"scenario_id": " "},
    {"bad_contour": True},
    {"extra_candidate_field": True},
    {"missing_observations": True},
    {"nan_offset": True},
    {"duplicate_candidate": True},
    {"all_zero_weights": True},
    {"negative_weight": True},
    {"nan_weight": True},
])
def test_rejects_unvalidated_inputs(tmp_path, change):
    data = batch([candidate("synthetic-a", observations=[row()])])
    cand = data["candidates"][0]
    if change.get("scale_grade_c"):
        cand["road"]["scale"] = {"grade": "C", "unit": "px"}
        cand["distresses"][0]["scale"] = {"grade": "C", "unit": "px"}
        cand["road"]["axes"] = cand["distresses"][0]["axes"] = "image_xy"
    elif change.get("scale_grade_a"):
        cand["road"]["scale"].update(grade="A", independent_check_id="synthetic-check")
    elif "station_m" in change:
        cand["station_m"] = change["station_m"]
    elif "scenario_id" in change:
        cand["scenario_id"] = change["scenario_id"]
    elif change.get("bad_contour"):
        cand["distresses"][0]["contour"] = [[2, 1], [2, 1], [2, 1]]
    elif change.get("extra_candidate_field"):
        cand["unexpected"] = "synthetic-marker"
    elif change.get("missing_observations"):
        del cand["observations"]
    elif change.get("nan_offset"):
        cand["observations"][0]["offset_m"] = float("nan")
    elif change.get("duplicate_candidate"):
        data["candidates"].append(deepcopy(cand))
    elif change.get("all_zero_weights"):
        data["weights"] = {"crossing": 0.0, "offset": 0.0, "slowdown": 0.0}
    elif change.get("negative_weight"):
        data["weights"]["crossing"] = -0.1
    elif change.get("nan_weight"):
        data["weights"]["crossing"] = float("nan")
    stderr = run(tmp_path, data, code=2)
    assert b"synthetic-marker" not in stderr
    assert b"Traceback" not in stderr


def test_rejects_bad_cli_weights_and_bad_files(tmp_path):
    path = tmp_path / "weights.json"
    path.write_text(json.dumps(batch([candidate(observations=[row()])])), encoding="utf-8")
    for args in (
        ("--weight-crossing", "-1"),
        ("--weight-crossing", "nan"),
        ("--weight-crossing", "0", "--weight-offset", "0", "--weight-slowdown", "0"),
    ):
        assert call(path, *args, code=2)

    bad = tmp_path / "bad.json"
    for raw in (b"{", b"\xff", b'{"a": 1, "a": 2}'):
        bad.write_bytes(raw)
        assert call(bad, code=2)

    link = tmp_path / "link.json"
    link.symlink_to(path)
    assert call(link, code=2)

    missing = tmp_path / "missing.json"
    assert call(missing, code=2)


def test_agent_read_only_view_is_unwired_and_does_not_mutate():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    report = evaluate(BatchInput.model_validate(data))
    snapshot = deepcopy(report)
    view = agent_read_only_view(report)
    assert report == snapshot
    assert view["source"] == "synthetic" and view["experimental"] is True
    assert view["behavior_risk_status"] == "ranked"
    assert view["behavior_risk_label"] == "可排序"
    assert [item["candidate_id"] for item in view["candidate_status"]] == [
        "synthetic-center", "synthetic-curb",
    ]
    assert "observations" not in json.dumps(view)


def test_equal_point_scores_with_non_degenerate_interval_hold(tmp_path):
    uncertain = (
        [row(offset=0.3, crossing="no", slow=False),
         row(offset=0.0, crossing="no", slow=False)]
        + [row(offset=None, crossing="no", slow=False) for _ in range(8)]
    )
    determined = (
        [row(offset=0.3, crossing="no", slow=False) for _ in range(5)]
        + [row(offset=0.0, crossing="no", slow=False) for _ in range(5)]
    )
    output = run(
        tmp_path,
        batch(
            [
                candidate("synthetic-a", "center", uncertain),
                candidate("synthetic-b", "curb", determined),
            ],
            weights={"crossing": 0.0, "offset": 1.0, "slowdown": 0.0},
        ),
    )
    candidates = metrics_by_id(output)
    first = candidates["synthetic-a"]["behavior"]
    second = candidates["synthetic-b"]["behavior"]
    assert first["metrics"]["crossing"]["numerator"] == 0
    assert first["metrics"]["crossing"]["denominator"] == 10
    assert first["metrics"]["crossing"]["unknown"] == 0
    assert second["metrics"]["crossing"]["numerator"] == 0
    assert second["metrics"]["crossing"]["denominator"] == 10
    assert second["metrics"]["crossing"]["unknown"] == 0
    assert first["metrics"]["offset"]["numerator"] == 1
    assert first["metrics"]["offset"]["no"] == 1
    assert first["metrics"]["offset"]["unknown"] == 8
    assert first["metrics"]["offset"]["denominator"] == 2
    assert first["metrics"]["offset"]["rate"] == pytest.approx(0.5)
    assert first["metrics"]["offset"]["lower"] == pytest.approx(0.1)
    assert first["metrics"]["offset"]["upper"] == pytest.approx(0.9)
    assert first["score"] == pytest.approx(0.5)
    assert first["score_sensitivity"] == pytest.approx({"lower": 0.1, "upper": 0.9})
    assert second["metrics"]["offset"]["numerator"] == 5
    assert second["metrics"]["offset"]["no"] == 5
    assert second["metrics"]["offset"]["unknown"] == 0
    assert second["metrics"]["offset"]["denominator"] == 10
    assert second["metrics"]["offset"]["rate"] == pytest.approx(0.5)
    assert second["metrics"]["offset"]["lower"] == pytest.approx(0.5)
    assert second["metrics"]["offset"]["upper"] == pytest.approx(0.5)
    assert second["score"] == pytest.approx(0.5)
    assert second["score_sensitivity"] == pytest.approx({"lower": 0.5, "upper": 0.5})
    ranking = output["rankings"]["behavior_risk"]
    assert ranking["status"] == "hold"
    assert ranking["label"] == "暂不能排序"
    assert ranking["groups"] == []
    assert ranking["hold_reasons"] == [
        "synthetic-a/synthetic-b:score_sensitivity_interval_overlap"
    ]
    width = output["rankings"]["width_loss"]
    assert width["status"] == "ranked"
    assert [group["candidate_ids"] for group in width["groups"]] == [
        ["synthetic-a"], ["synthetic-b"],
    ]
