"""Anthropic (Claude models) behind FORGE's `LLMClient` protocol (ADR-033)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from app.llm.client import Failure, Reply, StructuredClient, UsageTracker, account_failure, http_failure

# Set here so that no environment variable (ANTHROPIC_BASE_URL) can redirect the key and the user's code.
BASE_URL = "https://api.anthropic.com"
MAX_OUTPUT_TOKENS = 32_000  # thinking counts towards it
_NO_EFFORT_SETTING = ("claude-haiku-4", "claude-sonnet-4-5", "claude-3")
# An error can also arrive inside a stream that began with HTTP 200; its type then says what the status would have.
_STATUS_OF_TYPE = {"rate_limit_error": 429, "api_error": 500, "overloaded_error": 529, "timeout_error": 504,
                   "authentication_error": 401, "billing_error": 402, "permission_error": 403, "not_found_error": 404}


class AnthropicClient(StructuredClient):
    provider = "Anthropic"

    def __init__(self, api_key: str, model_name: str, timeout_seconds: int, max_retries: int, http_client: Any = None) -> None:
        import anthropic

        super().__init__(model_name, max_retries)
        self._sdk = anthropic
        # max_retries=0: StructuredClient retries instead, so that each retry is shown and Stop ends the wait.
        self._client = anthropic.Anthropic(api_key=api_key, base_url=BASE_URL, timeout=float(timeout_seconds), max_retries=0,
                                           http_client=http_client)

    def _can_think_less(self) -> bool:
        return not self.model_name.startswith(_NO_EFFORT_SETTING)

    def _send(self, system: str, contents: str, schema: type[BaseModel], *, less_thinking: bool, usage: UsageTracker) -> Reply:
        output: dict[str, Any] = {"format": {"type": "json_schema", "schema": self._sdk.transform_schema(schema)}}
        if less_thinking:
            output["effort"] = "low"
        # No temperature: current models reject it. Streamed, so the timeout measures silence rather than the
        # length of the answer, and a stopped run closes the connection instead of paying for the rest.
        with self._client.messages.stream(
            model=self.model_name, max_tokens=MAX_OUTPUT_TOKENS, system=system,
            messages=[{"role": "user", "content": contents}], output_config=output,  # type: ignore[arg-type]
        ) as stream:
            for _event in stream:
                usage.raise_if_stopped()
            message = stream.get_final_message()

        texts = [block.text for block in message.content if block.type == "text"]
        used = message.usage
        prompt = used.input_tokens + (used.cache_creation_input_tokens or 0) + (used.cache_read_input_tokens or 0)
        thinking = used.output_tokens_details.thinking_tokens or 0 if used.output_tokens_details else 0
        return Reply(
            # "schema_enforcement_failed" also ends here: without a valid answer the shared repair asks once more.
            text=texts[-1] if texts and message.stop_reason == "end_turn" else "",
            unusable={"refusal": "declined to answer", "max_tokens": "ran out of room for its answer",
                      "model_context_window_exceeded": "ran out of room for its answer"}.get(message.stop_reason or ""),
            prompt_tokens=prompt,
            output_tokens=used.output_tokens - thinking,
            thinking_tokens=thinking,
            total_tokens=prompt + used.output_tokens,
        )

    def _failure(self, exc: Exception) -> Failure:
        if isinstance(exc, self._sdk.APITimeoutError):
            return Failure(timed_out=True)
        if isinstance(exc, self._sdk.APIConnectionError):
            return Failure()
        if not isinstance(exc, self._sdk.APIStatusError):
            return Failure(retryable=False)
        body = exc.body if isinstance(exc.body, dict) else {}
        error = body.get("error") if isinstance(body.get("error"), dict) else {}
        status = exc.status_code if exc.status_code >= 400 else _STATUS_OF_TYPE.get(str(error.get("type")), 500)
        no_credit = status == 402 or (status == 400 and "credit balance" in str(error.get("message")).lower())
        known = account_failure(self.provider, self.model_name, status, no_credit=no_credit, unknown_model=status == 404)
        return known or http_failure(self.provider, status, exc.response.headers)
