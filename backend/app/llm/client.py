"""LLM access for the agent workflow (ADR-011).

The rest of the backend depends only on the `LLMClient` protocol: "give me an object of this Pydantic
type for this prompt". `GeminiClient` implements it with the official `google-genai` SDK using JSON mode
constrained by the schema, then validates the result with Pydantic — so every LLM output that reaches
the workflow is a typed, checked object, never free text that we parse with regexes.

Reliability:
* transient API errors (429 rate limit, 5xx) are retried with exponential backoff;
* after a timeout the retry asks for low thinking, because the same request tends to hang the same way;
* if the model returns JSON that does not match the schema, the call is retried once with the
  validation error appended to the prompt;
* every call's token usage and latency is recorded in a `UsageTracker` for metrics and cost estimates.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.core.errors import LLMError, ServiceUnavailableError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504})
TIMEOUT_STATUS = frozenset({408, 504})
MAX_WAIT_SECONDS = 60  # if the server asks us to wait longer than this, fail fast instead of retrying

_RETRY_DELAY_RE = re.compile(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s")
_QUOTA_VALUE_RE = re.compile(r"quotaValue['\"]?\s*:\s*['\"]?(\d+)")

# Every LLMError raised here carries details["failure_kind"], so callers can tell infrastructure
# trouble from model behaviour. The answer evaluation depends on this: an outage must not be scored
# as a worse answer (the workflow degrades gracefully on planner/judge errors).
FAILURE_QUOTA = "quota"              # daily quota exhausted; retrying today is pointless
FAILURE_UNAVAILABLE = "unavailable"  # retryable HTTP status or network error, retries used up
FAILURE_API = "api"                  # non-retryable HTTP error (bad key, unknown model, bad request)
FAILURE_SCHEMA = "schema"            # the model answered, but not in the required schema (model behaviour)
INFRASTRUCTURE_FAILURES = frozenset({FAILURE_QUOTA, FAILURE_UNAVAILABLE, FAILURE_API})


def server_retry_delay(message: str) -> int | None:
    """Seconds the API asked us to wait (google.rpc.RetryInfo), if it said."""
    match = _RETRY_DELAY_RE.search(message)
    return int(float(match.group(1))) if match else None


def quota_limit(message: str) -> int | None:
    """The quota value a 429 reported (google.rpc.QuotaFailure), e.g. 20 requests/day, if it said."""
    match = _QUOTA_VALUE_RE.search(message)
    return int(match.group(1)) if match else None


@dataclass
class CallRecord:
    step: str
    model: str
    prompt_tokens: int
    output_tokens: int
    thinking_tokens: int
    total_tokens: int
    latency_ms: float
    attempts: int


@dataclass
class UsageTracker:
    """Thread-safe accumulator of LLM calls for one investigation."""

    calls: list[CallRecord] = field(default_factory=list)
    # Told (step, message) before each retry: a call can wait minutes, and the user should see why.
    on_retry: Callable[[str, str], None] | None = field(default=None, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def retrying(self, step: str, message: str) -> None:
        if self.on_retry is not None:
            self.on_retry(step, message)

    def record(self, record: CallRecord) -> None:
        with self._lock:
            self.calls.append(record)

    def summary(self, settings: Settings | None = None) -> dict:
        settings = settings or get_settings()
        prompt = sum(c.prompt_tokens for c in self.calls)
        output = sum(c.output_tokens + c.thinking_tokens for c in self.calls)
        result = {
            "llm_calls": len(self.calls),
            "prompt_tokens": prompt,
            "output_tokens": output,
            "total_tokens": sum(c.total_tokens for c in self.calls),
            "llm_latency_ms": round(sum(c.latency_ms for c in self.calls), 1),
            "per_call": [asdict(c) for c in self.calls],
            "estimated_cost_usd": None,
        }
        # Cost only when the user configured prices; FORGE never assumes a price list.
        if settings.price_input_per_mtok is not None and settings.price_output_per_mtok is not None:
            result["estimated_cost_usd"] = round(
                prompt / 1e6 * settings.price_input_per_mtok + output / 1e6 * settings.price_output_per_mtok, 6
            )
        return result


def _retry_message(http_status: int | None, next_attempt: int, max_attempts: int, *, less_thinking: bool = False) -> str:
    """What the user is told about a retry. Never the raw error, which can quote the request."""
    if http_status == 429:
        reason = "Gemini is limiting requests"
    elif http_status in (None, 408, 504):
        reason = "Gemini did not answer in time"
    else:
        reason = "Gemini had a temporary problem"
    code = f" (HTTP {http_status})" if http_status else ""
    how = " with less thinking" if less_thinking else ""
    return f"{reason}{code}; trying again{how}, attempt {next_attempt} of {max_attempts}"


class LLMClient(Protocol):
    model_name: str

    def generate_structured(self, *, system: str, prompt: str, schema: type[T], step: str, usage: UsageTracker) -> T: ...


class GeminiClient:
    def __init__(self, api_key: str, model_name: str, temperature: float, timeout_seconds: int, max_retries: int) -> None:
        from google import genai
        from google.genai import types

        self.model_name = model_name
        self._types = types
        self._temperature = temperature
        self._max_retries = max(1, max_retries)
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_seconds * 1000))

    def _think_less(self, config) -> bool:  # noqa: ANN001 (an SDK type, imported lazily)
        """Lower the thinking level for the next attempt; False if this model has no such setting."""
        # WHY: Gemini 3 can stay in its hidden thinking until the deadline and send nothing. Measured on one
        # draft: no output in 120 s, twice; with low thinking the same request finished in 10 s.
        if not self.model_name.startswith("gemini-3"):
            return False  # older models reject thinking_level with HTTP 400
        config.thinking_config = self._types.ThinkingConfig(thinking_level=self._types.ThinkingLevel.LOW)
        return True

    def generate_structured(self, *, system: str, prompt: str, schema: type[T], step: str, usage: UsageTracker) -> T:
        from google.genai import errors

        contents = prompt
        for validation_attempt in range(2):
            config = self._types.GenerateContentConfig(
                system_instruction=system,
                temperature=self._temperature,
                response_mime_type="application/json",
                response_schema=schema,
            )
            started = time.perf_counter()
            response = None
            attempts = 0
            for attempt in range(self._max_retries):
                attempts = attempt + 1
                try:
                    response = self._client.models.generate_content(model=self.model_name, contents=contents, config=config)
                    break
                except errors.APIError as exc:
                    logger.warning("Gemini %s failed (HTTP %s, attempt %s): %s", step, exc.code, attempts, exc)
                    delay = server_retry_delay(str(exc))
                    if exc.code == 429 and delay is not None and delay > MAX_WAIT_SECONDS:
                        # WHY: a daily quota (free tier: 20 requests/day/model) resets in hours;
                        # retrying only makes the user wait for the same answer.
                        raise LLMError(
                            f"Gemini quota exhausted for model {self.model_name} (the API says retry in "
                            f"{delay // 3600}h{(delay % 3600) // 60:02d}m). Set FORGE_GEMINI_MODEL to another model "
                            "or enable billing on the Google AI project.",
                            details={"http_status": 429, "retry_after_seconds": delay, "failure_kind": FAILURE_QUOTA,
                                     "quota_limit": quota_limit(str(exc))},
                        ) from exc
                    retryable = exc.code in RETRYABLE_STATUS and attempt < self._max_retries - 1
                    if not retryable:
                        kind = FAILURE_UNAVAILABLE if exc.code in RETRYABLE_STATUS else FAILURE_API
                        raise LLMError(f"Gemini API error during {step} (HTTP {exc.code}): {exc}",
                                       details={"http_status": exc.code, "failure_kind": kind}) from exc
                    less = exc.code in TIMEOUT_STATUS and self._think_less(config)
                    usage.retrying(step, _retry_message(exc.code, attempts + 1, self._max_retries, less_thinking=less))
                    time.sleep(min(30.0, 2.0 * 2**attempt))
                except Exception as exc:  # network errors, timeouts
                    logger.warning("Gemini %s got no answer (attempt %s): %s: %s", step, attempts, type(exc).__name__, exc)
                    if attempt >= self._max_retries - 1:
                        raise LLMError(f"Gemini request failed during {step}: {type(exc).__name__}: {exc}",
                                       details={"failure_kind": FAILURE_UNAVAILABLE}) from exc
                    less = "timeout" in type(exc).__name__.lower() and self._think_less(config)
                    usage.retrying(step, _retry_message(None, attempts + 1, self._max_retries, less_thinking=less))
                    time.sleep(min(30.0, 2.0 * 2**attempt))
            assert response is not None
            latency = (time.perf_counter() - started) * 1000
            meta = response.usage_metadata
            usage.record(
                CallRecord(
                    step=step,
                    model=self.model_name,
                    prompt_tokens=(meta.prompt_token_count or 0) if meta else 0,
                    output_tokens=(meta.candidates_token_count or 0) if meta else 0,
                    thinking_tokens=(meta.thoughts_token_count or 0) if meta else 0,
                    total_tokens=(meta.total_token_count or 0) if meta else 0,
                    latency_ms=round(latency, 1),
                    attempts=attempts,
                )
            )
            parsed = response.parsed
            if isinstance(parsed, schema):
                return parsed
            text = response.text or ""
            try:
                return schema.model_validate_json(text)
            except ValidationError as exc:
                if validation_attempt == 1:
                    raise LLMError(f"Gemini returned output that does not match the {schema.__name__} schema during {step}.",
                                   details={"failure_kind": FAILURE_SCHEMA}) from exc
                contents = (
                    f"{prompt}\n\nYour previous response did not match the required JSON schema. "
                    f"Validation errors: {exc.errors()[:5]}. Respond again with valid JSON only."
                )
        raise LLMError(f"Unreachable: no response for {step}")


_client_lock = threading.Lock()
_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _client
    with _client_lock:
        if _client is None:
            settings = get_settings()
            if not settings.llm_configured:
                raise ServiceUnavailableError("No LLM is configured. " + settings.llm_setup_hint)
            assert settings.gemini_api_key is not None
            _client = GeminiClient(
                api_key=settings.gemini_api_key.get_secret_value(),
                model_name=settings.gemini_model,
                temperature=settings.llm_temperature,
                timeout_seconds=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
        return _client


def set_llm_client_for_testing(client: LLMClient | None) -> None:
    global _client
    with _client_lock:
        _client = client
