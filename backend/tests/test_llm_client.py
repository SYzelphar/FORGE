"""GeminiClient retry policy, with a fake transport (no network calls)."""

from __future__ import annotations

import threading
import time
from types import SimpleNamespace

import pytest
from google.genai import errors
from pydantic import BaseModel

from app.core.errors import LLMError, RunStopped
from app.llm.client import GeminiClient, UsageTracker, server_retry_delay


class Ping(BaseModel):
    ok: bool


def _quota_error(delay: str) -> errors.APIError:
    body = {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED",
                      "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
    return errors.APIError(429, body)


def _client(outcomes: list, model: str = "gemini-test") -> tuple[GeminiClient, list]:
    gemini = GeminiClient(api_key="offline-test", model_name=model, temperature=0, timeout_seconds=5, max_retries=5)
    calls: list = []

    def generate_content(**kwargs):  # noqa: ANN003
        calls.append({**kwargs, "config": kwargs["config"].model_copy()})  # as sent: retries change the config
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
    monkeypatch.setattr(UsageTracker, "wait", lambda _self, _s: None)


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


def test_a_stop_during_the_wait_before_a_retry_sends_nothing_more(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # the real wait
    gemini, calls = _client([errors.APIError(503, {"error": {"code": 503, "message": "busy"}}), _ok()])
    usage = UsageTracker()
    usage.on_retry = lambda _step, _message: threading.Timer(0.05, usage.stop.set).start()
    started = time.perf_counter()
    with pytest.raises(RunStopped):
        gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=usage)
    assert len(calls) == 1 and time.perf_counter() - started < 1.5, "the 2 s wait ends early"


def test_each_retry_is_announced_without_the_raw_error() -> None:
    outcomes = [errors.APIError(504, {"error": {"code": 504, "message": "secret request text"}}), _quota_error("5s"), TimeoutError("secret"), _ok()]
    gemini, _ = _client(outcomes)
    told: list[tuple[str, str]] = []
    gemini.generate_structured(system="s", prompt="p", schema=Ping, step="drafter.round1", usage=UsageTracker(on_retry=lambda *a: told.append(a)))
    assert told == [
        ("drafter.round1", "Gemini did not answer in time (HTTP 504); trying again, attempt 2 of 5"),
        ("drafter.round1", "Gemini is limiting requests (HTTP 429); trying again, attempt 3 of 5"),
        ("drafter.round1", "Gemini did not answer in time; trying again, attempt 4 of 5"),
    ]


@pytest.mark.parametrize(("model", "first_error", "lowered"), [
    ("gemini-3.7-flash", errors.APIError(504, {"error": {"code": 504, "message": "deadline"}}), True),
    ("gemini-3.7-flash", TimeoutError("read timed out"), True),
    ("gemini-3.7-flash", errors.APIError(503, {"error": {"code": 503, "message": "high demand"}}), False),
    ("gemini-2.5-flash", errors.APIError(504, {"error": {"code": 504, "message": "deadline"}}), False),
])
def test_only_a_timeout_lowers_thinking(model: str, first_error: Exception, lowered: bool) -> None:
    gemini, calls = _client([first_error, _ok()], model)
    told: list[str] = []
    gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=UsageTracker(on_retry=lambda _s, m: told.append(m)))
    assert calls[0]["config"].thinking_config is None, "the first attempt is never changed"
    thinking = calls[1]["config"].thinking_config
    assert (thinking is not None and thinking.thinking_level == "LOW") is lowered
    assert ("with less thinking" in told[0]) is lowered


def test_non_retryable_errors_raise_immediately() -> None:
    gemini, calls = _client([errors.APIError(400, {"error": {"code": 400, "message": "bad request"}})])
    with pytest.raises(LLMError, match="HTTP 400"):
        gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=UsageTracker())
    assert len(calls) == 1


def test_server_retry_delay_parsing() -> None:
    assert server_retry_delay("... 'retryDelay': '49988s' ...") == 49988
    assert server_retry_delay('"retryDelay": "2.5s"') == 2
    assert server_retry_delay("no hint") is None


def _bad_json() -> SimpleNamespace:
    return SimpleNamespace(parsed=None, text='{"nope": 1}',
                           usage_metadata=SimpleNamespace(prompt_token_count=10, candidates_token_count=2, thoughts_token_count=0, total_token_count=12))


def test_every_failure_is_tagged_with_its_kind() -> None:
    """The answer evaluation relies on these tags to keep outages out of the scores."""
    quota_body = {"error": {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaMetric": "requests_per_day", "quotaValue": "20"}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "40000s"}]}}
    cases = [
        ([errors.APIError(429, quota_body)], "quota"),
        ([errors.APIError(503, {"error": {"code": 503, "message": "high demand"}})] * 5, "unavailable"),
        ([TimeoutError("read timed out")] * 5, "unavailable"),
        ([errors.APIError(403, {"error": {"code": 403, "message": "bad key"}})], "api"),
        ([_bad_json(), _bad_json()], "schema"),
    ]
    for outcomes, kind in cases:
        gemini, _ = _client(list(outcomes))
        with pytest.raises(LLMError) as raised:
            gemini.generate_structured(system="s", prompt="p", schema=Ping, step="t", usage=UsageTracker())
        assert raised.value.details["failure_kind"] == kind, (kind, raised.value.message)
        if kind == "quota":
            assert raised.value.details["quota_limit"] == 20
