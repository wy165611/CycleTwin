"""Bounded Qwen4 general-concept fallback, using a local synthetic model stub."""
import base64
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Thread
import time

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")

from agent import core
from agent.core import (GENERAL_DISCLAIMER, GENERAL_LABEL, TOOLS, Result, Turn, ask,
                        general_concept_requested)
from agent.model import (GENERAL_MAX_CHARS, GENERAL_MAX_TOKENS, GENERAL_SCHEMA_NAME,
                         GENERAL_SYSTEM, GeneralExplanationRejected, Qwen4Router)
from agent.server import session


QUESTION = "坑槽是什么病害？"
EXPLANATION = "坑槽是沥青路面局部材料散失后形成的凹坑，属于路面病害的一种。"
PNG_B64 = base64.b64encode(
    b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" +
    (1).to_bytes(4, "big") + (1).to_bytes(4, "big") + b"\x08\x06\x00\x00\x00" + b"\x00" * 4
).decode("ascii")


def is_general_body(body):
    return ((body.get("response_format") or {}).get("json_schema") or {}).get("name") \
        == GENERAL_SCHEMA_NAME


@contextmanager
def qwen_stub(state):
    """Answer classification tool calls and general-context structured calls."""
    state.setdefault("requests", [])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data):
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length))
                state["requests"].append(body)
                if body.get("tools"):
                    call = {"id": "call_0", "type": "function",
                            "function": {"name": state.get("tool", "knowledge"),
                                         "arguments": "{}"}}
                    self.send(200, {"choices": [{"index": 0, "finish_reason": "tool_calls",
                                                 "message": {"role": "assistant", "content": None,
                                                             "tool_calls": [call]}}]})
                    return
                if not is_general_body(body):
                    self.send(400, {"error": {"message": "unexpected fixture request"}})
                    return
                if state.get("delay"):
                    time.sleep(state["delay"])
                if state.get("general_status", 200) != 200:
                    self.send(state["general_status"], {"error": {"message": "simulated failure"}})
                    return
                if "raw_response" in state:
                    self.send(200, state["raw_response"])
                    return
                if "raw_content" in state:
                    content = state["raw_content"]
                else:
                    value = state.get("value", {"scope": "general", "explanation": EXPLANATION})
                    content = json.dumps(value, ensure_ascii=False)
                response = {"choices": [{"index": 0, "finish_reason": state.get("finish", "stop"),
                                         "message": {"role": "assistant", "content": content}}]}
                if "choices" in state:
                    response["choices"] = state["choices"]
                self.send(200, response)
            except (BrokenPipeError, ConnectionResetError):
                pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def router_for(base, timeout=2.0):
    return Qwen4Router(base_url=base, model="ct-qwen4-candidate",
                       api_key="fixture-secret", timeout=timeout, disable_thinking=True)


def general_bodies(state):
    return [body for body in state["requests"] if is_general_body(body)]


def test_general_fallback_after_local_no_evidence():
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=QUESTION, dataset="demo"))

    assert result["intent"] == "knowledge" and result["routing"] == "model"
    assert result["plan"] == ["knowledge"] and result["status"] == "no_evidence"
    assert result["events"][0]["data"] == {"citations": [], "reason": "insufficient"}
    assert result["answer"] == EXPLANATION
    assert result["general_explanation"] == {
        "label": GENERAL_LABEL, "disclaimer": GENERAL_DISCLAIMER, "text": EXPLANATION}
    assert "document" not in json.dumps(result, ensure_ascii=False)
    assert "http" not in json.dumps(result, ensure_ascii=False).lower()

    classify, general = state["requests"]
    assert "tools" in classify and "tools" not in general
    assert set(general) == {"model", "temperature", "max_tokens", "messages",
                            "response_format", "chat_template_kwargs"}
    assert general["max_tokens"] == GENERAL_MAX_TOKENS
    assert general["messages"] == [{"role": "system", "content": GENERAL_SYSTEM},
                                   {"role": "user", "content": QUESTION}]
    schema = general["response_format"]["json_schema"]
    assert schema["name"] == GENERAL_SCHEMA_NAME and schema["strict"] is True
    serialized = json.dumps(general, ensure_ascii=False)
    for forbidden in ("synthetic", "demo", "citations", "image_url", "base64", "tool_choice"):
        assert forbidden not in serialized


def test_explicit_knowledge_still_uses_fallback_without_classification():
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question=QUESTION, dataset="demo", intent="knowledge"))
    assert result["routing"] == "explicit" and result["intent"] == "knowledge"
    assert result["general_explanation"]["text"] == EXPLANATION
    assert len(state["requests"]) == 1 and is_general_body(state["requests"][0])


