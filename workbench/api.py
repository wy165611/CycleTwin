"""Small, explicit asset and action allowlists for the system entry point."""
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Lock

from agent.core import DATASET
from sections import unique_keys
from . import reports
from .video import http as video_http
from .video.jobs import Jobs
from .reports import demo_context

WEB = Path(__file__).parent / "web"
ASSETS = {
    "/": (WEB / "index.html", "text/html"),
    "/agent": (WEB.parents[1] / "agent/web/index.html", "text/html"),
    "/workbench/style.css": (WEB / "style.css", "text/css"),
    "/workbench/video.css": (WEB / "video.css", "text/css"),
    "/favicon.ico": (WEB / "mark.svg", "image/svg+xml"),
    **{f"/workbench/{file}.js": (WEB / f"{file}.js", "text/javascript")
       for file in ("app", "ui", "road", "analysis", "inspection", "report", "video", "video-controller")},
}
ACTIONS = ("/api/overview", "/api/priority", "/api/inspection")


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
    try:
        size = int(handler.headers.get("Content-Length", "0"))
        if not 0 < size <= 8192:
            raise ValueError
        body = json.loads(handler.rfile.read(size), object_pairs_hook=unique_keys)
        if not isinstance(body, dict):
            raise ValueError
        with handler.server.analysis_lock:
            status, result = respond(ctx, demo, handler.path, body)
    except (ValueError, TypeError, RecursionError):
        return handler.send_body(400, {"error": "invalid_request"})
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
    if not demo:
        return 403, {"error": "demo_only"}
    if path == "/api/priority" and (not request or
            (set(request) == {"weights"} and isinstance(request["weights"], dict))):
        return 200, reports.priority(request.get("weights"))
    if path == "/api/inspection" and not request:
        return 200, reports.inspection()
    return 400, {"error": "invalid_request"}
