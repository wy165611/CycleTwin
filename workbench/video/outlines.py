"""Single-frame, optional bike-lane outline proposals. No uploads or weight downloads."""
from __future__ import annotations

from importlib.util import find_spec
from math import isfinite
import os
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image
from shapely import Polygon

from .detectors import Settings, VideoError
from .worker import LocalDetector

MAX_POINTS = 256
MAX_CANDIDATES = 12


def checked_polygon(raw, size):
    if not isinstance(raw, (tuple, list)) or not 3 <= len(raw) <= MAX_POINTS:
        raise VideoError("invalid_outline")
    pts = []
    for p in raw:
        if not isinstance(p, (tuple, list)) or len(p) != 2 or any(
            type(v) not in (int, float) or not isfinite(v) or not 0 <= v <= limit
            for v, limit in zip(p, size)
        ):
            raise VideoError("invalid_outline")
        pts.append([round(float(v), 2) for v in p])
    shape = Polygon(pts)
    if not shape.is_valid or shape.area < 1:
        raise VideoError("invalid_outline")
    return pts, shape.area


class OutlineModel:
    """Serial, lazily spawned CPU worker. Only the operator can configure a path."""
    def __init__(self, demo):
        self.worker = None
        self.lock = Lock()
        self.settings = None
        name = os.getenv("CT_LANE_WEIGHTS")
        self.status = "unconfigured"
        if not demo and name:
            path = Path(name)
            if path.is_absolute() and path.is_file() and path.suffix.lower() == ".pt" and find_spec("ultralytics"):
                self.settings = Settings("yolo", path, "cpu", 0.25, 640)
                self.status = "configured"
            else:
                self.status = "unavailable"

    def close(self):
        if self.worker is not None:
            self.worker.close()
            self.worker = None

    def propose(self, preview, size):
        if self.settings is None:
            raise VideoError("lane_model_unavailable")
        if not self.lock.acquire(blocking=False):
            raise VideoError("busy")
        try:
            if self.worker is None:
                self.worker = LocalDetector(self.settings)
            if self.worker.task != "segment":
                raise VideoError("lane_model_wrong_task")
            with Image.open(preview, formats=["JPEG"]) as im:
                w, h = im.size
                image = np.asarray(im.convert("RGB"))[:, :, ::-1].copy()
            found = self.worker.predict(image)
            proposals = []
            for hit in sorted(found, key=lambda d: -d["confidence"]):
                if hit["label"] != "bike_lane" or not hit["contour"]:
                    continue
                # Tolerances in preview pixels; simplify dense masks for human editing.
                shape = Polygon(hit["contour"])
                tol = 1.0
                shape = shape.simplify(tol, preserve_topology=True)
                while len(shape.exterior.coords) > MAX_POINTS + 1:
                    tol *= 2
                    shape = shape.simplify(tol, preserve_topology=True)
                raw = [[x * size[0] / w, y * size[1] / h] for x, y in list(shape.exterior.coords)[:-1]]
                try:
                    pts, area = checked_polygon(raw, size)
                except VideoError:
                    continue
                proposals.append(dict(points=pts, confidence=hit["confidence"],
                                      area_px2=area, fraction=area / (size[0] * size[1])))
                if len(proposals) >= MAX_CANDIDATES:
                    break
            return self.worker.sha256, proposals
        except Exception as exc:
            self.close()
            if isinstance(exc, VideoError) and str(exc) == "lane_model_wrong_task":
                raise
            raise VideoError("lane_model_failed") from exc
        finally:
            self.lock.release()
