"""Synthetic polygons and polylines only. No images, files or network.

The module is imported in a fixture and detached afterwards. A top-level import would leave
workbench.video.lane bound on the package and bypass the sys.modules stubs in test_gsd.py.
"""
import importlib
import math
import sys

import pytest

GSD = 0.01  # 1 px = 1 cm
IMAGE = (1600, 900)
TALL = (900, 1600)
OBLIQUE = (2000, 1200)


@pytest.fixture(scope="module")
def lane():
    name = "workbench.video.lane"
    existed = name in sys.modules
    module = importlib.import_module(name)
    yield module
    if not existed:
        sys.modules.pop(name, None)
        package = sys.modules.get("workbench.video")
        if package is not None and hasattr(package, "lane"):
            delattr(package, "lane")


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def det(label, contour=None, box=None):
    if box is None and contour is not None:
        xs, ys = zip(*contour)
        box = [min(xs), min(ys), max(xs), max(ys)]
    return dict(class_id=len(label), label=label, confidence=0.9, box=box, contour=contour)


def assert_road(points, expected, tol=1e-6):
    flat = [value for point in points for value in point]
    assert flat == pytest.approx([value for point in expected for value in point], abs=tol)


def test_rectangle_gives_metric_width_length_and_error(lane):
    geo = lane.from_detections([det("bike_lane", rect(50, 100, 1550, 400))], GSD, IMAGE)
    assert isinstance(geo, lane.LaneGeometry)
    assert geo.status == "ok" and geo.reasons == []
    assert geo.width_m == pytest.approx(3.0, abs=1e-6)
    assert geo.length_m == pytest.approx(15.0, abs=1e-6)
    assert geo.width_spread_m == pytest.approx(0.0, abs=1e-6)
    assert geo.error_m == pytest.approx(2 * GSD * math.sqrt(2))
    assert geo.divider_d_m is None


def test_d_is_zero_at_motor_side_and_grows_toward_curb(lane):
    # Travel runs left to right. Right-hand traffic puts the motor side on the top edge.
    geo = lane.from_detections([det("bike_lane", rect(50, 100, 1550, 400))], GSD, IMAGE)
    got = lane.to_road_frame([(50, 100), (1550, 100), (50, 400), (1550, 400)], geo)
    assert_road(got, [(0, 0), (15, 0), (0, 3), (15, 3)])


def test_vertical_lane_travels_up_with_motor_side_on_the_left(lane):
    geo = lane.from_detections([det("bike_lane", rect(100, 50, 400, 1550))], GSD, TALL)
    assert geo.width_m == pytest.approx(3.0, abs=1e-6)
    got = lane.to_road_frame([(100, 1550), (400, 50), (400, 1550), (100, 50)], geo)
    assert_road(got, [(0, 0), (15, 3), (0, 3), (15, 0)])


def test_thirty_degree_lane_width_and_road_coordinates(lane):
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    origin = (250, 50)

    def corner(u, w):  # u along the lane, w across it, both in px
        return (origin[0] + u * c - w * s, origin[1] + u * s + w * c)

    contour = [corner(0, 0), corner(1500, 0), corner(1500, 300), corner(0, 300)]
    geo = lane.from_detections([det("bike_lane", contour)], GSD, OBLIQUE)
    assert geo.status == "ok"
    assert geo.width_m == pytest.approx(3.0, abs=0.02)
    assert geo.length_m == pytest.approx(15.0, abs=0.02)
    # Travel runs up and to the left. The motor side is the edge at larger w.
    got = lane.to_road_frame([corner(1500, 300), corner(0, 0), corner(1500, 0), corner(0, 300)], geo)
    assert_road(got, [(0, 0), (15, 3), (0, 3), (15, 0)], tol=0.02)


def test_missing_lane_class_is_unavailable(lane):
    geo = lane.from_detections([det("lane_divider", rect(50, 95, 1550, 105))], GSD, IMAGE)
    assert geo.status == "unavailable" and geo.reasons == ["lane_not_detected"]
    assert geo.width_m is None and geo.length_m is None and geo.divider_d_m is None
    assert lane.from_detections([], GSD, IMAGE).reasons == ["lane_not_detected"]


def test_lane_without_contour_is_unavailable(lane):
    geo = lane.from_detections([det("bike_lane", box=[50, 100, 1550, 400])], GSD, IMAGE)
    assert geo.status == "unavailable" and geo.reasons == ["lane_contour_missing"]


