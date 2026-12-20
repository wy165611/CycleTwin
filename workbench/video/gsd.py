"""Nadir ground sample distance (GSD) for sampled DJI Flip frames.

Each value is a per-frame estimate from SRT relative altitude, a nominal horizontal
field of view and a nadir camera. Relative altitude is not verified as height above
the road surface. This module does not estimate depth and does not verify accuracy.
"""
import re
from bisect import bisect_right
from dataclasses import replace
from math import hypot, isfinite, radians, tan
from typing import get_args

import numpy as np
from shapely import Polygon

from flight_preflight import KEYS, TIMING, blocks, milliseconds
from priority_grading_v0 import BoundaryType
from . import lane, media

DJI_FLIP = dict(name="DJI Flip", hfov_deg=69.7265)
HFOV_DEG = DJI_FLIP["hfov_deg"]
EDGE_PX = 2
CUE_TOLERANCE_MS = 500
# 待实测标定: placeholder relative-altitude error in metres until a measured value is supplied.
ALTITUDE_ERROR_DEFAULT_M = 1.0
CALIBRATION_ID = "dji-flip-nadir-gsd-v0"
ALTITUDE_UNITS = {"m": 1.0, "米": 1.0, "ft": 0.3048}
DZOOM_KEYS = {"dzoom": "dzoom", "dzoom_ratio": "dzoom", "数字变焦": "dzoom"}
# name: number [unit]. The unit must end at a word boundary, so "30.000 abs_alt" has no unit.
PAIR = re.compile(r"([^\s:=：\[\]][^:=：\[\]]*?)\s*[:=：]\s*([+-]?[0-9]+(?:\.[0-9]+)?)"
                  r"(?:\s*([a-zA-Z米毫]+)(?!\w))?")
TAG = re.compile(r"<[^<>]*>")
BASIS = ("single frame; nadir GSD = 2*H*tan(HFOV/2)/(width_px*dzoom); "
         "H is SRT relative altitude; HFOV nominal; no depth")
WARNINGS = ["relative_altitude_not_verified_as_ground_height",
            "nadir_gsd_only_no_depth", "hfov_nominal_not_calibrated"]
# Lane direction assumptions. Each matrix maps image pixels (x right, y down) to the lane.py
# frame, where travel points up the image and the motor-vehicle side is on the left.
TRAVEL_DIRECTIONS = {
    "travel_up": ((1, 0), (0, 1)),
    "travel_down": ((-1, 0), (0, -1)),
    "travel_right": ((0, 1), (-1, 0)),
    "travel_left": ((0, -1), (1, 0)),
}
TRAFFIC_SIDES = ("right_hand", "left_hand")  # left_hand mirrors the frame after travel is aligned
MIRROR = np.array(((-1.0, 0.0), (0.0, 1.0)))
LANE_DEFAULTS = dict(travel_direction="travel_up", traffic="right_hand", divider_type=None)
DIVIDER_TYPES = frozenset(get_args(BoundaryType))  # V0 CrossingBoundary.boundary_type values


def _positive(name, value):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not isfinite(value) or value <= 0):
        raise ValueError(f"{name} must be a positive finite number")


def _positive_int(name, value):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _check_hfov(hfov_deg):
    _positive("hfov_deg", hfov_deg)
    if hfov_deg >= 180:
        raise ValueError("hfov_deg must be below 180")


def nadir_gsd(altitude_m, width_px, hfov_deg=HFOV_DEG, dzoom=1.0):
    """Metres per pixel across the image width at nadir: 2*H*tan(HFOV/2) / (width_px*dzoom)."""
    _positive("altitude_m", altitude_m)
    _positive_int("width_px", width_px)
    _check_hfov(hfov_deg)
    _positive("dzoom", dzoom)
    if dzoom < 1:
        raise ValueError("dzoom must be at least 1")
    return 2 * altitude_m * tan(radians(hfov_deg) / 2) / (width_px * dzoom)


def _number(text):
    number = float(text)
    return number if isfinite(number) else None


