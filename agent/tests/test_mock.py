"""Synthetic loopback protocol and task scenarios. No external endpoints."""
from contextlib import contextmanager
import json
from threading import Thread

import pytest

pytest.importorskip("qdrant_client", reason="Install agent/requirements.txt for Agent tests")
import httpx

from agent.mock import make_mock
from agent.server import make_server, session
from agent.core import CLARIFY_ANSWER


@contextmanager
def serving(server):
    with server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            thread.join()


@pytest.fixture(scope="module")
def port():
    with serving(make_mock(0, 0.6)) as number:
        yield number


@pytest.fixture(scope="module")
def app(port):
    with session(True, port, 0.2) as ctx, serving(make_server(ctx, 0, True)) as n:
        url = f"http://127.0.0.1:{n}"
        with httpx.Client(base_url=url, headers={"Origin": url}, trust_env=False) as client:
            yield client


def chat(port, messages, **options):
    return httpx.post(f"http://127.0.0.1:{port}/v1/chat/completions", trust_env=False,
                      json=dict(model="ct-mock", messages=messages, **options))


def test_chat_context_and_sse(port):
    history = [dict(role="user", content="synthetic turn one")]
    first = chat(port, history).json()["choices"][0]["message"]
    assert first == dict(role="assistant", content="模拟 · synthetic turn one")
    follow = dict(role="user", content="上一句")
    history.extend([first, follow])
    assert chat(port, history).json()["choices"][0]["message"] == first
    assert chat(port, [follow]).json()["choices"][0]["message"] != first
    response = chat(port, history, stream=True)
    assert response.headers["content-type"] == "text/event-stream"
    frames = response.text.strip().split("\n\n")
    assert frames.pop() == "data: [DONE]"
    chunks = [json.loads(frame.removeprefix("data: "))["choices"][0] for frame in frames]
    assert chunks[0]["delta"]["role"] == "assistant" and chunks[-1]["finish_reason"] == "stop"
    assert "".join(c["delta"].get("content", "") for c in chunks) == first["content"]


