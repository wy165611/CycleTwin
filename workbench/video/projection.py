"""Per-frame planar scenarios. Never transfer a calibration to another frame."""
import hashlib
from typing import Annotated

import numpy as np
from pydantic import Field
from shapely import Polygon
from shapely.errors import GEOSException

from contracts import Contract, Distress, Number, Point, Road, Scale
from sections import Request
from ..reports import project_geometry
from . import lane
from .gsd import CALIBRATION_ID, HFOV_DEG, lane_assumptions, lane_settings, measure_lane
from .tracking import is_lane


class Calibration(Contract):
    frame: Annotated[int, Field(strict=True, ge=0)]
    points: tuple[Point, Point, Point, Point]
    length_m: Annotated[Number, Field(gt=0, le=1000)]
    width_m: Annotated[Number, Field(gt=0, le=100)]
    error_m: Annotated[Number, Field(gt=0, le=100)]
    reference: Annotated[str, Field(min_length=1, max_length=64, pattern=r"^\S+$")]


def _homography(c, width, height):
    """Corners: origin, end-inner, end-curb, start-curb. Straight rectangular road."""
    if any(not (0 <= x <= width and 0 <= y <= height) for x, y in c.points):
        raise ValueError("outside image")
    polygon = Polygon(c.points)
    if (not polygon.is_valid or polygon.area < 100 or not polygon.equals(polygon.convex_hull)
            or len(polygon.convex_hull.exterior.coords) != 5):
        raise ValueError("expected a non-degenerate convex quadrilateral")
    rows, values = [], []
    for (x, y), (u, v) in zip(c.points, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        x, y = x / width, y / height
        rows.extend([[x, y, 1, 0, 0, 0, -u*x, -u*y], [0, 0, 0, x, y, 1, -v*x, -v*y]])
        values.extend([u, v])
    try:
        if np.linalg.cond(rows) > 1e7:
            raise ValueError("unstable calibration")
        h = np.append(np.linalg.solve(rows, values), 1).reshape(3, 3)
    except np.linalg.LinAlgError as exc:
        raise ValueError("singular calibration") from exc

    def project(points):
        projected = []
        for x, y in points:
            s, d, w = h @ [x/width, y/height, 1]
            if abs(w) < 1e-9:
                raise ValueError("unstable projection")
            projected.append((float(s/w * c.length_m), float(d/w * c.width_m)))
        return projected

    return polygon, project


def geometry(job, result, calibration):
    """Use one sampled image only. Bounding boxes always remain named proxies."""
    if calibration is None:
        return dict(status="uncalibrated")
    c = calibration
    if c.frame >= len(result["frames"]):
        raise ValueError("invalid frame")
    roi, project = _homography(c, job["width"], job["height"])
    sample = result["frames"][c.frame]
    excluded = {t["id"] for t in result["candidates"] if t["review"] == "dismissed"}
    frame_id = f'{job["id"]}-f{sample["index"]}'
    scale = Scale(grade="B", unit="m", calibration_id=c.reference,
                  basis="single frame planar scenario", error_bound_m=c.error_m)
    ref = dict(schema_version="0.1", road_id=job["id"], frame_id=frame_id,
               axes="s_forward_d_to_curb", source_id=frame_id, source_sha256=job["sha256"],
               source="synthetic" if job["mode"] == "example" else "inferred", scale=scale)
    road = Road(**ref, length=c.length_m, width=c.width_m)
    items = []
    stations = {round(c.length_m * i / 30, 8) for i in range(31)}
    stations = {s for s in stations if s <= c.length_m} | {c.length_m}
    for record in sample["detections"]:
        if is_lane(record) or record["id"] in excluded:
            continue
        x, y, right, bottom = record["box"]
        points = record["contour"] or [(x, y), (right, y), (right, bottom), (x, bottom)]
        clipped = Polygon(points).intersection(roi)
        if clipped.area <= 0:
            continue
        # Keep every connected piece separate when a concave mask crosses the ROI.
        parts = [clipped] if clipped.geom_type == "Polygon" else list(clipped.geoms)
        pieces = [p for p in parts if p.geom_type == "Polygon" and p.area > 0]
        for i, part in enumerate(pieces):
            contour = project(part.exterior.coords[:-1])
            poly = Polygon(contour)
            key = record["id"] + (f"-{i+1}" if len(pieces) > 1 else "")
            shape = dict(contour=contour) if record["contour"] else dict(bbox_proxy=poly.bounds)
            items.append(Distress(**ref, distress_id=key, kind=f'cls-{record["class_id"]}', **shape))
            stations.add(min(c.length_m, max(0, poly.representative_point().x)))
    if not items:
        # A missed detection is not a measurement that the road is clear.
        return dict(status="no_projected_candidates")
    request = Request(schema_version="0.1", scenario_id=frame_id, road=road,
                      distresses=items, stations_m=sorted(stations))
    digest = hashlib.sha256(request.model_dump_json().encode()).hexdigest()
    output = project_geometry(request, digest, False)
    if output["status"] == "ok":
        output["frame"] = c.frame
        output["time_s"] = sample["time_s"]
        output["proxies"] = sum(bool(d.bbox_proxy) for d in items)
    return output


EXAMPLE_CALIBRATION = Calibration(frame=3, points=((0, 65), (800, 65), (800, 385), (0, 385)),
                                  length_m=8, width_m=3.2, error_m=.1, reference="artificial-plane")


LANE_BASIS = "lane from detections at nadir GSD scale; straight road; no depth"


def _number(value):
    return None if value is None else float(value)


def _lane_view(status, reasons, source, geo=None, divider_type=None):
    """source is manual for a lane from a manual request, otherwise model."""
    return dict(status=status, divider_d_m=_number(getattr(geo, "divider_d_m", None)),
                reasons=list(reasons), width_m=_number(getattr(geo, "width_m", None)),
                length_m=_number(getattr(geo, "length_m", None)),
                error_m=_number(getattr(geo, "error_m", None)), divider_type=divider_type, source=source)


def _gsd_view(assessed, reference=None):
    if assessed is None:
        return dict(status="not_run", srt_status=None, hfov_deg=HFOV_DEG, altitude_error_status=None,
                    altitude_error_m=None, warnings=[], frames=[], reference=None)
    frames = [dict(time_s=row["time_s"], altitude_m=row["altitude_m"], gsd_m=row["gsd_m"],
                   status=row["status"], reason=row["reason"], warnings=row["warnings"])
              for row in assessed["frames"]]
    return dict(status=assessed["status"], srt_status=assessed["srt_status"],
                hfov_deg=assessed["hfov_deg"], altitude_error_status=assessed["altitude_error_status"],
                altitude_error_m=assessed["altitude_error_m"], warnings=assessed["warnings"],
                frames=frames, reference=reference)


def _hold(reasons, lane_view, gsd, assumptions=None):
    return dict(geometry_v0=dict(status="hold", reasons=list(reasons)), lane=lane_view, gsd=gsd,
                assumptions=assumptions)


def _reference(assessed, result, excluded, manual):
    """Pick the single frame that defines the scenario. Returns (frame index or None, reasons)."""
    if assessed is None:
        return None, ["gsd_not_run"]
    rows = assessed["frames"]
    if manual is not None:
        if rows[manual["frame"]]["status"] == "ok":
            return manual["frame"], []
        return None, ["manual_frame_uncalibrated"]
    metric = [i for i, row in enumerate(rows) if row["status"] == "ok"]
    if not metric:
        return None, ["gsd_uncalibrated", *sorted({row["reason"] for row in rows if row["reason"]})]

    def live(i):
        return sum(not is_lane(item) and item["id"] not in excluded
                   for item in result["frames"][i]["detections"])

    # The metric frame with the most live detections. The earliest frame wins a tie.
    return max(metric, key=lambda i: (live(i), -i)), []


def _scenario(info, frame, row, geo, live):
    """Road-frame Request for one frame, or None when no detection lands on the road."""
    frame_id = f'{info["id"]}-f{frame["index"]}'
    ref = dict(schema_version="0.1", road_id=info["id"], frame_id=frame_id,
               axes="s_forward_d_to_curb", source="inferred", source_id=frame_id,
               source_sha256=info["sha256"])
    road = Road(**ref, scale=Scale(grade="B", unit="m", calibration_id=CALIBRATION_ID,
                                   basis=LANE_BASIS, error_bound_m=geo.error_m),
                length=geo.length_m, width=geo.width_m)
    scale = Scale.model_validate(row["scale"])
    stations = {round(geo.length_m * i / 30, 8) for i in range(31)}

    def to_road(points):
        return [(float(s), float(d)) for s, d in lane.to_road_frame(points, geo)]

    items = []
    for record in live:
        x0, y0, x1, y1 = record["box"]
        contour = to_road(record["contour"]) if record["contour"] else None
        polygon = Polygon(contour) if contour and len(set(contour)) >= 3 else None
        if polygon is not None and polygon.is_valid and polygon.area > 0:
            shape, along = dict(contour=contour), [s for s, _ in contour]
        else:
            # A box, or a contour that is no longer a valid polygon, becomes a named bbox proxy.
            box = to_road([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
            along, across = [s for s, _ in box], [d for _, d in box]
            if min(along) >= max(along) or min(across) >= max(across):
                continue
            shape = dict(bbox_proxy=(min(along), min(across), max(along), max(across)))
        stations.add(min(geo.length_m, max(0.0, (min(along) + max(along)) / 2)))
        items.append(Distress(**ref, scale=scale, distress_id=record["id"],
                              kind=f'cls-{record["class_id"]}', **shape))
    if not items:
        return None
    request = Request(schema_version="0.1", scenario_id=frame_id, road=road,
                      distresses=tuple(items), stations_m=tuple(sorted(stations)))
    return request.model_dump(mode="json")


def geometry_v0(info, result, assessed, manual=None, settings=None):
    """Metric road scenario for one reference frame, built from lane geometry and the nadir GSD.

    Lane-class detections go to lane.py only. Distresses are the other detections, minus
    dismissed candidates. Returns geometry_v0, lane, gsd and assumptions (the lane.py direction
    assumptions, or None when lane.py did not run). A missing lane or scale holds the scenario
    with reasons. settings comes from gsd.lane_settings(); None uses the defaults, and its
    divider_type is reported in lane.divider_type on every lane view. The 4-point calibration
    path does not use this function.
    """
    settings = lane_settings() if settings is None else settings
    divider = settings["divider_type"]
    source = "manual" if manual is not None else "model"
    excluded = {t["id"] for t in result["candidates"] if t["review"] == "dismissed"}
    index, reasons = _reference(assessed, result, excluded, manual)
    if index is None:
        return _hold(reasons, _lane_view("unavailable", reasons, source, divider_type=divider), _gsd_view(assessed))
    frame, row = result["frames"][index], assessed["frames"][index]
    live = [item for item in frame["detections"] if not is_lane(item) and item["id"] not in excluded]
    reference = dict(frame=index, time_s=frame["time_s"], frame_id=f'{info["id"]}-f{frame["index"]}',
                     detections=[item for item in row["detections"] if item["id"] not in excluded])
    gsd = _gsd_view(assessed, reference)
    items = frame.get("lane_detections", [])
    # A reviewed per-frame outline overrides the legacy lane face, not an explicit
    # manual calibration or a divider. Pending suggestions are not in the result.
    if manual is None and (outline := frame.get("reviewed_outline")):
        items = [d for d in items if d["label"] != "bike_lane"] + [
            dict(label="bike_lane", contour=outline["points"])]
        source = "reviewed_bike_lane"
    assumptions = lane_assumptions(items, manual, settings)
    try:
        geo = measure_lane(items, row, assessed["altitude_error_m"],
                           (info["width"], info["height"]), manual, settings)
    except (ValueError, ArithmeticError, GEOSException):
        return _hold(["lane_failed"], _lane_view("unavailable", ["lane_failed"], source, divider_type=divider),
                     gsd, assumptions)
    if geo.status != "ok":
        reasons = list(geo.reasons) or [f"lane_{geo.status}"]
        return _hold(reasons, _lane_view(geo.status, reasons, source, geo, divider), gsd, assumptions)
    lane_view = _lane_view("ok", list(geo.reasons), source, geo, divider)
    try:
        scenario = _scenario(info, frame, row, geo, live)
    except (ValueError, TypeError, ArithmeticError, GEOSException):
        return _hold(["geometry_invalid"], lane_view, gsd, assumptions)
    if scenario is None:
        return _hold(["no_projected_candidates"], lane_view, gsd, assumptions)
    return dict(geometry_v0=scenario, lane=lane_view, gsd=gsd, assumptions=assumptions)