def _metres(number, unit):
    """Metres for a relative altitude. A unitless value is metres, as DJI SRT files write it."""
    value = _number(number)
    if value is None or (unit is not None and unit not in ALTITUDE_UNITS):
        return None
    return value * ALTITUDE_UNITS[unit] if unit else value


def _pairs(line):
    """Yield (name, number, unit) for each key/value pair in one SRT line. unit is None when absent.

    Bracketed pairs are read per bracket when any are present. <font> tags are ignored.
    """
    text = TAG.sub(" ", line)
    for part in re.findall(r"\[([^\[\]]+)\]", text) or [text]:
        for name, number, unit in PAIR.findall(part):
            yield name.strip().lower().replace(" ", "_"), number, unit or None


def _cue_fields(lines):
    """Same explicit key/value rule as flight_preflight. Ambiguous or unusable values become None."""
    altitudes, zooms, unitless = set(), set(), False
    for line in lines:
        for name, number, unit in _pairs(line):
            if KEYS.get(name) == "relative_altitude":
                altitudes.add(_metres(number, unit))
                unitless = unitless or unit is None
            elif DZOOM_KEYS.get(name):
                value = _number(number) if unit is None else None
                zooms.add(value if value is not None and value >= 1 else None)
    altitude = altitudes.pop() if len(altitudes) == 1 else None
    if not zooms:
        dzoom, missing = 1.0, True
    else:
        dzoom, missing = (zooms.pop() if len(zooms) == 1 else None), False
    return dict(altitude_m=altitude, altitude_unit_assumed=unitless,
                dzoom=dzoom, dzoom_missing=missing)


def read_srt(lines):
    """Parse SRT text into cues. Structure checks match flight_preflight; cue values may be None."""
    cues, previous_end = [], None
    for number, block in enumerate(blocks(lines), 1):
        if len(block) < 3 or not re.fullmatch(r"[0-9]{1,9}", block[0]) or int(block[0]) != number:
            return dict(status="unsupported_structure", block=number, cues=[])
        timing = TIMING.fullmatch(block[1])
        if not timing:
            return dict(status="unsupported_timing", block=number, cues=[])
        start, end = map(milliseconds, timing.groups())
        if start >= end or (previous_end is not None and start < previous_end):
            return dict(status="invalid_range_or_order", block=number, cues=[])
        previous_end = end
        cues.append(dict(start_ms=start, end_ms=end, **_cue_fields(block[2:])))
    if not cues:
        return dict(status="empty", cues=[])
    return dict(status="parsed", cues=cues)


def nearest_cue(time_ms, cues, starts, tolerance_ms=CUE_TOLERANCE_MS):
    """Return (cue, distance_ms), or (None, distance_ms) when the nearest cue is beyond tolerance.

    cues and starts come from read_srt(): sorted and non-overlapping.
    """
    position = bisect_right(starts, time_ms)
    best = None
    for index in (position - 1, position):
        if 0 <= index < len(cues):
            cue = cues[index]
            distance = max(0, cue["start_ms"] - time_ms, time_ms - cue["end_ms"])
            if best is None or distance < best[1]:
                best = (cue, distance)
    if best is None:
        return None, None
    cue, distance = best
    return (cue, distance) if distance <= tolerance_ms else (None, distance)


def _shape(item):
    """Pixel size from the contour's minimum rotated rectangle. Falls back to the box as a proxy."""
    contour = item.get("contour")
    if contour and len(contour) >= 3:
        polygon = Polygon(contour)
        if polygon.is_valid and polygon.area > 0:
            corners = list(polygon.minimum_rotated_rectangle.exterior.coords)
            sides = [hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(corners, corners[1:])]
            return dict(bbox_proxy=False, area_px2=polygon.area,
                        long_px=max(sides), short_px=min(sides))
    left, top, right, bottom = item["box"]
    width, height = right - left, bottom - top
    return dict(bbox_proxy=True, area_px2=width * height,
                long_px=max(width, height), short_px=min(width, height))


