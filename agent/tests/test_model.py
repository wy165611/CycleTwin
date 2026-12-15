from dataclasses import replace
import os
from threading import Thread

import httpx
import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")
from pydantic import ValidationError

from agent.core import Context, Turn, ask
from agent.mock import make_mock
from agent.model import (CLASSIFY_MAX_TOKENS, Compatible, CompletionRequest,
                         MAX_CLASSIFY_CHARS, classify_with)
from agent.server import session


class NoLibrary:
    def search(self, question):
        return []


class RecordingRouter:
    def __init__(self, intent="cycling"):
        self.intent = intent
        self.questions = []

    def classify(self, question):
        self.questions.append(question)
        return self.intent


def test_base_url_must_be_loopback_http_or_https():
    for url in ("http://example.invalid/v1", "https://user:pass@example.invalid/v1",
                "https://example.invalid/v1?x=1", "https://example.invalid/v1#f",
                "ftp://127.0.0.1/v1", ""):
        with pytest.raises(ValidationError):
            Compatible(base_url=url, model="m", api_key="k", timeout=5)
    for url in ("https://example.invalid/v1", "http://127.0.0.1:8766/v1",
                "http://localhost:9000/v1"):
        assert Compatible(base_url=url, model="m", api_key="k", timeout=5).model == "m"


def test_thinking_disabled_and_no_tools_sent(monkeypatch):
    seen = {}

    def post(url, **kw):
        seen.update(kw)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "cycling"}}]})

    monkeypatch.setattr(httpx, "post", post)
    router = Compatible(base_url="http://127.0.0.1:8766/v1", model="ct-candidate",
                        api_key="fixture-key", timeout=5, disable_thinking=True)
    assert router.classify("骑行统计") == "cycling"
    body = seen["json"]
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["max_tokens"] == CLASSIFY_MAX_TOKENS and body["temperature"] == 0
    assert len(body["messages"]) == 2
    assert not {"tools", "tool_choice", "parallel_tool_calls"} & set(body)
    assert seen["trust_env"] is False and seen["follow_redirects"] is False
    assert "fixture-key" not in repr(router) and "fixture-key" not in str(router.model_dump())

    seen.clear()
    default = Compatible(base_url="http://127.0.0.1:8766/v1", model="ct-candidate",
                         api_key="fixture-key", timeout=5)
    assert default.classify("骑行统计") == "cycling"
    assert "chat_template_kwargs" not in seen["json"]


def test_classification_prompt_is_bounded(monkeypatch):
    seen = {}

    def post(url, **kw):
        seen.update(kw)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "knowledge"}}]})

    monkeypatch.setattr(httpx, "post", post)
    client = Compatible(base_url="http://127.0.0.1:8766/v1", model="m", api_key="k", timeout=5)
    assert classify_with(client, "问" * 500) == "knowledge"
    assert len(seen["json"]["messages"][-1]["content"]) == MAX_CLASSIFY_CHARS
    assert seen["json"]["max_tokens"] == CLASSIFY_MAX_TOKENS


def test_completion_request_bounds():
    CompletionRequest(system="s", prompt="p", max_tokens=CLASSIFY_MAX_TOKENS)
    base = dict(system="s", prompt="p", max_tokens=16)
    for change in ({"prompt": "p" * 257}, {"system": "s" * 257}, {"max_tokens": 0},
                   {"max_tokens": 1025}, {"prompt": ""}, {"system": ""}):
        with pytest.raises(ValidationError):
            CompletionRequest(**(base | change))


def test_compatible_over_http_against_mock_text_router():
    server = make_mock(0, 0.2)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    try:
        port = server.server_port
        router = Compatible(base_url=f"http://127.0.0.1:{port}/v1", model="ct-mock",
                            api_key="fixture-key", timeout=5, disable_thinking=True)
        assert router.classify("骑行统计") == "cycling"
        assert router.classify("llm knowledge") == "knowledge"
    finally:
        server.shutdown()
        thread.join()


