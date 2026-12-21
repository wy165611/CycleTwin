"""Small, explicit asset and action allowlists for the system entry point."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock

from pydantic import ValidationError

from agent.core import DATASET
from sections import unique_keys
from . import reports
from .video import http as video_http
from .video.jobs import Jobs
from .reports import demo_context
from .priority_v0 import PriorityV0Request, evaluate_priority_v0

WEB = Path(__file__).parent / "web"
ASSETS = {
    "/": (WEB / "index.html", "text/html"),
    "/agent": (WEB.parents[1] / "agent/web/index.html", "text/html"),
    "/workbench/style.css": (WEB / "style.css", "text/css"),
    "/workbench/video.css": (WEB / "video.css", "text/css"),
    "/favicon.ico": (WEB / "mark.svg", "image/svg+xml"),
    **{f"/workbench/{file}.js": (WEB / f"{file}.js", "text/javascript")
       for file in ("app", "ui", "road", "analysis", "inspection", "report", "video", "video-controller", "outline")},
}
PRIORITY_V0 = "/api/priority/v0"
ACTIONS = ("/api/overview", "/api/priority", "/api/inspection", PRIORITY_V0)
# Request body limits in bytes. Only the v0 route takes geometry contours, so only it is raised.
BODY_LIMIT = 8192
PRIORITY_V0_BODY_LIMIT = 2 * 1024 * 1024


class Server(ThreadingHTTPServer):
    # A browser may preconnect without sending a request. Handle other sockets
    # immediately, and wait for workers to exit before closing the local library.
    daemon_threads = False

    def __init__(self, *args, demo=False, **kwargs):
        self.analysis_lock = Lock()
        super().__init__(*args, **kwargs)
        self.videos = Jobs(demo)

    def server_close(self):
        super().server_close()
        if hasattr(self, "videos"):
            self.videos.close()


def handle_post(handler, ctx, demo):
    # Every invalid request to the v0 priority route is a 422. The other routes keep 400.
    v0 = handler.path == PRIORITY_V0
    invalid = 422 if v0 else 400
    limit = PRIORITY_V0_BODY_LIMIT if v0 else BODY_LIMIT
    try:
        size = int(handler.headers.get("Content-Length", "0"))
        if not 0 < size <= limit:
            raise ValueError
        body = json.loads(handler.rfile.read(size), object_pairs_hook=unique_keys)
        if not isinstance(body, dict):
            raise ValueError
        with handler.server.analysis_lock:
            status, result = respond(ctx, demo, handler.path, body)
    except (ValueError, TypeError, RecursionError):
        return handler.send_body(invalid, {"error": "invalid_request"})
    except (OSError, ArithmeticError):
        return handler.send_body(500, {"error": "request_failed"})
    return handler.send_body(status, result)


def respond(ctx, demo, path, request):
    """Never accept paths, media, observations, command arguments, or arbitrary URLs."""
    if path == "/api/overview" and set(request) == {"dataset"}:
        dataset = DATASET.validate_python(request["dataset"])
        if dataset not in ctx.allowed:
            return 403, {"error": "unavailable_dataset"}
        return 200, reports.overview(ctx, dataset, demo)
    if path == PRIORITY_V0:
        return _priority_v0(request)
    if not demo:
        return 403, {"error": "demo_only"}
    if path == "/api/priority" and (not request or
            (set(request) == {"weights"} and isinstance(request["weights"], dict))):
        return 200, reports.priority(request.get("weights"))
    if path == "/api/inspection" and not request:
        return 200, reports.inspection()
    return 400, {"error": "invalid_request"}


def _priority_v0(request):
    """Grade posted geometry_v0, lane and exposure. gsd is display only. Reads no files."""
    try:
        body = PriorityV0Request.model_validate(request)
        return 200, evaluate_priority_v0(body.geometry_v0, body.lane, body.exposure,
                                         gsd=body.gsd)
    except (ValueError, TypeError) as exc:  # pydantic's ValidationError is a ValueError
        return 422, {"error": "invalid_request", "detail": _problems(exc)}


def _problems(exc: Exception) -> list[str]:
    if isinstance(exc, ValidationError):
        return [f"{'.'.join(map(str, item['loc'])) or 'body'}: {item['msg']}"
                for item in exc.errors()]
    return [str(exc)]