def _measure(item, gsd_m=None, altitude_m=None, altitude_error_m=None):
    shape = _shape(item)
    row = dict(id=item.get("id"), class_id=item.get("class_id"), confidence=item.get("confidence"),
               bbox_proxy=shape["bbox_proxy"], area_px2=shape["area_px2"],
               long_px=shape["long_px"], short_px=shape["short_px"],
               area_m2=None, long_m=None, short_m=None, long_error_bound_m=None)
    if gsd_m is not None:
        row.update(area_m2=shape["area_px2"] * gsd_m ** 2, long_m=shape["long_px"] * gsd_m,
                   short_m=shape["short_px"] * gsd_m)
        # Two ends of the length, each EDGE_PX px, plus the altitude term over the length.
        row["long_error_bound_m"] = gsd_m * (2 * EDGE_PX + shape["long_px"] * altitude_error_m / altitude_m)
    return row


def _frame(sample, srt, starts, width_px, height_px, hfov_deg, altitude_error_m, tolerance_ms):
    time_s = float(sample["time_s"])
    items = sample.get("detections", [])
    row = dict(time_s=time_s, status="uncalibrated", reason=None, cue_distance_ms=None,
               altitude_m=None, dzoom=None, gsd_m=None, footprint_m=None, scale=None,
               warnings=[], detections=[_measure(item) for item in items])
    if srt["status"] != "parsed":
        row["reason"] = f"srt_{srt['status']}"
        return row
    cue, distance = nearest_cue(time_s * 1000, srt["cues"], starts, tolerance_ms)
    row["cue_distance_ms"] = distance
    if cue is None:
        row["reason"] = "no_cue_within_tolerance"
        return row
    altitude, dzoom = cue["altitude_m"], cue["dzoom"]
    row["altitude_m"] = altitude
    if altitude is None or altitude <= 0:
        row["reason"] = "altitude_unusable"
        return row
    if dzoom is None:
        row["reason"] = "dzoom_unsupported"
        return row
    if cue["dzoom_missing"]:
        row["warnings"].append("dzoom_missing_default_1")
    if cue["altitude_unit_assumed"]:
        row["warnings"].append("rel_alt_unit_assumed_m")
    gsd = nadir_gsd(altitude, width_px, hfov_deg, dzoom)
    # error_bound_m: bound for a 1 px length, i.e. two ends at EDGE_PX each plus the altitude term.
    error_bound = gsd * (2 * EDGE_PX + altitude_error_m / altitude)
    row.update(status="ok", dzoom=dzoom, gsd_m=gsd, footprint_m=[gsd * width_px, gsd * height_px],
               scale=dict(grade="B", unit="m", calibration_id=CALIBRATION_ID, basis=BASIS,
                          error_bound_m=error_bound),
               detections=[_measure(item, gsd, altitude, altitude_error_m) for item in items])
    return row


def assess(frames, srt_lines, width_px, height_px, *, hfov_deg=HFOV_DEG,
           altitude_error_m=None, tolerance_ms=CUE_TOLERANCE_MS):
    """Assess sampled frames. Pixel measures always appear. Metric values need a usable SRT cue.

    frames: dicts with time_s and detections, as in media.inspect()["frames"].
    srt_lines: SRT text lines, or None when no SRT was supplied.
    altitude_error_m: measured relative-altitude error in metres. None uses
    ALTITUDE_ERROR_DEFAULT_M, reported as altitude_error_status 待实测标定.
    """
    _positive_int("width_px", width_px)
    _positive_int("height_px", height_px)
    _check_hfov(hfov_deg)
    if altitude_error_m is None:
        altitude_error_m, altitude_error_status = ALTITUDE_ERROR_DEFAULT_M, "待实测标定"
    else:
        if not isfinite(altitude_error_m) or altitude_error_m < 0:
            raise ValueError("altitude_error_m must be a non-negative finite number")
        altitude_error_status = "supplied"
    if not isfinite(tolerance_ms) or tolerance_ms < 0:
        raise ValueError("tolerance_ms must be a non-negative finite number")
    srt = read_srt(srt_lines) if srt_lines is not None else dict(status="not_supplied", cues=[])
    starts = [cue["start_ms"] for cue in srt["cues"]]
    rows = [_frame(sample, srt, starts, width_px, height_px, hfov_deg, altitude_error_m, tolerance_ms)
            for sample in frames]
    calibrated = sum(row["status"] == "ok" for row in rows)
    return dict(status="ok" if calibrated else "uncalibrated", srt_status=srt["status"],
                profile=DJI_FLIP["name"], hfov_deg=hfov_deg, width_px=width_px,
                height_px=height_px, edge_px=EDGE_PX, altitude_error_m=altitude_error_m,
                altitude_error_status=altitude_error_status,
                calibrated_frames=calibrated, frames=rows, warnings=list(WARNINGS))


