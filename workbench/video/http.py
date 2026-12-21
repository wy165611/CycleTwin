"""Video endpoints are mounted only by the workspace, after the host check."""
import json
import re

from sections import unique_keys
from .detectors import VideoError
from .jobs import MAX_UPLOAD, SRT_LIMIT

PREFIX = "/api/video/"
FRAME = re.compile(r"/api/video/frame/(video-[a-f0-9]{24})/([0-9]{1,4})\.jpg")
ACTIONS = {"list", "example", "upload", "status", "result", "cancel", "delete",
           "review", "calibrate", "link", "lane", "outline", "confirm-outline", "clear-outline"}


def serve_frame(handler):
    match = FRAME.fullmatch(handler.path)
    if not match or handler.headers.get("Sec-Fetch-Site") not in (None, "same-origin"):
        return handler.send_body(404, {"error": "not_found"})
    try:
        data = handler.server.videos.frame(match[1], int(match[2]))
    except (VideoError, OSError):
        return handler.send_body(404, {"error": "not_found"})
    return handler.send_body(200, data, "image/jpeg")


MULTIPART = "multipart/form-data"
HEAD_LIMIT = SRT_LIMIT + 16 * 1024
BOUNDARY = re.compile(r"[0-9A-Za-z'()+_,./:=?-]{1,70}")
DISPOSITION = re.compile(rb'form-data; name="(srt|video)"(?:; filename="[^"\r\n]*")?')


class _Body:
    """Bytes already read from the request, then the rest of the socket."""

    def __init__(self, head, rfile):
        self.head, self.rfile = head, rfile

    def read(self, n):
        if self.head:
            chunk, self.head = self.head[:n], self.head[n:]
            return chunk
        return self.rfile.read(n)


def _part(head, position):
    """Return (body offset, field name) for the part whose headers start at position."""
    end = head.find(b"\r\n\r\n", position - 2)
    if end < 0:
        raise ValueError
    lines = head[position:end].split(b"\r\n") if end > position else []
    disposition = [line for line in lines if line.lower().startswith(b"content-disposition:")]
    if len(disposition) != 1:
        raise ValueError
    match = DISPOSITION.fullmatch(disposition[0].split(b":", 1)[1].strip())
    if match is None:
        raise ValueError
    return end + 4, match[1]


def _multipart(rfile, headers, size):
    """Split a multipart/form-data upload into (srt, video_reader, video_size, tail).
    The body is an srt part followed by a video part. The video runs up to Content-Length
    minus the closing delimiter, which the caller checks after reading. Bytes after the
    video are not parsed."""
    boundary = headers.get_param("boundary")
    if not isinstance(boundary, str) or not BOUNDARY.fullmatch(boundary):
        raise ValueError
    delimiter = b"--" + boundary.encode("ascii")
    head = rfile.read(min(size, HEAD_LIMIT))
    if not head.startswith(delimiter + b"\r\n"):
        raise ValueError
    body, name = _part(head, len(delimiter) + 2)
    if name != b"srt":
        raise ValueError
    stop = head.find(b"\r\n" + delimiter, body)
    if stop < 0 or stop - body > SRT_LIMIT:
        raise ValueError
    after = stop + 2 + len(delimiter)
    if head[after:after + 2] != b"\r\n":
        raise ValueError
    srt = head[body:stop]
    body, name = _part(head, after + 2)
    if name != b"video":
        raise ValueError
    tail = b"\r\n" + delimiter + b"--\r\n"
    return srt, _Body(head[body:], rfile), size - body - len(tail), tail


def handle(handler, ctx):
    action = handler.path[len(PREFIX):]
    if action not in ACTIONS:
        return handler.send_body(404, {"error": "not_found"})
    headers = handler.headers
    kinds = ("video/mp4", MULTIPART) if action == "upload" else ("application/json",)
    if (headers.get_content_type() not in kinds or "Transfer-Encoding" in headers
            or "Content-Encoding" in headers or len(headers.get_all("Content-Length", [])) != 1):
        return handler.send_body(403, {"error": "origin_or_type"})
    jobs = handler.server.videos
    try:
        size = int(headers["Content-Length"])
        if action == "upload":
            if not 0 < size <= MAX_UPLOAD:
                raise VideoError("file_size")
            handler.connection.settimeout(60)
            srt, source, length, tail = None, handler.rfile, size, b""
            if headers.get_content_type() == MULTIPART:
                srt, source, length, tail = _multipart(handler.rfile, headers, size)
            result = jobs.submit(source, length, rate=int(headers.get("X-Sample-Rate", "2")),
                                 mode=headers.get("X-Video-Mode"), target=headers.get("X-Frame-Target"),
                                 srt=srt, tail=tail)
        else:
            if not 0 < size <= (16384 if action == "confirm-outline" else 8192):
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
