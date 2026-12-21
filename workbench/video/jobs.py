"""Bounded single-user jobs. Never persist original footage or accept a path."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
from io import BytesIO
from importlib.util import find_spec
from math import isfinite
from pathlib import Path
import secrets
import shutil
import tempfile
from threading import Event, RLock

from shapely.errors import GEOSException

from agent.core import Result, Turn, cycling
from .. import reports
from .detectors import MarkerDetector, Settings, VideoError
from .gateway import RemoteDetector
from .worker import LocalDetector
from .outlines import OutlineModel, checked_polygon
from . import gsd
from .media import example, inspect
from .projection import Calibration, EXAMPLE_CALIBRATION, geometry, geometry_v0

MAX_UPLOAD = 4 * 1024**3
SRT_LIMIT = 1024 * 1024
MAX_JOBS = 8
TERMINAL = {"complete", "cancelled", "failed"}


def _srt_lines(data):
    """Decode an optional SRT body. Only bounded UTF-8 text is accepted."""
    if data is None:
        return None
    if not isinstance(data, bytes) or len(data) > SRT_LIMIT:
        raise VideoError("invalid_srt")
    try:
        return data.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError as exc:
        raise VideoError("invalid_srt") from exc


def _point(value, info):
    if not isinstance(value, list) or len(value) != 2:
        raise ValueError
    x, y = value
    for number in (x, y):
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not isfinite(number):
            raise ValueError
    if not (0 <= x <= info["width"] and 0 <= y <= info["height"]):
        raise ValueError
    return (float(x), float(y))


LANE_KEYS = ("travel_direction", "traffic", "divider_type")
LANE_REQUIRED = frozenset(("frame", "line_a_px", "line_b_px"))
LANE_FIELDS = LANE_REQUIRED | {"divider_px", *LANE_KEYS}


def _manual(data, info, frames):
    """Manual lane lines: two edge lines, each two [x, y] pixel endpoints on one sampled frame.
    divider_px is optional: one line of two endpoints that marks the motor-vehicle side."""
    frame = data["frame"]
    if type(frame) is not int or not 0 <= frame < len(frames):
        raise ValueError

    def line(value):
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError
        return tuple(_point(point, info) for point in value)

    divider = data.get("divider_px")
    return dict(frame=frame, line_a_px=line(data["line_a_px"]), line_b_px=line(data["line_b_px"]),
                divider_px=None if divider is None else line(divider))


def _lane_settings(data):
    """Direction assumptions and divider_type from a lane request. A bad value is invalid_lane_setting."""
    try:
        return gsd.lane_settings({key: data[key] for key in LANE_KEYS if key in data})
    except ValueError as exc:
        raise VideoError("invalid_lane_setting") from exc


@dataclass
class Job:
    info: dict
    folder: Path
    stop: Event = field(default_factory=Event)
    result: dict | None = None
    calibration: Calibration | None = None
    projection: dict | None = None
    linked: str | None = None
    srt: list | None = None
    assessed: dict | None = None
    manual: dict | None = None
    outline_proposal: dict | None = None  # transient, never included in the published frame/result
    lane_settings: dict | None = None
    v0: dict | None = None

    def overview(self, ctx):
        stats = reports._read_part(reports._cycling, ctx, self.linked) if self.linked else dict(status="unlinked")
        return dict(dataset=self.info["id"], demo=self.info["mode"] == "example",
                    video={**self.info, **self.result, "linked": self.linked,
                           "calibration": self.calibration.model_dump() if self.calibration else None},
                    geometry=self.projection, cycling=stats, **self.v0)

    def agent(self, ctx, key, turn):
        if key == "cycling":
            if self.linked:
                return cycling(ctx, Turn(intent="cycling", question=turn.question, dataset=self.linked))
            return Result(status="unavailable", data={"reason": "unlinked"})
        if self.info["mode"] == "preview":
            return Result(status="unavailable", data={"reason": "preview"})
        synthetic = self.info["mode"] == "example"
        source = "synthetic" if synthetic else "inferred"
        items = [t for t in self.result["candidates"] if t["review"] != "dismissed"]
        records = []
        for item in items[:50]:
            frame = self.result["frames"][item["best"]]
            hit = next(d for d in frame["detections"] if d["id"] == item["id"])
            records.append(dict(id=item["id"], kind=item["label"], grade="C", source=source,
                                shape="contour" if hit["contour"] else "bbox_proxy",
                                time_s=frame["time_s"], review=item["review"],
                                confidence=None if synthetic else item["confidence"]))
        return Result(status="ok", data=dict(video=True, road=self.info["id"],
            source=source, count=len(items), confirmed=sum(t["review"] == "confirmed" for t in items),
            sha256=self.info["sha256"], records=records))


class Jobs:
    def __init__(self, demo):
        self.demo = demo
        self.settings = Settings.configured(demo)
        self.lane_model = OutlineModel(demo)
        self.available = find_spec("av") is not None
        self.lock = RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inspection")
        self.storage = tempfile.TemporaryDirectory(prefix="ct-video-")
        self.jobs = {}
        self.detector = None
        self.uploading = False

    def close(self):
        with self.lock:
            for job in self.jobs.values():
                job.stop.set()
        self.pool.shutdown(wait=True)
        if self.detector is not None:
            self.detector.close()
        self.lane_model.close()
        self.storage.cleanup()

    def catalog(self):
        with self.lock:
            cfg = self.settings
            return dict(lane_model=self.lane_model.status, mode=cfg.mode if self.available else "missing_decoder",
                        target=cfg.target, confidence=cfg.confidence if cfg.mode == "yolo" else None,
                        max_bytes=MAX_UPLOAD, max_jobs=MAX_JOBS, example=self.demo and self.available,
                        jobs=[j.info.copy() for j in reversed(self.jobs.values())])

    def get(self, key, complete=False):
        if not isinstance(key, str) or key not in self.jobs:
            raise VideoError("unknown_job")
        job = self.jobs[key]
        if complete and job.info["stage"] != "complete":
            raise VideoError("not_ready")
        return job

    def agent(self, ctx, key, turn):
        with self.lock:
            try:
                job = self.get(turn.dataset, complete=True)
            except VideoError:
                return Result(status="unavailable", data={"reason": "select_authorized_dataset"})
            return job.agent(ctx, key, turn)

    def frame(self, key, index):
        with self.lock:
            job = self.get(key, complete=True)
            if not 0 <= index < len(job.result["frames"]):
                raise VideoError("unknown_job")
            return (job.folder / f"{index}.jpg").read_bytes()

    def submit(self, source=None, size=0, *, rate=2, mode="example", target=None, srt=None, tail=b""):
        if not self.available:
            raise VideoError("missing_decoder")
        lines = _srt_lines(srt)
        if source is None:
            if not self.demo or mode != "example":
                raise VideoError("demo_only")
            if lines is not None:
                raise VideoError("invalid_srt")
        else:
            # mode gsd runs the scale assessment without a detector, so it needs no model match.
            if mode == "gsd":
                if target is not None:
                    raise VideoError("model_mismatch")
            elif (mode != self.settings.mode or mode not in ("preview", "remote", "yolo")
                    or target != self.settings.target):
                raise VideoError("model_mismatch")
            if not 0 < size <= MAX_UPLOAD:
                raise VideoError("file_size")
        if type(rate) is not int or rate not in (1, 2):
            raise ValueError
        with self.lock:
            if self.uploading or any(j.info["stage"] not in TERMINAL for j in self.jobs.values()):
                raise VideoError("busy")
            if len(self.jobs) >= MAX_JOBS:
                raise VideoError("job_limit")
            self.uploading = True
        try:
            return self._receive(source, size, rate, mode, lines, tail)
        finally:
            with self.lock:
                self.uploading = False

    def _receive(self, source, size, rate, mode, lines=None, tail=b""):
        key = "video-" + secrets.token_hex(12)
        folder = Path(self.storage.name) / key
        folder.mkdir(mode=0o700)
        try:
            clip = tempfile.TemporaryFile(dir=folder)
            try:
                digest = hashlib.sha256()
                if source is None:
                    example(clip)
                    clip.seek(0)
                    digest.update(clip.read())
                else:
                    remaining = size
                    while remaining:
                        chunk = source.read(min(remaining, 1024 * 1024))
                        if not chunk or (remaining == size and chunk[4:8] != b"ftyp"):
                            raise VideoError("invalid_video")
                        digest.update(chunk)
                        clip.write(chunk)
                        remaining -= len(chunk)
                if tail and source.read(len(tail)) != tail:
                    raise VideoError("invalid_video")
                clip.seek(0)
                info = dict(id=key, mode=mode, sample_rate=rate, stage="queued",
                            sha256=digest.hexdigest(), sampled=0, detections=0,
                            srt=lines is not None)
                job = Job(info, folder, srt=lines)
                with self.lock:
                    self.jobs[key] = job
                    self.pool.submit(self._run, job, clip)
                    return info.copy()
            except Exception:
                clip.close()
                raise
        except Exception:
            with self.lock:
                self.jobs.pop(key, None)
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def _run(self, job, clip):
        def update(**changes):
            with self.lock:
                job.info.update(changes)

        detector = None
        mode = job.info["mode"]
        error = None
        assessed = None
        try:
            with clip:
                if mode == "example":
                    detector = MarkerDetector()
                if mode == "yolo":
                    update(stage="load_model")
                    if self.detector is None:
                        self.detector = LocalDetector(self.settings)
                    detector = self.detector
                if mode == "remote":
                    detector = RemoteDetector(self.settings)
                update(stage="probe")
                result = inspect(clip, job.folder, detector, job.info["sample_rate"], update, job.stop)
                if job.srt is not None or mode == "gsd":
                    update(stage="aggregate")
                    assessed = gsd.assess_mp4(clip, result["frames"], job.srt)
            update(stage="aggregate")
            calibration = EXAMPLE_CALIBRATION if mode == "example" else None
            projection = geometry(job.info, result, calibration)
            v0 = geometry_v0(job.info, result, assessed)
            cfg = detector if mode == "remote" else self.settings
            model = (dict(task=detector.task, sha256=detector.sha256, confidence=cfg.confidence,
                          image_size=cfg.image_size) if mode in ("remote", "yolo") else None)
            with self.lock:
                if job.stop.is_set():
                    raise VideoError("cancelled")
                job.result = result
                job.calibration = calibration
                job.projection = projection
                job.assessed = assessed
                job.v0 = v0
                update(stage="complete", model=model, count=len(result["candidates"]))
        except VideoError as exc:
            error = str(exc)
        except Exception:
            error = {"load_model": "model_failed", "probe": "invalid_video",
                     "aggregate": "projection_failed"}.get(job.info["stage"], "processing_failed")
        finally:
            if mode == "remote" and detector is not None:
                detector.close()
            if error:
                if mode == "yolo" and self.detector and error in {"inference_failed", "invalid_output"}:
                    self.detector.close()
                    self.detector = None
                shutil.rmtree(job.folder, ignore_errors=True)
                update(stage="cancelled" if job.stop.is_set() else "failed", error=error)

    @staticmethod
    def _reviewed_frame(job, idx, frame):
        frames = job.result["frames"].copy()
        frames[idx] = frame
        result = dict(job.result, frames=frames)
        v0 = geometry_v0(job.info, result, job.assessed, job.manual, job.lane_settings)
        return result, v0

    def action(self, path, data, ctx):
        if path == "list" and not data:
            return self.catalog()
        if path == "example" and not data:
            return self.submit()
        if "id" not in data:
            raise ValueError
        fields = set(data) - {"id"}
        if path == "outline" and fields == {"frame"}:
            index = data["frame"]
            with self.lock:
                job = self.get(data["id"], complete=True)
                if type(index) is not int or not 0 <= index < len(job.result["frames"]):
                    raise VideoError("invalid_outline")
                # Copy preview bytes under the job lock; do not hold that lock for inference.
                preview = BytesIO(self.frame(data["id"], index))
                size = job.info["width"], job.info["height"]
            sha, choices = self.lane_model.propose(preview, size)
            proposal = dict(frame=index, token=secrets.token_hex(12), sha256=sha, candidates=choices)
            with self.lock:
                self.get(data["id"], complete=True).outline_proposal = proposal
            return proposal
        with self.lock:
            job = self.get(data["id"])
            if path == "status" and not fields:
                return job.info.copy()
            if path == "cancel" and not fields and job.info["stage"] not in TERMINAL:
                job.stop.set()
                return dict(stopping=True)
            if path == "delete" and not fields and job.info["stage"] in TERMINAL:
                if job.folder.exists():
                    shutil.rmtree(job.folder)
                del self.jobs[data["id"]]
                return dict(deleted=True)
            if job.info["stage"] != "complete":
                raise VideoError("not_ready")
            if path == "result" and not fields:
                return job.overview(ctx)
            if path == "link" and fields == {"dataset"} and not self.demo:
                if data["dataset"] is not None and data["dataset"] not in ctx.allowed:
                    raise VideoError("unavailable_dataset")
                job.linked = data["dataset"]
                return dict(linked=job.linked)
            try:
                if path == "confirm-outline" and fields == {"frame", "token", "choice", "points"}:
                    prop, idx, choice = job.outline_proposal, data["frame"], data["choice"]
                    if (prop is None or type(idx) is not int or prop["frame"] != idx
                            or prop["token"] != data["token"] or type(choice) is not int
                            or not 0 <= choice < len(prop["candidates"])):
                        raise VideoError("stale_outline")
                    size = job.info["width"], job.info["height"]
                    pts, area = checked_polygon(data["points"], size)
                    src = prop["candidates"][choice]
                    outline = dict(points=pts, area_px2=area, fraction=area/(size[0]*size[1]),
                                   sha256=prop["sha256"], confidence=src["confidence"],
                                   edited=pts != src["points"], source="reviewed_bike_lane")
                    frame = job.result["frames"][idx]
                    result, v0 = self._reviewed_frame(job, idx, dict(frame, reviewed_outline=outline))
                    job.result, job.v0, job.outline_proposal = result, v0, None
                    return dict(frame=idx, reviewed_outline=outline)
                if path == "clear-outline" and fields == {"frame"}:
                    idx = data["frame"]
                    if type(idx) is not int or not 0 <= idx < len(job.result["frames"]):
                        raise VideoError("invalid_outline")
                    frame = job.result["frames"][idx].copy()
                    if frame.pop("reviewed_outline", None) is None:
                        raise VideoError("stale_outline")
                    result, v0 = self._reviewed_frame(job, idx, frame)
                    job.result, job.v0, job.outline_proposal = result, v0, None
                    return dict(frame=idx)
                if path == "calibrate" and fields == {"calibration"}:
                    c = data["calibration"]
                    calibration = Calibration.model_validate(c) if c is not None else None
                    projected = geometry(job.info, job.result, calibration)
                    job.projection, job.calibration = projected, calibration
                    return dict(status=projected["status"])
                if path == "lane" and fields == {"clear"} and data["clear"] is True:
                    # Back to the model result, with the direction settings at their defaults.
                    v0 = geometry_v0(job.info, job.result, job.assessed)
                    job.v0, job.manual, job.lane_settings = v0, None, None
                    return dict(lane=v0["lane"], assumptions=v0["assumptions"])
                # A manual lane replaces any earlier manual lane, whatever its status.
                if path == "lane" and LANE_REQUIRED <= fields <= LANE_FIELDS:
                    manual = _manual(data, job.info, job.result["frames"])
                    settings = _lane_settings(data)
                    v0 = geometry_v0(job.info, job.result, job.assessed, manual, settings)
                    job.v0, job.manual, job.lane_settings = v0, manual, settings
                    return dict(lane=v0["lane"], assumptions=v0["assumptions"])
                if path == "review" and fields == {"candidate", "review"}:
                    review = data["review"]
                    if review not in ("confirmed", "pending", "dismissed"):
                        raise ValueError
                    candidates = job.result["candidates"]
                    if not any(t["id"] == data["candidate"] for t in candidates):
                        raise ValueError
                    updated = [dict(t, review=review) if t["id"] == data["candidate"] else t
                               for t in candidates]
                    result = dict(job.result, candidates=updated)
                    v0 = geometry_v0(job.info, result, job.assessed, job.manual, job.lane_settings)
                    job.projection = geometry(job.info, result, job.calibration)
                    job.v0 = v0
                    job.result = result
                    return dict(review=review)
            except (ValueError, ArithmeticError, GEOSException) as exc:
                raise VideoError("invalid_projection" if path == "calibrate" else "invalid_request") from exc
        raise ValueError
