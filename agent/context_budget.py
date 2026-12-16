"""Conservative per-turn context accounting for the local Qwen4 session service.

The budget is always an estimate: Qwen4 tokenizer counts are used when the
already-running loopback server offers its tokenizer endpoint, otherwise a
deliberately conservative UTF-8 byte-based upper estimate is used. No estimate
is presented as exact.
"""
import json

from .conversation import model_history, safe_history_text
from .model import (
    CHAT_MAX_TOKENS, CLASSIFY_SYSTEM, GENERAL_CONTEXT_MAX_CHARS,
    OBSERVATION_SCHEMA, OBSERVATION_SYSTEM, QWEN4_MAX_QUESTION_CHARS,
    QWEN4_MAX_TOKENS, Qwen4Router, chat_request_body, general_request_body,
    qwen4_tools,
)

CONTEXT_WINDOW_TOKENS = 16384
CONTEXT_NEAR_FULL_RATIO = 0.80
CONTEXT_SAFETY_MARGIN = 128
IMAGE_CONTEXT_TOKENS = 4096
CONTEXT_OUTPUT_RESERVE = CHAT_MAX_TOKENS


def _serialize(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _char_upper_bound(text):
    # A byte-level BPE tokenizer cannot emit more ordinary tokens than bytes in
    # the input. Add a small allowance for template scaffolding.
    return len(text.encode("utf-8")) + 16


def _history_messages(history):
    return model_history(history)


def _probe_bodies(history, question, has_image, *, disable_thinking=True, classify_thinking=True):
    past = _history_messages(history)
    prompt = question[:QWEN4_MAX_QUESTION_CHARS]
    general_body, _ = general_request_body(question, past, disable_thinking=disable_thinking)
    classify_body = {
        "max_tokens": QWEN4_MAX_TOKENS,
        "messages": [{"role": "system", "content": CLASSIFY_SYSTEM}, *past,
                     {"role": "user", "content": prompt}],
        "tools": qwen4_tools(), "tool_choice": "required", "parallel_tool_calls": False,
    }
    if not classify_thinking:
        classify_body["chat_template_kwargs"] = {"enable_thinking": False}
    result = [
        chat_request_body(question, past, disable_thinking=disable_thinking),
        classify_body,
        general_body,
    ]
    if history and not has_image:
        last = history[-1]
        if (isinstance(last, dict) and last.get("kind") == "chat" and last.get("general") is True
                and safe_history_text(last.get("question"))
                and len(last["question"]) <= GENERAL_CONTEXT_MAX_CHARS
                and safe_history_text(last.get("answer"))):
            contextual_body, _ = general_request_body(
                question, past, context=last["question"], context_answer=last["answer"],
                disable_thinking=disable_thinking)
            if contextual_body != general_body:
                result.append(contextual_body)
    if has_image:
        result.append({
            "max_tokens": 220,
            "messages": [
                {"role": "system", "content": OBSERVATION_SYSTEM},
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,"}},
                ]},
            ],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "image_observation", "strict": True, "schema": OBSERVATION_SCHEMA}},
        })
    return result


def measure_context(router, history, question, has_image=False):
    """Return a conservative used-token estimate, including the upcoming turn."""
    kwargs = ({"disable_thinking": router.disable_thinking,
               "classify_thinking": router.classify_thinking}
              if isinstance(router, Qwen4Router) else {})
    bodies = [_serialize(body) for body in _probe_bodies(history, question, has_image, **kwargs)]
    counts = []
    source = "conservative_estimate"
    if isinstance(router, Qwen4Router):
        counted = []
        for body in bodies:
            value = router.count_tokens(body)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                counted = []
                break
            counted.append(value)
        if counted:
            counts = counted
            source = "qwen4_tokenizer_estimate"
    if not counts:
        counts = [_char_upper_bound(body) for body in bodies]
    used = (max(counts) + CONTEXT_OUTPUT_RESERVE + CONTEXT_SAFETY_MARGIN
            + (IMAGE_CONTEXT_TOKENS if has_image else 0))
    limit = CONTEXT_WINDOW_TOKENS
    near = used >= int(limit * CONTEXT_NEAR_FULL_RATIO)
    allowed = used <= limit
    if allowed:
        message = ("上下文接近上限，请点「新会话」开始新对话。旧会话不会被截断或清空。"
                   if near else "")
    else:
        message = "会话上下文超出预算上限，本轮未发送给模型。请点「新会话」；旧会话不会被截断或清空。"
    return {"used_tokens": used, "limit_tokens": limit, "near_full": near,
            "allowed": allowed, "source": source, "message": message}
