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

from agent.core import Turn, ask, observation_requested, speed_method_requested
from agent.model import OBSERVATION_LABELS, Qwen4Router
from agent.server import IMAGE_ASK_MAX_BYTES, make_server, session
from agent.vision import MAX_IMAGE_DIMENSION, ImageInput

OBS_Q = ("只根据这张图描述可见的路表纹理和是否有连续裂纹；对看不清的内容请说看不清，"
         "不查询以前的道路记录，不估算宽度深度")
STD_Q = "请描述路面标准第4.7.2条对自行车专用路的要求"
NEGATED_NORM_Q = "只看这张照片描述可见路表和裂纹，不要查规范或以往记录。"
NEGATED_NORM_SYN_Q = "只看当前这张照片描述可见路表和裂纹，不用查规范或以往记录。"
SPEED_METHOD_Q = "巡检照片能用于骑行测速吗？"
SPEED_METHOD_SYN_Q = "巡检抽帧能用来测骑行速度吗？"
SPEED_METHOD_NEEDS_Q = "测速需要什么视频或证据？"
SPEED_METHOD_PREFIX_Q = "请检索本地文献：巡检照片能用于骑行测速吗？"
SPEED_METHOD_TRACK_Q = "骑行轨迹能用来测速吗"
SPEED_METHOD_DRONE_Q = "可以用无人机视频测速度吗"
SPEED_STATS_POLITE_Q = "请根据已授权的骑行视频轨迹统计骑行速度，可以吗？"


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


def observation_result(crack_status, visibility="清晰路表", texture="颗粒状"):
    return json.dumps({"surface_visibility": visibility, "surface_texture": texture,
                       "continuous_crack": crack_status}, ensure_ascii=False)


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
        assert "疑似可见裂纹" in result["answer"]
        assert "可见颗粒状路表纹理；可见疑似连续线状裂纹" in result["answer"]
        assert "未查询道路记录" not in result["answer"]
        event = result["events"][0]
        assert event["tool"] == "image_observation" and event["status"] == "ok"
        assert event["data"]["crack_status"] == "疑似可见裂纹"
        assert event["data"]["surface_visibility"] == "清晰路表"
        assert event["data"]["surface_texture"] == "颗粒状"
        assert "citations" not in event["data"] and "records" not in event["data"]
        assert "tools" not in body1 and "tool_choice" not in body1
        assert body1["response_format"]["type"] == "json_schema"
        schema = body1["response_format"]["json_schema"]
        assert schema["name"] == "image_observation" and schema["strict"] is True
        assert set(schema["schema"]["properties"]) == {
            "surface_visibility", "surface_texture", "continuous_crack"}
        assert schema["schema"]["properties"]["continuous_crack"]["enum"] == list(OBSERVATION_LABELS)
        assert [m["role"] for m in body1["messages"]] == ["system", "user"]
        content = body1["messages"][1]["content"]
        assert content[0] == {"type": "text", "text": OBS_Q}
        assert content[1]["image_url"]["url"] == "data:image/png;base64," + IMG1
        assert "synthetic" not in json.dumps(body1) and "citations" not in json.dumps(body1)
        assert state["requests"][-1]["headers"]["Authorization"] == "Bearer fixture-secret"

        state["content"] = observation_result("未见明显裂纹", texture="均匀平整")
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
        assert "路表纹理均匀平整；未见明显连续裂纹" in result2["answer"]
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
        result = ask(replace(offline, library=BombLibrary()),
                     Turn(question="只看当前上传照片", intent="image_observation"))
        assert result["intent"] == "image_observation" and result["status"] == "unavailable"
        assert result["routing"] == "explicit"
        assert "未启用 Qwen4 图片观察模式" in result["answer"] and "未生成观察结果" in result["answer"]
        assert "工具请求无效" not in result["answer"]
        auto_without_image = ask(replace(offline, library=BombLibrary()), Turn(question=OBS_Q))
        assert auto_without_image["intent"] != "image_observation"