def test_tool_protocol(port):
    messages = [dict(role="user", content="骑行")]
    tools = [{"type": "function", "function": {"name": "cycling"}}]
    choice = chat(port, messages, tools=tools).json()["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    call, = choice["message"]["tool_calls"]
    assert call["function"] == dict(name="cycling", arguments="{}")
    messages.extend([choice["message"], dict(role="tool", tool_call_id=call["id"], content="fixture")])
    assert chat(port, messages).json()["choices"][0]["finish_reason"] == "stop"
    messages[-1]["tool_call_id"] = "wrong"
    assert chat(port, messages).status_code == 400


@pytest.mark.parametrize("question,dataset,intent,status", [
    ("文献中的巡检照片", "demo", "knowledge", "ok"),
    ("zzzz", "demo", "knowledge", "no_evidence"),
    ("查询病害", "demo", "distress", "ok"),
    ("坑槽", None, "distress", "unavailable"),
    ("查询病害", "unknown", "distress", "unavailable"),
    ("骑行统计", "demo", "cycling", "ok"),
    ("越线", None, "cycling", "unavailable"),
    ("减速", "unknown", "cycling", "unavailable"),
    ("风险评估", "demo", "risk", "not_implemented"),
    ("仿真", "demo", "simulation", "not_implemented"),
    ("优化", "demo", "optimization", "not_implemented"),
    ("巡检照片核查报告", "demo", "draft", "ok"),
    ("核查草稿", "demo", "draft", "ok"),
    ("巡检照片报告", None, "draft", "ok"),
    ("报告", None, "draft", "no_evidence"),
])
def test_task(app, question, dataset, intent, status):
    result = app.post("/ask", json=dict(question=question, dataset=dataset)).json()
    if question == "zzzz" or (question == "坑槽" and dataset is None):
        assert (result["routing"], result["status"]) == ("clarify", "no_evidence")
        assert result["intent"] == "knowledge"
        assert result["answer"] == CLARIFY_ANSWER
        if question == "zzzz":
            assert result["plan"] == ["knowledge"]
            assert result["events"][0]["data"]["citations"] == []
        else:
            assert result["plan"] == result["events"] == []
        return
    assert (result["routing"], result["intent"], result["status"]) == ("model", intent, status)
    plan = ["knowledge", "distress", "cycling", "draft"] if intent == "draft" else [intent]
    assert result["plan"] == plan == [e["tool"] for e in result["events"]]
    assert len(plan) <= 4 and result["events"][-1]["status"] == status
    data = result["events"][0]["data"]
    if "照片" in question:
        assert data["citations"][0]["page"] == 2
    if status == "not_implemented":
        assert data == {}
    if intent == "draft":
        assert ("草稿" in result["answer"]) == (status == "ok")
        assert result["events"][1]["status"] == ("ok" if dataset else "unavailable")
    if intent == "cycling" and status == "ok":
        assert data["cohort"]["included"] == 4
    if intent == "distress" and status == "ok":
        assert data["count"] == 1


@pytest.mark.parametrize("fault", ["/unknown", "/args", "/many", "/bad", "/slow", "/down"])
def test_fault_recovery(app, fault):
    result = app.post("/ask", json={"question": fault, "dataset": "demo"}).json()
    if fault in ("/slow", "/down"):
        assert result["routing"] == "model_unavailable" and result["plan"] == ["knowledge"]
        assert result["status"] == "no_evidence"
    else:
        assert result["routing"] == "rejected" and result["status"] == "error"
        assert result["events"] == result["plan"] == []
    recovered = app.post("/ask", json={"question": "文献中的巡检照片", "dataset": "demo"}).json()
    assert recovered["status"] == "ok" and recovered["routing"] == "model"


def test_context_boundaries(app):
    query = dict(question="再查一次", dataset="demo")
    fresh = app.post("/session", json={}).json()
    sid = fresh["session_id"]
    assert app.post("/ask", json=dict(query, session_id=sid)).json()["routing"] == "clarify"
    for bad in ({"previous": {"question": "巡检照片", "dataset": "demo", "intent": "knowledge"}},
                {"general_context": {"question": "坑槽"}}, {"intent": "shell"},
                {"dataset": "../file"}):
        assert app.post("/ask", json=dict(query, session_id=sid, **bad)).status_code == 400
    first = app.post("/ask", json=dict(question="文献中的巡检照片", dataset="demo", session_id=sid)).json()
    assert first["routing"] == "model" and first["status"] == "ok"
    result = app.post("/ask", json=dict(query, session_id=sid)).json()
    assert result["routing"] == "context" and result["status"] == "ok"
    saved = app.get(f"/session/{sid}").json()
    assert saved["turn_count"] == 3 and len(saved["messages"]) == 3
    for message in saved["messages"]:
        assert message["result"]["history_only"] is True
        assert "events" in message["result"] and all("data" not in event for event in message["result"]["events"])
    replacement = app.post("/session/clear", json={"session_id": sid}).json()
    assert replacement["session_id"] != sid and replacement["messages"] == []
    assert app.get(f"/session/{sid}").status_code == 404
    result = app.post("/ask", json=dict(query, session_id=replacement["session_id"])).json()
    assert result["routing"] == "clarify"


def test_timeout_outage_and_malformed_transport(port):
    url = f"http://127.0.0.1:{port}/v1/chat/completions"
    with pytest.raises(httpx.ReadTimeout):
        httpx.post(url, trust_env=False, timeout=0.1, json={
            "model": "ct-mock", "messages": [{"role": "user", "content": "/slow"}]})
    assert chat(port, [dict(role="user", content="/down")]).status_code == 503
    assert "choices" not in chat(port, [dict(role="user", content="/bad")]).json()


def test_explicit_task_skips_model(app):
    result = app.post("/ask", json=dict(intent="simulation", question="/slow")).json()
    assert result["routing"] == "explicit" and result["status"] == "not_implemented"


def test_step_cap_before_execution(monkeypatch, app):
    from agent import core

    monkeypatch.setattr(core, "MAX_STEPS", 3)
    seen = []
    monkeypatch.setitem(core.TOOLS, "knowledge", lambda *_: seen.append(True))
    response = app.post("/ask", json=dict(question="报告", dataset="demo"))
    assert response.status_code == 500 and not seen
