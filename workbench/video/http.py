"""Video endpoints are mounted only by the workspace, after the host check."""
import json
import re

from sections import unique_keys
from .detectors import VideoError
from .jobs import MAX_UPLOAD

PREFIX = "/api/video/"
FRAME = re.compile(r"/api/video/frame/(video-[a-f0-9]{24})/([0-9]{1,4})\.jpg")
ACTIONS = {"list", "example", "upload", "status", "result", "cancel", "delete",
           "review", "calibrate", "link"}


def serve_frame(handler):
    match = FRAME.fullmatch(handler.path)
    if not match or handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        return handler.send_body(404, {"error": "not_found"})
    try:
        data = handler.server.videos.frame(match[1], int(match[2]))
    except (VideoError, OSError):
        return handler.send_body(404, {"error": "not_found"})
    return handler.send_body(200, data, "image/jpeg")


def handle(handler, ctx):
    action = handler.path[len(PREFIX):]
    if action not in ACTIONS:
        return handler.send_body(404, {"error": "not_found"})
    headers = handler.headers
    expected = "video/mp4" if action == "upload" else "application/json"
    if (headers.get_content_type() != expected or "Transfer-Encoding" in headers
            or "Content-Encoding" in headers or len(headers.get_all("Content-Length", [])) != 1):
        return handler.send_body(403, {"error": "origin_or_type"})
    jobs = handler.server.videos
    try:
        size = int(headers["Content-Length"])
        if action == "upload":
            if not 0 < size <= MAX_UPLOAD:
                raise VideoError("file_size")
            handler.connection.settimeout(60)
            result = jobs.submit(handler.rfile, size, rate=int(headers.get("X-Sample-Rate", "2")),
                                 mode=headers.get("X-Video-Mode"), target=headers.get("X-Frame-Target"))
        else:
            if not 0 < size <= 8192:
                raise ValueError
            data = json.loads(handler.rfile.read(size), object_pairs_hook=unique_keys)
            if not isinstance(data, dict):
                raise ValueError
            result = jobs.action(action, data, ctx)
    except VideoError as exc:
        error = str(exc)
        code = {"file_size": 413, "demo_only": 403, "unknown_job": 404, "not_ready": 409,
                "model_mismatch": 409, "busy": 409, "job_limit": 409, "missing_decoder": 503,
                "unavailable_dataset": 403}.get(error, 400)
        return handler.send_body(code, {"error": error})
    except (ValueError, TypeError, ArithmeticError, RecursionError):
        return handler.send_body(400, {"error": "invalid_request"})
    except (OSError, ImportError, RuntimeError):
        return handler.send_body(500, {"error": "request_failed"})
    return handler.send_body(202 if action in ("upload", "example") else 200, result)
