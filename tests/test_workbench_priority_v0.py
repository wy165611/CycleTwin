"""Tests for workbench/priority_v0.py, workbench/trajectory.py, the exposure payload,
the inferred opt-in gate, and POST /api/priority/v0.

The API tests call ``handle_post`` with a stub handler. No socket is opened.
"""
from __future__ import annotations

import copy
from io import BytesIO
import json
from math import cos, pi, sin
from pathlib import Path
import subprocess
import sys
from threading import Lock
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from contracts import Distress, Road
from priority_grading_v0 import BatchV0Input, ExposureInputModel, V0Observation, evaluate_batch
from workbench.priority_v0 import (
    ExposurePayload,
    evaluate_priority_v0,
    max_occupancy_station,
    station_grid,
)
from workbench.trajectory import TrajectoryExtractor, TrajectoryExtractorBase

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/priority-grading-v0-synthetic.json"
OPT_IN = {"allow_inferred": True}
SCALE = {"grade": "B", "unit": "m", "calibration_id": "wb-cal",
         "basis": "lane geometry", "error_bound_m": 0.04}
EXPOSURE = {
    "separation": "non_physical_or_crossable",
    "speed_samples_kmh": [32, 34, 35, 36, 37, 38, 39, 40, 40, 41, 41, 42, 42, 43, 44,
                          44, 45, 45, 46, 48],
    "vehicle_count": 90,
    "duration_s": 900.0,
}
LANE = {"status": "ok", "divider_d_m": 2.6, "reasons": [], "width_m": 3.0,
        "length_m": 10.0, "error_m": 0.04, "divider_type": "paint_line"}
RECT = [[4.0, 0.0], [6.0, 0.0], [6.0, 2.0], [4.0, 2.0]]
TRIANGLE = [[6.5, 0.0], [7.0, 0.0], [6.8, 1.0]]
TRAJECTORY_REASON = "trajectory_extraction_not_implemented"


def _road(length=10.0):
    return {"schema_version": "0.1", "road_id": "r1", "frame_id": "f1",
            "axes": "s_forward_d_to_curb", "source": "inferred", "source_id": "f1",
            "scale": dict(SCALE), "width": 3.0, "length": length}


def _defect(distress_id, contour):
    return {"schema_version": "0.1", "road_id": "r1", "frame_id": "f1",
            "axes": "s_forward_d_to_curb", "source": "inferred", "source_id": "d",
            "scale": dict(SCALE), "distress_id": distress_id, "kind": "cls-1",
            "contour": contour}


def _geometry(*defects, scenario_id="wb-f1"):
    payload = {"schema_version": "0.1", "road": _road(), "distresses": list(defects),
               "stations_m": [5.0]}
    if scenario_id is not None:
        payload["scenario_id"] = scenario_id
    return payload


def _two_defects():
    return _geometry(_defect("D0001", RECT), _defect("D0002", TRIANGLE))


def _obs(pid, source="inferred", offset=0.3):
    return {"rider_pass_id": pid, "source": source, "upstream_free": "yes",
            "offset_m": offset, "crossing": "no", "response": "riding",
            "upstream": {"method": "frames", "speeds_mps": [5.0, 5.0, 5.0]},
            "min_speed_mps": 4.0}


def _by_id(out, distress_id):
    return next(item for item in out["defects"] if item["distress_id"] == distress_id)


class _FakeExtractor(TrajectoryExtractorBase):
    """Records each call. Returns ``rows`` when given, else an empty list with ``reason``."""

    def __init__(self, *, reason=None, rows=(), must_not_run=False):
        self.reason = reason
        self.rows = list(rows)
        self.must_not_run = must_not_run
        self.calls = []

    def observations(self, job, lane, gsd):
        assert not self.must_not_run, "extractor must not run when observations are supplied"
        self.calls.append((job, lane, gsd))
        self.last_reason = None if self.rows else self.reason
        return list(self.rows)


def test_inferred_source_rejected_without_opt_in_and_accepted_with_it():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    top = copy.deepcopy(data)
    top["source"] = "inferred"
    cand = copy.deepcopy(data)
    cand["candidates"][0]["source"] = "inferred"
    obs = copy.deepcopy(data)
    obs["candidates"][0]["observations"][0]["source"] = "inferred"
    for payload in (top, cand, obs):
        with pytest.raises(ValidationError, match="allow_inferred"):
            BatchV0Input.model_validate(payload)
        BatchV0Input.model_validate(payload, context=OPT_IN)