@pytest.mark.parametrize("content", [
    "not json",
    json.dumps({"surface_visibility": "清晰路表"}),
    observation_result("确定裂纹"),
    json.dumps({"visible_texture": "裂缝宽约三厘米，属中度病害，应尽快灌缝",
                "crack_status": "疑似可见裂纹"}, ensure_ascii=False),
    json.dumps({"surface_visibility": "清晰路表",
                "surface_texture": "裂缝宽约三厘米，属中度病害，应尽快灌缝",
                "continuous_crack": "疑似可见裂纹"}, ensure_ascii=False),
    "裂缝宽约三厘米，属中度病害，应尽快灌缝",
    "这条裂缝有三厘米宽，属于一级病害",
    json.dumps({"surface_visibility": "清晰路表", "surface_texture": "颗粒状",
                "continuous_crack": "疑似可见裂纹",
                "visible_texture": "这条裂缝有三厘米宽，属于一级病害"}, ensure_ascii=False),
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
        for forbidden in ("三厘米", "宽约", "中度", "一级", "灌缝", "mm", "严重度"):
            assert forbidden not in result["answer"]
        assert "visible_texture" not in result["events"][0]["data"]
        assert "citations" not in result["events"][0]["data"]


@pytest.mark.parametrize("visibility,texture,crack,expected_texture,expected_crack", [
    ("模糊", "颗粒状", "疑似可见裂纹", "看不清", "无法判断"),
    ("非道路", "颗粒状", "疑似可见裂纹", "不适用", "无法判断"),
    ("无法辨认", "颗粒状", "未见明显裂纹", "看不清", "无法判断"),
])
def test_boundary_visibility_forces_unable_with_controlled_rendering(
        visibility, texture, crack, expected_texture, expected_crack):
    state = {"content": observation_result(crack, visibility, texture)}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        result = ask(ctx, Turn(question=OBS_Q, image=ImageInput(media_type="image/png", data=IMG1)))
        data = result["events"][0]["data"]
        assert result["status"] == "ok"
        assert data["crack_status"] == expected_crack and data["surface_texture"] == expected_texture
        assert expected_crack in result["answer"]
        if expected_crack == "无法判断":
            assert "看不清或无法判断" in result["answer"]


def test_standard_text_question_never_diverted_to_observation():
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base))
        result = ask(ctx, Turn(question=STD_Q, dataset="demo"))
        assert result["intent"] == "knowledge" and result["routing"] == "rules"
        assert result["plan"] == ["knowledge"]
        assert state["requests"] == []
        assert result["intent"] != "image_observation"
        assert result["events"][0]["tool"] == "knowledge"
        assert "上传" not in result["answer"] and "图片观察" not in result["answer"]
        with_image = ask(ctx, Turn(question=STD_Q, dataset="demo",
                                   image=ImageInput(media_type="image/png", data=IMG1)))
        assert with_image["intent"] == "knowledge" and with_image["routing"] == "rules"
        assert state["requests"] == []
        assert with_image["events"][0]["tool"] == "knowledge"
        assert "上传" not in with_image["answer"] and "图片观察" not in with_image["answer"]


@pytest.mark.parametrize("question", [NEGATED_NORM_Q, NEGATED_NORM_SYN_Q])
def test_negated_norm_word_does_not_preempt_observation(question):
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base), library=BombLibrary())
        result = ask(ctx, Turn(question=question, dataset="demo",
                               image=ImageInput(media_type="image/png", data=IMG1)))
        assert result["intent"] == "image_observation"
        assert result["routing"] == "model" and result["plan"] == ["image_observation"]
        assert result["status"] == "ok" and "疑似可见裂纹" in result["answer"]
        assert result["events"][0]["tool"] == "image_observation"
        body = state["requests"][-1]["body"]
        content = body["messages"][1]["content"]
        assert content[0] == {"type": "text", "text": question}
        assert content[1]["image_url"]["url"] == "data:image/png;base64," + IMG1
        assert "tools" not in body and "tool_choice" not in body


