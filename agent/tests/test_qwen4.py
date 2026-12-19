"""Qwen4 loopback tool-calling route and bounded image upload regression.

Uses only local stub servers and synthetic fixtures. No real model or data.
"""
import base64
from contextlib import contextmanager
from dataclasses import replace
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from pydantic import ValidationError

from agent.core import Context, Turn, ask
from agent.model import (INTENTS, Qwen4Router, RejectedCall, qwen4_tools)
from agent.server import IMAGE_ASK_MAX_BYTES, make_server, session
from agent.vision import (MAX_IMAGE_BYTES, MAX_IMAGE_DIMENSION, ImageInput, inspect)


def png_header(width, height, extra=b""):
    return (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" +
            width.to_bytes(4, "big") + height.to_bytes(4, "big") +
            b"\x08\x06\x00\x00\x00" + b"\x00" * 4 + extra)


def jpeg_header(width, height, extra=b""):
    payload = b"\x00" * 13
    return (b"\xff\xd8\xff\xc0\x00\x11\x08" + height.to_bytes(2, "big") +
            width.to_bytes(2, "big") + payload + extra)


def webp_header(width, height, extra=b""):
    payload = b"\x00\x00\x00\x00" + (width - 1).to_bytes(3, "little") + (height - 1).to_bytes(3, "little")
    return b"RIFF" + (14 + len(payload) + len(extra)).to_bytes(4, "little") + b"WEBP" + \
        b"VP8X" + len(payload).to_bytes(4, "little") + payload + extra


PNG_B64 = base64.b64encode(png_header(1, 1)).decode("ascii")


