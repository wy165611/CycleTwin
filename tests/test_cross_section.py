"""Analytical regression cases only. All declarations and shapes are synthetic."""
import pytest

from contracts import Distress, Road
from cross_section import cross_section

DATA = dict(
    schema_version="0.1", road_id="synthetic-road", frame_id="synthetic-frame",
    axes="s_forward_d_to_curb", source="synthetic", source_id="synthetic-input",
    scale=dict(grade="B", unit="m", calibration_id="synthetic-map",
               basis="synthetic plane", error_bound_m=0.1),
)
CASE = "synthetic-section"
ROAD = Road(**DATA, length=10, width=2.5)


def rectangle(low, high, key="one"):
    return Distress(**DATA, distress_id=key,
                    contour=((2, low), (4, low), (4, high), (2, high)))


def section(*items, s=3, **kwargs):
    return cross_section(ROAD, items, s, scenario_id=CASE, **kwargs)


@pytest.mark.parametrize("low,high,widest", [(0.9, 1.6, 0.9), (1.8, 2.5, 1.8),
                                              (0, 0.7, 1.8)])
def test_same_coverage_different_clearance(low, high, widest):
    result = section(rectangle(low, high))
    assert result.total_free_m == pytest.approx(1.8)
    assert result.max_clear_m == pytest.approx(widest)
    assert result.loss_ratio == pytest.approx(1 - widest / 2.5)
    assert result.buffered_max_clear_m is None and result.centers_m is None
    assert result.scenario_id == CASE and result.road.source == "synthetic"


@pytest.mark.parametrize("s", [0, 10])
def test_no_distress_at_road_ends(s):
    result = section(s=s)
    assert result.free_m == ((0, 2.5),) and result.occupied_m == ()
    assert result.total_free_m == result.max_clear_m == 2.5
    assert result.loss_ratio == 0


def test_clip_merge_and_order():
    items = (rectangle(-1, 0.5), rectangle(0.25, 1, "two"),
             rectangle(1, 1.5, "three"), rectangle(2, 4, "four"),
             rectangle(0.1, 0.2, "five"), rectangle(3, 4, "six"))
    for order in (items, reversed(items)):
        result = section(*order)
        assert result.occupied_m == ((0, 1.5), (2, 2.5))
        assert result.free_m == ((1.5, 2),)
        assert result.total_free_m == result.max_clear_m == 0.5


def test_full_coverage():
    result = section(rectangle(-1, 3), buffer_m=0.1, body_width_m=0.8)
    assert result.free_m == result.centers_m == ()
    assert result.occupied_m == ((0, 2.5),)
    assert result.total_free_m == result.max_clear_m == result.buffered_max_clear_m == 0
    assert result.loss_ratio == 1


def test_point_tangency_and_longitudinal_edges():
    tip = Distress(**DATA, distress_id="tip", contour=((2, 0), (3, 1), (2, 2)))
    assert section(tip, rectangle(-1, 0)).free_m == ((0, 2.5),)
    for s in (2, 4):
        assert section(rectangle(1, 2), s=s).occupied_m == ((1, 2),)
    assert section(rectangle(1, 2), s=4.01).occupied_m == ()


def test_concavity_and_isolated_touch_in_same_polygon():
    shape = Distress(**DATA, distress_id="comb", contour=(
        (1, 0), (4, 0), (4, 0.5), (2, 0.5), (3, 1), (2, 1.5),
        (4, 1.5), (4, 2), (1, 2)))
    assert section(shape).occupied_m == ((0, 0.5), (1.5, 2))
    assert section(shape).free_m == ((0.5, 1.5), (2, 2.5))


def test_buffer_and_body_applied_once_per_side():
    result = section(rectangle(1, 1.5), buffer_m=0.125, body_width_m=0.5)
    assert result.max_clear_m == 1
    assert result.buffered_max_clear_m == 0.75
    assert result.centers_m == ((0.375, 0.625), (1.875, 2.125))
    assert section(body_width_m=2.5).centers_m == ((1.25, 1.25),)
    assert section(body_width_m=2.500001).centers_m == ()
    assert section(buffer_m=2).buffered_max_clear_m == 0


@pytest.mark.parametrize("args", [
    {"s": -1}, {"s": 11}, {"s": float("nan")}, {"s": True},
    {"buffer_m": -0.1}, {"body_width_m": 0}, {"body_width_m": float("inf")},
])
def test_invalid_arguments(args):
    with pytest.raises(ValueError):
        section(**args)


def test_gate_before_intersection():
    with pytest.raises(ValueError, match="named scenario"):
        cross_section(ROAD, (), 2)
    pixel = Distress(**(DATA | {"scale": dict(grade="C", unit="px")}),
                     distress_id="pixel", contour=((6, 0), (7, 1), (7, 2)))
    with pytest.raises(ValueError, match="nonmetric"):
        section(pixel)
    with pytest.raises(ValueError, match="duplicate"):
        section(rectangle(0, 1), rectangle(1, 2))


def test_box_stays_a_proxy_even_on_declared_a():
    dummy = DATA | dict(source="manual", scale=DATA["scale"] | dict(
        grade="A", independent_check_id="synthetic-check"))
    lane = Road(**dummy, length=10, width=2.5)
    proxy = Distress(**dummy, distress_id="proxy", bbox_proxy=(2, 0, 4, 1))
    assert cross_section(lane, (), 3).max_clear_m == 2.5
    with pytest.raises(ValueError, match="box proxy"):
        cross_section(lane, (proxy,), 3)
    result = cross_section(lane, (proxy,), 3, scenario_id=CASE)
    assert result.occupied_m == ((0, 1),)
    assert result.distresses[0].contour is None


def test_tiny_gap_and_rounding_at_exact_fit():
    left, right = rectangle(0, 1), rectangle(1 + 1e-12, 3, "two")
    gap = section(left, right, buffer_m=0)
    assert gap.free_m == ((1, 1 + 1e-12),)
    assert gap.buffered_max_clear_m == gap.max_clear_m > 0
    result = section(rectangle(0.9, 1.6), buffer_m=0.1, body_width_m=0.7)
    assert len(result.centers_m) == 2
    for low, high in result.centers_m:
        assert low == high
