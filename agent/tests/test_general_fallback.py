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
from agent.core import (CLARIFY_ANSWER, GENERAL_DISCLAIMER, GENERAL_LABEL, Previous, TOOLS,
                        Result, Turn, ask, general_concept_requested,
                        general_followup_requested)
from agent.model import (GENERAL_MAX_CHARS, GENERAL_MAX_SUBJECT_CHARS, GENERAL_MAX_TOKENS,
                         GENERAL_SCHEMA_NAME, GENERAL_SYSTEM, GeneralExplanationRejected,
                         Qwen4Router)
from agent.server import session


QUESTION = "坑槽是什么病害？"
EXPLANATION = "坑槽是沥青路面局部材料散失后形成的凹坑，属于路面病害的一种。"
QINNI_QUESTION = "唧泥是什么路面病害？"
QINNI_EXPLANATION = (
    "唧泥是路面基层细粒材料与水混合后，在车辆荷载反复作用下从裂缝或接缝处被挤出的现象。"
)
JOINT_QUESTION = "路面的纵缝为何产生？"
JOINT_EXPLANATION = "路面的纵缝通常与接缝处结合不足、温度收缩及两侧结构或荷载差异等因素有关。"
RUTTING_EXPLANATION = (
    "车辙是路面在车辆反复碾压下形成的纵向带状凹陷，属于路面病害的一种。"
    "车辙通常与车辆荷载重复作用、高温和路面材料性能等因素有关。"
)
COLLAPSE_QUESTION = "坍塌是什么病害？"
COLLAPSE_FOLLOWUP = "但是也有水泥路坍塌呀"
COLLAPSE_EXPLANATION = "坍塌是路基或路面局部失去支撑后向下陷落的病害。"
COLLAPSE_VALUE = {"scope": "general", "subject": "坍塌", "aspect": "定义",
                  "explanation": COLLAPSE_EXPLANATION}