def test_only_literal_true_opts_in_to_inferred():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["source"] = "inferred"
    with pytest.raises(ValidationError):
        BatchV0Input.model_validate(data, context={"allow_inferred": "yes"})


def test_evaluate_batch_needs_explicit_opt_in_for_inferred_candidates():
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["candidates"][0]["source"] = "inferred"
    request = BatchV0Input.model_validate(data, context=OPT_IN)
    with pytest.raises(ValueError, match="synthetic candidate source required"):
        evaluate_batch(request)
    out = evaluate_batch(request, allow_inferred=True)
    target = data["candidates"][0]["candidate_id"]
    row = next(item for item in out["candidates"] if item["candidate_id"] == target)
    assert row["source"] == "inferred"


def test_cli_rejects_inferred_samples(tmp_path):
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    top = copy.deepcopy(data)
    top["source"] = "inferred"
    cand = copy.deepcopy(data)
    cand["candidates"][0]["source"] = "inferred"
    for name, payload in (("top.json", top), ("cand.json", cand)):
        path = tmp_path / name
        path.write_text(json.dumps(payload), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, ROOT / "priority_grading_v0.py", str(path)],
            capture_output=True, timeout=60,
        )
        assert proc.returncode == 2
        assert not proc.stdout and b"Traceback" not in proc.stderr


def test_geometry_hold_returns_hold_reasons_and_no_defects():
    lane = {"status": "unavailable", "reasons": ["lane_not_detected"]}
    out = evaluate_priority_v0(
        {"status": "hold", "reasons": ["gsd_uncalibrated", "srt_not_supplied"]},
        lane, EXPOSURE,
    )
    assert out["status"] == "hold"
    assert out["hold_reasons"] == ["gsd_uncalibrated", "srt_not_supplied"]
    assert out["defects"] == [] and out["scenario_id"] is None


def test_geometry_hold_rejects_observations_for_unknown_defects():
    with pytest.raises(ValueError, match="unknown distress_id"):
        evaluate_priority_v0({"status": "hold", "reasons": ["gsd_not_run"]},
                             LANE, EXPOSURE, {"D0001": [_obs("p1")]})


def test_scenario_without_scenario_id_holds_and_invents_nothing():
    out = evaluate_priority_v0(_geometry(_defect("D0001", RECT), scenario_id=None),
                               LANE, EXPOSURE)
    assert out["status"] == "hold"
    assert out["hold_reasons"] == ["scenario_id_missing"]
    assert out["scenario_id"] is None and out["defects"] == []


def test_one_candidate_per_defect_with_side_by_side_methods_and_no_merged_grade():
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    assert out["status"] == "ok" and out["hold_reasons"] == []
    assert out["scenario_id"] == "wb-f1"
    assert [item["distress_id"] for item in out["defects"]] == ["D0001", "D0002"]
    for item in out["defects"]:
        assert set(item) == {"distress_id", "station", "crossing_boundary",
                             "method_a", "method_b", "warnings"}
        assert "grade" in item["method_a"] and "grade" in item["method_b"]
    assert "grade" not in out
    assert "controlled_ablation_view" not in json.dumps(out)
    json.dumps(out, allow_nan=False)


def test_max_occupancy_ties_go_to_lowest_station():
    # The rectangle blocks d in [0, 2] at every station, so every station ties.
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    station = _by_id(out, "D0001")["station"]
    assert station["station_m"] == 4.0
    assert station["loss_ratio"] == pytest.approx(2 / 3)


def test_max_occupancy_finds_widest_point_of_triangle():
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    assert _by_id(out, "D0002")["station"]["station_m"] == pytest.approx(6.8)


def test_defect_outside_road_has_no_station_and_holds():
    geometry = _geometry(_defect("D0009", [[11.0, 0.0], [12.0, 0.0], [12.0, 1.0]]))
    out = evaluate_priority_v0(geometry, LANE, EXPOSURE)
    item = out["defects"][0]
    assert item["station"] is None
    assert item["method_a"]["hold_reasons"] == ["defect_outside_road"]
    assert item["method_b"]["hold_reasons"] == ["defect_outside_road", TRAJECTORY_REASON]


