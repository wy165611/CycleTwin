"""Regression & property tests for priority_grading_v0.py (V0 pilot freeze)."""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
import itertools
import json
from pathlib import Path
import random
import subprocess
import sys

import pytest

from contracts import Distress, Road
from priority_grading_v0 import (
    CrossingBoundary,
    ExposureInput,
    V0Observation,
    aggregate_v0_observations,
    discretize_rates,
    evaluate_controlled_comparison,
    evaluate_exposure_interval,
    evaluate_method_a,
    evaluate_method_b,
    method_a_point_grade,
    percentile_85_exact,
    phi_discrete,
    psi_fused,
    psi_geom_exposure,
    weighted_behavior_score,
    zero_event_upper_bound_95,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/priority-grading-v0-synthetic.json"

SCALE_A = {
    "grade": "B", "unit": "m", "calibration_id": "syn-calib",
    "basis": "synthetic planar check", "error_bound_m": 0.04,
}
SCALE_B = {
    "grade": "B", "unit": "m", "calibration_id": "syn-calib-b",
    "basis": "synthetic fixture", "error_bound_m": 0.10,
}

PAINT_BOUNDARY = CrossingBoundary(
    has_crossable_boundary=True,
    boundary_type="paint_line",
    boundary_description="solid white line between bike lane and motor lane",
)
HARD_BOUNDARY = CrossingBoundary(
    has_crossable_boundary=False,
    boundary_type="none_hard_barrier",
    boundary_description="continuous raised concrete curb barrier",
)
E3_EXPOSURE = ExposureInput(
    separation="non_physical_or_crossable",
    speed_samples_kmh=tuple(30 + i for i in range(20)),  # V85 = 46.15 > 40
    vehicle_count=90,
    duration_s=900.0,  # Q = 360 > 300
)
E1_HARD = ExposureInput(separation="hard_physical")


def _road(width=3.0, length=10.0, scale=None, source="synthetic"):
    return Road.model_validate({
        "schema_version": "0.1", "road_id": "r1", "frame_id": "f1",
        "axes": "s_forward_d_to_curb", "source": source, "source_id": "sr",
        "scale": scale or dict(SCALE_A), "width": width, "length": length,
    })


def _distress(d0, d1, scale=None, distress_id="d1", source="synthetic", **extra):
    return Distress.model_validate({
        "schema_version": "0.1", "road_id": "r1", "frame_id": "f1",
        "axes": "s_forward_d_to_curb", "source": source, "source_id": "sd",
        "scale": scale or dict(SCALE_A), "distress_id": distress_id,
        "contour": [[2.0, d0], [6.0, d0], [6.0, d1], [2.0, d1]],
        **extra,
    })


def _obs(pid, offset=0.0, crossing="no", response="riding", min_speed=4.8,
         upstream_free="yes", upstream="auto"):
    if upstream == "auto":
        upstream = (
            None if response.startswith("distress_")
            else {"method": "frames", "speeds_mps": [5.0, 5.0, 5.0]}
        )
    if upstream is None and response.startswith("distress_") and min_speed == 4.8:
        min_speed_val = None
    else:
        min_speed_val = min_speed
    return V0Observation.model_validate({
        "rider_pass_id": pid,
        "source": "synthetic",
        "upstream_free": upstream_free,
        "offset_m": offset,
        "crossing": crossing,
        "response": response,
        "upstream": upstream,
        "min_speed_mps": min_speed_val,
    })


def _run_cli(path, code=0):
    proc = subprocess.run(
        [sys.executable, ROOT / "priority_grading_v0.py", str(path)],
        capture_output=True, timeout=15,
    )
    assert proc.returncode == code, proc.stderr
    if code:
        assert not proc.stdout and proc.stderr and b"Traceback" not in proc.stderr
        return proc.stderr
    assert not proc.stderr
    return proc.stdout


def test_cli_example_deterministic_and_covers_all_five_revisions():
    raw1 = _run_cli(EXAMPLE)
    raw2 = _run_cli(EXAMPLE)
    assert raw1 == raw2
    out = json.loads(raw1)
    by_id = {c["candidate_id"]: c for c in out["candidates"]}

    # Revision 1 & 5: Parallel view + shared exposure M1 vs M2
    wide = by_id["synthetic-e3-wide-shallow"]
    assert wide["primary_parallel_view"]["method_a"]["grade"] == "HIGH"
    assert wide["primary_parallel_view"]["method_b"]["grade"] == "MEDIUM"
    ab_wide = wide["controlled_ablation_view"]
    assert ab_wide["exposure_identical_guaranteed"] is True
    assert ab_wide["shared_exposure"]["e_min"] == 3 and ab_wide["shared_exposure"]["e_max"] == 3
    assert ab_wide["m1_geometry_plus_exposure"]["grade"] == "HIGH"
    assert ab_wide["m2_geometry_exposure_behavior_fused"]["grade"] == "MEDIUM"
    assert ab_wide["behavior_marginal_effect"] == {
        "status": "downgraded", "delta_tiers": -1, "from": "HIGH", "to": "MEDIUM",
    }
    # Revision 3: reconciled unknown response with confirmed no slowdown
    assert wide["primary_parallel_view"]["method_b"]["consistency_counts"][
        "reconciled_no_slowdown_excludes_stop_push"
    ] == 2
    assert wide["primary_parallel_view"]["method_b"]["metrics"]["crossing"]["reported_fraction"] == "0/40"
    assert wide["primary_parallel_view"]["method_b"]["metrics"]["crossing"]["zero_event_95_upper_bound"] > 0.05
    assert "zero_crossing_95pct_upper_bound_exceeds_5pct" in wide["primary_parallel_view"]["method_b"]["warnings"]

    edge = by_id["synthetic-e3-edge-pothole"]
    assert edge["primary_parallel_view"]["method_a"]["grade"] == "MEDIUM"
    assert edge["primary_parallel_view"]["method_b"]["grade"] == "HIGH"
    assert edge["primary_parallel_view"]["method_a"]["depth_advisory"][0]["advisory_band"] == "high_depth_gt_50mm"
    assert edge["controlled_ablation_view"]["m1_geometry_plus_exposure"]["grade"] == "HIGH"
    assert edge["controlled_ablation_view"]["m2_geometry_exposure_behavior_fused"]["grade"] == "HIGH"

    # Revision 1: insufficient tracks keeps Method A grade, sets Method B and M2 to HOLD
    low_n = by_id["synthetic-low-n-hold"]
    assert low_n["primary_parallel_view"]["method_a"]["grade"] == "HIGH"
    assert low_n["primary_parallel_view"]["method_b"]["grade"] == "HOLD"
    assert "insufficient_sample_size_lt_30" in low_n["primary_parallel_view"]["method_b"]["hold_reasons"]
    assert low_n["controlled_ablation_view"]["m1_geometry_plus_exposure"]["grade"] == "HIGH"
    assert low_n["controlled_ablation_view"]["m2_geometry_exposure_behavior_fused"]["grade"] == "HOLD"

    # Revision 4 + Revision 2: borderline geometry with road_width error -> HOLD; hard barrier -> not_applicable
    border = by_id["synthetic-borderline-geom-hold"]
    ma = border["primary_parallel_view"]["method_a"]
    assert ma["grade"] == "HOLD"
    assert ma["grade_interval"] == ["LOW", "MEDIUM"]
    assert ma["nominal_grade"] == "MEDIUM"
    assert ma["error_box_2d"]["delta_w_m"] == 0.1
    assert ma["error_box_2d"]["delta_c_m"] == 0.2
    mb = border["primary_parallel_view"]["method_b"]
    assert mb["grade"] == "LOW"
    assert mb["metrics"]["crossing"]["not_applicable"] == 32
    assert mb["metrics"]["crossing"]["unknown"] == 0
    assert mb["metrics"]["crossing"]["reported_fraction"] == "N/A (no crossable boundary)"


def test_revision2_boundary_and_rider_dedup_validation():
    # Duplicate rider_pass_id rejected (even across free/non-free rows)
    dup = [_obs("r01"), _obs("r01", upstream_free="no")]
    with pytest.raises(ValueError, match="duplicate rider_pass_id"):
        aggregate_v0_observations(dup, PAINT_BOUNDARY)

    # Crossable boundary forbids not_applicable
    with pytest.raises(ValueError, match="cannot be 'not_applicable'"):
        aggregate_v0_observations([_obs("r01", crossing="not_applicable")], PAINT_BOUNDARY)

    # Non-crossable boundary requires not_applicable
    with pytest.raises(ValueError, match="must be 'not_applicable'"):
        aggregate_v0_observations([_obs("r01", crossing="no")], HARD_BOUNDARY)

    # CrossingBoundary internal consistency
    with pytest.raises(ValueError):
        CrossingBoundary(has_crossable_boundary=True, boundary_type="none_hard_barrier", boundary_description="bad")
    with pytest.raises(ValueError):
        CrossingBoundary(has_crossable_boundary=False, boundary_type="paint_line", boundary_description="bad")
    with pytest.raises(ValueError):
        CrossingBoundary(has_crossable_boundary=True, boundary_type="paint_line", boundary_description="   ")

    # Hard barrier site scores cleanly without crossing denominator HOLD
    obs_hard = [_obs(f"h{i}", offset=0.0, crossing="not_applicable", min_speed=4.8) for i in range(30)]
    res = evaluate_method_b(obs_hard, HARD_BOUNDARY, E1_HARD)
    assert res["grade"] == "LOW"
    assert res["crossing_threshold_comparison"] == "not_applicable"
    assert res["metrics"]["crossing"]["unknown"] == 0
    assert res["metrics"]["crossing"]["not_applicable"] == 30


def test_revision3_reconciliation_and_zero_event_bound():
    # Contradictory distress_stop with confirmed < 15% slowdown MUST be rejected
    bad = [_obs("b1", response="distress_stop", upstream={"method": "frames", "speeds_mps": [5, 5, 5]}, min_speed=4.8)]
    with pytest.raises(ValueError, match="contradictory observation"):
        aggregate_v0_observations(bad, PAINT_BOUNDARY)

    # response=unknown with confirmed NO slowdown -> excludes stop_push even in worst case!
    rows = (
        [_obs(f"u{i}", offset=0.0, crossing="no", response="unknown", min_speed=4.8) for i in range(10)]
        + [_obs(f"r{i}", offset=0.0, crossing="no", response="riding", min_speed=4.8) for i in range(20)]
    )
    res = evaluate_method_b(rows, PAINT_BOUNDARY, E1_HARD)
    assert res["grade"] == "LOW"
    assert res["metrics"]["stop_push"]["yes"] == 0
    assert res["metrics"]["stop_push"]["unknown"] == 0
    assert res["metrics"]["stop_push"]["upper"] == 0.0
    assert res["metrics"]["slowdown"]["unknown"] == 0
    assert res["consistency_counts"]["reconciled_no_slowdown_excludes_stop_push"] == 10

    # response=unknown WITH observed slowdown >= 15% -> slowdown=yes, stop_push=unknown
    rows2 = (
        [_obs(f"s{i}", offset=0.0, crossing="no", response="unknown", min_speed=4.0) for i in range(5)]
        + [_obs(f"r{i}", offset=0.0, crossing="no", response="riding", min_speed=4.8) for i in range(25)]
    )
    res2 = evaluate_method_b(rows2, PAINT_BOUNDARY, E1_HARD)
    assert res2["metrics"]["slowdown"]["yes"] == 5
    assert res2["metrics"]["slowdown"]["unknown"] == 0
    assert res2["metrics"]["stop_push"]["yes"] == 0
    assert res2["metrics"]["stop_push"]["unknown"] == 5
    assert res2["consistency_counts"]["unknown_response_with_observed_slowdown"] == 5
    assert res2["grade"] == "HOLD"  # sp in [0, 5/30=1/6 >= 15%] straddles D1->D3

    # Rule of Three exact check at N=30 (~9.50%)
    ub30 = zero_event_upper_bound_95(30)
    assert 0.094 < ub30 < 0.096


def test_revision4_2d_geometry_error_box_tightness_and_road_width_error():
    # Single-side distress on W=2.5, c=1.8, eps=0.10:
    # road_width_measured=True -> delta_w=0.10, delta_c=0.20 -> HOLD [LOW, MEDIUM]
    r = _road(width=2.5, scale=SCALE_B)
    d = _distress(1.8, 2.5, scale=SCALE_B)
    res_meas = evaluate_method_a(r, (d,), 4.0, scenario_id="sc", road_width_measured=True)
    assert res_meas["grade"] == "HOLD"
    assert res_meas["grade_interval"] == ("LOW", "MEDIUM")
    assert res_meas["error_box_2d"]["endpoint_basis"] == ["road0_distress"]

    # If road width is exact drawing (road_width_measured=False): delta_w=0, delta_c=0.10
    # c in [1.7, 1.9], W=2.5 -> strictly MEDIUM!
    res_exact_w = evaluate_method_a(r, (d,), 4.0, scenario_id="sc", road_width_measured=False)
    assert res_exact_w["grade"] == "MEDIUM"
    assert res_exact_w["grade_interval"] == ("MEDIUM", "MEDIUM")

    # Exhaustive corner tightness check on random 2D boxes (c', W')
    rng = random.Random(42)
    for _ in range(300):
        w = Fraction(rng.randint(15, 40), 10)
        c = Fraction(rng.randint(1, int(w * 10) - 1), 10)
        dw = Fraction(rng.randint(0, 10), 100)
        dc = Fraction(rng.randint(0, 20), 100)
        if w - dw <= 0:
            continue
        w_lo, w_hi = w - dw, w + dw
        c_lo, c_hi = max(Fraction(0), c - dc), c + dc
        g_min_formula = 1 if c_hi >= w_lo else method_a_point_grade(c_hi, w_lo, True)
        g_max_formula = method_a_point_grade(c_lo, w_hi, True)
        # Grid sample inside box
        w_grid = [w_lo + (w_hi - w_lo) * Fraction(k, 6) for k in range(7)]
        c_grid = [c_lo + (c_hi - c_lo) * Fraction(k, 6) for k in range(7)]
        vals = []
        for wp in w_grid:
            for cp in c_grid:
                cp_clamped = min(cp, wp)
                vals.append(method_a_point_grade(cp_clamped, wp, has_occupancy=(cp_clamped < wp)))
        assert g_min_formula <= min(vals) <= max(vals) <= g_max_formula


def test_runner_up_can_become_widest_with_endpoint_error(tmp_path):
    road = _road(width=2.90, scale=SCALE_B)

    def defects(pairs):
        return tuple(_distress(lo, hi, scale=SCALE_B, distress_id=f"d{i}")
                     for i, (lo, hi) in enumerate(pairs))

    nominal = defects([(1.39, 1.44), (2.82, 2.90)])
    perturbed = defects([(1.32, 1.35), (2.88, 2.90)])  # All movements <= 0.10 m.
    # Exercise the offline CLI, including serialization of the asymmetric interval.
    batch = json.loads(EXAMPLE.read_text())
    row = batch["candidates"][0]
    row.update(road=road.model_dump(mode="json"), station_m=4.0, road_width_measured=False,
               distresses=[d.model_dump(mode="json") for d in nominal], observations=[])
    batch["candidates"] = [row]
    path = tmp_path / "competing-spans.json"
    path.write_text(json.dumps(batch))
    result = json.loads(_run_cli(path))["candidates"][0]["primary_parallel_view"]["method_a"]

    assert result["nominal_grade"] == "HIGH"
    assert result["grade"] == "HOLD"
    assert result["grade_interval"] == ["MEDIUM", "HIGH"]
    assert result["error_box_2d"]["c_interval_m"] == [1.29, 1.58]
    assert result["error_box_2d"]["delta_c_m"] == 0.19
    witness = evaluate_method_a(road, perturbed, 4.0, scenario_id="sc", road_width_measured=False)
    assert witness["max_clear_m"] == 1.53
    assert witness["nominal_grade"] == "MEDIUM"


def test_uncompetitive_interior_span_does_not_widen_clearance_interval():
    # Largest endpoint error (0.20 m) belongs to a tiny interior span, not the widest.
    road = _road(width=2.9, scale=SCALE_B)
    defects = (_distress(1.39, 2.51, scale=SCALE_B),
               _distress(2.61, 2.90, scale=SCALE_B, distress_id="d2"))
    result = evaluate_method_a(road, defects, 4.0, scenario_id="sc", road_width_measured=False)
    assert result["grade"] == "HIGH"
    assert result["error_box_2d"]["c_interval_m"] == [1.29, 1.49]


def test_math_monotonicity_mece_and_coupled_box_tightness():
    # 1. Phi exhaustive 3^5=243 states, 7,776 comparable pairs
    states = list(itertools.product((0, 1, 2), (0, 1, 2), (0, 1, 2), (0, 1, 2), (1, 2, 3)))
    mono_pairs = 0
    for x in states:
        for y in states:
            if all(a <= b for a, b in zip(x, y)):
                mono_pairs += 1
                assert phi_discrete(*x) <= phi_discrete(*y)
    assert mono_pairs == 6 ** 5

    # 2. Psi_A+E and Psi_fused global monotonicity
    for a1, a2 in itertools.product((1, 2, 3), repeat=2):
        for e1, e2 in itertools.product((1, 2, 3), repeat=2):
            if a1 <= a2 and e1 <= e2:
                assert psi_geom_exposure(a1, e1) <= psi_geom_exposure(a2, e2)
    for m1, m2 in itertools.product((1, 2, 3), repeat=2):
        for b1, b2 in itertools.product((1, 2, 3), repeat=2):
            if m1 <= m2 and b1 <= b2:
                assert psi_fused(m1, b1) <= psi_fused(m2, b2)

    # 3. Exhaustive coupled uncertainty box tightness WITH Revision 3 row types
    rng = random.Random(2026)
    for _ in range(150):
        n = rng.randint(1, 10)
        # Counts for (sp, slow) row categories:
        # (1,1), (0,1), (0,0), (0,?), (?,1), (?,?)
        cats = rng.choices(["11", "01", "00", "0u", "u1", "uu"], k=n)
        y_c = rng.randint(0, n)
        u_c = rng.randint(0, n - y_c)
        y_o = rng.randint(0, n)
        u_o = rng.randint(0, n - y_o)
        e_lo = rng.randint(1, 3)
        e_hi = rng.randint(e_lo, 3)
        e_vals = [e_lo] if e_lo == e_hi else ([1, 3] if rng.random() < 0.3 and e_lo == 1 and e_hi == 3 else list(range(e_lo, e_hi + 1)))

        y_sp = cats.count("11")
        u_sp = cats.count("u1") + cats.count("uu")
        y_sl = cats.count("11") + cats.count("01") + cats.count("u1")
        u_sl = cats.count("0u") + cats.count("uu")

        L = (Fraction(y_c, n), Fraction(y_sp, n), Fraction(y_o, n), Fraction(y_sl, n))
        U = (Fraction(y_c + u_c, n), Fraction(y_sp + u_sp, n), Fraction(y_o + u_o, n), Fraction(y_sl + u_sl, n))
        f_min = phi_discrete(*discretize_rates(*L), e_lo)
        f_max = phi_discrete(*discretize_rates(*U), e_hi)

        # Enumerate feasible (y_sp', y_sl') pairs respecting row constraints
        n_0u = cats.count("0u")
        n_u1 = cats.count("u1")
        n_uu = cats.count("uu")
        obs_min, obs_max = 3, 1
        for k_c in range(u_c + 1):
            for k_o in range(u_o + 1):
                for k_0u in range(n_0u + 1):
                    for k_u1 in range(n_u1 + 1):
                        for k_uu_sp in range(n_uu + 1):
                            for k_uu_sl_extra in range(n_uu - k_uu_sp + 1):
                                r = (
                                    Fraction(y_c + k_c, n),
                                    Fraction(y_sp + k_u1 + k_uu_sp, n),
                                    Fraction(y_o + k_o, n),
                                    Fraction(y_sl + k_0u + k_uu_sp + k_uu_sl_extra, n),
                                )
                                sub = discretize_rates(*r)
                                for e in e_vals:
                                    val = phi_discrete(*sub, e)
                                    obs_min = min(obs_min, val)
                                    obs_max = max(obs_max, val)
        assert (f_min, f_max) == (obs_min, obs_max)


def test_exact_thresholds_and_weighted_score_na_boundary():
    # Exact V85 Type 7 interpolation
    assert percentile_85_exact(list(range(20, 40))) == Fraction(723, 20)
    # Exact floating-point trap: W=2.8, c=2.1 -> loss_ratio = 1/4 -> MEDIUM
    assert method_a_point_grade(Fraction(21, 10), Fraction(28, 10), True) == 2
    # Negative exposure inputs rejected even under hard_physical
    with pytest.raises(ValueError):
        evaluate_exposure_interval(ExposureInput(separation="hard_physical", v85_kmh=-1))
    # Weighted score with no crossable boundary treats crossing as exact 0
    obs_hard = [_obs(f"h{i}", offset=0.30, crossing="not_applicable", min_speed=4.0) for i in range(30)]
    agg = aggregate_v0_observations(obs_hard, HARD_BOUNDARY)
    score, lo, hi = weighted_behavior_score(agg["metrics_exact"], has_crossable_boundary=False)
    assert score == lo == hi == Fraction(1, 2)  # 0.5*0 + 0.2*1 + 0.3*1


def test_cli_rejects_bad_inputs_and_symlinks(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    # Non-synthetic source rejected
    bad_src = deepcopy(data)
    bad_src["source"] = "manual"
    p = tmp_path / "bad_src.json"
    p.write_text(json.dumps(bad_src), encoding="utf-8")
    assert _run_cli(p, code=2)

    # Duplicate rider_pass_id rejected
    bad_dup = deepcopy(data)
    bad_dup["candidates"][0]["observations"][1]["rider_pass_id"] = bad_dup["candidates"][0]["observations"][0]["rider_pass_id"]
    p2 = tmp_path / "bad_dup.json"
    p2.write_text(json.dumps(bad_dup), encoding="utf-8")
    assert b"duplicate rider_pass_id" in _run_cli(p2, code=2)

    # Symlink rejected
    link = tmp_path / "link.json"
    link.symlink_to(EXAMPLE)
    assert _run_cli(link, code=2)
