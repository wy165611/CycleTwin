"""Per-frame planar scenarios. Never transfer a calibration to another frame."""
import hashlib
from typing import Annotated

import numpy as np
from pydantic import Field
from shapely import Polygon

from contracts import Contract, Distress, Number, Point, Road, Scale
from sections import Request
from ..reports import project_geometry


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
        if record["id"] in excluded:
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