def assess_mp4(path, frames, srt_lines=None, **options):
    """Read width and height from the MP4 header with media.probe_size, then call assess."""
    width_px, height_px = media.probe_size(path)
    return assess(frames, srt_lines, width_px, height_px, **options)


def lane_settings(overrides=None) -> dict:
    """LANE_DEFAULTS with overrides applied. Unknown names and values outside the allowed sets raise
    ValueError. divider_type None means undeclared, which priority_v0 reports as missing evidence."""
    overrides = dict(overrides or {})
    unknown = sorted(set(overrides) - set(LANE_DEFAULTS))
    if unknown:
        raise ValueError(f"unknown lane setting: {unknown}")
    settings = {**LANE_DEFAULTS, **overrides}
    if not _one_of(settings["travel_direction"], TRAVEL_DIRECTIONS):
        raise ValueError(f"travel_direction must be one of {sorted(TRAVEL_DIRECTIONS)}")
    if not _one_of(settings["traffic"], TRAFFIC_SIDES):
        raise ValueError(f"traffic must be one of {list(TRAFFIC_SIDES)}")
    if settings["divider_type"] is not None and not _one_of(settings["divider_type"], DIVIDER_TYPES):
        raise ValueError("divider_type must be null or a V0 boundary_type")
    return settings


def _one_of(value, allowed) -> bool:
    return isinstance(value, str) and value in allowed


def frame_matrix(settings) -> np.ndarray:
    """Matrix from image pixels to the lane.py frame. It is orthogonal, so its inverse is its transpose."""
    travel = np.asarray(TRAVEL_DIRECTIONS[settings["travel_direction"]], dtype=float)
    mirror = MIRROR if settings["traffic"] == "left_hand" else np.eye(2)
    return mirror @ travel


def _to_frame(points, matrix) -> np.ndarray:
    """Image pixels to the lane.py frame, one row per point."""
    return np.asarray(points, dtype=float).reshape(-1, 2) @ matrix.T


def _to_image(vector, matrix) -> tuple[float, float]:
    """One point or direction from the lane.py frame back to image pixels."""
    x, y = np.asarray(vector, dtype=float) @ matrix
    return float(x), float(y)


def _mapped_detection(item, matrix) -> dict:
    """A lane detection with its contour and box centre moved into the lane.py frame.

    lane.py reads only the centre of a divider box, so the box is kept as a degenerate box at that centre.
    """
    mapped = dict(item)
    if item.get("contour") is not None:
        mapped["contour"] = _to_frame(item["contour"], matrix).tolist()
    if item.get("box") is not None:
        x0, y0, x1, y1 = (float(value) for value in item["box"])
        cx, cy = _to_frame([((x0 + x1) / 2, (y0 + y1) / 2)], matrix)[0]
        mapped["box"] = [float(cx), float(cy), float(cx), float(cy)]
    return mapped