def test_defect_span_is_clipped_to_the_road():
    road = Road.model_validate(_road())
    distress = Distress.model_validate(
        _defect("D0008", [[9.5, 0.0], [10.5, 0.0], [10.5, 1.0]]))
    station = max_occupancy_station(road, distress, "wb-f1")
    assert station["span_m"] == [9.5, 10.0]
    assert 9.5 <= station["station_m"] <= 10.0


def test_station_grid_keeps_both_ends_without_duplicates():
    grid = station_grid(4.0, 4.12, 0.05)
    assert grid[0] == 4.0 and grid[-1] == pytest.approx(4.12)
    assert len(grid) == 4
    assert station_grid(4.0, 4.0) == [4.0]


def test_max_occupancy_station_is_none_when_defect_off_road():
    road = Road.model_validate(_road())
    distress = Distress.model_validate(
        _defect("D0009", [[11.0, 0.0], [12.0, 0.0], [12.0, 1.0]]))
    assert max_occupancy_station(road, distress, "wb-f1") is None


def test_declared_divider_type_sets_crossable_flag():
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    boundary = out["defects"][0]["crossing_boundary"]
    assert boundary["status"] == "declared"
    assert boundary["has_crossable_boundary"] is True
    assert boundary["boundary_type"] == "paint_line"
    hard = evaluate_priority_v0(_two_defects(), dict(LANE, divider_type="none_hard_barrier"),
                                EXPOSURE)
    assert hard["defects"][0]["crossing_boundary"]["has_crossable_boundary"] is False


def test_missing_divider_is_not_applicable_and_holds_only_method_b():
    lane = dict(LANE, divider_d_m=None, divider_type=None)
    out = evaluate_priority_v0(_two_defects(), lane, EXPOSURE)
    for item in out["defects"]:
        assert item["crossing_boundary"]["status"] == "not_applicable"
        assert item["warnings"] == ["divider_missing"]
        assert item["method_b"]["grade"] == "HOLD"
        assert item["method_b"]["hold_reasons"] == ["crossing_boundary_missing",
                                                    TRAJECTORY_REASON]
    assert _by_id(out, "D0001")["method_a"]["grade"] == "HIGH"


def test_divider_without_type_is_missing_evidence():
    out = evaluate_priority_v0(_two_defects(), dict(LANE, divider_type=None), EXPOSURE)
    item = out["defects"][0]
    assert item["crossing_boundary"]["status"] == "missing_evidence"
    assert item["warnings"] == ["divider_type_undeclared"]
    assert item["method_b"]["hold_reasons"] == ["crossing_boundary_missing", TRAJECTORY_REASON]


def test_invalid_divider_type_is_rejected():
    with pytest.raises(ValueError, match="lane.divider_type"):
        evaluate_priority_v0(_two_defects(), dict(LANE, divider_type="bogus_line"), EXPOSURE)


def test_inferred_observations_reach_method_b_and_other_sources_are_rejected():
    observations = {"D0001": [_obs("p1"), _obs("p2", offset=0.5)]}
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE, observations)
    assert _by_id(out, "D0001")["method_b"]["included"] == 2
    assert _by_id(out, "D0002")["method_b"]["included"] == 0
    with pytest.raises(ValueError, match="source 'inferred'"):
        evaluate_priority_v0(_two_defects(), LANE, EXPOSURE,
                             {"D0001": [_obs("p1", source="synthetic")]})
    with pytest.raises(ValueError, match="source 'inferred'"):
        evaluate_priority_v0(_two_defects(), LANE, EXPOSURE,
                             {"D0001": [_obs("p1", source="manual")]})


def test_strict_inputs_reject_extra_missing_or_inconsistent_fields():
    with pytest.raises(ValueError):
        evaluate_priority_v0(dict(_two_defects(), extra=1), LANE, EXPOSURE)
    with pytest.raises(ValueError):
        evaluate_priority_v0(_two_defects(), dict(LANE, status="maybe"), EXPOSURE)
    with pytest.raises(ValueError):
        evaluate_priority_v0(_two_defects(), LANE, {"vehicle_count": 3})
    with pytest.raises(ValueError):
        evaluate_priority_v0(_two_defects(), LANE, dict(EXPOSURE, v85_kmh=-1))
    with pytest.raises(ValueError, match="lane.status must be ok"):
        evaluate_priority_v0(_two_defects(),
                             dict(LANE, status="hold", reasons=["width_spread_high"]),
                             EXPOSURE)
    with pytest.raises(ValueError):
        evaluate_priority_v0({"status": "hold", "reasons": ["x"], "extra": 1}, LANE, EXPOSURE)


