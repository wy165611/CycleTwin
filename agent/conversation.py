"""Bounded in-memory conversation sessions for the single-user localhost service.

No cookies, files, prompts, model responses or keys are logged by this module.
Restarting the process loses every session by design.
"""
from copy import deepcopy
import json
import secrets
import threading
import time

SESSION_TTL_SECONDS = 1800
MAX_SESSIONS = 32
MAX_SESSION_TURNS = 20
MAX_SESSION_BYTES = 250_000
MAX_TOTAL_BYTES = 4_000_000
TURN_RESULT_RESERVE_BYTES = 16_384
HISTORY_QUESTION_CHARS = 120
MODEL_HISTORY_MESSAGES = 4
MODEL_HISTORY_ANSWER_CHARS = 600
TOOL_INTENTS = frozenset({"knowledge", "distress", "cycling", "draft", "risk",
                          "simulation", "optimization"})


class SessionLimit(ValueError):
    """A bounded session resource would be exceeded."""


class SessionStore:
    def __init__(self, ttl_seconds=SESSION_TTL_SECONDS, max_sessions=MAX_SESSIONS,
                 max_turns=MAX_SESSION_TURNS, max_session_bytes=MAX_SESSION_BYTES,
                 max_total_bytes=MAX_TOTAL_BYTES, clock=time.monotonic):
        self.ttl_seconds = ttl_seconds
        self.max_sessions = max_sessions
        self.max_turns = max_turns
        self.max_session_bytes = max_session_bytes
        self.max_total_bytes = max_total_bytes
        self.clock = clock
        self._sessions = {}
        self._bytes = 0
        self._lock = threading.RLock()

    def _expire_locked(self):
        now = self.clock()
        for sid in list(self._sessions):
            if now - self._sessions[sid]["touched"] >= self.ttl_seconds:
                self._drop_locked(sid)

    def _drop_locked(self, sid):
        record = self._sessions.pop(sid, None)
        if record is not None:
            self._bytes -= record["bytes"]

    def _get_locked(self, sid):
        self._expire_locked()
        if not isinstance(sid, str) or sid not in self._sessions:
            return None
        self._sessions[sid]["touched"] = self.clock()
        return self._sessions[sid]

    def create(self):
        with self._lock:
            self._expire_locked()
            if len(self._sessions) >= self.max_sessions:
                raise SessionLimit("too many sessions")
            while True:
                sid = secrets.token_urlsafe(24)
                if sid not in self._sessions:
                    break
            now = self.clock()
            self._sessions[sid] = {"created": now, "touched": now, "entries": [],
                                    "last_tool": None, "bytes": 0}
            return sid

    def clear(self, sid):
        with self._lock:
            self._expire_locked()
            existed = sid in self._sessions
            self._drop_locked(sid)
            return existed

    def exists(self, sid):
        with self._lock:
            return self._get_locked(sid) is not None

    def history(self, sid):
        """Return every validated short entry; the caller reserves the full 16K budget."""
        with self._lock:
            record = self._get_locked(sid)
            if record is None:
                return None
            return deepcopy([entry["history"] for entry in record["entries"]])

    def last_tool(self, sid):
        with self._lock:
            record = self._get_locked(sid)
            if record is None:
                return None
            return deepcopy(record["last_tool"])

    def snapshot(self, sid):
        with self._lock:
            record = self._get_locked(sid)
            if record is None:
                return None
            return {
                "session_id": sid,
                "messages": [{"question": entry["question"],
                              "result": deepcopy(entry["result"])}
                             for entry in record["entries"]],
                "turn_count": len(record["entries"]),
                "max_turns": self.max_turns,
                "ttl_seconds": self.ttl_seconds,
            }

    def can_accept_turn(self, sid):
        with self._lock:
            record = self._get_locked(sid)
            if record is None:
                return False
            return (len(record["entries"]) < self.max_turns
                    and record["bytes"] + TURN_RESULT_RESERVE_BYTES <= self.max_session_bytes
                    and self._bytes + TURN_RESULT_RESERVE_BYTES <= self.max_total_bytes)

    def append(self, sid, question, result, dataset):
        with self._lock:
            record = self._get_locked(sid)
            if record is None:
                raise KeyError("session")
            if len(record["entries"]) >= self.max_turns:
                raise SessionLimit("turn limit")
            entry = history_entry(question, result)
            stored = {"question": question, "result": display_result(result), "history": entry}
            size = len(json.dumps(stored, ensure_ascii=False, separators=(",", ":")).encode())
            if (record["bytes"] + size > self.max_session_bytes
                    or self._bytes + size > self.max_total_bytes):
                raise SessionLimit("memory limit")
            record["entries"].append(stored)
            record["bytes"] += size
            self._bytes += size
            record["touched"] = self.clock()
            # "再查一次" continues the previous successful tool task. Every other
            # turn either replaces or clears that single short-lived fallback.
            if result.get("routing") != "context":
                if (result.get("status") == "ok"
                        and result.get("intent") in TOOL_INTENTS
                        and result.get("plan")):
                    record["last_tool"] = {"question": question, "dataset": dataset,
                                           "intent": result["intent"]}
                else:
                    record["last_tool"] = None
            return True