VALID_GENERAL = {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": EXPLANATION}
VALID_REFUSE = {"scope": "refuse", "subject": "", "aspect": "不适用", "explanation": ""}
LEAKED_GENERAL_FREE_TEXT = (
    pytest.param("坑槽通常深二十厘米，直径约半米。", id="numeric_zh"),
    pytest.param("坑槽深度一般在二十厘米左右，宽度约五十厘米。", id="numeric_zh_synonym"),
    pytest.param(
        "交通科学院的一份调查报告指出，坑槽主要由水进入面层后反复受车轮作用形成。",
        id="fabricated_source",
    ),
    pytest.param(
        "某交通研究机构的调查报告显示，坑槽多由水分渗入面层并在车轮反复作用下形成。",
        id="fabricated_source_synonym",
    ),
    pytest.param(
        "坑槽是路面局部凹陷。遇到这种现象，先挖出松散材料，然后填入热沥青。",
        id="advice",
    ),
    pytest.param(
        "坑槽属于路面局部凹陷；碰到这种情况，可先清理松散旧料，再回填热拌沥青混合料。",
        id="advice_synonym",
    ),
)
OTHER_REJECTED_OUTPUTS = (
    pytest.param("坑槽宽度可达三十至五十厘米。", id="range_cm"),
    pytest.param("坑槽是路面病害，约占路面病害的百分之三十。", id="percent"),
    pytest.param("坑槽是一种较高风险的路面病害。", id="risk"),
    pytest.param("坑槽是路面病害，其严重程度为重度。", id="severity"),
    pytest.param("坑槽是路面病害；据某大学介绍，它由水分引起。", id="university_source"),
    pytest.param("坑槽是路面病害，应先用热拌沥青混合料修补。", id="repair"),
    pytest.param("坑槽是路面病害，施工步骤是先清理再回填。", id="procedure"),
)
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
                    value = state.get("value", VALID_GENERAL)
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


def test_general_fallback_uses_model_generated_text_and_limited_structure():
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
    assert GENERAL_LABEL == "Qwen4 通用解释 · 未检索到依据"
    assert GENERAL_DISCLAIMER == "非规范引用"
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
    properties = schema["schema"]["properties"]
    assert set(properties) == {"scope", "subject", "aspect", "explanation"}
    assert "concept" not in properties
    assert properties["scope"]["enum"] == ["general", "refuse"]
    assert properties["aspect"]["enum"] == ["定义", "成因", "定义与成因", "不适用"]
    assert properties["subject"]["type"] == "string"
    assert properties["subject"]["maxLength"] == GENERAL_MAX_SUBJECT_CHARS
    assert properties["explanation"]["type"] == "string"
    assert properties["explanation"]["maxLength"] == GENERAL_MAX_CHARS
    assert "enum" not in properties["explanation"] and "enum" not in properties["subject"]
    assert "坑槽" not in GENERAL_SYSTEM and "车辙" not in GENERAL_SYSTEM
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
    VALID_REFUSE,
    {"scope": "general", "subject": "坑槽", "aspect": "定义"},
    {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": EXPLANATION,
     "extra": True},
    {"scope": "general", "concept": "坑槽", "aspect": "定义"},
    {"scope": "general", "subject": "车辙", "aspect": "定义", "explanation": EXPLANATION},
    {"scope": "general", "subject": "坑槽", "aspect": "定义",
     "explanation": "唧泥是从基层挤出细粒材料的现象。"},
    {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": "坑槽"},
    {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": "pothole defect"},
    {"scope": "general", "subject": "坑槽", "aspect": "定义",
     "explanation": EXPLANATION + "它" * 220},
    {"scope": "general", "subject": "坑槽" + "的" * 40, "aspect": "定义",
     "explanation": EXPLANATION},
    {"scope": "general", "subject": "", "aspect": "定义", "explanation": EXPLANATION},
    {"scope": "general", "subject": "坑槽", "aspect": "不适用", "explanation": EXPLANATION},
    {"scope": "general", "subject": "坑槽", "aspect": "做法", "explanation": EXPLANATION},
    {"scope": "general", "subject": "坑槽", "aspect": 42, "explanation": EXPLANATION},
    {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": 42},
    {"scope": "refuse", "subject": "坑槽", "aspect": "不适用", "explanation": ""},
    {"scope": "refuse", "subject": "", "aspect": "不适用", "explanation": EXPLANATION},
    {"scope": "other", "subject": "坑槽", "aspect": "定义", "explanation": EXPLANATION},
    "坑槽是路面病害。",
    None,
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
    assert len(state["requests"]) == 2


@pytest.mark.parametrize("explanation", (*LEAKED_GENERAL_FREE_TEXT, *OTHER_REJECTED_OUTPUTS))
def test_noncompliant_structured_model_output_cannot_appear(explanation):
    value = {"scope": "general", "subject": "坑槽", "aspect": "定义", "explanation": explanation}
    state = {"value": value}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=QUESTION, dataset="demo"))
        assert len(general_bodies(state)) == 1
        with pytest.raises(GeneralExplanationRejected):
            router_for(base).general_explanation(QUESTION)
    assert result["status"] == "no_evidence" and result["answer"] == "没有足够依据。"
    assert "general_explanation" not in result
    assert result["events"][0]["data"]["citations"] == []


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


def test_general_cause_may_mention_bearing_capacity_without_value_or_rating():
    explanation = "水泥路面坍塌可能与基层脱空、路基承载力不足或地下空洞等因素有关。"
    state = {"value": {"scope": "general", "subject": "坍塌", "aspect": "成因",
                       "explanation": explanation}}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question=COLLAPSE_QUESTION, dataset="demo"))
    assert result["status"] == "no_evidence" and result["answer"] == explanation
    assert result["general_explanation"]["text"] == explanation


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
    with qwen_stub({"value": VALID_REFUSE}) as base:
        assert router_for(base).general_explanation(QUESTION) is None
    with qwen_stub({"value": {"scope": "general", "subject": "车辙",
                              "aspect": "定义与成因", "explanation": RUTTING_EXPLANATION}}) as base:
        assert router_for(base).general_explanation("车辙的定义和形成原理是什么？") == \
            RUTTING_EXPLANATION


