"""Synthetic fixtures only, including simulated measurement declarations."""
import pytest
from pydantic import ValidationError

from contracts import Distress, Road, require_metric


@pytest.fixture
def example():
    return dict(
        schema_version="0.1", road_id="synthetic-road", frame_id="synthetic-frame",
        axes="s_forward_d_to_curb", source="synthetic", source_id="synthetic-fixture",
        scale=dict(grade="B", unit="m", calibration_id="synthetic-map",
                   basis="synthetic planar example", error_bound_m=0.1),
    )


@pytest.fixture
def declared_a(example):
    # Exercise the A input format with dummy references, never field data.
    return dict(example, source="measured", scale=dict(
        example["scale"], grade="A", independent_check_id="synthetic-check"
    ))


def road(data, **changes):
    return Road.model_validate(dict(data, width=2.5, length=12) | changes)


def defect(data, **changes):
    return Distress.model_validate(dict(
        data, distress_id="synthetic-d1", contour=((1, -0.1), (2, 0), (1, 1)),
    ) | changes)


def test_a_round_trip_and_unknown_depth(declared_a):
    item = defect(declared_a, source="manual")
    assert item.depth_m is None and item.kind is None
    assert Distress.model_validate_json(item.model_dump_json()) == item
    require_metric(road(declared_a), (item,))
    assert defect(declared_a, depth_m=0, depth_measurement_id="synthetic-ref").depth_m == 0


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), True, "2"])
def test_bad_width(example, value):
    with pytest.raises(ValidationError):
        road(example, width=value)


@pytest.mark.parametrize("change", [
    {"length": -1}, {"road_id": " "}, {"source": "unknown"}, {"source": "fake"},
    {"frame_id": ""}, {"axes": "image_xy"}, {"schema_version": "9"},
    {"source_sha256": "xyz"}, {"unexpected": True},
])
def test_bad_record(example, change):
    with pytest.raises(ValidationError):
        road(example, **change)


@pytest.mark.parametrize("change", [
    {"grade": "A"}, {"basis": " "}, {"error_bound_m": -1}, {"error_bound_m": None},
    {"error_bound_m": float("inf")}, {"unit": "px"}, {"calibration_id": None},
    {"grade": "C"}, {"grade": "D"},
])
def test_scale_metadata(example, change):
    with pytest.raises(ValidationError):
        road(example, scale=example["scale"] | change)


@pytest.mark.parametrize("source", ["synthetic", "scenario"])
def test_generated_cannot_claim_a(declared_a, source):
    with pytest.raises(ValidationError):
        defect(declared_a, source=source)


@pytest.mark.parametrize("change", [
    {"depth_m": 0.1}, {"depth_measurement_id": "synthetic-depth"},
    {"depth_m": -1, "depth_measurement_id": "synthetic-depth"},
    {"contour": None}, {"contour": [(1, 0)]},
    {"contour": [(0, 0), (1, 1), (2, 2)]},
    {"contour": [(0, 0), (2, 2), (0, 2), (2, 0)]},
    {"contour": [(0, 0), (1, float("nan")), (1, 0)]},
    {"bbox_proxy": (0, 0, 1, 2)}, {"contour": None, "bbox_proxy": (1, 0, 1, 2)},
])
def test_invalid_distress(example, change):
    with pytest.raises(ValidationError):
        defect(example, **change)


def test_scenario_required_on_either_record(example, declared_a):
    for lane, item in [
        (road(example), defect(declared_a)),
        (road(declared_a), defect(example)),
        (road(declared_a), defect(declared_a, source="inferred")),
        (road(declared_a), defect(declared_a, contour=None, bbox_proxy=(0, 0, 1, 2))),
    ]:
        for invalid in (None, "", " "):
            with pytest.raises(ValueError):
                require_metric(lane, (item,), scenario_id=invalid)
        require_metric(lane, (item,), scenario_id="synthetic-case")


@pytest.mark.parametrize("unit", ["px", "unitless"])
def test_c_never_metric(example, unit):
    raw = dict(example, axes="image_xy", source="unknown", scale=dict(grade="C", unit=unit))
    with pytest.raises(ValueError, match="nonmetric"):
        require_metric(road(raw), (), scenario_id="synthetic-case")
    with pytest.raises(ValueError, match="nonmetric"):
        require_metric(road(example), (defect(raw),), scenario_id="synthetic-case")
    with pytest.raises(ValidationError):
        defect(raw, depth_m=1, depth_measurement_id="synthetic-depth")


def test_mixed_ids(example):
    item = defect(example)
    for group in [(item, item), (defect(example, road_id="other"),),
                  (defect(example, frame_id="other"),)]:
        with pytest.raises(ValueError):
            require_metric(road(example), group, scenario_id="synthetic-case")
