"""OpenAI (Responses API) behind FORGE's `LLMClient` protocol (ADR-033)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.llm.client import Failure, Reply, StructuredClient, UsageTracker, account_failure, http_failure

# Set here so that no environment variable (OPENAI_BASE_URL) can redirect the key and the user's code.
BASE_URL = "https://api.openai.com/v1"
MAX_OUTPUT_TOKENS = 32_000  # reasoning counts towards it
_NO_REASONING_SETTING = ("gpt-3", "gpt-4", "chatgpt")
_NO_CREDIT = {"credit_balance_exhausted", "insufficient_quota", "organization_spend_limit_exceeded", "project_spend_limit_exceeded",
              "api_key_spend_limit_exceeded", "organization_usage_limit_exceeded"}
_FINAL_EVENTS = {"response.completed", "response.incomplete", "response.failed"}


class StreamError(Exception):
    """The request was accepted, but its stream ended in an error or simply ended."""

    def __init__(self, code: str | None, message: str) -> None:
        super().__init__(message)
        self.code = code


def strict_schema(schema: type[BaseModel]) -> dict[str, Any]:
    """The schema in OpenAI's strict form: every field required, no extra fields, no defaults."""
    import openai

    def clean(node: Any) -> Any:
        if isinstance(node, list):
            return [clean(item) for item in node]
        if not isinstance(node, dict):
            return node
        # `properties` and `$defs` map names to schemas, so a field called "default" there must stay.
        return {key: {name: clean(sub) for name, sub in value.items()} if key in ("properties", "$defs") else clean(value)
                for key, value in node.items() if key != "default"}

    return clean(openai.pydantic_function_tool(schema)["function"]["parameters"])


class OpenAIClient(StructuredClient):
    provider = "OpenAI"

    def __init__(self, api_key: str, model_name: str, timeout_seconds: int, max_retries: int, http_client: Any = None) -> None:
        import openai

        super().__init__(model_name, max_retries)
        self._sdk = openai
        # max_retries=0: StructuredClient retries instead, so that each retry is shown and Stop ends the wait.
        self._client = openai.OpenAI(api_key=api_key, base_url=BASE_URL, timeout=float(timeout_seconds), max_retries=0, http_client=http_client)

    def _can_think_less(self) -> bool:
        return not self.model_name.startswith(_NO_REASONING_SETTING)

    def _send(self, system: str, contents: str, schema: type[BaseModel], *, less_thinking: bool, usage: UsageTracker) -> Reply:
        extra: dict[str, Any] = {"reasoning": {"effort": "low"}} if less_thinking else {}
        final = None
        # store=False: OpenAI otherwise keeps the request, which holds the user's code, for later retrieval.
        # Streamed for the same two reasons as Anthropic (see anthropic_client._send).
        with self._client.responses.create(
            model=self.model_name, instructions=system, input=contents, max_output_tokens=MAX_OUTPUT_TOKENS, store=False, stream=True,
            text={"format": {"type": "json_schema", "name": schema.__name__, "strict": True, "schema": strict_schema(schema)}},
            **extra,
        ) as stream:
            for event in stream:
                usage.raise_if_stopped()
                if event.type in _FINAL_EVENTS:
                    final = event.response
                elif event.type == "error":
                    raise StreamError(event.code, event.message)
        if final is None:
            raise StreamError(None, "the answer broke off")
        if final.status == "failed":
            raise StreamError(final.error.code if final.error else None, final.error.message if final.error else "no reason given")

        refused = any(part.type == "refusal" for item in final.output if item.type == "message" for part in item.content)
        reason = final.incomplete_details.reason if final.incomplete_details else None
        used = final.usage
        thinking = used.output_tokens_details.reasoning_tokens or 0 if used and used.output_tokens_details else 0
        return Reply(
            text=final.output_text,
            unusable="declined to answer" if refused or reason == "content_filter"
            else "ran out of room for its answer" if final.status == "incomplete" else None,
            prompt_tokens=used.input_tokens if used else 0,
            output_tokens=used.output_tokens - thinking if used else 0,
            thinking_tokens=thinking,
            total_tokens=used.total_tokens if used else 0,
        )

    def _failure(self, exc: Exception) -> Failure:
        if isinstance(exc, self._sdk.APITimeoutError):
            return Failure(timed_out=True)
        if isinstance(exc, self._sdk.APIConnectionError):
            return Failure()
        if not isinstance(exc, (self._sdk.APIError, StreamError)):
            return Failure(retryable=False)
        code = str(exc.code or "")
        if isinstance(exc, self._sdk.APIStatusError):
            status, headers = exc.status_code, exc.response.headers
        else:  # inside a stream: only the code says what happened
            status, headers = 429 if code == "rate_limit_exceeded" else None, None
        no_credit = code in _NO_CREDIT or getattr(exc, "type", None) == "insufficient_quota"
        known = account_failure(self.provider, self.model_name, status, no_credit=no_credit, unknown_model=code == "model_not_found" or status == 404)
        return known or http_failure(self.provider, status, headers)