def test_trajectory_base_is_abstract_and_default_is_placeholder():
    with pytest.raises(TypeError):
        TrajectoryExtractorBase()

    class Partial(TrajectoryExtractorBase):
        pass

    with pytest.raises(TypeError):
        Partial()
    extractor = TrajectoryExtractor()
    assert isinstance(extractor, TrajectoryExtractorBase)
    assert extractor.observations(None, LANE, None) == []
    assert extractor.last_reason == TRAJECTORY_REASON


def test_default_trajectory_reason_holds_method_b_for_every_defect_without_observations():
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    for item in out["defects"]:
        assert item["method_b"]["grade"] == "HOLD"
        assert item["method_b"]["hold_reasons"] == ["no_observations", TRAJECTORY_REASON]


def test_custom_extractor_reason_and_job_gsd_reach_only_defects_without_observations():
    extractor = _FakeExtractor(reason="camera_offline")
    observations = {"D0001": [_obs("p1"), _obs("p2", offset=0.5)]}
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE, observations,
                               extractor=extractor, job="job-1", gsd={"scale": 1})
    assert len(extractor.calls) == 1
    job, lane, gsd = extractor.calls[0]
    assert job == "job-1" and gsd == {"scale": 1}
    assert lane["divider_type"] == "paint_line"
    assert _by_id(out, "D0001")["method_b"]["included"] == 2
    assert "camera_offline" not in _by_id(out, "D0001")["method_b"]["hold_reasons"]
    assert _by_id(out, "D0002")["method_b"]["hold_reasons"] == ["camera_offline", "no_observations"]


def test_extractor_is_not_consulted_when_every_defect_has_observations():
    observations = {"D0001": [_obs("p1")], "D0002": [_obs("p2")]}
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE, observations,
                               extractor=_FakeExtractor(must_not_run=True))
    assert _by_id(out, "D0001")["method_b"]["included"] == 1
    assert _by_id(out, "D0002")["method_b"]["included"] == 1


def test_extractor_rows_are_not_attached_until_a_distress_mapping_exists():
    row = V0Observation.model_validate(_obs("p9"), context=OPT_IN)
    with pytest.raises(NotImplementedError, match="distress_id"):
        evaluate_priority_v0(_two_defects(), LANE, EXPOSURE,
                             extractor=_FakeExtractor(rows=[row]))


def test_exposure_derives_q_lane_from_counts_and_lane_count():
    model = ExposurePayload.model_validate(dict(EXPOSURE, lane_count=2)).to_model()
    assert isinstance(model, ExposureInputModel)
    assert model.q_lane_vph == pytest.approx(180.0)
    assert model.vehicle_count is None
    assert ExposurePayload.model_validate(EXPOSURE).to_model().q_lane_vph == pytest.approx(360.0)


def test_lane_count_reaches_method_b_exposure_block():
    out = evaluate_priority_v0(_two_defects(), LANE, dict(EXPOSURE, lane_count=2))
    exposure = _by_id(out, "D0001")["method_b"]["exposure"]
    assert exposure["q_lane_vph"] == pytest.approx(180.0)
    assert exposure["duration_s"] == 900.0


def test_v85_with_sample_count_is_accepted_as_speed_evidence():
    exposure = {"separation": "non_physical_or_crossable", "v85_kmh": 45.0,
                "speed_sample_count": 20, "vehicle_count": 90, "duration_s": 900.0}
    out = evaluate_priority_v0(_two_defects(), LANE, exposure)
    block = _by_id(out, "D0001")["method_b"]["exposure"]
    assert block["v85_kmh"] == 45.0
    assert block["speed_sample_count"] == 20
    assert block["missing_reasons"] == []


