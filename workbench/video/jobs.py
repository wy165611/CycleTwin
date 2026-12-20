"""Bounded single-user jobs. Never persist original footage or accept a path."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
from importlib.util import find_spec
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
from .media import example, inspect
from .projection import Calibration, EXAMPLE_CALIBRATION, geometry

MAX_UPLOAD = 4 * 1024**3
MAX_JOBS = 8
TERMINAL = {"complete", "cancelled", "failed"}


@dataclass
class Job:
    info: dict
    folder: Path
    stop: Event = field(default_factory=Event)
    result: dict | None = None
    calibration: Calibration | None = None
    projection: dict | None = None
    linked: str | None = None

    def overview(self, ctx):
        stats = reports._read_part(reports._cycling, ctx, self.linked) if self.linked else dict(status="unlinked")
        return dict(dataset=self.info["id"], demo=self.info["mode"] == "example",
                    video={**self.info, **self.result, "linked": self.linked,
                           "calibration": self.calibration.model_dump() if self.calibration else None},
                    geometry=self.projection, cycling=stats)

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
        self.storage.cleanup()

    def catalog(self):
        with self.lock:
            cfg = self.settings
            return dict(mode=cfg.mode if self.available else "missing_decoder",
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

    def submit(self, source=None, size=0, *, rate=2, mode="example", target=None):
        if not self.available:
            raise VideoError("missing_decoder")
        if source is None:
            if not self.demo or mode != "example":
                raise VideoError("demo_only")
        else:
            if (mode != self.settings.mode or mode not in ("preview", "remote", "yolo")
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
            return self._receive(source, size, rate, mode)
        finally:
            with self.lock:
                self.uploading = False

    def _receive(self, source, size, rate, mode):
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
                clip.seek(0)
                info = dict(id=key, mode=mode, sample_rate=rate, stage="queued",
                            sha256=digest.hexdigest(), sampled=0, detections=0)
                job = Job(info, folder)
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
            update(stage="aggregate")
            calibration = EXAMPLE_CALIBRATION if mode == "example" else None
            projection = geometry(job.info, result, calibration)
            cfg = detector if mode == "remote" else self.settings
            model = (dict(task=detector.task, sha256=detector.sha256, confidence=cfg.confidence,
                          image_size=cfg.image_size) if mode in ("remote", "yolo") else None)
            with self.lock:
                if job.stop.is_set():
                    raise VideoError("cancelled")
                job.result = result
                job.calibration = calibration
                job.projection = projection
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

    def action(self, path, data, ctx):
        if path == "list" and not data:
            return self.catalog()
        if path == "example" and not data:
            return self.submit()
        if "id" not in data:
            raise ValueError
        fields = set(data) - {"id"}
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
                if path == "calibrate" and fields == {"calibration"}:
                    c = data["calibration"]
                    calibration = Calibration.model_validate(c) if c is not None else None
                    projected = geometry(job.info, job.result, calibration)
                    job.projection, job.calibration = projected, calibration
                    return dict(status=projected["status"])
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
                    job.projection = geometry(job.info, result, job.calibration)
                    job.result = result
                    return dict(review=review)
            except (ValueError, ArithmeticError, GEOSException) as exc:
                raise VideoError("invalid_projection" if path == "calibrate" else "invalid_request") from exc
        raise ValueError
