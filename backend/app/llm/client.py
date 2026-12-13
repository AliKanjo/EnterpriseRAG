"""LLM providers. Only Groq for now; anything with `generate_json` can replace it."""

import json
from typing import Protocol

import httpx


class LLMError(Exception):
    """The LLM could not be reached or returned something unusable."""


class LLMClient(Protocol):
    def generate_json(self, system: str, user: str) -> dict: ...


class GroqClient:
    """Groq chat completions (OpenAI-compatible API), asking for a JSON object back."""

    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, timeout: float = 30.0):
        if not api_key:
            raise LLMError("GROQ_API_KEY is not set.")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout

    def generate_json(self, system: str, user: str) -> dict:
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            response = httpx.post(
                self.URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
                timeout=self._timeout,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return json.loads(content)
        except httpx.HTTPStatusError as exc:
            raise LLMError(f"Groq returned HTTP {exc.response.status_code}.") from exc
        except (httpx.HTTPError, KeyError, IndexError, json.JSONDecodeError) as exc:
            raise LLMError(f"Groq call failed: {type(exc).__name__}.") from exc
