"""GeminiClient retry policy, with a fake transport (no network calls)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel

from app.core.errors import LLMError
from app.llm import client as client_module
from app.llm.client import GeminiClient, UsageTracker, server_retry_delay


class Ping(BaseModel):
    ok: bool


def _quota_error(delay: str) -> errors.APIError:
    body = {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED",
                      "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
    return errors.APIError(429, body)


def _client(outcomes: list) -> tuple[GeminiClient, list]:
    gemini = GeminiClient(api_key="offline-test", model_name="gemini-test", temperature=0, timeout_seconds=5, max_retries=5)
    calls: list = []

    def generate_content(**kwargs):  # noqa: ANN003
        calls.append(kwargs)
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    gemini._client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    return gemini, calls


def _ok() -> SimpleNamespace:
    return SimpleNamespace(parsed=Ping(ok=True), text='{"ok": true}',
                           usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2, thoughts_token_count=0, total_token_count=12))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module.time, "sleep", lambda _s: None)


def test_daily_quota_fails_fast_with_clear_message() -> None:
    gemini, calls = _client([_quota_error("49988s")])
    with pytest.raises(LLMError, match="quota exhausted for model gemini-test"):
        gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=UsageTracker())
    assert len(calls) == 1, "a quota that resets in hours is not retried"


def test_transient_errors_are_retried() -> None:
    gemini, calls = _client([errors.APIError(503, {"error": {"code": 503, "message": "high demand"}}), _quota_error("5s"), _ok()])
    usage = UsageTracker()
    result = gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=usage)
    assert result.ok and len(calls) == 3 and usage.calls[0].attempts == 3


def test_non_retryable_errors_raise_immediately() -> None:
    gemini, calls = _client([errors.APIError(400, {"error": {"code": 400, "message": "bad request"}})])
    with pytest.raises(LLMError, match="HTTP 400"):
        gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=UsageTracker())
    assert len(calls) == 1


def test_server_retry_delay_parsing() -> None:
    assert server_retry_delay("... 'retryDelay': '49988s' ...") == 49988
    assert server_retry_delay('"retryDelay": "2.5s"') == 2
    assert server_retry_delay("no hint") is None
