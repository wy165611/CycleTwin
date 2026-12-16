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
                    "for the question. Never answer with free text; local tools decide quotes and values.")},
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
