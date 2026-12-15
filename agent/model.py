"""Server-side text completion, used only for optional intent classification. No tool parameters or sources come from an LLM."""
from typing import Literal, Protocol

import json

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

Intent = Literal["knowledge", "distress", "cycling", "risk", "simulation", "optimization", "draft"]
INTENTS = TypeAdapter(Intent)


class Router(Protocol):
    def classify(self, question: str) -> Intent: ...


class CompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    system: str = Field(min_length=1)
    prompt: str = Field(min_length=1)
    max_tokens: int = Field(default=256, gt=0)


class TextCompletion(Protocol):
    def complete(self, request: CompletionRequest) -> str: ...


def classify_with(client: TextCompletion, question: str) -> Intent:
    request = CompletionRequest(
        system="Return only one intent: " + ", ".join(INTENTS.json_schema()["enum"]),
        prompt=question, max_tokens=24,
    )
    return INTENTS.validate_python(client.complete(request).strip())


class Compatible(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    model: str = Field(min_length=1)
    api_key: SecretStr
    timeout: float = Field(gt=0, le=120)

    def classify(self, question: str) -> Intent:
        return classify_with(self, question)

    def complete(self, request: CompletionRequest) -> str:
        response = self.post({
            "max_tokens": request.max_tokens,
            "messages": [{"role": "system", "content": request.system},
                         {"role": "user", "content": request.prompt}],
        })
        return self.text(response)

    def post(self, body: dict) -> httpx.Response:
        url = httpx.URL(self.base_url)
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (url.scheme != "https" and not (local and url.scheme == "http")) or (
                not url.host or url.userinfo or url.query or url.fragment):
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
