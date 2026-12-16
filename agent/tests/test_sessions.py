"""Session bounds and expiry; no model or network needed."""
from concurrent.futures import ThreadPoolExecutor
import threading

import pytest

from agent.conversation import SessionLimit, SessionStore


def _result(**changes):
    value = {"intent": "chat", "routing": "model", "plan": [], "events": [],
             "status": "ok", "answer": "一段短的通用回答"}
    value.update(changes)
    return value


def test_ttl_is_sliding_and_expired_id_does_not_revive():
    now = [0.0]
    store = SessionStore(ttl_seconds=10, clock=lambda: now[0])
    sid = store.create()
    assert store.history(sid) == []
    now[0] = 4.9
    assert store.history(sid) == []
    now[0] = 9.8
    assert store.history(sid) == []
    now[0] = 19.9
    assert store.history(sid) is None
    assert store.last_tool(sid) is None
    assert store.snapshot(sid) is None
    assert store.exists(sid) is False
    other = store.create()
    assert other != sid and store.history(other) == []


def test_clear_drops_the_id_and_creates_a_new_unguessable_one():
    store = SessionStore()
    sid = store.create()
    store.append(sid, "上一题", _result(), "demo")
    assert store.exists(sid) and store.clear(sid)
    assert store.history(sid) is None and store.clear(sid) is False
    new = store.create()
    assert new != sid and len(new) >= 32
    assert store.history(new) == []


def test_concurrent_creation_respects_max_sessions():
    store = SessionStore(max_sessions=3)
    barrier = threading.Barrier(12)

    def attempt(_):
        barrier.wait()
        try:
            return store.create()
        except SessionLimit:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        created = list(pool.map(attempt, range(12)))
    ids = [value for value in created if value is not None]
    assert len(ids) == 3 and len(set(ids)) == 3
    assert all(store.exists(value) for value in ids)
    with pytest.raises(SessionLimit):
        store.create()


def test_turn_and_memory_limits_fail_without_partial_append():
    store = SessionStore(max_turns=1)
    sid = store.create()
    store.append(sid, "问题", _result(), "demo")
    assert len(store.history(sid)) == 1
    assert store.can_accept_turn(sid) is False
    with pytest.raises(SessionLimit):
        store.append(sid, "第二题", _result(), "demo")
    assert len(store.history(sid)) == 1

    tight = SessionStore(max_session_bytes=300)
    other = tight.create()
    with pytest.raises(SessionLimit):
        tight.append(other, "问" * 1000, _result(), "demo")
    assert tight.history(other) == []
    assert tight.snapshot(other)["turn_count"] == 0

    global_cap = SessionStore(max_total_bytes=300)
    first, second = global_cap.create(), global_cap.create()
    with pytest.raises(SessionLimit):
        global_cap.append(second, "问" * 1000, _result(), "demo")
    assert global_cap.history(first) == []


def test_history_has_only_small_summaries_not_tool_data():
    store = SessionStore()
    sid = store.create()
    result = _result(
        intent="knowledge", routing="model", plan=["knowledge"],
        events=[{"tool": "knowledge", "status": "ok",
                 "data": {"citations": [{"quote": "不应保留的原文"}]}}],
        answer="有据回答")
    store.append(sid, "问题", result, "demo")
    snap = store.snapshot(sid)
    stored = snap["messages"][0]["result"]
    assert "quote" not in str(stored) and "不应保留的原文" not in str(snap)
    assert stored["events"] == [{"tool": "knowledge", "status": "ok"}]
    assert store.history(sid) == [{
        "question": "问题",
        "answer": "上一轮使用本地工具 knowledge；只保留工具名和状态，不发送原文、记录、引用或图片。",
        "kind": "tool", "general": False,
    }]


def test_last_tool_is_cleared_by_general_turn_but_kept_by_context_repeat():
    store = SessionStore()
    sid = store.create()
    tool_turn = {"question": "查询病害记录", "dataset": "demo", "intent": "distress"}
    store.append(sid, "查询病害记录",
                 _result(intent="distress", routing="model", plan=["distress"]), "demo")
    assert store.last_tool(sid) == tool_turn
    store.append(sid, "那是什么病害？", _result(), "demo")
    assert store.last_tool(sid) is None

    store.append(sid, "查询病害记录",
                 _result(intent="distress", routing="model", plan=["distress"]), "demo")
    store.append(sid, "再查一次",
                 _result(intent="distress", routing="context", plan=["distress"]), "demo")
    assert store.last_tool(sid) == tool_turn


def test_safe_history_keeps_multiline_chat_and_marks_unusable_text_without_losing_other_turns():
    from agent.conversation import HISTORY_BOUNDARY, model_history

    def entry(question):
        return {"kind": "chat", "question": question, "answer": "你好。"}

    assert model_history([entry("第一行\n第二行"), entry("<不能作为模型历史的标记>"),
                          entry("后续问题")]) == [
        {"role": "user", "content": "第一行\n第二行"},
        {"role": "assistant", "content": "你好。"},
        {"role": "assistant", "content": HISTORY_BOUNDARY},
        {"role": "user", "content": "后续问题"},
        {"role": "assistant", "content": "你好。"},
    ]
