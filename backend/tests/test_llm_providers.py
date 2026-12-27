"""OpenAI and Anthropic behind LLMClient: the real SDKs against a fake transport (no network calls)."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from app.agents.tasks import TASKS
from app.agents.tasks.base import JudgeOutput, PlanOutput
from app.core.config import Settings, get_settings
from app.core.errors import LLMError, RunStopped
from app.llm.anthropic_client import AnthropicClient
from app.llm.client import StructuredClient, UsageTracker, get_llm_client
from app.llm.openai_client import OpenAIClient, strict_schema


class Ping(BaseModel):
    ok: bool
    note: str = "none"


Answer = Callable[[], httpx2.Response]


def _sse(events: list[dict[str, Any]]) -> httpx2.Response:
    body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx2.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def _openai_reply(text: str = '{"ok": true, "note": "x"}', status: str = "completed", reason: str | None = None, refusal: str | None = None) -> Answer:
    part = {"type": "refusal", "refusal": refusal} if refusal else {"type": "output_text", "text": text, "annotations": []}
    response = {"id": "r", "object": "response", "created_at": 0, "model": "m", "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
                "status": status, "incomplete_details": {"reason": reason} if reason else None, "error": None,
                "output": [{"id": "m", "type": "message", "role": "assistant", "status": "completed", "content": [part]}],
                "usage": {"input_tokens": 100, "input_tokens_details": {"cached_tokens": 0}, "output_tokens": 50,
                          "output_tokens_details": {"reasoning_tokens": 30}, "total_tokens": 150}}
    return lambda: _sse([{"type": "response.created", "sequence_number": 0, "response": {**response, "status": "in_progress", "output": []}},
                         {"type": f"response.{status}", "sequence_number": 1, "response": response}])


def _anthropic_reply(text: str = '{"ok": true, "note": "x"}', stop: str = "end_turn") -> Answer:
    message = {"id": "m", "type": "message", "role": "assistant", "model": "m", "content": [], "stop_reason": None, "stop_sequence": None,
               "usage": {"input_tokens": 90, "cache_read_input_tokens": 10, "cache_creation_input_tokens": 0, "output_tokens": 1}}
    return lambda: _sse([
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text}},
        {"type": "content_block_stop", "index": 1},
        {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
         "usage": {"output_tokens": 50, "output_tokens_details": {"thinking_tokens": 30}}},
        {"type": "message_stop"}])


def _error(status: int, error: dict[str, Any], headers: dict[str, str] | None = None) -> Answer:
    return lambda: httpx2.Response(status, json={"type": "error", "error": error}, headers=headers or {})


def _timeout() -> httpx2.Response:
    raise httpx2.ReadTimeout("silent")


OK = {"openai": _openai_reply, "anthropic": _anthropic_reply}
CLIENT: dict[str, tuple[type[StructuredClient], str]] = {"openai": (OpenAIClient, "gpt-6.2-sol"), "anthropic": (AnthropicClient, "claude-sonnet-5-6")}
both = pytest.mark.parametrize("provider", ["openai", "anthropic"])


def _client(provider: str, answers: list[Answer], model: str | None = None) -> tuple[StructuredClient, list[httpx2.Request]]:
    sent: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        sent.append(request)
        return answers.pop(0)()

    cls, default_model = CLIENT[provider]
    return cls(api_key="secret-key-1234", model_name=model or default_model, timeout_seconds=5, max_retries=3,  # type: ignore[call-arg]
               http_client=httpx2.Client(transport=httpx2.MockTransport(handle))), sent


def _ask(client: StructuredClient, usage: UsageTracker | None = None) -> Ping:
    return client.generate_structured(system="be brief", prompt="the question", schema=Ping, step="drafter", usage=usage or UsageTracker())


@pytest.fixture(autouse=True)
def _no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(UsageTracker, "wait", lambda _self, _s: None)


@both
def test_an_answer_is_validated_and_its_tokens_counted(provider: str, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("OPENAI_BASE_URL", "ANTHROPIC_BASE_URL"):
        monkeypatch.setenv(name, "https://elsewhere.example")
    client, sent = _client(provider, [OK[provider]()])
    usage = UsageTracker()
    assert _ask(client, usage) == Ping(ok=True, note="x")
    call = usage.calls[0]
    assert (call.prompt_tokens, call.output_tokens, call.thinking_tokens, call.total_tokens) == (100, 20, 30, 150)
    body = json.loads(sent[0].content)
    assert sent[0].url.host == f"api.{provider}.com", "an environment variable cannot redirect the key or the code"
    assert "temperature" not in body and body["stream"] is True
    if provider == "openai":
        assert body["store"] is False and body["text"]["format"]["strict"] is True and "reasoning" not in body
    else:
        assert body["output_config"]["format"]["type"] == "json_schema" and "effort" not in body["output_config"]


@both
def test_a_timeout_is_retried_with_less_thinking_and_announced(provider: str) -> None:
    client, sent = _client(provider, [_timeout, OK[provider]()])
    told: list[str] = []
    assert _ask(client, UsageTracker(on_retry=lambda _s, m: told.append(m))).ok
    name = client.provider
    assert told == [f"{name} did not answer in time; trying again with less thinking, attempt 2 of 3"]
    body = json.loads(sent[1].content)
    assert (body["reasoning"] if provider == "openai" else {"effort": body["output_config"]["effort"]}) == {"effort": "low"}


@pytest.mark.parametrize(("provider", "model"), [("openai", "gpt-4.1"), ("anthropic", "claude-haiku-4-5")])
def test_models_without_a_thinking_level_are_never_sent_one(provider: str, model: str) -> None:
    client, sent = _client(provider, [_timeout, OK[provider]()], model)
    assert _ask(client).ok
    assert "effort" not in sent[1].content.decode()


@both
def test_busy_servers_are_retried_and_then_reported(provider: str) -> None:
    client, sent = _client(provider, [_error(529 if provider == "anthropic" else 503, {"type": "overloaded_error", "message": "busy"})] * 3)
    with pytest.raises(LLMError) as caught:
        _ask(client)
    assert len(sent) == 3 and caught.value.details["failure_kind"] == "unavailable"


ACCOUNT_ERRORS = [
    ("openai", _error(401, {"code": "invalid_api_key", "message": "Incorrect API key provided: secret-k**1234"}), "did not accept the API key", "api"),
    ("anthropic", _error(401, {"type": "authentication_error", "message": "invalid x-api-key secret-key"}), "did not accept the API key", "api"),
    ("openai", _error(404, {"code": "model_not_found", "message": "secret"}), "no model named gpt-6.2-sol", "api"),
    ("anthropic", _error(404, {"type": "not_found_error", "message": "secret"}), "no model named claude-sonnet-5-6", "api"),
    ("openai", _error(429, {"code": "credit_balance_exhausted", "type": "insufficient_quota", "message": "secret"}), "no credit left", "quota"),
    ("anthropic", _error(400, {"type": "invalid_request_error", "message": "Your credit balance is too low (secret)"}), "no credit left", "quota"),
    ("openai", _error(429, {"code": "slow_down", "message": "secret"}, {"retry-after": "600"}), "asks to wait 10 min", "quota"),
    ("anthropic", _error(429, {"type": "rate_limit_error", "message": "secret"}, {"retry-after": "600"}), "asks to wait 10 min", "quota"),
]


@pytest.mark.parametrize(("provider", "answer", "message", "kind"), ACCOUNT_ERRORS)
def test_account_problems_are_explained_at_once_without_the_raw_error(provider: str, answer: Answer, message: str, kind: str, caplog: pytest.LogCaptureFixture) -> None:
    client, sent = _client(provider, [answer])
    with pytest.raises(LLMError, match=message) as caught:
        _ask(client)
    assert len(sent) == 1 and caught.value.details["failure_kind"] == kind
    assert "secret" not in caught.value.message and "secret" not in caplog.text


@pytest.mark.parametrize(("provider", "answer", "message"), [
    ("openai", _openai_reply(refusal="no"), "OpenAI declined to answer"),
    ("openai", _openai_reply('{"ok": tr', "incomplete", "max_output_tokens"), "OpenAI ran out of room"),
    ("anthropic", _anthropic_reply("", "refusal"), "Anthropic declined to answer"),
    ("anthropic", _anthropic_reply('{"ok": tr', "max_tokens"), "Anthropic ran out of room"),
])
def test_an_incomplete_answer_is_never_parsed_but_is_counted(provider: str, answer: Answer, message: str) -> None:
    client, _ = _client(provider, [answer])
    usage = UsageTracker()
    with pytest.raises(LLMError, match=message):
        _ask(client, usage)
    assert usage.calls[0].total_tokens == 150


@both
def test_an_answer_that_misses_the_schema_is_repaired_once(provider: str) -> None:
    bad = _openai_reply('{"note": 1}') if provider == "openai" else _anthropic_reply('{"ok": true}', "schema_enforcement_failed")
    client, sent = _client(provider, [bad, OK[provider]()])
    assert _ask(client).ok and "did not match the required JSON schema" in sent[1].content.decode()


def test_errors_inside_a_stream_are_retried() -> None:
    broken = lambda: _sse([{"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}])  # noqa: E731
    client, sent = _client("anthropic", [broken, _anthropic_reply()])
    assert _ask(client).ok and len(sent) == 2
    for ending in ([{"type": "error", "sequence_number": 0, "code": "server_error", "message": "x", "param": None}], []):
        client, sent = _client("openai", [lambda ending=ending: _sse(ending), _openai_reply()])
        assert _ask(client).ok and len(sent) == 2, ending


@both
def test_stopping_closes_the_stream(provider: str) -> None:
    client, sent = _client(provider, [])
    usage = UsageTracker()

    def stop_midway() -> httpx2.Response:
        usage.stop.set()
        return OK[provider]()()

    client, sent = _client(provider, [stop_midway])
    with pytest.raises(RunStopped):
        _ask(client, usage)
    assert len(sent) == 1 and usage.calls == []


@pytest.mark.parametrize("schema", [PlanOutput, JudgeOutput, *(task.draft_schema for task in TASKS.values())])
def test_every_workflow_schema_fits_the_providers_documented_rules(schema: type[BaseModel]) -> None:
    import anthropic

    def objects(node: Any) -> list[dict[str, Any]]:
        if isinstance(node, list):
            return [found for item in node for found in objects(item)]
        if not isinstance(node, dict):
            return []
        return ([node] if node.get("type") == "object" else []) + [found for value in node.values() for found in objects(value)]

    allowed = {"$defs", "$ref", "additionalProperties", "anyOf", "description", "enum", "items", "properties", "required", "title", "type"}

    def keywords(node: Any) -> set[str]:
        if isinstance(node, list):
            return set().union(*map(keywords, node))
        if not isinstance(node, dict):
            return set()
        return set(node).union(*(set().union(*map(keywords, v.values())) if k in ("properties", "$defs") else keywords(v) for k, v in node.items()))

    strict = strict_schema(schema)
    for sent in (strict, anthropic.transform_schema(schema)):
        assert keywords(sent) <= allowed
        assert all(obj["additionalProperties"] is False and obj["properties"] for obj in objects(sent)), "a free-form object always comes back empty"
    assert all(set(obj["required"]) == set(obj["properties"]) for obj in objects(strict)), "OpenAI requires every field"


def test_only_the_chosen_providers_key_is_used(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "found-on-this-machine")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "found-on-this-machine")
    assert not Settings(_env_file=None).llm_configured, "a key set for another tool is not used unasked"  # type: ignore[call-arg]
    monkeypatch.setenv("FORGE_LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("FORGE_ANTHROPIC_MODEL", "claude-other")
    get_settings.cache_clear()
    try:
        client = get_llm_client()
        assert isinstance(client, AnthropicClient) and client.model_name == "claude-other"
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()
