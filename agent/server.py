"""Single-user localhost service. Video ingestion is isolated to the optional workspace."""
import argparse
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
from threading import Lock

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen.canvas import Canvas

from . import rag
from .context_budget import measure_context
from .conversation import SessionLimit, SessionStore
from .core import Context, DATASET, Parameters, Turn, ask
from .model import Compatible, MockRouter, Qwen4Router
from .vision import MAX_IMAGE_B64
from sections import unique_keys

WEB = Path(__file__).parent / "web"
ASK_MAX_BYTES = 8192
IMAGE_ASK_MAX_BYTES = MAX_IMAGE_B64 + 16384
ASSETS = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
          "/style.css": ("style.css", "text/css")}


def with_turn_budget(context, turn_count, max_turns):
    """Show the independent fixed turn limit before the next turn is rejected."""
    near = turn_count * 5 >= max_turns * 4
    reached = turn_count >= max_turns
    message = context["message"]
    if near:
        detail = "已达" if reached else "接近"
        notice = (f"本会话已用 {turn_count}/{max_turns} 轮，{detail}轮数上限。"
                  "请点「新会话」继续，旧会话不会被清空。")
        message = " ".join(part for part in (message, notice) if part)
    return dict(context, turn_count=turn_count, max_turns=max_turns,
                near_turn_limit=near, turn_limit_reached=reached, message=message)


def demo(root):
    examples = WEB.parents[1] / "examples"
    shutil.copyfile(examples / "central.json", root / "demo.road.json")
    shutil.copyfile(examples / "pilot-synthetic.jsonl", root / "demo.pilot.jsonl")
    path = root / "合成巡检笔记.pdf"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    pdf = Canvas(str(path), invariant=True)
    for text in ("合成演示资料。此文档只供离线软件测试。",
                 "合成示例：巡检照片不能用于骑行测速，应另用连续视频核对。"):
        pdf.setFont("STSong-Light", 14)
        pdf.drawString(24, 700, text)
        pdf.showPage()
    pdf.save()
    library = rag.Library(root / "index", rag.Lexical())
    library.ingest(path)
    return Context(library, root, ("demo",))


@contextmanager
def session(is_demo, mock_port=None, mock_timeout=2.0, *, allow_empty_index=False):
    with tempfile.TemporaryDirectory() as tmp:
        if is_demo:
            ctx = demo(Path(tmp))
            if mock_port is not None:
                ctx = replace(ctx, router=MockRouter(
                    base_url=f"http://127.0.0.1:{mock_port}/v1", model="ct-mock",
                    api_key="local-mock", timeout=mock_timeout))
        else:
            allowed = tuple(DATASET.validate_python(s) for s in os.getenv("CT_DATASETS", "").split(",") if s)
            params = Parameters.model_validate_json(os.environ["CT_PARAMS"]) if os.getenv("CT_PARAMS") else None
            router = None
            mode = os.getenv("CT_MODEL_MODE", "intent")
            if mode not in ("intent", "qwen4"):
                raise ValueError("invalid model mode")
            if os.getenv("CT_ENABLE_MODEL") == "1":
                base_url = os.environ["CT_BASE_URL"]
                model = os.environ["CT_MODEL"]
                timeout = os.getenv("CT_TIMEOUT", "15")
                api_key = os.environ["CT_API_KEY"]
                if mode == "qwen4":
                    router = Qwen4Router(base_url=base_url, model=model,
                                         api_key=api_key, timeout=timeout,
                                         disable_thinking=True)
                else:
                    router = Compatible(base_url=base_url, model=model,
                                        api_key=api_key, timeout=timeout,
                                        disable_thinking=True)
                if not router.api_key.get_secret_value():
                    raise ValueError("empty key")
            root = Path(os.environ["CT_DATA_ROOT"]) if allowed else Path(tmp)
            if allowed and (not root.is_absolute() or not root.is_dir() or root.is_symlink()):
                raise ValueError("invalid data root")
            if os.getenv("CT_INDEX"):
                library = rag.configured()
            elif allow_empty_index and not os.getenv("CT_BGE_DIR"):
                # The road and cycling workspace can be used before a PDF
                # collection exists. No demo documents enter a local session.
                library = rag.Library(Path(tmp) / "empty-index", rag.Lexical())
            else:
                raise ValueError("configure index")
            ctx = Context(library, root, allowed, params, router)
        try:
            yield ctx
        finally:
            ctx.library.close()