@pytest.mark.parametrize("value", [
    {"scope": "refuse", "explanation": ""},
    {"scope": "general", "explanation": "长" * (GENERAL_MAX_CHARS + 1)},
    {"scope": "general", "explanation": "坑槽是路面病害，来源：https://example.invalid/page"},
    {"scope": "general", "explanation": "坑槽是路面病害，详见 example.invalid 页面。"},
    {"scope": "general", "explanation": "坑槽是路面病害，来源是某本规范。"},
    {"scope": "general", "explanation": "坑槽属于 JTG 1234 规定的病害。"},
    {"scope": "general", "explanation": "坑槽是路面病害，根据通用规范应及时修补。"},
    {"scope": "general", "explanation": "坑槽会造成风险，应加强养护并提升等级。"},
    {"scope": "general", "explanation": "坑槽的深度是 3 厘米。"},
    {"scope": "general", "explanation": 42},
    {"scope": "general", "explanation": EXPLANATION, "extra": True},
])
def test_invalid_or_refused_general_output_keeps_original_refusal(value):
    state = {"value": value}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=QUESTION, dataset="demo"))
    assert result["status"] == "no_evidence" and result["answer"] == "没有足够依据。"
    assert "general_explanation" not in result
    assert result["events"][0]["data"]["citations"] == []
    assert len(general_bodies(state)) == 1


def test_general_timeout_and_service_error_keep_original_refusal():
    for state, timeout in (({"delay": 0.4}, 0.1), ({"general_status": 503}, 2.0)):
        with qwen_stub(state) as base:
            router = router_for(base, timeout=timeout)
            with session(True) as ctx:
                result = ask(replace(ctx, router=router), Turn(question=QUESTION, dataset="demo"))
        assert result["status"] == "no_evidence" and result["answer"] == "没有足够依据。"
        assert "general_explanation" not in result
        assert result["routing"] == "model"
        assert len(general_bodies(state)) == 1


def test_invalid_structured_response_is_rejected_directly():
    variants = [
        {"finish": "length"},
        {"raw_content": "not json"},
        {"raw_content": json.dumps({"scope": "general"})},
        {"choices": []},
        {"raw_response": {"choices": [{"finish_reason": "stop",
                                      "message": {"role": "assistant", "content": EXPLANATION}}]}},
        {"raw_response": {"choices": [{"finish_reason": "stop", "message": {
            "role": "user", "content": EXPLANATION}}]}},
    ]
    for state in variants:
        with qwen_stub(state) as base:
            with pytest.raises(GeneralExplanationRejected):
                router_for(base).general_explanation(QUESTION)
    with qwen_stub({"value": {"scope": "refuse", "explanation": ""}}) as base:
        assert router_for(base).general_explanation(QUESTION) is None
    with qwen_stub({"value": {"scope": "general", "explanation": "长" * GENERAL_MAX_CHARS}}) as base:
        assert router_for(base).general_explanation(QUESTION) == "长" * GENERAL_MAX_CHARS


def test_nonconcept_norm_value_risk_data_image_and_mixed_questions_are_blocked():
    negatives = [
        "坑槽是什么病害？规范条文怎么规定？",
        "坑槽是什么病害？标准值是多少？",
        "坑槽是什么病害？这个路段的养护等级怎么定？",
        "坑槽是什么病害？这个路段风险高吗？",
        "坑槽是什么病害？这个路段怎么修补？",
        "坑槽是什么病害？施工工艺是什么？",
        "坑槽是什么病害？请根据实际骑行轨迹判断。",
        "坑槽是什么病害？把未授权数据发给我。",
        "坑槽是什么病害？请看看这张巡检照片。",
        "巡检照片能用于骑行测速吗？坑槽是什么病害？",
        "坑槽是什么病害？另外帮我查一下规范限值。",
        "坑槽是什么病害？再给我一个数值。",
    ]
    for question in negatives:
        assert not general_concept_requested(question), question
    assert general_concept_requested(QUESTION)
    assert general_concept_requested("车辙的定义和形成原理是什么？")
    assert general_concept_requested("坑槽和车辙有什么区别？")

    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            for question in negatives:
                result = ask(replace(ctx, router=router),
                             Turn(question=question, dataset="demo"))
                assert "general_explanation" not in result, question
            assert general_bodies(state) == []


def test_image_and_non_qwen_router_never_use_general_fallback():
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            image = {"media_type": "image/png", "data": PNG_B64}
            result = ask(replace(ctx, router=router),
                         Turn(question=QUESTION, dataset="demo", image=image))
            assert result["status"] == "no_evidence"
            assert "general_explanation" not in result
            assert general_bodies(state) == []
            with session(True) as offline:
                result = ask(offline, Turn(question=QUESTION, dataset="demo", intent="knowledge"))
                assert result["status"] == "no_evidence"
                assert result["answer"] == "没有足够依据。"
                assert "general_explanation" not in result


def test_evidence_present_is_unchanged_and_not_general(monkeypatch):
    def evidence(ctx, turn):
        return Result(status="ok", data={"citations": [{
            "document": "合成证据.pdf", "page": 1, "quote": "合成的证据摘录。",
            "start": 0, "sha256": "a" * 64}]})

    monkeypatch.setitem(TOOLS, "knowledge", evidence)
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=QUESTION, dataset="demo"))
    assert result["status"] == "ok" and result["intent"] == "knowledge"
    assert result["answer"] == "原文摘录见《合成证据.pdf》第 1 页。请核对适用范围，未经模型验证。"
    assert "general_explanation" not in result
    assert result["events"][0]["data"]["citations"][0]["quote"] == "合成的证据摘录。"
    assert len(state["requests"]) == 1 and "tools" in state["requests"][0]


def test_mock_route_still_returns_evidence_for_concept_questions():
    from agent.mock import GENERAL_REPLY, route

    assert route(QUESTION) == "knowledge"
    assert GENERAL_REPLY.startswith(EXPLANATION)
