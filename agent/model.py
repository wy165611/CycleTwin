"""Optional intent classification only. No tool parameters or sources come from an LLM."""
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

Intent = Literal["knowledge", "distress", "cycling", "risk", "simulation", "optimization", "draft"]
INTENTS = TypeAdapter(Intent)


class Router(Protocol):
    def classify(self, question: str) -> Intent: ...


class Compatible(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    base_url: str
    model: str = Field(min_length=1)
    api_key: SecretStr
    timeout: float = Field(gt=0, le=120)

    def classify(self, question: str) -> Intent:
        url = httpx.URL(self.base_url)
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (url.scheme != "https" and not (local and url.scheme == "http")) or (
                not url.host or url.userinfo or url.query or url.fragment):
            raise ValueError("invalid model URL")
        prompt = "Return only one intent: " + ", ".join(INTENTS.json_schema()["enum"])
        response = httpx.post(self.base_url.rstrip("/") + "/chat/completions",
                              headers={"Authorization": "Bearer " + self.api_key.get_secret_value()},
                              json={"model": self.model, "temperature": 0, "max_tokens": 24,
                                    "messages": [{"role": "system", "content": prompt},
                                                 {"role": "user", "content": question}]},
                              timeout=self.timeout, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        return INTENTS.validate_python(response.json()["choices"][0]["message"]["content"].strip())