def test_insufficient_traffic_samples_are_reported_as_missing_speed_evidence():
    exposure = dict(EXPOSURE, speed_samples_kmh=[32, 35, 40, 44, 48])
    item = _by_id(evaluate_priority_v0(_two_defects(), LANE, exposure), "D0001")
    block = item["method_b"]["exposure"]
    assert block["v85_kmh"] is None
    assert block["speed_sample_count"] == 5
    assert block["e_v_interval"] == [1, 3]
    assert block["missing_reasons"] == ["exposure_speed_missing_or_insufficient"]
    assert item["method_b"]["grade"] == "HOLD"


def test_volume_window_below_fifteen_minutes_is_missing_volume_evidence():
    out = evaluate_priority_v0(_two_defects(), LANE, dict(EXPOSURE, duration_s=600.0))
    block = _by_id(out, "D0001")["method_b"]["exposure"]
    assert block["q_lane_vph"] is None
    assert block["e_q_interval"] == [1, 3]
    assert block["missing_reasons"] == ["exposure_volume_missing_or_insufficient"]


@pytest.mark.parametrize("exposure", [
    dict(EXPOSURE, v85_kmh=45.0),                                    # two speed sources
    {"separation": "unknown", "v85_kmh": 45.0},                      # v85 without a count
    dict(EXPOSURE, speed_sample_count=20),                           # count derived from samples
    {"separation": "unknown", "lane_count": 2, "duration_s": 900.0}, # lanes without vehicles
    dict(EXPOSURE, lane_count=0),                                    # at least one lane
    dict(EXPOSURE, q_lane_vph=180.0),                                # volume comes from counts
])
def test_exposure_rejects_ambiguous_or_inconsistent_fields(exposure):
    with pytest.raises(ValueError):
        ExposurePayload.model_validate(exposure)


class _StubHandler:
    """Carries what handle_post reads from the HTTP handler. No socket is opened."""

    def __init__(self, path, raw, content_length=None):
        self.path = path
        self.headers = {"Content-Length": str(len(raw)) if content_length is None
                        else content_length}
        self.rfile = BytesIO(raw)
        self.server = SimpleNamespace(analysis_lock=Lock())

    def send_body(self, code, data, mime="application/json"):
        return code, data


@pytest.fixture(scope="module")
def api():
    pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for API tests")
    from workbench import api as module
    return module


def _post(api, path, body=None, *, demo=False, raw=None, content_length=None):
    payload = raw if raw is not None else json.dumps(body).encode("utf-8")
    return api.handle_post(_StubHandler(path, payload, content_length), None, demo)


def _v0_body(**overrides):
    body = {"geometry_v0": _two_defects(), "lane": LANE, "exposure": EXPOSURE}
    body.update(overrides)
    return body


def test_v0_route_is_a_post_action_and_returns_the_function_output(api):
    assert "/api/priority/v0" in api.ACTIONS
    status, result = _post(api, "/api/priority/v0", _v0_body())
    assert status == 200
    direct = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    assert json.loads(json.dumps(result)) == json.loads(json.dumps(direct))


def test_v0_route_is_not_gated_by_demo_mode(api):
    assert _post(api, "/api/priority/v0", _v0_body(), demo=True)[0] == 200
    assert _post(api, "/api/priority/v0", _v0_body(), demo=False)[0] == 200


@pytest.mark.parametrize("body, expected", [
    (_v0_body(observations={"D0001": [_obs("p1")]}), "observations"),
    (_v0_body(exposure=dict(EXPOSURE, foo=1)), "exposure.foo"),
    (_v0_body(exposure={"vehicle_count": 3}), "exposure.separation"),
    (_v0_body(exposure=dict(EXPOSURE, v85_kmh=45.0)), "give speed_samples_kmh or v85_kmh, not both"),
    (_v0_body(lane=dict(LANE, divider_type="bogus_line")), "lane.divider_type"),
    (_v0_body(lane=dict(LANE, status="hold", reasons=["x"])), "lane.status must be ok"),
    (_v0_body(geometry_v0=dict(_two_defects(), extra=1)), "geometry_v0.extra"),
    ({"geometry_v0": _two_defects(), "exposure": EXPOSURE}, "lane: Field required"),
])
def test_v0_route_rejects_bad_payloads_with_422_and_names_the_field(api, body, expected):
    status, result = _post(api, "/api/priority/v0", body)
    assert status == 422
    assert result["error"] == "invalid_request"
    assert any(expected in line for line in result["detail"]), result["detail"]


