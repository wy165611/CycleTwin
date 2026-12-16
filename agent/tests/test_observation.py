"""Bounded image observation regression (structured JSON, no old road tool proposal)."""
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

from agent.core import Turn, ask, observation_requested
from agent.model import OBSERVATION_LABELS, Qwen4Router
from agent.server import IMAGE_ASK_MAX_BYTES, make_server, session
from agent.vision import MAX_IMAGE_DIMENSION, ImageInput

OBS_Q = ("只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，"
         "不查询以前的道路记录，不估算宽度深度")


def png_header(width, height, extra=b""):
    return (b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" +
            width.to_bytes(4, "big") + height.to_bytes(4, "big") +
            b"\x08\x06\x00\x00\x00" + b"\x00" * 4 + extra)


IMG1 = base64.b64encode(png_header(1, 1)).decode("ascii")
IMG2 = base64.b64encode(png_header(2, 2, b"\x00\x00")).decode("ascii")


class BombLibrary:
    def search(self, question):
        raise AssertionError("image observation must not query local RAG")

    def close(self):
        pass


@contextmanager
def stub(state):
    state.setdefault("requests", [])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data):
            raw = data if isinstance(data, bytes) else json.dumps(data).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            if state.get("delay"):
                import time
                time.sleep(state["delay"])
            if state.get("status", 200) != 200:
                return self.send(state["status"], {"error": {"message": "down"}})
            content = state.get("content", "{}")
            if not isinstance(content, str):
                content = json.dumps(content, ensure_ascii=False)
            self.send(200, {"choices": [{"index": 0, "message": {
                "role": "assistant", "content": content}, "finish_reason": "stop"}]})

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        yield server, f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@contextmanager
def serving(ctx):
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
            server.server_close()
            thread.join()


def router(base, timeout=2.0, key="fixture-secret"):
    return Qwen4Router(base_url=base, model="ct-qwen4-candidate", api_key=key,
                       timeout=timeout, disable_thinking=True)


def observation_result(status, texture="灰色颗粒状路表纹理，看不清细节"):
    return json.dumps({"visible_texture": texture, "crack_status": status}, ensure_ascii=False)


def test_natural_observation_same_question_only_image_differs():
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        image1 = ImageInput(media_type="image/png", data=IMG1)
        result = ask(ctx, Turn(question=OBS_Q, dataset="demo", image=image1))
        body1 = state["requests"][-1]["body"]
        assert result["intent"] == "image_observation"
        assert result["routing"] == "model" and result["plan"] == ["image_observation"]
        assert result["status"] == "ok"
        assert "图片观察" in result["answer"] and "不是检测或量测" in result["answer"]
        assert "疑似可见裂纹" in result["answer"] and "灰色颗粒" in result["answer"]
        assert "未查询道路记录" not in result["answer"]
        event = result["events"][0]
        assert event["tool"] == "image_observation" and event["status"] == "ok"
        assert event["data"]["crack_status"] == "疑似可见裂纹"
        assert "citations" not in event["data"] and "records" not in event["data"]
        assert "tools" not in body1 and "tool_choice" not in body1
        assert body1["response_format"]["type"] == "json_schema"
        schema = body1["response_format"]["json_schema"]
        assert schema["name"] == "image_observation" and schema["strict"] is True
        assert schema["schema"]["properties"]["crack_status"]["enum"] == list(OBSERVATION_LABELS)
        assert [m["role"] for m in body1["messages"]] == ["system", "user"]
        content = body1["messages"][1]["content"]
        assert content[0] == {"type": "text", "text": OBS_Q}
        assert content[1]["image_url"]["url"] == "data:image/png;base64," + IMG1
        assert "synthetic" not in json.dumps(body1) and "citations" not in json.dumps(body1)
        assert state["requests"][-1]["headers"]["Authorization"] == "Bearer fixture-secret"

        state["content"] = observation_result("未见明显裂纹", "均匀灰色颗粒纹理，未见连续深色线条")
        image2 = ImageInput(media_type="image/png", data=IMG2)
        result2 = ask(ctx, Turn(question=OBS_Q, dataset="demo", image=image2))
        body2 = state["requests"][-1]["body"]
        first = json.loads(json.dumps(body1))
        second = json.loads(json.dumps(body2))
        del first["messages"][1]["content"][1]["image_url"]
        del second["messages"][1]["content"][1]["image_url"]
        assert first == second
        assert result2["events"][0]["data"]["crack_status"] == "未见明显裂纹"
        assert "未见明显裂纹" in result2["answer"]
        assert result["events"][0]["data"]["crack_status"] != result2["events"][0]["data"]["crack_status"]


def test_explicit_observation_requires_image_and_offline_is_honest():
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        missing = ask(ctx, Turn(question="只看当前上传照片", intent="image_observation"))
        assert missing["intent"] == "image_observation" and missing["status"] == "unavailable"
        assert missing["routing"] == "explicit" and state["requests"] == []
        assert "未生成观察结果" in missing["answer"] and "模型未收到图片" in missing["answer"]
        assert missing["events"][0]["data"]["reason"] == "image_missing"
        assert "工具请求无效" not in missing["answer"]

        explicit = ask(ctx, Turn(question="描述可见内容", intent="image_observation",
                                 image=ImageInput(media_type="image/png", data=IMG1)))
        assert explicit["status"] == "ok" and explicit["routing"] == "model"
        assert explicit["events"][0]["data"]["crack_status"] == "疑似可见裂纹"

    with session(True) as offline:
        result = ask(replace(offline, library=BombLibrary()), Turn(question=OBS_Q))
        assert result["intent"] == "image_observation" and result["status"] == "unavailable"
        assert result["routing"] == "rules"
        assert "未启用 Qwen4 图片观察模式" in result["answer"] and "未生成观察结果" in result["answer"]
        assert "工具请求无效" not in result["answer"]


