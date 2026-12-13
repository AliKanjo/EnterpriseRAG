"""LLM providers. Only Groq for now; anything with `generate_json` can replace it."""

import json
import time
from typing import Protocol

import httpx


class LLMError(Exception):
    """The LLM could not be reached or returned something unusable."""


class LLMRateLimited(LLMError):
    """The provider's rate limit was reached and the wait is too long to retry now."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        return None


class LLMClient(Protocol):
    def generate_json(self, system: str, user: str) -> dict: ...


class GroqClient:
    """Groq chat completions (OpenAI-compatible API), asking for a JSON object back."""

    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, timeout: float = 30.0, *, max_retries: int = 3,
                 max_wait: float = 30.0, sleep=time.sleep):
        if not api_key:
            raise LLMError("GROQ_API_KEY is not set.")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._max_retries = max_retries
        self._max_wait = max_wait  # longer waits (e.g. a daily limit) are not retried
        self._sleep = sleep

    def generate_json(self, system: str, user: str) -> dict:
        payload = {
            "model": self._model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        for attempt in range(self._max_retries + 1):
            try:
                response = httpx.post(
                    self.URL,
                    headers={"Authorization": f"Bearer {self._api_key}"},
                    json=payload,
                    timeout=self._timeout,
                )
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    self._sleep(2**attempt)
                    continue
                raise LLMError(f"Groq call failed: {type(exc).__name__}.") from exc
            if response.status_code == 429 or response.status_code >= 500:
                wait = _retry_after(response) or 2**attempt
                if attempt < self._max_retries and wait <= self._max_wait:
                    self._sleep(wait)
                    continue
                if response.status_code == 429:
                    raise LLMRateLimited(
                        "The language model's rate limit was reached. Please try again later.", wait
                    )
            try:
                response.raise_for_status()
                content = response.json()["choices"][0]["message"]["content"]
                return json.loads(content)
            except httpx.HTTPStatusError as exc:
                raise LLMError(f"Groq returned HTTP {exc.response.status_code}.") from exc
            except (KeyError, IndexError, TypeError, ValueError) as exc:
                raise LLMError(f"Groq returned an unusable response: {type(exc).__name__}.") from exc
        raise LLMError("Groq call failed.")  # not reached