def test_two_separate_lane_pieces_hold(lane):
    pieces = [det("bike_lane", rect(50, 100, 700, 400)), det("bike_lane", rect(900, 100, 1550, 400))]
    geo = lane.from_detections(pieces, GSD, IMAGE)
    assert geo.status == "hold" and geo.reasons == ["lane_fragmented"]


def test_tiny_stray_piece_is_ignored(lane):
    pieces = [det("bike_lane", rect(50, 100, 1550, 400)), det("bike_lane", rect(1500, 600, 1510, 610))]
    geo = lane.from_detections(pieces, GSD, IMAGE)
    assert geo.status == "ok" and geo.reasons == []


def test_enclosed_hole_from_occlusion_holds(lane):
    bars = [rect(50, 100, 1550, 150), rect(50, 350, 1550, 400),
            rect(50, 150, 600, 350), rect(900, 150, 1550, 350)]
    geo = lane.from_detections([det("bike_lane", bar) for bar in bars], GSD, IMAGE)
    assert geo.status == "hold" and geo.reasons == ["lane_occluded"]


def test_strongly_narrowing_lane_holds_on_spread(lane):
    trapezoid = [(50, 100), (1550, 200), (1550, 300), (50, 400)]
    geo = lane.from_detections([det("bike_lane", trapezoid)], GSD, IMAGE)
    assert geo.status == "hold" and geo.reasons == ["width_spread_high"]
    assert geo.width_m == pytest.approx(2.0, abs=0.1)


def test_square_blob_is_not_a_lane(lane):
    geo = lane.from_detections([det("bike_lane", rect(100, 100, 400, 400))], GSD, IMAGE)
    assert geo.status == "hold" and geo.reasons == ["lane_not_elongated"]


def test_divider_on_motor_side_gives_zero_divider_offset(lane):
    bike = det("bike_lane", rect(50, 100, 1550, 400))
    geo = lane.from_detections([bike, det("lane_divider", rect(50, 95, 1550, 105))], GSD, IMAGE)
    assert geo.status == "ok" and geo.divider_d_m == pytest.approx(0.0, abs=1e-9)


def test_divider_on_curb_side_flips_the_motor_side(lane):
    bike = det("bike_lane", rect(50, 100, 1550, 400))
    geo = lane.from_detections([bike, det("lane_divider", rect(50, 395, 1550, 405))], GSD, IMAGE)
    assert geo.divider_d_m == pytest.approx(0.0, abs=1e-9)
    assert_road(lane.to_road_frame([(50, 400), (50, 100)], geo), [(0, 0), (0, 3)])


def test_manual_lines_define_width_from_the_midline(lane):
    # The second line is drawn right to left, which must not change the result.
    geo = lane.from_manual_lines([(50, 100), (1550, 100)], [(1550, 400), (50, 400)], GSD)
    assert geo.status == "ok" and geo.reasons == []
    assert geo.width_m == pytest.approx(3.0, abs=1e-6)
    assert geo.length_m == pytest.approx(15.0, abs=1e-6)
    assert geo.divider_d_m is None
    assert_road(lane.to_road_frame([(50, 100), (50, 400)], geo), [(0, 0), (0, 3)])


def test_manual_lines_without_overlap_hold(lane):
    geo = lane.from_manual_lines([(0, 100), (100, 100)], [(1000, 400), (1500, 400)], GSD)
    assert geo.status == "hold" and geo.reasons == ["lines_not_overlapping"]


def test_manual_line_that_doubles_back_is_rejected(lane):
    with pytest.raises(ValueError):
        lane.from_manual_lines([(0, 100), (500, 100), (100, 100)], [(0, 400), (1500, 400)], GSD)


@pytest.mark.parametrize("gsd", [0, -0.01, float("nan"), float("inf"), None])
def test_invalid_gsd_is_rejected(lane, gsd):
    bike = det("bike_lane", rect(50, 100, 1550, 400))
    with pytest.raises(ValueError):
        lane.from_detections([bike], gsd, IMAGE)
    with pytest.raises(ValueError):
        lane.from_manual_lines([(50, 100), (1550, 100)], [(50, 400), (1550, 400)], gsd)


def test_unavailable_lane_has_no_road_frame(lane):
    geo = lane.from_detections([], GSD, IMAGE)
    with pytest.raises(ValueError):
        lane.to_road_frame([(0, 0)], geo)