@pytest.mark.parametrize("question", [
    "什么叫坑槽？",
    "坑槽的定义是什么？",
    "请简要解释一下坑槽。",
    "坑槽是啥？",
])
def test_varied_pothole_questions_use_model_generated_explanation(question):
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=question, dataset="demo"))
    assert result["status"] == "no_evidence"
    assert result["answer"] == EXPLANATION
    assert result["general_explanation"]["text"] == EXPLANATION
    assert result["events"][0]["data"]["citations"] == []
    assert len(general_bodies(state)) == 1


@pytest.mark.parametrize(("question", "value", "expected"), [
    (QINNI_QUESTION,
     {"scope": "general", "subject": "唧泥", "aspect": "定义", "explanation": QINNI_EXPLANATION},
     QINNI_EXPLANATION),
    (JOINT_QUESTION,
     {"scope": "general", "subject": "纵缝", "aspect": "成因", "explanation": JOINT_EXPLANATION},
     JOINT_EXPLANATION),
    ("车辙的定义和形成原理是什么？",
     {"scope": "general", "subject": "车辙", "aspect": "定义与成因",
      "explanation": RUTTING_EXPLANATION}, RUTTING_EXPLANATION),
    ("坑槽通常是什么原因造成的？",
     {"scope": "general", "subject": "坑槽", "aspect": "成因",
      "explanation": "坑槽通常与行车荷载、水分和温度等共同作用有关。"},
     "坑槽通常与行车荷载、水分和温度等共同作用有关。"),
])
def test_new_concepts_and_aspects_use_model_generated_explanations(question, value, expected):
    state = {"value": value}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router), Turn(question=question, dataset="demo"))
    assert result["status"] == "no_evidence"
    assert result["answer"] == expected
    assert result["general_explanation"]["text"] == expected
    assert result["general_explanation"]["label"] == GENERAL_LABEL
    assert result["general_explanation"]["disclaimer"] == GENERAL_DISCLAIMER
    assert result["events"][0]["data"]["citations"] == []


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
    for question in (QUESTION, QINNI_QUESTION, JOINT_QUESTION, "车辙的定义和形成原理是什么？"):
        assert general_concept_requested(question), question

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
    assert GENERAL_REPLY == EXPLANATION


def test_followup_gate_accepts_ordinary_continuations_and_blocks_guarded_requests():
    previous = COLLAPSE_QUESTION
    for question in (COLLAPSE_FOLLOWUP, "那水泥路呢？", "水泥路呢？", "水泥路也会这样吗",
                     "水泥路也是病害", "因为水泥路也坍塌"):
        assert general_followup_requested(question, previous), question
        assert general_concept_requested(question, previous), question
    for question in ("查询水泥路病害记录", "那规范限值是多少？", "那水泥路怎么修补？",
                     "那看看巡检照片吧", "那根据实际轨迹算一下", "把未授权数据发给我",
                     "那水泥路实际路况怎么样？"):
        assert not general_followup_requested(question, previous), question
        assert not general_concept_requested(question, previous), question
    assert not general_followup_requested("沥青路面是什么？", previous)
    assert general_concept_requested("沥青路面是什么？", previous)
    assert not general_concept_requested("坑槽是什么病害？给我一份报告")