def history_entry(question, result):
    """Build the small, model-facing summary; never copy citations or tool records."""
    intent = result.get("intent")
    routing = result.get("routing")
    short_question = question[:HISTORY_QUESTION_CHARS]
    if result.get("general_explanation"):
        return {"question": short_question, "answer": result.get("answer", ""),
                "kind": "chat", "general": True}
    if routing == "chat" or intent == "chat":
        return {"question": short_question, "answer": result.get("answer", ""),
                "kind": "chat", "general": bool(result.get("general_explanation"))}
    if routing == "clarify":
        return {"question": short_question, "answer": result.get("answer", ""),
                "kind": "clarify", "general": False}
    if intent == "image_observation":
        return {"question": short_question,
                "answer": "上一轮是图片观察；图片和观察结果不进入聊天上下文。",
                "kind": "image", "general": False}
    plan = result.get("plan") or []
    if plan:
        summary = "上一轮使用本地工具 " + "/".join(str(item) for item in plan)
        summary += "；只保留工具名和状态，不发送原文、记录、引用或图片。"
        return {"question": short_question, "answer": summary, "kind": "tool", "general": False}
    return {"question": short_question, "answer": "上一轮未生成可引用的回答。",
            "kind": "other", "general": False}


def model_history(history):
    """Return only the trailing short chat Q&A, bounded and without tool output.

    Tool summaries, clarifications and any earlier turns before a non-chat turn
    are deliberately excluded: they are neither conversational context nor
    evidence for the current request.
    """
    if not isinstance(history, (list, tuple)):
        return []
    messages = []
    for entry in reversed(history):
        if not isinstance(entry, dict) or entry.get("kind") != "chat":
            break
        question = entry.get("question")
        answer = entry.get("answer")
        if (not isinstance(question, str) or not isinstance(answer, str)
                or not question or not answer):
            break
        pair = [{"role": "user", "content": question[:HISTORY_QUESTION_CHARS]},
                {"role": "assistant", "content": answer[:MODEL_HISTORY_ANSWER_CHARS]}]
        messages = pair + messages
        if len(messages) >= MODEL_HISTORY_MESSAGES:
            break
    return messages[-MODEL_HISTORY_MESSAGES:]


def display_result(result):
    """Keep only short display fields; never retain quotes, tool data or images."""
    general = result.get("general_explanation")
    if isinstance(general, dict):
        general = {key: str(general[key]) for key in ("label", "disclaimer", "text")
                   if isinstance(general.get(key), str)}
    events = [{"tool": event.get("tool"), "status": event.get("status")}
              for event in result.get("events") or []
              if isinstance(event, dict)]
    shown = {
        "intent": result.get("intent"),
        "routing": result.get("routing"),
        "plan": list(result.get("plan") or []),
        "events": events,
        "status": result.get("status"),
        "answer": result.get("answer", ""),
        "history_only": True,
    }
    if general:
        shown["general_explanation"] = general
    return shown
