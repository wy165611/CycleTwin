"""Lane width and road frame from bike-lane detections or two manual polylines.

Pure numpy and shapely: pixel input, metre output, no I/O.

Road frame, as in docs/road-contracts.md: s grows along the travel direction and d is
0 at the motor-vehicle side, growing toward the curb. Without a lane_divider the image
is read as travel pointing up, with the motor-vehicle side on the left (right-hand
traffic). A lane_divider nearer the opposite edge reverses that choice.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from shapely import contains_xy, make_valid
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

EDGE_PX = 2.0  # assumed localisation error per edge, in pixels
SECTIONS = 25  # transverse cuts across the lane
TRIM = 0.05  # fraction of the length dropped at each end before cutting
MAX_SPREAD_RATIO = 0.15  # (p90 - p10) / median width above this holds the lane
MIN_PIECE_RATIO = 0.05  # secondary polygon or hole, relative to its reference area
MIN_ELONGATION = 2.0  # std along the axis / std across it
MIN_SEGMENT_PX = 1.0
MIN_SECTIONS = 3
GRID = 300  # samples along the longer side when reading the lane interior


@dataclass
class LaneClasses:
    lane: str = "bike_lane"
    divider: str = "lane_divider"


@dataclass
class LaneGeometry:
    status: str  # ok, hold or unavailable
    length_m: float | None
    width_m: float | None
    width_spread_m: float | None
    error_m: float | None
    divider_d_m: float | None
    reasons: list[str]
    axis_origin_px: tuple[float, float] | None = None  # pixel point where s = 0 and d = 0
    axis_dir: tuple[float, float] | None = None  # unit travel direction, pixel space
    normal_dir: tuple[float, float] | None = None  # unit direction of increasing d
    edge_a_px: tuple[tuple[float, float], tuple[float, float]] | None = None  # motor-side edge
    edge_b_px: tuple[tuple[float, float], tuple[float, float]] | None = None  # curb-side edge
    gsd_m_per_px: float | None = None


def _gsd(value) -> float:
    try:
        gsd = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("gsd_m_per_px must be a positive number") from exc
    if not math.isfinite(gsd) or gsd <= 0:
        raise ValueError("gsd_m_per_px must be a positive number")
    return gsd


def _size(image_size) -> tuple[float, float]:
    try:
        width, height = (float(value) for value in image_size)
    except (TypeError, ValueError) as exc:
        raise ValueError("image_size must be (width, height)") from exc
    if not (math.isfinite(width) and math.isfinite(height) and width > 0 and height > 0):
        raise ValueError("image_size must be positive")
    return width, height


def _unit(vector) -> np.ndarray:
    vector = np.asarray(vector, dtype=float)
    norm = float(np.hypot(vector[0], vector[1]))
    if not (math.isfinite(norm) and norm > 0):
        raise ValueError("degenerate direction")
    return vector / norm


def _frame(direction) -> tuple[np.ndarray, np.ndarray]:
    """Unit travel axis with non-positive y (up the image), and its right-hand normal."""
    v = _unit(direction)
    if v[1] > 1e-12 or (abs(v[1]) <= 1e-12 and v[0] < 0):
        v = -v
    return v, np.array([-v[1], v[0]])


def _parts(geom, kind: str) -> list:
    if geom.is_empty:
        return []
    if geom.geom_type == kind:
        return [geom]
    return [part for sub in getattr(geom, "geoms", ()) for part in _parts(sub, kind)]


def _polygons(points) -> list[Polygon]:
    try:
        xy = np.asarray(points, dtype=float)
    except (TypeError, ValueError):
        return []
    if xy.ndim != 2 or xy.shape[1] != 2 or len(xy) < 3 or not np.isfinite(xy).all():
        return []
    return [part for part in _parts(make_valid(Polygon(xy)), "Polygon") if part.area > 0]


def _axis(lane: Polygon) -> tuple[np.ndarray, float] | None:
    """Principal axis of the lane interior and its std ratio along and across it."""
    x0, y0, x1, y1 = lane.bounds
    step = max(x1 - x0, y1 - y0) / GRID
    if not step > 0:
        return None
    xs = np.arange(x0, x1, step) + step / 2
    ys = np.arange(y0, y1, step) + step / 2
    grid_x, grid_y = np.meshgrid(xs, ys)
    xy = np.column_stack([grid_x.ravel(), grid_y.ravel()])
    pts = xy[contains_xy(lane, xy[:, 0], xy[:, 1])]
    if len(pts) < 10:
        return None
    values, vectors = np.linalg.eigh(np.cov((pts - pts.mean(axis=0)).T))
    return vectors[:, 1], math.sqrt(values[1] / max(values[0], 1e-12))


def _divider_centres(items) -> np.ndarray:
    points = []
    for item in items:
        polys = _polygons(item.get("contour"))
        if polys:
            centre = unary_union(polys).centroid
            points.append((centre.x, centre.y))
        elif item.get("box") is not None:
            x0, y0, x1, y1 = (float(value) for value in item["box"])
            points.append(((x0 + x1) / 2, (y0 + y1) / 2))
    return np.asarray(points, dtype=float).reshape(-1, 2)


def _widths(widths_px, gsd: float, reasons: list[str]) -> tuple[float, float, float]:
    """Median width, p90 - p10 spread and error_m, all in metres. Adds a reason if spread is high."""
    widths = np.asarray(widths_px, dtype=float) * gsd
    median = float(np.median(widths))
    spread = float(np.percentile(widths, 90) - np.percentile(widths, 10))
    if spread > MAX_SPREAD_RATIO * median:
        reasons.append("width_spread_high")
    return median, spread, math.hypot(spread, EDGE_PX * gsd * math.sqrt(2))


def _frame_fields(v, normal, s0: float, s1: float, d0: float, d1: float, gsd: float) -> dict:
    def point(s, d):
        xy = s * v + d * normal
        return float(xy[0]), float(xy[1])

    return dict(axis_origin_px=point(s0, d0), axis_dir=(float(v[0]), float(v[1])),
                normal_dir=(float(normal[0]), float(normal[1])),
                edge_a_px=(point(s0, d0), point(s1, d0)), edge_b_px=(point(s0, d1), point(s1, d1)),
                gsd_m_per_px=gsd)


def _empty(status: str, reasons: list[str]) -> LaneGeometry:
    return LaneGeometry(status, None, None, None, None, None, list(reasons))


def from_detections(detections, gsd_m_per_px, image_size,
                    classes: LaneClasses = LaneClasses()) -> LaneGeometry:
    """Lane width from lane-class contours. A lane_divider, when present, fixes the motor side."""
    gsd = _gsd(gsd_m_per_px)
    image_w, image_h = _size(image_size)
    lanes, dividers, seen, contoured = [], [], 0, 0
    for item in detections:
        try:
            label = item["label"]
        except (KeyError, TypeError) as exc:
            raise ValueError("detection needs a label") from exc
        if label == classes.lane:
            seen += 1
            if item.get("contour") is not None:
                contoured += 1
                lanes.extend(_polygons(item["contour"]))
        elif label == classes.divider:
            dividers.append(item)
    if not seen:
        return _empty("unavailable", ["lane_not_detected"])
    if not lanes:
        return _empty("unavailable", ["lane_geometry_invalid" if contoured else "lane_contour_missing"])
    pieces = sorted(_parts(unary_union(lanes), "Polygon"), key=lambda p: p.area, reverse=True)
    main = pieces[0]
    reasons = []
    if len(pieces) > 1 and pieces[1].area >= MIN_PIECE_RATIO * sum(p.area for p in pieces):
        reasons.append("lane_fragmented")
    occluded = any(Polygon(ring).area >= MIN_PIECE_RATIO * main.area for ring in main.interiors)
    found = _axis(main)
    if found is None:
        return _empty("unavailable", ["lane_too_small"])
    direction, elongation = found
    if elongation < MIN_ELONGATION:
        return _empty("hold", ["lane_not_elongated"])
    v, normal = _frame(direction)
    centres = _divider_centres(dividers)
    coords = np.asarray(main.exterior.coords)[:-1]
    if len(centres):
        divider_n = float(np.median(centres @ normal))
        if abs(divider_n - (coords @ normal).max()) < abs(divider_n - (coords @ normal).min()):
            normal = -normal
    along, across = coords @ v, coords @ normal
    s0, s1 = float(along.min()), float(along.max())
    d0, d1 = float(across.min()), float(across.max())
    span = s1 - s0
    reach = math.hypot(image_w, image_h)
    widths, split = [], 0
    for s in np.linspace(s0 + TRIM * span, s1 - TRIM * span, SECTIONS):
        base = s * v
        cut = LineString([base + (d0 - reach) * normal, base + (d1 + reach) * normal])
        segments = [seg for seg in _parts(cut.intersection(main), "LineString")
                    if seg.length > MIN_SEGMENT_PX]
        if len(segments) == 1:
            widths.append(segments[0].length)
        elif len(segments) > 1:
            split += 1
    if split or occluded:
        reasons.append("lane_occluded")
    if len(widths) < MIN_SECTIONS:
        return _empty("unavailable", ["lane_too_small"])
    median, spread, error = _widths(widths, gsd, reasons)
    divider_d = None
    if len(centres):
        divider_d = float((np.median(centres @ normal) - d0) * gsd)
    return LaneGeometry("hold" if reasons else "ok", span * gsd, median, spread, error, divider_d,
                        reasons, **_frame_fields(v, normal, s0, s1, d0, d1, gsd))


def _polyline(raw) -> np.ndarray:
    try:
        xy = np.asarray(raw, dtype=float)
    except (TypeError, ValueError) as exc:
        raise ValueError("manual line needs [x, y] points") from exc
    if xy.ndim != 2 or xy.shape[1] != 2 or len(xy) < 2 or not np.isfinite(xy).all():
        raise ValueError("manual line needs at least two finite [x, y] points")
    xy = xy[np.r_[True, np.any(np.diff(xy, axis=0) != 0, axis=1)]]
    if len(xy) < 2:
        raise ValueError("manual line has no extent")
    return xy


def _ordered(xy: np.ndarray, v: np.ndarray) -> np.ndarray:
    along = xy @ v
    steps = np.diff(along)
    if np.all(steps >= 0) and along[-1] > along[0]:
        return xy
    if np.all(steps <= 0) and along[0] > along[-1]:
        return xy[::-1]
    raise ValueError("manual line must advance monotonically along the lane")


def from_manual_lines(line_a_px, line_b_px, gsd_m_per_px) -> LaneGeometry:
    """Two edge polylines. The axis is their mid-direction; width is the median gap across it."""
    gsd = _gsd(gsd_m_per_px)
    a, b = _polyline(line_a_px), _polyline(line_b_px)
    ua, ub = _unit(a[-1] - a[0]), _unit(b[-1] - b[0])
    if ua @ ub < 0:
        ub = -ub
    v, normal = _frame(ua + ub)
    a, b = _ordered(a, v), _ordered(b, v)
    if np.mean(a @ normal) > np.mean(b @ normal):
        a, b = b, a
    s_in, n_in = a @ v, a @ normal
    s_out, n_out = b @ v, b @ normal
    lo, hi = max(s_in[0], s_out[0]), min(s_in[-1], s_out[-1])
    if not hi > lo:
        return _empty("hold", ["lines_not_overlapping"])
    samples = np.linspace(lo + TRIM * (hi - lo), hi - TRIM * (hi - lo), SECTIONS)
    widths_px = np.interp(samples, s_out, n_out) - np.interp(samples, s_in, n_in)
    if np.any(widths_px <= 0):
        return _empty("hold", ["lines_cross"])
    reasons = []
    median, spread, error = _widths(widths_px, gsd, reasons)
    s0, s1 = min(s_in[0], s_out[0]), max(s_in[-1], s_out[-1])
    d0, d1 = float(np.median(n_in)), float(np.median(n_out))
    return LaneGeometry("hold" if reasons else "ok", (hi - lo) * gsd, median, spread, error, None,
                        reasons, **_frame_fields(v, normal, s0, s1, d0, d1, gsd))


def to_road_frame(points_px, lane: LaneGeometry) -> list[tuple[float, float]]:
    """Map pixel points to (s, d) in metres. Requires the frame fields of a LaneGeometry."""
    if (lane.axis_origin_px is None or lane.axis_dir is None or lane.normal_dir is None
            or lane.gsd_m_per_px is None):
        raise ValueError("lane geometry has no road frame")
    xy = np.asarray(points_px, dtype=float).reshape(-1, 2)
    if not np.isfinite(xy).all():
        raise ValueError("points must be finite")
    relative = xy - np.asarray(lane.axis_origin_px, dtype=float)
    s = relative @ np.asarray(lane.axis_dir, dtype=float) * lane.gsd_m_per_px
    d = relative @ np.asarray(lane.normal_dir, dtype=float) * lane.gsd_m_per_px
    return [(float(a), float(b)) for a, b in zip(s, d)]
