"""Model adapters use full-resolution BGR pixels and return image-space evidence."""
from dataclasses import dataclass, field
import hashlib
from importlib.util import find_spec
from math import isfinite
import os
from pathlib import Path
import re
from urllib.parse import urlsplit

import numpy as np
from shapely import Polygon

MAX_BOXES = 100
MAX_VERTICES = 512


class VideoError(Exception):
    """Only fixed error codes cross the HTTP boundary."""


@dataclass(frozen=True)
class Settings:
    mode: str = "preview"
    weights: Path | None = None
    device: str | None = None
    confidence: float = 0.25
    image_size: int = 640
    endpoint: str | None = field(default=None, repr=False)
    token: str | None = field(default=None, repr=False)

    @property
    def target(self):
        return urlsplit(self.endpoint).netloc if self.endpoint else None

    @classmethod
    def configured(cls, demo):
        # A demo never unpickles weights or contacts a remote service.
        if demo:
            return cls()
        endpoint = os.getenv("CT_VIDEO_ENDPOINT")
        if endpoint:
            token = os.getenv("CT_VIDEO_TOKEN", "")
            try:
                url = urlsplit(endpoint)
                if (os.getenv("CT_VIDEO_WEIGHTS") or not url.hostname or url.username is not None
                        or url.query or url.fragment or url.port == 0
                        or not re.fullmatch(r"[!-~]{16,256}", token)
                        or not (url.scheme == "https" or
                                (url.scheme == "http" and url.hostname in ("127.0.0.1", "::1")))):
                    raise ValueError
            except ValueError:
                return cls("invalid_config")
            return cls(mode="remote", endpoint=endpoint, token=token)
        if not os.getenv("CT_VIDEO_WEIGHTS"):
            return cls()
        path = Path(os.environ["CT_VIDEO_WEIGHTS"])
        device = os.getenv("CT_VIDEO_DEVICE") or None
        try:
            confidence = float(os.getenv("CT_VIDEO_CONF", "0.25"))
            size = int(os.getenv("CT_VIDEO_IMGSZ", "640"))
            if (not path.is_absolute() or path.suffix != ".pt" or not path.is_file()
                    or not 0 < confidence <= 1 or not 160 <= size <= 4096
                    or (device and not re.fullmatch(r"cpu|mps|[0-9]{1,2}|cuda:[0-9]{1,2}", device))):
                raise ValueError
        except (ValueError, OSError):
            return cls("invalid_config")
        if find_spec("ultralytics") is None:
            return cls("missing_yolo")
        return cls("yolo", path, device, confidence, size)


def detection(class_id, label, score, box, points, width, height):
    """Clip rounding at image edges, reject invalid boxes, never invent a mask."""
    score = float(score)
    label = str(label).strip()
    bounds = list(map(float, box))
    if (not label or len(label) > 120 or not label.isprintable()
            or not 0 <= score <= 1 or class_id < 0 or len(bounds) != 4
            or not all(map(isfinite, bounds))):
        raise VideoError("invalid_output")
    x1, y1, x2, y2 = bounds
    clipped = [max(x1, 0), max(y1, 0), min(x2, width), min(y2, height)]
    if clipped[0] >= clipped[2] or clipped[1] >= clipped[3]:
        raise VideoError("invalid_output")
    contour = None
    if points is not None and len(points) >= 3:
        xy = np.asarray(points, dtype=float)
        if xy.ndim != 2 or xy.shape[1] != 2 or not np.isfinite(xy).all():
            raise VideoError("invalid_output")
        shape = Polygon(np.clip(xy, 0, [width, height]))
        if shape.is_valid and shape.area > 0:
            if len(xy) > MAX_VERTICES:
                shape = shape.simplify(1.0, preserve_topology=True)
            if len(shape.exterior.coords) <= MAX_VERTICES + 1:
                contour = list(shape.exterior.coords)[:-1]
    return dict(class_id=class_id, label=label, confidence=score, box=clipped, contour=contour)


class YoloDetector:
    def __init__(self, settings):
        # Only the operator's trusted, pre-existing absolute path can reach YOLO.
        # It must never accept filenames, model identifiers or URLs from a client.
        os.environ.setdefault("YOLO_AUTOINSTALL", "false")
        os.environ.setdefault("YOLO_OFFLINE", "true")
        from ultralytics import YOLO

        self.settings = settings
        with settings.weights.open("rb") as stream:
            self.sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
        self.model = YOLO(str(settings.weights))
        self.task = self.model.task
        if self.task not in ("detect", "segment"):
            raise VideoError("wrong_task")

    def predict(self, image):
        height, width = image.shape[:2]
        result, = self.model.predict(
            source=image, conf=self.settings.confidence, device=self.settings.device,
            imgsz=self.settings.image_size, max_det=MAX_BOXES, verbose=False,
            save=False, save_txt=False, show=False,
        )
        if result.boxes is None or tuple(result.orig_shape) != (height, width):
            raise VideoError("invalid_output")
        masks = result.masks.xy if result.masks is not None else [None] * len(result.boxes)
        records = []
        for box, score, category, mask in zip(
                result.boxes.xyxy.tolist(), result.boxes.conf.tolist(),
                result.boxes.cls.tolist(), masks, strict=True):
            key = int(category)
            if key != category:
                raise VideoError("invalid_output")
            records.append(detection(key, result.names[key], score, box, mask, width, height))
        return records


class MarkerDetector:
    """Only for the built-in synthetic clip. Two colors stand in for model outputs."""
    task = "marker"
    sha256 = None

    def predict(self, image):
        b, g, r = image.transpose(2, 0, 1)
        masks = [(r > 205) & (g < 105) & (b < 90), (b > 200) & (g > 165) & (r < 65)]
        output = []
        for i, mask in enumerate(masks):
            y, x = np.nonzero(mask)
            if len(x) < 30:
                continue
            box = [x.min(), y.min(), x.max() + 1, y.max() + 1]
            output.append(detection(i, ("模拟裂缝", "模拟坑槽")[i], 1., box, None,
                                    image.shape[1], image.shape[0]))
        return output