def make_server(ctx, port, is_demo, conversations=None, *, workbench=None):
    if workbench and is_demo:
        ctx = workbench.demo_context(ctx)
    conversations = conversations or SessionStore()
    post_lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        timeout = 8 if workbench else None

        def handle(self):
            try:
                super().handle()
            except (BrokenPipeError, ConnectionResetError):
                pass  # Browser stopped waiting. No retry or server-side cancellation.

        def log_message(self, *args):
            pass  # Never log prompts or request paths.

        def send_body(self, code, data, mime="application/json"):
            body = data if isinstance(data, bytes) else json.dumps(data, allow_nan=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", mime if mime == "image/jpeg" else mime + "; charset=utf-8")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            return self.headers.get("Host") in {f"{name}:{self.server.server_port}"
                                                for name in ("127.0.0.1", "localhost")}

        def do_GET(self):
            if not self.local():
                return self.send_body(403, {"error": "local_only"})
            if workbench and self.path.startswith(workbench.video_http.PREFIX):
                return workbench.video_http.serve_frame(self)
            if workbench and self.path in workbench.ASSETS:
                file, mime = workbench.ASSETS[self.path]
                return self.send_body(200, file.read_bytes(), mime)
            if self.path in ASSETS:
                file, mime = ASSETS[self.path]
                return self.send_body(200, (WEB / file).read_bytes(), mime)
            if self.path.startswith("/session/"):
                sid = self.path[len("/session/"):]
                payload = self.session_payload(sid)
                if payload is None:
                    return self.send_body(404, {"error": "session_expired"})
                return self.send_body(200, payload)
            if self.path == "/status":
                docs = ctx.library.docs.values()
                vision = isinstance(ctx.router, Qwen4Router)
                mode = ("qwen4" if vision else "mock" if isinstance(ctx.router, MockRouter)
                        else "intent" if ctx.router else "offline")
                return self.send_body(200, dict(demo=is_demo, datasets=ctx.allowed,
                    mock=isinstance(ctx.router, MockRouter), model_enabled=bool(ctx.router),
                    model_mode=mode, vision_enabled=vision,
                    documents=sum(d["chunks"] > 0 for d in docs),
                    blank_pages=sum(len(d["no_text_pages"]) for d in docs),
                    encoder="BGE-M3" if isinstance(ctx.library.encoder, rag.BGE) else "离线词项"))
            self.send_body(404, {"error": "not_found"})

        def session_payload(self, sid):
            snapshot = conversations.snapshot(sid)
            if snapshot is None:
                return None
            history = conversations.history(sid)
            snapshot["context"] = with_turn_budget(
                measure_context(ctx.router, history, "", False),
                snapshot["turn_count"], snapshot["max_turns"])
            return snapshot

        def do_POST(self):
            if not self.local() or self.headers.get("Origin") != "http://" + self.headers["Host"]:
                return self.send_body(403, {"error": "origin_or_type"})
            if workbench and self.path.startswith(workbench.video_http.PREFIX):
                return workbench.video_http.handle(self, ctx)
            if self.headers.get_content_type() != "application/json":
                return self.send_body(403, {"error": "origin_or_type"})
            if workbench and self.path in workbench.ACTIONS:
                return workbench.handle_post(self, ctx, is_demo)
            if self.path not in ("/ask", "/session", "/session/clear"):
                return self.send_body(404, {"error": "not_found"})
            # Keep the complete Agent turn (including budget checks and append)
            # serialized even when the workspace serves other connections.
            with post_lock:
                return self.agent_post()

        def agent_post(self):
            vision = isinstance(ctx.router, Qwen4Router)
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= (IMAGE_ASK_MAX_BYTES if vision else ASK_MAX_BYTES):
                    raise ValueError
                request = json.loads(self.rfile.read(size), object_pairs_hook=unique_keys)
                if not isinstance(request, dict):
                    raise ValueError
                if self.path == "/session":
                    if request:
                        raise ValueError
                    try:
                        sid = conversations.create()
                    except SessionLimit:
                        return self.send_body(409, {"error": "session_limit"})
                    return self.send_body(200, self.session_payload(sid))
                if self.path == "/session/clear":
                    if set(request) != {"session_id"} or not isinstance(request["session_id"], str):
                        raise ValueError
                    conversations.clear(request["session_id"])
                    try:
                        sid = conversations.create()
                    except SessionLimit:
                        return self.send_body(409, {"error": "session_limit"})
                    return self.send_body(200, self.session_payload(sid))
                if "previous" in request or "general_context" in request:
                    raise ValueError
                sid = request.pop("session_id", None)
                if sid is not None and not isinstance(sid, str):
                    raise ValueError
                turn = Turn.model_validate(request)
                if turn.image is not None:
                    if not vision:
                        return self.send_body(400, {"error": "image_unavailable"})
                    if turn.intent not in ("auto", "image_observation"):
                        return self.send_body(400, {"error": "image_requires_auto"})
            except (ValueError, TypeError, RecursionError):
                return self.send_body(400, {"error": "invalid_turn"})
            if sid is None:
                try:
                    sid = conversations.create()
                except SessionLimit:
                    return self.send_body(409, {"error": "session_limit"})
            history = conversations.history(sid)
            if history is None:
                return self.send_body(404, {"error": "session_expired"})
            last_tool = conversations.last_tool(sid)
            budget = measure_context(ctx.router, history, turn.question, turn.image is not None)
            context = with_turn_budget(budget, len(history), conversations.max_turns)
            if not budget["allowed"]:
                return self.send_body(409, dict(error="context_limit", context=context))
            if not conversations.can_accept_turn(sid):
                return self.send_body(409, {"error": "session_limit", "context": context,
                                            "message": "会话轮数或内存已达上限，请点「新会话」开始新对话。"})
            try:
                current = replace(ctx, video_lookup=self.server.videos.agent) if workbench else ctx
                result = ask(current, turn, history=history, last_tool=last_tool)
                conversations.append(sid, turn.question, result, turn.dataset)
            except Exception:
                return self.send_body(500, {"error": "request_failed"})
            result = dict(result, session_id=sid, context=with_turn_budget(
                budget, len(history) + 1, conversations.max_turns))
            self.send_body(200, result)

    if workbench:
        return workbench.Server(("127.0.0.1", port), Handler, demo=is_demo)
    return HTTPServer(("127.0.0.1", port), Handler)


def main(*, workbench=None):
    parser = argparse.ArgumentParser(description="CycleTwin system workspace" if workbench else __doc__)
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mock-port", type=int)
    parser.add_argument("--mock-timeout", type=float, default=2.0)
    args = parser.parse_args()
    if args.mock_port is not None and (not args.demo or not 1024 <= args.mock_port <= 65535
                                      or args.mock_port == args.port or not 0 < args.mock_timeout <= 120):
        parser.error("use --demo with a distinct mock port and timeout in (0,120] seconds")
    if not 1024 <= args.port <= 65535:
        parser.error("use port 1024..65535")
    try:
        with session(args.demo, args.mock_port, args.mock_timeout,
                     allow_empty_index=workbench is not None) as ctx, make_server(
                ctx, args.port, args.demo, workbench=workbench) as server:
            print(f"http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except Exception:
        parser.error("startup failed: check local settings, model files, index lock and port")


if __name__ == "__main__":
    main()
