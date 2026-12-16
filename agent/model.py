"""Server-side text completion, used only for optional intent classification. No tool parameters or sources come from an LLM."""
from typing import Literal, Protocol

import json

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter, field_validator, model_validator

Intent = Literal["knowledge", "distress", "cycling", "risk", "simulation", "optimization", "draft"]
INTENTS = TypeAdapter(Intent)
# One short question and a small output budget fit a 1024-token context; no history is sent.
MAX_CLASSIFY_CHARS = 240
CLASSIFY_MAX_TOKENS = 24
QWEN4_MAX_QUESTION_CHARS = 500
QWEN4_MAX_TOKENS = 64
GENERAL_MAX_TOKENS = 256
GENERAL_MAX_CHARS = 240
GENERAL_SCHEMA_NAME = "general_concept_explanation"
TOOL_DESCRIPTIONS = {
    "knowledge": "retrieve a local document quote with page and character offset",
    "distress": "query authorized synthetic or local road distress records",
    "cycling": "compute local anonymous cycling statistics",
    "draft": "compose a local draft from the registered read-only tools",
    "risk": "select the reserved risk task; returns not implemented without data",
    "simulation": "select the reserved simulation task; returns not implemented without data",
    "optimization": "select the reserved optimization task; returns not implemented without data",
}


class Router(Protocol):
    def classify(self, question: str) -> Intent: ...


class CompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    system: str = Field(min_length=1, max_length=256)
    prompt: str = Field(min_length=1, max_length=256)
    max_tokens: int = Field(default=256, gt=0, le=1024)


class TextCompletion(Protocol):
    def complete(self, request: CompletionRequest) -> str: ...


def classify_with(client: TextCompletion, question: str) -> Intent:
    request = CompletionRequest(
        system="Return only one intent: " + ", ".join(INTENTS.json_schema()["enum"]),
        prompt=question[:MAX_CLASSIFY_CHARS], max_tokens=CLASSIFY_MAX_TOKENS,
    )
    return INTENTS.validate_python(client.complete(request).strip())


def valid_model_url(base_url: str) -> bool:
    url = httpx.URL(base_url)
    local = url.host in {"localhost", "127.0.0.1", "::1"}
    return ((url.scheme == "https" or (local and url.scheme == "http"))
            and bool(url.host) and not url.userinfo and not url.query and not url.fragment)


def valid_loopback_v1_url(base_url: str) -> bool:
    try:
        url = httpx.URL(base_url)
    except Exception:
        return False
    return (url.scheme == "http" and url.host == "127.0.0.1"
            and isinstance(url.port, int) and 1024 <= url.port <= 65535
            and url.path.rstrip("/") == "/v1"
            and not url.userinfo and not url.query and not url.fragment)