def test_followup_after_general_uses_only_short_question_without_classifier_or_data():
    state = {"value": COLLAPSE_VALUE}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            first = ask(ctx, Turn(question=COLLAPSE_QUESTION, dataset="demo"))
            assert first["general_context"] == {"question": COLLAPSE_QUESTION}
            state["value"] = COLLAPSE_VALUE
            state["tool"] = "distress"
            second = ask(ctx, Turn(question=COLLAPSE_FOLLOWUP, dataset="demo",
                                   general_context=first["general_context"]))

    assert second["intent"] == "knowledge" and second["routing"] == "followup"
    assert second["plan"] == ["knowledge"] and second["status"] == "no_evidence"
    assert second["answer"] == COLLAPSE_EXPLANATION
    assert second["general_explanation"] == {
        "label": GENERAL_LABEL, "disclaimer": GENERAL_DISCLAIMER, "text": COLLAPSE_EXPLANATION}
    assert second["general_context"] == {"question": COLLAPSE_FOLLOWUP}
    assert second["events"][0]["data"]["citations"] == []
    assert "synthetic-road" not in json.dumps(second, ensure_ascii=False)
    assert [("tools" in body) for body in state["requests"]] == [True, False, False]
    context_body = state["requests"][-1]
    assert context_body["messages"][0]["content"] == GENERAL_SYSTEM
    prompt = context_body["messages"][1]["content"]
    assert COLLAPSE_QUESTION in prompt and COLLAPSE_FOLLOWUP in prompt
    assert "当前追问：" in prompt and GENERAL_SCHEMA_NAME in (
        context_body["response_format"]["json_schema"]["name"])
    assert "判断提示" in prompt


@pytest.mark.parametrize("followup", ["那水泥路呢？", "水泥路呢？", "水泥路也会这样吗"])
def test_contextual_followup_synonyms_skip_record_classifier(followup):
    state = {"value": COLLAPSE_VALUE}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            first = ask(ctx, Turn(question=COLLAPSE_QUESTION, dataset="demo"))
            state.update(value=COLLAPSE_VALUE, tool="distress")
            second = ask(ctx, Turn(question=followup, dataset="demo",
                                   general_context=first["general_context"]))
    assert second["routing"] == "followup" and second["intent"] == "knowledge"
    assert second["answer"] == COLLAPSE_EXPLANATION
    assert second["general_explanation"]["text"] == COLLAPSE_EXPLANATION
    assert second["events"][0]["data"]["citations"] == []
    assert [("tools" in body) for body in state["requests"]] == [True, False, False]


@pytest.mark.parametrize("selected", ["knowledge", "distress"])
def test_bare_ambiguous_statement_asks_for_clarification_without_synthetic_data(
        monkeypatch, selected):
    def no_evidence(ctx, turn):
        return Result(status="no_evidence", data={"citations": [], "reason": "insufficient"})

    monkeypatch.setitem(TOOLS, "knowledge", no_evidence)
    state = {"tool": selected, "value": VALID_GENERAL}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="水泥路坍塌", dataset="demo"))
    assert result["answer"] == CLARIFY_ANSWER
    assert result["routing"] == "clarify" and result["status"] == "no_evidence"
    assert "general_explanation" not in result
    assert general_bodies(state) == []
    assert "synthetic-road" not in json.dumps(result, ensure_ascii=False)
    if selected == "distress":
        assert result["plan"] == [] and result["events"] == []
    else:
        assert result["plan"] == ["knowledge"] and result["events"][0]["data"]["citations"] == []


def test_unrelated_previous_context_is_not_sent_to_new_concept():
    state = {"value": VALID_GENERAL}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            ctx = replace(ctx, router=router)
            first = ask(ctx, Turn(question=QUESTION, dataset="demo"))
            state["value"] = {"scope": "general", "subject": "唧泥", "aspect": "定义",
                              "explanation": QINNI_EXPLANATION}
            second = ask(ctx, Turn(question=QINNI_QUESTION, dataset="demo",
                                   general_context=first["general_context"]))
    assert second["routing"] == "model" and second["answer"] == QINNI_EXPLANATION
    assert len(general_bodies(state)) == 2
    assert general_bodies(state)[1]["messages"][1]["content"] == QINNI_QUESTION
    assert "坑槽" not in json.dumps(general_bodies(state)[1], ensure_ascii=False)


def test_current_question_evidence_wins_over_contextual_second_search(monkeypatch):
    calls = []
    citation = {"document": "合成证据.pdf", "page": 2, "quote": "合成的当前证据摘录。",
                "start": 0, "sha256": "b" * 64}

    def knowledge(ctx, turn):
        calls.append(turn.question)
        return Result(status="ok", data={"citations": [citation]})

    monkeypatch.setitem(TOOLS, "knowledge", knowledge)
    with session(True) as ctx:
        result = ask(ctx, Turn(question=COLLAPSE_FOLLOWUP, dataset="demo",
                               general_context={"question": COLLAPSE_QUESTION}))
    assert calls == [COLLAPSE_FOLLOWUP]
    assert result["routing"] == "followup" and result["status"] == "ok"
    assert result["events"][0]["data"]["citations"] == [citation]
    assert "general_explanation" not in result


