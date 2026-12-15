"""Server-side text completion, used only for optional intent classification. No tool parameters or sources come from an LLM."""
from typing import Literal, Protocol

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
        url = httpx.URL(self.base_url)
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (url.scheme != "https" and not (local and url.scheme == "http")) or (
                not url.host or url.userinfo or url.query or url.fragment):
            raise ValueError("invalid model URL")
        response = httpx.post(self.base_url.rstrip("/") + "/chat/completions",
                              headers={"Authorization": "Bearer " + self.api_key.get_secret_value()},
                              json={"model": self.model, "temperature": 0, "max_tokens": request.max_tokens,
                                    "messages": [{"role": "system", "content": request.system},
                                                 {"role": "user", "content": request.prompt}]},
                              timeout=self.timeout, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        try:
            content = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise ValueError("invalid completion response") from None
        if not isinstance(content, str) or not content.strip():
            raise ValueError("invalid completion text")
        return content