@pytest.mark.parametrize("raw, content_length", [
    (b"{not json", None),
    (b"[]", None),
    (b"", "0"),
    (b'{"geometry_v0": {}, "geometry_v0": {}}', None),
    (json.dumps(_v0_body(exposure=dict(EXPOSURE, duration_s=float("nan")))).encode(), None),
])
def test_v0_route_rejects_malformed_bodies_with_422(api, raw, content_length):
    status, result = _post(api, "/api/priority/v0", raw=raw, content_length=content_length)
    assert status == 422
    assert result["error"] == "invalid_request"


def test_old_priority_route_keeps_its_contract_and_400_on_bad_input(api):
    assert _post(api, "/api/priority", {}, demo=False) == (403, {"error": "demo_only"})
    assert _post(api, "/api/priority", {"candidates": []}, demo=True) == (
        400, {"error": "invalid_request"})
    assert _post(api, "/api/priority", _v0_body(), demo=True) == (
        400, {"error": "invalid_request"})


def _gsd_detection(distress_id="D0001", **overrides):
    """One detection row, as workbench/video/gsd.py writes it into gsd.reference."""
    row = {"id": distress_id, "class_id": 1, "confidence": 0.82, "bbox_proxy": False,
           "area_px2": 1200.0, "long_px": 80.0, "short_px": 15.0,
           "area_m2": 0.0432, "long_m": 2.88, "short_m": 0.54, "long_error_bound_m": 0.1}
    row.update(overrides)
    return row


def _gsd_payload(*detections, frame_id="wb-f1"):
    return {"status": "ok", "srt_status": "parsed", "hfov_deg": 69.7265,
            "altitude_error_status": "待实测标定", "altitude_error_m": 1.0, "warnings": [],
            "frames": [], "reference": {"frame": 0, "time_s": 1.5, "frame_id": frame_id,
                                        "detections": list(detections)}}


def test_gsd_reference_is_shown_for_display_and_never_changes_grades():
    plain = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)
    gsd = _gsd_payload(_gsd_detection("D0001"),
                       _gsd_detection("D0002", bbox_proxy=True, area_px2=None, area_m2=None,
                                      long_m=None, short_m=None, long_error_bound_m=None))
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE, gsd=gsd)
    assert out["defects"] == plain["defects"]
    assert plain["gsd_reference"] is None
    ref = out["gsd_reference"]
    assert ref["frame"] == 0 and ref["time_s"] == 1.5 and ref["frame_id"] == "wb-f1"
    assert ref["detections"][0]["area_m2"] == 0.0432
    assert ref["detections"][0]["long_m"] == 2.88
    assert ref["detections"][1]["bbox_proxy"] is True
    assert ref["detections"][1]["long_m"] is None


def test_gsd_without_reference_is_accepted_and_shows_nothing():
    out = evaluate_priority_v0(_two_defects(), LANE, EXPOSURE,
                               gsd={"status": "uncalibrated", "reference": None})
    assert out["gsd_reference"] is None
    assert out["status"] == "ok"


@pytest.mark.parametrize("gsd, expected", [
    ("not-an-object", "gsd must be an object"),
    (_gsd_payload(_gsd_detection(area_px2=float("nan"))), "gsd.reference.detections.0.area_px2"),
    (_gsd_payload(_gsd_detection(area_px2=-1.0)), "gsd.reference.detections.0.area_px2"),
    (_gsd_payload(_gsd_detection(bbox_proxy="maybe")), "gsd.reference.detections.0.bbox_proxy"),
    (_gsd_payload(_gsd_detection(surprise=1)), "gsd.reference.detections.0.surprise"),
    (dict(_gsd_payload(), reference=dict(_gsd_payload()["reference"], junk=1)),
     "gsd.reference.junk"),
    ({"reference": dict(_gsd_payload()["reference"], frame=-1)}, "gsd.reference.frame"),
    ({"reference": "not-an-object"}, "gsd.reference"),
])
def test_malformed_gsd_reference_is_rejected_and_names_the_field(gsd, expected):
    with pytest.raises(ValueError, match=expected):
        evaluate_priority_v0(_two_defects(), LANE, EXPOSURE, gsd=gsd)