def _image_frame(geo, matrix):
    """Map the road-frame fields of a LaneGeometry from the lane.py frame back to image pixels."""
    if geo.axis_origin_px is None:
        return geo
    return replace(geo, axis_origin_px=_to_image(geo.axis_origin_px, matrix),
                   axis_dir=_to_image(geo.axis_dir, matrix),
                   normal_dir=_to_image(geo.normal_dir, matrix),
                   edge_a_px=tuple(_to_image(point, matrix) for point in geo.edge_a_px),
                   edge_b_px=tuple(_to_image(point, matrix) for point in geo.edge_b_px))


def _divider_d(points, geo) -> float:
    """Mean distance of the divider endpoints from the motor-vehicle edge, in metres."""
    return float(np.mean([d for _, d in lane.to_road_frame(points, geo)]))


def _manual_geometry(manual, gsd_m, matrix):
    """Lane from two edge lines and an optional divider line, in the lane.py frame.

    The divider decides the motor-vehicle side, as lane_divider does for detections. When the divider
    lies nearer the curb edge, the frame is mirrored so that the divider side is the motor-vehicle side.
    Returns (geometry, matrix used).
    """
    a, b, divider = manual["line_a_px"], manual["line_b_px"], manual.get("divider_px")
    geo = lane.from_manual_lines(_to_frame(a, matrix), _to_frame(b, matrix), gsd_m)
    if divider is None or geo.width_m is None:
        return geo, matrix
    if _divider_d(_to_frame(divider, matrix), geo) > geo.width_m / 2:
        matrix = MIRROR @ matrix
        geo = lane.from_manual_lines(_to_frame(a, matrix), _to_frame(b, matrix), gsd_m)
    return replace(geo, divider_d_m=_divider_d(_to_frame(divider, matrix), geo)), matrix


def _image_side(vector) -> str:
    x, y = (float(value) for value in vector)
    if abs(x) >= abs(y):
        return "image_right" if x > 0 else "image_left"
    return "image_down" if y > 0 else "image_up"


def lane_assumptions(items, manual=None, settings=None):
    """Direction assumptions for one run, reported with every lane result.

    motor_side is lane_divider when a divider decides the side: a lane_divider detection, or a
    divider_px line on a manual lane. Otherwise it is the image side that travel_direction and
    traffic put the motor-vehicle side on.
    """
    settings = lane_settings() if settings is None else settings
    if manual is None:
        divided = any(item.get("label") == lane.LaneClasses().divider for item in items)
    else:
        divided = manual.get("divider_px") is not None
    motor_side = "lane_divider" if divided else _image_side(frame_matrix(settings).T @ np.array([-1.0, 0.0]))
    return dict(configurable=True, travel_direction=settings["travel_direction"],
                traffic=settings["traffic"], motor_side=motor_side)


def measure_lane(items, row, altitude_error_m, image_size, manual=None, settings=None):
    """Run lane.py on one reference frame and return its geometry in image pixels.

    The direction assumptions are applied by moving pixels into the lane.py frame and back, so lane.py
    itself is unchanged. The returned error_m is the worst-case road width error, each source once:
    2 * EDGE_PX * GSD (both sides) + width_spread_m + width_m * altitude_error_m / altitude_m.
    lane.py's own error_m is not used, because it combines the edge term with the spread by root sum of squares.
    items: lane-class detections of the frame. row: the assessed frame, with gsd_m and altitude_m.
    Raises ValueError, ArithmeticError or GEOSException from lane.py on bad input.
    """
    settings = lane_settings() if settings is None else settings
    matrix = frame_matrix(settings)
    gsd_m = row["gsd_m"]
    if manual is None:
        geo = lane.from_detections([_mapped_detection(item, matrix) for item in items], gsd_m, image_size)
    else:
        geo, matrix = _manual_geometry(manual, gsd_m, matrix)
    geo = _image_frame(geo, matrix)
    if geo.width_m is None:
        return geo
    edge_term = 2 * EDGE_PX * gsd_m
    altitude_term = geo.width_m * altitude_error_m / row["altitude_m"]
    return replace(geo, error_m=edge_term + geo.width_spread_m + altitude_term)
