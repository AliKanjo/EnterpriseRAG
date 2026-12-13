"""Groq client: retries on rate limits and server errors, without real network calls."""

import httpx
import pytest

from app.llm import client as client_module
from app.llm.client import GroqClient, LLMError, LLMRateLimited


def _reply(status, body=None, headers=None):
    request = httpx.Request("POST", GroqClient.URL)
    return httpx.Response(status, json=body, headers=headers or {}, request=request)


OK = {"choices": [{"message": {"content": '{"sufficient": true}'}}]}


@pytest.fixture
def replies(monkeypatch):
    queue, calls = [], []

    def fake_post(url, **kwargs):
        calls.append(kwargs["json"])
        return queue.pop(0)

    monkeypatch.setattr(client_module.httpx, "post", fake_post)
    return queue, calls


def make_client(waits):
    return GroqClient("key", "model", sleep=waits.append)


def test_returns_parsed_json(replies):
    queue, calls = replies
    queue.append(_reply(200, OK))
    assert make_client([]).generate_json("s", "u") == {"sufficient": True}
    assert calls[0]["response_format"] == {"type": "json_object"}


def test_retries_a_short_rate_limit_then_succeeds(replies):
    queue, _ = replies
    queue += [_reply(429, {}, {"retry-after": "2"}), _reply(200, OK)]
    waits = []
    assert make_client(waits).generate_json("s", "u") == {"sufficient": True}
    assert waits == [2.0]


def test_long_rate_limit_is_not_waited_for(replies):
    queue, _ = replies
    queue.append(_reply(429, {}, {"retry-after": "3600"}))
    waits = []
    with pytest.raises(LLMRateLimited) as info:
        make_client(waits).generate_json("s", "u")
    assert info.value.retry_after == 3600 and waits == []


def test_gives_up_after_repeated_server_errors(replies):
    queue, _ = replies
    queue += [_reply(503, {}) for _ in range(4)]
    waits = []
    with pytest.raises(LLMError):
        make_client(waits).generate_json("s", "u")
    assert waits == [1, 2, 4]


def test_non_json_content_is_an_llm_error(replies):
    queue, _ = replies
    queue.append(_reply(200, {"choices": [{"message": {"content": "not json"}}]}))
    with pytest.raises(LLMError):
        make_client([]).generate_json("s", "u")


def test_client_errors_are_not_retried(replies):
    queue, _ = replies
    queue.append(_reply(401, {}))
    waits = []
    with pytest.raises(LLMError, match="401"):
        make_client(waits).generate_json("s", "u")
    assert waits == []