class Compatible(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    model: str = Field(min_length=1)
    api_key: SecretStr
    timeout: float = Field(gt=0, le=120)
    disable_thinking: bool = False

    @field_validator("base_url")
    @classmethod
    def check_base_url(cls, value):
        if not valid_model_url(value):
            raise ValueError("invalid model URL")
        return value

    def classify(self, question: str) -> Intent:
        return classify_with(self, question)

    def complete(self, request: CompletionRequest) -> str:
        body = {
            "max_tokens": request.max_tokens,
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
        }
        if self.disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        response = self.post(body)
        return self.text(response)

    def post(self, body: dict) -> httpx.Response:
        if not valid_model_url(self.base_url):
            raise ValueError("invalid model URL")
        response = httpx.post(self.base_url.rstrip("/") + "/chat/completions",
                              headers={"Authorization": "Bearer " + self.api_key.get_secret_value()},
                              json={"model": self.model, "temperature": 0, **body},
                              timeout=self.timeout, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        return response

    @staticmethod
    def text(response: httpx.Response) -> str:
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ValueError("invalid completion response") from None
        if not isinstance(content, str) or not content.strip():
            raise ValueError("invalid completion text")
        return content


class RejectedCall(ValueError):
    """No local task may run on an invalid function proposal."""


class UnreliableObservation(ValueError):
    """The model did not return a valid bounded image observation."""


class GeneralExplanationRejected(ValueError):
    """The model did not return a valid bounded general explanation."""


OBSERVATION_LABELS = ("疑似可见裂纹", "未见明显裂纹", "无法判断")
OBSERVATION_VISIBILITY = ("清晰路表", "模糊", "非道路", "无法辨认")
OBSERVATION_TEXTURE = ("均匀平整", "颗粒状", "斑驳粗糙", "看不清", "不适用")
OBSERVATION_SCHEMA = {
    "type": "object",
    "properties": {
        "surface_visibility": {"type": "string", "enum": list(OBSERVATION_VISIBILITY)},
        "surface_texture": {"type": "string", "enum": list(OBSERVATION_TEXTURE)},
        "continuous_crack": {"type": "string", "enum": list(OBSERVATION_LABELS)},
    },
    "required": ["surface_visibility", "surface_texture", "continuous_crack"],
    "additionalProperties": False,
}
OBSERVATION_SYSTEM = (
    "你是 CycleTwin 的图片观察辅助（不是检测或量测）。只根据当前图片输出中文 JSON，字段 "
    "surface_visibility、surface_texture、continuous_crack。\n"
    "- surface_visibility 只能选：清晰路表 / 模糊 / 非道路 / 无法辨认。\n"
    "- surface_texture 只能选：均匀平整 / 颗粒状 / 斑驳粗糙 / 看不清 / 不适用。\n"
    "- continuous_crack 只能选：疑似可见裂纹 / 未见明显裂纹 / 无法判断。\n"
    "- 判定：\n"
    "  * 图片呈现清晰道路/路面（包括合成灰色路面、颗粒纹理或道路示意图）：可见连续深色裂纹线 "
    "-> 疑似可见裂纹；未见明显连续裂纹 -> 未见明显裂纹；并按可见纹理选均匀平整/颗粒状/斑驳粗糙。\n"
    "  * 图片严重模糊 -> surface_visibility=模糊，surface_texture=看不清，"
    "continuous_crack=无法判断。\n"
    "  * 彩色色块/文字/人物等非道路内容 -> surface_visibility=非道路，surface_texture=不适用，"
    "continuous_crack=无法判断。\n"
    "  * 无法辨认是否道路或路表 -> surface_visibility=无法辨认，surface_texture=看不清，"
    "continuous_crack=无法判断。\n"
    "- 不要因为图片是合成图或示意图就判为无法判断；只要可见路面纹理或裂纹就按可见内容判断。\n"
    "- 不查询道路记录；不估算或描述宽度/深度/长度等尺寸；不输出严重度、风险、施工或养护结论。"
)

GENERAL_CONCEPTS = {
    "坑槽": (
        "坑槽是沥青路面局部材料散失后形成的凹坑，属于路面病害的一种。",
        "坑槽通常与行车荷载、水分和温度等共同作用有关。",
    ),
    "车辙": (
        "车辙是路面在车辆反复碾压下形成的纵向带状凹陷，属于路面病害的一种。",
        "车辙通常与车辆荷载重复作用、高温和路面材料性能等因素有关。",
    ),
    "裂缝": (
        "裂缝是路面出现的线状开裂，属于路面病害的一种。",
        "裂缝可能与温度变化、荷载作用和材料老化等因素有关。",
    ),
    "沉陷": (
        "沉陷是路面局部或较大范围向下凹陷的现象，属于路面病害的一种。",
        "沉陷可能与路基压实不足、水分作用和荷载等因素有关。",
    ),
    "松散": (
        "松散是路面表层材料逐渐脱落的现象，属于路面病害的一种。",
        "松散可能与材料老化、黏结不足和车辆荷载等因素有关。",
    ),
    "泛油": (
        "泛油是沥青路面表面沥青向上析出的现象，属于路面病害的一种。",
        "泛油可能与沥青用量偏高、高温和车辆荷载等因素有关。",
    ),
    "路面病害": (
        "路面病害是道路路面在使用过程中出现的各种损坏现象的总称。",
        "路面病害通常与荷载、环境和材料性能等多种因素有关。",
    ),
    "水损害": (
        "水损害是水分进入路面结构后造成路面性能下降的现象。",
        "水损害通常与水分渗入、荷载作用和材料性能等因素有关。",
    ),
    "沥青路面": (
        "沥青路面是以沥青材料作为结合料铺筑的路面。",
        "沥青路面的性能通常与沥青、集料和材料组成等因素有关。",
    ),
    "水泥混凝土路面": (
        "水泥混凝土路面是以水泥混凝土作为面层的路面。",
        "水泥混凝土路面的性能通常与材料组成、温度和荷载等因素有关。",
    ),
}
GENERAL_ASPECTS = ("定义", "成因", "定义与成因", "不适用")
GENERAL_CONCEPT_ENUM = (*GENERAL_CONCEPTS, "不适用")


def general_answer(concept: str, aspect: str) -> str | None:
    """Return text built only from a validated local enum, never model prose."""
    fields = GENERAL_CONCEPTS.get(concept)
    if fields is None:
        return None
    definition, cause = fields
    if aspect == "定义":
        return definition
    if aspect == "成因":
        return cause
    if aspect == "定义与成因":
        return definition + cause
    return None


GENERAL_SYSTEM = (
    "你是 CycleTwin 的通用概念解释兜底：本地知识库没有检索到依据。"
    "只有当整条问题明确只问通用概念的定义或成因，并且不涉及规范条文或具体标准值、"
    "施工/修补/养护建议、具体路段的养护等级或风险、实际轨迹或数据、图片视频观察，"
    "也没有把这些和概念问题混在一起时，才把 scope 设为 general。"
    "任何含糊、混合或涉及具体对象/数值/操作的问题，以及比较、分类、来源、具体数值"
    "或其他没有安全枚举属性的问题，都把 scope 设为 refuse。"
    "只输出 JSON，严格包含 scope、concept、aspect 三个字段。"
    "scope=general 时，concept 必须是问题所问的主体概念，只能选："
    f"{'、'.join(GENERAL_CONCEPTS)}；"
    "aspect 只能选：定义（是什么/定义/含义）、成因（为什么/成因/原理）、"
    "定义与成因（两者都问）。不得返回自由文本、解释段落或额外字段。"
    "scope=refuse 时 concept 和 aspect 都必须是“不适用”。"
)
GENERAL_SCHEMA = {
    "type": "object",
    "properties": {
        "scope": {"type": "string", "enum": ["general", "refuse"]},
        "concept": {"type": "string", "enum": list(GENERAL_CONCEPT_ENUM)},
        "aspect": {"type": "string", "enum": list(GENERAL_ASPECTS)},
    },
    "required": ["scope", "concept", "aspect"],
    "additionalProperties": False,
}


def qwen4_tools():
    return [{"type": "function", "function": {
        "name": name, "description": TOOL_DESCRIPTIONS[name], "strict": True,
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }} for name in INTENTS.json_schema()["enum"]]


class Qwen4Router(Compatible):
    """Explicit Qwen4 route: real tool_calls only, fixed loopback service, read-only intents."""

    disable_thinking: bool = True

    @model_validator(mode="after")
    def check_loopback(self):
        if not valid_loopback_v1_url(self.base_url):
            raise ValueError("Qwen4 requires http://127.0.0.1:PORT/v1")
        return self

    def classify(self, question: str, image: str | None = None) -> Intent:
        prompt = question[:QWEN4_MAX_QUESTION_CHARS]
        if image is None:
            content = prompt
        else:
            if not isinstance(image, str) or not image.startswith("data:image/"):
                raise ValueError("invalid image data URI")
            content = [{"type": "text", "text": prompt},
                       {"type": "image_url", "image_url": {"url": image}}]
        body = {
            "max_tokens": QWEN4_MAX_TOKENS,
            "messages": [
                {"role": "system", "content": (
                    "You are CycleTwin's read-only task router. Call exactly one provided function "
                    "for the question. A question that only asks a general definition or principle "
                    "must select knowledge so local retrieval runs first. Never answer with free text; "
                    "local tools decide quotes and values.")},
                {"role": "user", "content": content},
            ],
            "tools": qwen4_tools(),
            "tool_choice": "required",
            "parallel_tool_calls": False,
        }
        if self.disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        response = self.post(body)
        try:
            choices = response.json()["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            choice = choices[0]
            message = choice["message"]
            if message["role"] != "assistant" or choice["finish_reason"] != "tool_calls":
                raise ValueError
            calls = message["tool_calls"]
            if not isinstance(calls, list) or len(calls) != 1:
                raise ValueError
            call = calls[0]
            function = call["function"]
            if (call["type"] != "function" or not isinstance(call["id"], str) or not call["id"]
                    or set(function) != {"name", "arguments"}
                    or json.loads(function["arguments"]) != {}):
                raise ValueError
            return INTENTS.validate_python(function["name"])
        except (KeyError, ValueError, TypeError, RecursionError, AttributeError):
            raise RejectedCall("invalid tool proposal") from None

    def observe(self, question: str, image: str) -> dict:
        if not isinstance(image, str) or not image.startswith("data:image/"):
            raise UnreliableObservation("missing image")
        body = {
            "max_tokens": 220,
            "messages": [
                {"role": "system", "content": OBSERVATION_SYSTEM},
                {"role": "user", "content": [
                    {"type": "text", "text": question[:QWEN4_MAX_QUESTION_CHARS]},
                    {"type": "image_url", "image_url": {"url": image}},
                ]},
            ],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": "image_observation", "strict": True, "schema": OBSERVATION_SCHEMA}},
        }
        if self.disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        response = self.post(body)
        try:
            choices = response.json()["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            message = choices[0]["message"]
            if message["role"] != "assistant":
                raise ValueError
            parsed = json.loads(message["content"])
            if not isinstance(parsed, dict) or set(parsed) != {
                    "surface_visibility", "surface_texture", "continuous_crack"}:
                raise ValueError
            if (parsed["surface_visibility"] not in OBSERVATION_VISIBILITY
                    or parsed["surface_texture"] not in OBSERVATION_TEXTURE
                    or parsed["continuous_crack"] not in OBSERVATION_LABELS):
                raise ValueError
            return parsed
        except (KeyError, ValueError, TypeError, RecursionError, AttributeError):
            raise UnreliableObservation("invalid image observation response") from None

    def general_explanation(self, question: str) -> str | None:
        """Return local template text for a validated concept/aspect, or None on refusal."""
        body = {
            "max_tokens": GENERAL_MAX_TOKENS,
            "messages": [
                {"role": "system", "content": GENERAL_SYSTEM},
                {"role": "user", "content": question[:QWEN4_MAX_QUESTION_CHARS]},
            ],
            "response_format": {"type": "json_schema", "json_schema": {
                "name": GENERAL_SCHEMA_NAME, "strict": True, "schema": GENERAL_SCHEMA}},
        }
        if self.disable_thinking:
            body["chat_template_kwargs"] = {"enable_thinking": False}
        response = self.post(body)
        try:
            choices = response.json()["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError
            choice = choices[0]
            message = choice["message"]
            if (choice["finish_reason"] != "stop" or message["role"] != "assistant"
                    or not isinstance(message["content"], str)):
                raise ValueError
            parsed = json.loads(message["content"])
            if (not isinstance(parsed, dict) or set(parsed) != {"scope", "concept", "aspect"}
                    or not all(isinstance(parsed[key], str) for key in parsed)):
                raise ValueError
            if parsed["scope"] == "refuse":
                if parsed["concept"] != "不适用" or parsed["aspect"] != "不适用":
                    raise ValueError
                return None
            if parsed["scope"] != "general":
                raise ValueError
            text = general_answer(parsed["concept"], parsed["aspect"])
            if not text or len(text) > GENERAL_MAX_CHARS:
                raise ValueError
            return text
        except (KeyError, ValueError, TypeError, RecursionError, AttributeError):
            raise GeneralExplanationRejected("invalid general explanation response") from None


class MockRouter(Compatible):
    """One local function proposal. Only the operator can select a dataset."""

    def classify(self, question: str) -> Intent:
        tools = [{"type": "function", "function": {
            "name": name, "strict": True,
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False}
        }} for name in INTENTS.json_schema()["enum"]]
        response = self.post({"messages": [{"role": "user", "content": question}],
                              "tools": tools, "tool_choice": "required", "parallel_tool_calls": False})
        try:
            choice, = response.json()["choices"]
            message = choice["message"]
            if message["role"] != "assistant" or choice["finish_reason"] != "tool_calls":
                raise ValueError
            call, = message["tool_calls"]
            function = call["function"]
            if (call["type"] != "function" or not isinstance(call["id"], str) or not call["id"]
                    or set(function) != {"name", "arguments"}
                    or json.loads(function["arguments"]) != {}):
                raise ValueError
            return INTENTS.validate_python(function["name"])
        except (KeyError, ValueError, TypeError, RecursionError):
            raise RejectedCall("invalid tool proposal") from None