@contextmanager
def stub(state):
    state.setdefault("requests", [])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            if state.get("delay"):
                import time
                time.sleep(state["delay"])
            if state.get("status", 200) != 200:
                return self.send(state["status"], {"error": {"message": "down"}})
            if "raw" in state:
                return self.send(200, state["raw"])
            calls = state.get("calls", 1)
            message = {"role": "assistant", "content": None}
            if state.get("finish", "tool_calls") == "tool_calls":
                message["tool_calls"] = [
                    {"id": f"call_{i}", "type": "function",
                     "function": {"name": state.get("tool", "cycling"),
                                  "arguments": state.get("arguments", "{}")}}
                    for i in range(calls)]
            else:
                message["content"] = state.get("content", "cycling")
            self.send(200, {"choices": [{"index": 0, "message": message,
                                         "finish_reason": state.get("finish", "tool_calls")}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def router_for(state, timeout=2.0):
    return Qwen4Router(base_url=state.get("base", ""), model="ct-qwen4-candidate",
                       api_key="fixture-secret", timeout=timeout, disable_thinking=True)


@contextmanager
def server_client(ctx):
    with make_server(ctx, 0, True) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        host, port = server.server_address

        def request(path, body=None, **headers):
            conn = HTTPConnection(host, port, timeout=10)
            try:
                default = {"Origin": f"http://{host}:{port}", "Content-Type": "application/json"}
                conn.request("POST" if body else "GET", path, body, default | headers)
                response = conn.getresponse()
                return response.status, response.read()
            finally:
                conn.close()

        try:
            yield request
        finally:
            server.shutdown()
            thread.join()


def test_qwen4_requires_loopback_v1_url():
    for url in ("https://127.0.0.1:8770/v1", "http://localhost:8770/v1",
                "http://127.0.0.1:8770/", "http://127.0.0.1:8770/v1?x=1",
                "http://user:pass@127.0.0.1:8770/v1", "http://example.invalid:8770/v1"):
        with pytest.raises(ValidationError):
            Qwen4Router(base_url=url, model="m", api_key="k", timeout=5)
    ok = Qwen4Router(base_url="http://127.0.0.1:8770/v1", model="ct-qwen4-candidate",
                     api_key="fixture-secret", timeout=5)
    assert ok.disable_thinking is True
    assert ok.classify_thinking is True
    assert "fixture-secret" not in repr(ok) and "fixture-secret" not in str(ok.model_dump())
    assert [tool["function"]["name"] for tool in qwen4_tools()] == [
        *INTENTS.json_schema()["enum"], "chat"]


def test_qwen4_text_tool_call_uses_local_tools_only():
    state = {"tool": "cycling"}
    with stub(state) as (_, base):
        state["base"] = base
        router = router_for(state)
        assert router.classify("骑行统计") == "cycling"
        capture = state["requests"][-1]
        body = capture["body"]
        assert capture["path"] == "/v1/chat/completions"
        assert capture["headers"]["Authorization"] == "Bearer fixture-secret"
        assert body["model"] == "ct-qwen4-candidate" and body["temperature"] == 0
        assert body["max_tokens"] == 256
        assert body["tool_choice"] == "required" and body["parallel_tool_calls"] is False
        # Classification may use a short thinking trace; other Qwen4 calls
        # still keep thinking disabled by default.
        assert "chat_template_kwargs" not in body
        assert {tool["function"]["name"] for tool in body["tools"]} == {
            *INTENTS.json_schema()["enum"], "chat"}
        assert [m["role"] for m in body["messages"]] == ["system", "user"]
        assert isinstance(body["messages"][1]["content"], str)
        assert "synthetic-central" not in json.dumps(body) and "citations" not in json.dumps(body)

        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            result = ask(ctx, Turn(question="骑行统计", dataset="demo"))
        assert result["routing"] == "model" and result["intent"] == "cycling"
        assert result["events"][0]["data"]["cohort"]["included"] == 4
        assert result["events"][0]["data"]["sha256"]
        assert "synthetic-central" not in json.dumps(state["requests"][-1]["body"])


def test_qwen4_image_tool_call_and_server_bounds():
    state = {"tool": "knowledge"}
    with stub(state) as (_, base):
        state["base"] = base
        router = router_for(state)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            with server_client(ctx) as local:
                status, raw = local("/status")
                info = json.loads(raw)
                assert status == 200 and info["model_mode"] == "qwen4" and info["vision_enabled"] is True
                assert "fixture-secret" not in raw.decode()

                payload = {"question": "请结合这张巡检照片说明可用的核对路径。", "dataset": "demo",
                           "image": {"media_type": "image/png", "data": PNG_B64}}
                status, raw = local("/ask", json.dumps(payload))
                result = json.loads(raw)
                assert status == 200 and result["routing"] == "model" and result["intent"] == "knowledge"
                assert result["events"][0]["tool"] == "knowledge"
                assert result["events"][0]["data"]["citations"] == []
                request = state["requests"][-1]["body"]
                content = request["messages"][-1]["content"]
                assert isinstance(content, list) and len(content) == 2
                assert content[0]["type"] == "text" and content[1]["type"] == "image_url"
                uri = content[1]["image_url"]["url"]
                assert uri == "data:image/png;base64," + PNG_B64
                assert "http" not in uri and "dataset" not in json.dumps(request)
                assert "连续视频" not in json.dumps(request)

                status, raw = local("/ask", json.dumps(dict(payload, intent="knowledge")))
                assert status == 400 and json.loads(raw)["error"] == "image_requires_auto"
                for bad in (
                    {"question": "q", "image": {"media_type": "image/gif", "data": PNG_B64}},
                    {"question": "q", "image": {"media_type": "image/png", "data": "AAAA"}},
                    {"question": "q", "image": {"media_type": "image/png", "data": PNG_B64,
                                                "url": "https://example.invalid/x.png"}},
                    {"question": "q", "image": [{"media_type": "image/png", "data": PNG_B64}]},
                    {"question": "q", "image": {"media_type": "image/png", "data": base64.b64encode(
                        png_header(MAX_IMAGE_DIMENSION + 1, 1)).decode()}},
                ):
                    assert local("/ask", json.dumps(bad))[0] == 400
                status, _ = local("/ask", "x", **{"Content-Length": str(IMAGE_ASK_MAX_BYTES + 1)})
                assert status == 400


def test_image_input_formats_and_dimensions():
    for media_type, raw in (("image/png", png_header(2048, 2048)),
                            ("image/jpeg", jpeg_header(640, 480)),
                            ("image/webp", webp_header(2048, 1024))):
        image = ImageInput(media_type=media_type, data=base64.b64encode(raw).decode())
        assert image.uri().startswith("data:" + media_type + ";base64,")
    for media_type, raw in (("image/png", png_header(MAX_IMAGE_DIMENSION + 1, 1)),
                            ("image/png", png_header(1, 0)),
                            ("image/png", jpeg_header(10, 10)),
                            ("image/jpeg", png_header(10, 10)),
                            ("image/webp", b"RIFF" + b"\x00" * 40)):
        with pytest.raises(ValidationError):
            ImageInput(media_type=media_type, data=base64.b64encode(raw).decode())
    oversized = png_header(1, 1) + b"\x00" * (MAX_IMAGE_BYTES - 28)
    with pytest.raises(ValueError):
        inspect("image/png", base64.b64encode(oversized).decode())
    with pytest.raises(ValidationError):
        ImageInput(media_type="image/png", data="A" * (MAX_IMAGE_BYTES * 2))


def test_qwen4_invalid_proposals_are_rejected():
    variants = [
        {"finish": "stop", "content": "cycling"},
        {"tool": "shell"},
        {"arguments": '{"path":"../x"}'},
        {"calls": 2},
        {"raw": b"not json"},
        {"raw": json.dumps({"unexpected": True}).encode()},
    ]
    for variant in variants:
        state = {"tool": "cycling"} | variant
        if variant.get("raw") == b"not json":
            pass
        with stub(state) as (_, base):
            state["base"] = base
            router = router_for(state)
            with pytest.raises(RejectedCall):
                router.classify("骑行统计")
            with session(True) as ctx:
                result = ask(replace(ctx, router=router), Turn(question="骑行统计", dataset="demo"))
            assert result["routing"] == "rejected" and result["status"] == "error"
            assert result["events"] == [] and result["plan"] == []


def test_qwen4_speed_method_guard_keeps_local_evidence_and_stats_route_model():
    state = {"tool": "cycling"}
    with stub(state) as (_, base):
        state["base"] = base
        router = router_for(state)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            for question in ("巡检照片能用于骑行测速吗？", "巡检抽帧能用来测骑行速度吗？",
                             "测速需要什么视频或证据？", "骑行轨迹能用来测速吗",
                             "可以用无人机视频测速度吗"):
                result = ask(ctx, Turn(question=question, dataset="demo"))
                assert result["intent"] == "knowledge" and result["routing"] == "rules"
                assert result["plan"] == ["knowledge"]
                assert result["events"][0]["tool"] == "knowledge"
                assert state["requests"] == []
            image = ImageInput.model_validate({"media_type": "image/png", "data": PNG_B64})
            result = ask(ctx, Turn(question="巡检照片能用于骑行测速吗？", dataset="demo", image=image))
            assert result["intent"] == "knowledge" and result["routing"] == "rules"
            ref = result["events"][0]["data"]["citations"][0]
            assert result["status"] == "ok" and ref["page"] == 2 and "连续视频" in ref["quote"]
            assert state["requests"] == []
            stats = ask(ctx, Turn(question="请统计这段骑行轨迹的速度", dataset="demo"))
            assert stats["intent"] == "cycling" and stats["routing"] == "model"
            assert stats["plan"] == ["cycling"] and stats["status"] == "ok"
            assert stats["events"][0]["tool"] == "cycling" and "纳入 4 人" in stats["answer"]
            assert len(state["requests"]) == 1
            denied = ask(ctx, Turn(question="请统计这段骑行轨迹的速度", dataset="not-authorized"))
            assert denied["intent"] == "cycling" and denied["routing"] == "model"
            assert denied["status"] == "unavailable"
            assert denied["events"][0]["data"] == {"reason": "select_authorized_dataset"}
            assert "纳入" not in denied["answer"] and "越线率" not in denied["answer"]
            assert len(state["requests"]) == 2


def test_qwen4_polite_speed_stats_request_reaches_data_guard():
    state = {"tool": "cycling"}
    with stub(state) as (_, base):
        state["base"] = base
        router = router_for(state)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            polite = "请根据已授权的骑行视频轨迹统计骑行速度，可以吗？"
            allowed = ask(ctx, Turn(question=polite, dataset="demo"))
            assert allowed["intent"] == "cycling" and allowed["routing"] == "model"
            assert allowed["plan"] == ["cycling"] and allowed["status"] == "ok"
            assert allowed["events"][0]["tool"] == "cycling"
            assert "纳入 4 人" in allowed["answer"]
            denied = ask(ctx, Turn(question=polite, dataset="not-authorized"))
            assert denied["intent"] == "cycling" and denied["routing"] == "model"
            assert denied["status"] == "unavailable"
            assert denied["events"][0]["data"] == {"reason": "select_authorized_dataset"}
            assert "纳入" not in denied["answer"] and "越线率" not in denied["answer"]
            assert len(state["requests"]) == 2


def test_qwen4_service_failures_fall_back_to_local_rules():
    for variant in ({"status": 503}, {"delay": 0.4}):
        state = {"tool": "cycling"} | variant
        with stub(state) as (_, base):
            state["base"] = base
            router = router_for(state, timeout=0.1)
            with session(True) as ctx:
                ctx = replace(ctx, router=router)
                question = "请结合这张巡检照片说明可用的核对路径。"
                result = ask(ctx, Turn(question=question, dataset="demo"))
                assert result["routing"] == "model_unavailable" and result["plan"] == ["knowledge"]
                assert result["events"][0]["data"]["citations"] == []
                assert "没有足够依据" in result["answer"]
                image = {"media_type": "image/png", "data": PNG_B64}
                result = ask(ctx, Turn(question=question, dataset="demo",
                                       image=ImageInput.model_validate(image)))
                assert result["routing"] == "model_unavailable"
                assert result["events"][0]["data"]["citations"] == []
                assert PNG_B64 not in json.dumps(result)


def test_offline_and_mock_reject_images_without_contacting_model(monkeypatch, tmp_path):
    monkeypatch.setenv("CT_INDEX", str(tmp_path / "idx"))
    monkeypatch.setenv("CT_DATASETS", "")
    monkeypatch.setenv("CT_PARAMS", "")
    monkeypatch.setenv("CT_BGE_DIR", "")
    monkeypatch.delenv("CT_ENABLE_MODEL", raising=False)
    with session(False) as ctx:
        with server_client(ctx) as local:
            info = json.loads(local("/status")[1])
            assert info["model_enabled"] is False and info["model_mode"] == "offline"
            assert info["vision_enabled"] is False
            payload = {"question": "巡检照片", "image": {"media_type": "image/png", "data": PNG_B64}}
            status, raw = local("/ask", json.dumps(payload))
            assert status == 400 and json.loads(raw)["error"] == "image_unavailable"


def test_session_explicit_qwen4_configuration(monkeypatch, tmp_path):
    monkeypatch.setenv("CT_INDEX", str(tmp_path / "idx"))
    monkeypatch.setenv("CT_DATASETS", "")
    monkeypatch.setenv("CT_PARAMS", "")
    monkeypatch.setenv("CT_BGE_DIR", "")
    monkeypatch.setenv("CT_ENABLE_MODEL", "1")
    monkeypatch.setenv("CT_MODEL_MODE", "qwen4")
    monkeypatch.setenv("CT_BASE_URL", "http://127.0.0.1:8770/v1")
    monkeypatch.setenv("CT_MODEL", "ct-qwen4-candidate")
    monkeypatch.setenv("CT_API_KEY", "fixture-only")
    monkeypatch.setenv("CT_TIMEOUT", "15")
    with session(False) as ctx:
        assert isinstance(ctx.router, Qwen4Router)
    monkeypatch.setenv("CT_BASE_URL", "https://example.invalid/v1")
    with pytest.raises(ValidationError):
        with session(False):
            pass
    monkeypatch.setenv("CT_BASE_URL", "http://127.0.0.1:8770/v1")
    monkeypatch.setenv("CT_MODEL_MODE", "unsafe")
    with pytest.raises(ValueError):
        with session(False):
            pass