def test_positive_norm_request_with_image_stays_local_knowledge():
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base))
        for question in ("请查规范：路面标准对自行车专用路的要求是什么？",
                         "请依据现行条文说明自行车专用路的要求"):
            result = ask(ctx, Turn(question=question, dataset="demo",
                                   image=ImageInput(media_type="image/png", data=IMG1)))
            assert result["intent"] == "knowledge" and result["routing"] == "rules"
            assert result["plan"] == ["knowledge"] and result["status"] == "no_evidence"
            assert "没有足够依据" in result["answer"]
            assert "图片观察" not in result["answer"] and "上传" not in result["answer"]
            assert result["events"][0]["tool"] == "knowledge"
            assert state["requests"] == []


def test_speed_method_matcher_is_narrow():
    for question in (SPEED_METHOD_Q, SPEED_METHOD_SYN_Q, SPEED_METHOD_NEEDS_Q,
                     SPEED_METHOD_TRACK_Q, SPEED_METHOD_DRONE_Q,
                     "巡检视频能用于计算骑行速度吗？",
                     "巡检照片是否适合骑行测速？",
                     "巡检抽帧2FPS适合测速吗？"):
        assert speed_method_requested(question)
    for question in (
        SPEED_STATS_POLITE_Q,
        "请计算这段骑行轨迹的速度", "请统计这段骑行轨迹的速度",
        "请汇总合成骑行样本的越线率", "骑行速度受哪些因素影响？",
        "请用巡检照片测速", "巡检照片测速结果统计", "巡检抽帧的2FPS用途是什么",
        "巡检照片能用于骑行超速检测吗", STD_Q, NEGATED_NORM_Q, OBS_Q,
    ):
        assert not speed_method_requested(question), question


@pytest.mark.parametrize(("question", "expect_citation"), [
    (SPEED_METHOD_Q, True),
    (SPEED_METHOD_SYN_Q, False),
    (SPEED_METHOD_NEEDS_Q, False),
    (SPEED_METHOD_PREFIX_Q, False),
])
def test_speed_method_consultation_stays_local_evidence(question, expect_citation):
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base))
        for image in (None, ImageInput(media_type="image/png", data=IMG1)):
            result = ask(ctx, Turn(question=question, dataset="demo", image=image))
            assert result["intent"] == "knowledge" and result["routing"] == "rules"
            assert result["plan"] == ["knowledge"]
            assert result["events"][0]["tool"] == "knowledge"
            assert "图片观察" not in result["answer"] and "上传" not in result["answer"]
            assert state["requests"] == []
            data = result["events"][0]["data"]
            if expect_citation:
                assert result["status"] == "ok"
                ref = data["citations"][0]
                assert ref["page"] == 2 and "连续视频" in ref["quote"] and ref["sha256"]
            else:
                assert result["status"] == "no_evidence"
                assert data["citations"] == [] and "没有足够依据" in result["answer"]


def test_explicit_image_observation_survives_speed_method_guard():
    state = {"content": observation_result("疑似可见裂纹")}
    with stub(state) as (_, base), session(True) as ctx:
        ctx = replace(ctx, router=router(base))
        result = ask(ctx, Turn(question=SPEED_METHOD_Q, dataset="demo", intent="image_observation",
                               image=ImageInput(media_type="image/png", data=IMG1)))
        assert result["intent"] == "image_observation" and result["routing"] == "model"
        assert result["status"] == "ok" and "疑似可见裂纹" in result["answer"]
        assert result["events"][0]["tool"] == "image_observation"
        assert state["requests"][-1]["body"]["messages"][1]["content"][1]["image_url"]["url"] == \
            "data:image/png;base64," + IMG1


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
    for question in (STD_Q, "巡检照片能用于骑行测速吗？",
                     "请检索本地文献：巡检照片能用于骑行测速吗？",
                     "请描述路表纹理和连续裂纹", "请观察这张图片",
                     "这是一张合成道路病害图片，请调用合适工具查询这条合成道路的病害记录。",
                     "查询病害记录和来源", "汇总越线率和未知人数"):
        assert not observation_requested(question)


def test_observation_server_guards_and_ui_assets():
    state = {"content": observation_result("无法判断", texture="看不清")}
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