def test_session_rejects_bad_model_config(monkeypatch, tmp_path):
    monkeypatch.setenv("CT_INDEX", str(tmp_path / "idx"))
    monkeypatch.setenv("CT_DATASETS", "")
    monkeypatch.setenv("CT_PARAMS", "")
    monkeypatch.setenv("CT_BGE_DIR", "")
    monkeypatch.setenv("CT_ENABLE_MODEL", "1")
    monkeypatch.setenv("CT_BASE_URL", "http://127.0.0.1:8766/v1")
    monkeypatch.setenv("CT_MODEL", "ct-candidate")
    monkeypatch.setenv("CT_API_KEY", "fixture-only")
    monkeypatch.setenv("CT_TIMEOUT", "15")
    with session(False) as ctx:
        assert ctx.router is not None and ctx.router.disable_thinking is True

    monkeypatch.delenv("CT_API_KEY")
    with pytest.raises(KeyError):
        with session(False):
            pass
    monkeypatch.setenv("CT_API_KEY", "")
    with pytest.raises(ValueError):
        with session(False):
            pass
    monkeypatch.setenv("CT_API_KEY", "fixture-only")
    monkeypatch.setenv("CT_BASE_URL", "http://example.invalid/v1")
    with pytest.raises(ValidationError):
        with session(False):
            pass
    monkeypatch.setenv("CT_BASE_URL", "http://127.0.0.1:8766/v1")
    monkeypatch.setenv("CT_TIMEOUT", "121")
    with pytest.raises(ValidationError):
        with session(False):
            pass
    monkeypatch.setenv("CT_TIMEOUT", "15")
    monkeypatch.setenv("CT_MODEL", "")
    with pytest.raises(ValidationError):
        with session(False):
            pass


def test_offline_default_never_contacts_model(monkeypatch, tmp_path):
    monkeypatch.delenv("CT_ENABLE_MODEL", raising=False)
    monkeypatch.setenv("CT_INDEX", str(tmp_path / "idx"))
    monkeypatch.setenv("CT_DATASETS", "")
    monkeypatch.setenv("CT_PARAMS", "")
    monkeypatch.setenv("CT_BGE_DIR", "")
    monkeypatch.setenv("CT_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("CT_API_KEY", "fixture-only")
    called = []
    monkeypatch.setattr(httpx, "post", lambda *a, **k: called.append(True))
    with session(False) as ctx:
        assert ctx.router is None
        result = ask(ctx, Turn(question="骑行统计"))
        assert result["routing"] == "rules" and called == []


def test_previous_context_is_local_not_sent_to_model(tmp_path):
    router = RecordingRouter()
    ctx = Context(NoLibrary(), tmp_path, ("demo",), router=router)
    prior = dict(question="上一次的合成问题", dataset="demo", intent="knowledge")
    result = ask(ctx, Turn(question="再查一次", dataset="demo", previous=prior))
    assert result["routing"] == "context" and result["intent"] == "knowledge"
    assert router.questions == []
    result = ask(ctx, Turn(question="新的合成问题", dataset="demo", previous=prior))
    assert result["routing"] == "model" and router.questions == ["新的合成问题"]


def test_model_timeout_and_http_error_fall_back(monkeypatch, tmp_path):
    def slow(url, **kw):
        raise httpx.ReadTimeout("slow", request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", slow)
    router = Compatible(base_url="http://127.0.0.1:8766/v1", model="m", api_key="k",
                        timeout=5, disable_thinking=True)
    ctx = Context(NoLibrary(), tmp_path, (), router=router)
    result = ask(ctx, Turn(question="骑行统计"))
    assert result["routing"] == "model_unavailable" and result["plan"] == ["knowledge"]
    assert result["status"] == "no_evidence" and result["events"][0]["data"]["citations"] == []

    def down(url, **kw):
        return httpx.Response(503, request=httpx.Request("POST", url), json={"error": "down"})

    monkeypatch.setattr(httpx, "post", down)
    result = ask(ctx, Turn(question="骑行统计"))
    assert result["routing"] == "model_unavailable" and result["plan"] == ["knowledge"]