def test_v0_route_accepts_gsd_and_returns_its_reference_detections(api):
    status, result = _post(api, "/api/priority/v0", _v0_body(gsd=_gsd_payload(_gsd_detection())))
    assert status == 200
    assert result["gsd_reference"]["detections"][0]["short_m"] == 0.54
    assert json.dumps(result, allow_nan=False)


def test_v0_route_rejects_malformed_gsd_with_422(api):
    body = _v0_body(gsd=_gsd_payload(_gsd_detection(long_m=float("inf"))))
    status, result = _post(api, "/api/priority/v0", body)
    assert status == 422
    assert any("gsd.reference.detections.0.long_m" in line for line in result["detail"])


def test_station_search_budget_rejects_oversized_spans_before_building_stations():
    from sections import Request
    from workbench.priority_v0 import MAX_STATION_EVALUATIONS, station_budget
    huge = _geometry(_defect("D0001", [[0.0, 0.0], [1e9, 0.0], [1e9, 2.0], [0.0, 2.0]]))
    huge["road"] = _road(1e9)
    with pytest.raises(ValueError, match="station search needs more than"):
        evaluate_priority_v0(huge, LANE, EXPOSURE)
    model = Request.model_validate(_two_defects())
    assert 0 < station_budget(model.road, model.distresses) <= MAX_STATION_EVALUATIONS
    assert evaluate_priority_v0(_two_defects(), LANE, EXPOSURE)["status"] == "ok"


def test_total_vertex_limit_holds_before_any_station_search(monkeypatch):
    import workbench.priority_v0 as module

    def no_search(*args, **kwargs):
        raise AssertionError("station search entered")

    monkeypatch.setattr(module, "station_budget", no_search)
    count = module.MAX_TOTAL_VERTICES // 500 + 1
    geometry = _geometry(*(_defect(f"D{i:04d}", _circle(float(i))) for i in range(1, count + 1)))
    result = evaluate_priority_v0(geometry, LANE, EXPOSURE)
    assert result["status"] == "hold" and result["hold_reasons"] == ["vertex_limit_exceeded"]
    assert result["defects"] == [] and result["scenario_id"] == "wb-f1"


def test_v0_route_rejects_oversized_station_search_with_422(api):
    huge = _geometry(_defect("D0001", [[0.0, 0.0], [1e9, 0.0], [1e9, 2.0], [0.0, 2.0]]))
    huge["road"] = _road(1e9)
    status, result = _post(api, "/api/priority/v0", _v0_body(geometry_v0=huge))
    assert status == 422
    assert any("station search needs more than" in line for line in result["detail"])


OTHER_BODY_LIMIT = 8192


def _circle(s_m, d_m=1.0, radius=0.3, vertices=500):
    """Convex contour. 500 vertices is under MAX_VERTICES (512) in workbench/video/detectors.py."""
    return [[round(s_m + radius * cos(2 * pi * k / vertices), 6),
             round(d_m + radius * sin(2 * pi * k / vertices), 6)] for k in range(vertices)]


def test_v0_route_accepts_about_100_kb_of_geometry(api):
    geometry = _geometry(*(_defect(f"D{i:04d}", _circle(float(i), vertices=222)) for i in range(1, 10)))
    raw = json.dumps(_v0_body(geometry_v0=geometry)).encode("utf-8")
    assert OTHER_BODY_LIMIT < len(raw) <= 120_000
    status, result = _post(api, "/api/priority/v0", raw=raw)
    assert status == 200, result
    assert result["status"] == "ok" and len(result["defects"]) == 9


def test_v0_route_refuses_a_body_over_2_mib_with_422(api):
    raw = b"{" + b" " * (2 * 1024 * 1024) + b"}"
    assert _post(api, "/api/priority/v0", raw=raw) == (422, {"error": "invalid_request"})


def test_v0_route_refuses_a_declared_length_over_2_mib_before_reading(api):
    declared = str(2 * 1024 * 1024 + 1)
    assert _post(api, "/api/priority/v0", raw=b"{}", content_length=declared) == (
        422, {"error": "invalid_request"})


@pytest.mark.parametrize("path", ["/api/overview", "/api/priority", "/api/inspection"])
def test_other_routes_keep_the_8192_byte_limit(api, path):
    raw = b"{" + b" " * 8200 + b"}"
    assert _post(api, path, raw=raw, demo=True) == (400, {"error": "invalid_request"})