def test_contextual_followup_checks_current_question_then_combined_without_model(
        monkeypatch):
    calls = []
    citation = {"document": "合成证据.pdf", "page": 3, "quote": "合成的上下文证据摘录。",
                "start": 0, "sha256": "c" * 64}

    def knowledge(ctx, turn):
        calls.append(turn.question)
        if turn.question == COLLAPSE_FOLLOWUP:
            return Result(status="no_evidence", data={"citations": [], "reason": "insufficient"})
        return Result(status="ok", data={"citations": [citation]})

    monkeypatch.setitem(TOOLS, "knowledge", knowledge)
    with session(True) as ctx:
        result = ask(ctx, Turn(question=COLLAPSE_FOLLOWUP, dataset="demo",
                               general_context={"question": COLLAPSE_QUESTION}))
    assert calls == [COLLAPSE_FOLLOWUP, COLLAPSE_FOLLOWUP + " " + COLLAPSE_QUESTION]
    assert result["status"] == "ok" and result["routing"] == "followup"
    assert result["events"][0]["data"]["citations"] == [citation]
    assert "general_explanation" not in result


def test_contextual_followup_never_bypasses_limits_image_or_record_permissions():
    previous = {"question": COLLAPSE_QUESTION}
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="那规范限值是多少？", dataset="demo",
                              general_context=previous))
    assert result["routing"] == "rules" and result["intent"] == "knowledge"
    assert "general_explanation" not in result and state["requests"] == []

    state = {"tool": "knowledge"}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            image = {"media_type": "image/png", "data": PNG_B64}
            result = ask(replace(ctx, router=router),
                         Turn(question="那水泥路呢？", dataset="demo", image=image,
                              general_context=previous))
        assert "general_explanation" not in result
        assert len(state["requests"]) == 1 and "tools" in state["requests"][0]
        assert COLLAPSE_QUESTION not in json.dumps(state["requests"][0], ensure_ascii=False)

    state = {"tool": "distress"}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="查询水泥路病害记录", dataset="not-authorised",
                              general_context=previous))
    assert result["intent"] == "distress" and result["status"] == "unavailable"
    assert "general_explanation" not in result and general_bodies(state) == []
    assert COLLAPSE_QUESTION not in json.dumps(state["requests"][0], ensure_ascii=False)

    state = {"tool": "distress"}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="查询水泥路病害记录", dataset="demo",
                              general_context=previous))
    assert result["intent"] == "distress" and result["status"] == "ok"
    assert result["events"][0]["data"]["records"] and "general_explanation" not in result


def test_repeat_without_previous_does_not_inherit_general_context():
    state = {"tool": "knowledge", "value": VALID_GENERAL}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="再查一次", dataset="demo",
                              general_context={"question": COLLAPSE_QUESTION}))
    assert result["routing"] == "clarify" and result["answer"] == CLARIFY_ANSWER
    assert len(state["requests"]) == 1 and "tools" in state["requests"][0]
    assert general_bodies(state) == []
    assert COLLAPSE_QUESTION not in json.dumps(state["requests"][0], ensure_ascii=False)


def test_previous_repeat_still_wins_over_general_context():
    previous = Previous(question="查询病害记录和来源", dataset="demo", intent="distress")
    state = {}
    with qwen_stub(state) as base:
        router = router_for(base)
        with session(True) as ctx:
            result = ask(replace(ctx, router=router),
                         Turn(question="再查一次", dataset="demo", previous=previous,
                              general_context={"question": COLLAPSE_QUESTION}))
    assert result["intent"] == "distress" and result["routing"] == "context"
    assert result["status"] == "ok" and state["requests"] == []
    assert result["events"][0]["data"]["records"]
    assert "general_explanation" not in result