@pytest.mark.parametrize("content", [
    "not json",
    json.dumps({"visible_texture": "灰色纹理"}),
    observation_result("确定裂纹"),
    observation_result("宽度约 12 mm，深度约 3 cm"),
    observation_result("严重度高，建议施工维修"),
    observation_result("   "),
])
def test_unreliable_observation_is_rejected_honestly(content):
    state = {"content": content}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        result = ask(ctx, Turn(question=OBS_Q, image=ImageInput(media_type="image/png", data=IMG1)))
        assert result["intent"] == "image_observation" and result["status"] == "unavailable"
        assert result["routing"] == "model_unavailable"
        assert "未生成观察结果" in result["answer"]
        assert "工具请求无效" not in result["answer"]
        assert "12 mm" not in result["answer"] and "严重度" not in result["answer"]
        assert "visible_texture" not in result["events"][0]["data"]
        assert "citations" not in result["events"][0]["data"]


def test_observation_service_failure_and_timeout_do_not_fabricate():
    for variant in ({"status": 503}, {"delay": 0.4}):
        state = {"content": observation_result("疑似可见裂纹")} | variant
        with stub(state) as (_, base), session(True) as ctx:
            ctx = replace(ctx, router=router(base, timeout=0.1), library=BombLibrary())
            result = ask(ctx, Turn(question=OBS_Q, image=ImageInput(media_type="image/png", data=IMG1)))
            assert result["intent"] == "image_observation" and result["status"] == "unavailable"
            assert result["routing"] == "model_unavailable"
            assert "未生成观察结果" in result["answer"]
            assert "不会用道路记录或本地文献代替" in result["answer"]
            assert "疑似可见裂纹" not in result["answer"]
            assert "工具请求无效" not in result["answer"]


def test_observation_request_matcher_preserves_data_paths():
    assert observation_requested(OBS_Q)
    assert observation_requested("只看当前上传照片，描述可见内容")
    assert observation_requested("图片观察：路表纹理")
    for question in ("巡检照片能用于骑行测速吗？",
                     "请检索本地文献：巡检照片能用于骑行测速吗？",
                     "这是一张合成道路病害图片，请调用合适工具查询这条合成道路的病害记录。",
                     "查询病害记录和来源", "汇总越线率和未知人数"):
        assert not observation_requested(question)


def test_observation_server_guards_and_ui_assets():
    state = {"content": observation_result("无法判断", "看不清")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        with serving(ctx) as local:
            status, _ = local("/")
            assert status == 200
            status, raw = local("/")
            assert b'id="image"' in raw
            status, js = local("/app.js")
            assert status == 200 and b"image_observation" in js and "图片观察 · 不是检测或量测".encode() in js
            valid = json.dumps({"question": "只看当前上传照片", "intent": "image_observation",
                                "image": {"media_type": "image/png", "data": IMG1}})
            status, raw = local("/ask", valid)
            result = json.loads(raw)
            assert status == 200 and result["intent"] == "image_observation"
            assert result["events"][0]["data"]["crack_status"] == "无法判断"
            assert "图片观察" in result["answer"] and "不是检测或量测" in result["answer"]
            for bad in (
                {"question": "q", "image": {"type": "image_url", "image_url": {
                    "url": "http://127.0.0.1:9/x.png"}}},
                {"question": "q", "image": {"media_type": "image/png", "data": IMG1,
                                            "url": "https://example.invalid/x.png"}},
                {"question": "q", "image": [{"media_type": "image/png", "data": IMG1},
                                            {"media_type": "image/png", "data": IMG2}]},
                {"question": "q", "image": {"media_type": "image/png", "data": "AAAA"}},
                {"question": "q", "image": {"media_type": "image/png", "data": base64.b64encode(
                    png_header(MAX_IMAGE_DIMENSION + 1, 1)).decode()}},
                {"question": "q", "intent": "knowledge", "image": {"media_type": "image/png", "data": IMG1}},
            ):
                assert local("/ask", json.dumps(bad))[0] == 400
            status, _ = local("/ask", "x", **{"Content-Length": str(IMAGE_ASK_MAX_BYTES + 1)})
            assert status == 400
            assert IMG1 not in result["answer"] and "fixture-secret" not in raw.decode()

    with session(True) as offline:
        with serving(offline) as local:
            status, raw = local("/ask", json.dumps({
                "question": "只看当前上传照片", "intent": "image_observation",
                "image": {"media_type": "image/png", "data": IMG1}}))
            assert status == 400 and json.loads(raw)["error"] == "image_unavailable"
            status, raw = local("/ask", json.dumps({
                "question": "只看当前上传照片", "intent": "image_observation"}))
            result = json.loads(raw)
            assert status == 200 and result["status"] == "unavailable"
            assert "未启用 Qwen4 图片观察模式" in result["answer"]
            status, js = local("/app.js")
            assert b"image_observation" in js
