"""LLM access for the agent workflow (ADR-011).

The rest of the backend depends only on the `LLMClient` protocol: "give me an object of this Pydantic
type for this prompt". Gemini, OpenAI and Anthropic each implement it with their official SDK, asking for
JSON constrained by the schema; the result is then validated with Pydantic — so every LLM output that
reaches the workflow is a typed, checked object, never free text that we parse with regexes.

`StructuredClient` holds what must behave the same for every provider (below); a provider only says how to
send one request and what its errors mean (ADR-033).

Reliability:
* transient API errors (429 rate limit, 5xx) are retried with exponential backoff;
* after a timeout the retry asks for low thinking, because the same request tends to hang the same way;
* if the model returns JSON that does not match the schema, the call is retried once with the
  validation error appended to the prompt;
* a stopped run (ADR-032) sends nothing more;
* every call's token usage and latency is recorded in a `UsageTracker` for metrics and cost estimates.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.config import Settings, get_settings
from app.core.errors import LLMError, RunStopped, ServiceUnavailableError

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = frozenset({408, 429, 500, 502, 503, 504, 529})  # 529: Anthropic is overloaded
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
    # Set when the user stops the run. Checked around every call: a request already sent cannot be recalled.
    stop: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def retrying(self, step: str, message: str) -> None:
        if self.on_retry is not None:
            self.on_retry(step, message)

    def raise_if_stopped(self) -> None:
        if self.stop.is_set():
            raise RunStopped

    def wait(self, seconds: float) -> None:
        """Back off before a retry, but wake up at once if the run is stopped."""
        self.stop.wait(seconds)
        self.raise_if_stopped()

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


def _retry_message(provider: str, http_status: int | None, next_attempt: int, max_attempts: int, *, less_thinking: bool = False) -> str:
    """What the user is told about a retry. Never the raw error, which can quote the request."""
    if http_status == 429:
        reason = f"{provider} is limiting requests"
    elif http_status in (None, 408, 504):
        reason = f"{provider} did not answer in time"
    else:
        reason = f"{provider} had a temporary problem"
    code = f" (HTTP {http_status})" if http_status else ""
    how = " with less thinking" if less_thinking else ""
    return f"{reason}{code}; trying again{how}, attempt {next_attempt} of {max_attempts}"


class LLMClient(Protocol):
    model_name: str

    def generate_structured(self, *, system: str, prompt: str, schema: type[T], step: str, usage: UsageTracker) -> T: ...


@dataclass
class Reply:
    """One answer from a provider, in FORGE's terms."""

    text: str
    prompt_tokens: int = 0
    output_tokens: int = 0  # visible output; thinking is counted apart
    thinking_tokens: int = 0
    total_tokens: int = 0
    parsed: BaseModel | None = None
    unusable: str | None = None  # why there is no complete answer ("declined to answer"); its text is never parsed


@dataclass
class Failure:
    """What a failed request means, whichever SDK raised it."""

    status: int | None = None  # HTTP status; None if no answer arrived
    retryable: bool = True
    timed_out: bool = False
    # A plain explanation for errors only the user can fix. It ends the call at once and replaces the raw
    # error, which can quote part of the API key.
    message: str | None = None
    kind: str | None = None  # defaults to unavailable / api, by `retryable`
    details: dict[str, Any] = field(default_factory=dict)
    wait: float = 0.0  # seconds the server asked for


class StructuredClient:
    """The behaviour every provider shares: retries, stopping, usage records, validation and one repair."""

    provider: ClassVar[str]

    def __init__(self, model_name: str, max_retries: int) -> None:
        self.model_name = model_name
        self._max_retries = max(1, max_retries)

    # --- what a provider implements ---

    def _send(self, system: str, contents: str, schema: type[BaseModel], *, less_thinking: bool, usage: UsageTracker) -> Reply:
        """Send one request. Raises the SDK's own errors, or RunStopped."""
        raise NotImplementedError

    def _failure(self, exc: Exception) -> Failure:
        raise NotImplementedError

    def _can_think_less(self) -> bool:
        """Whether this model accepts a lower thinking level (older ones reject the setting with HTTP 400)."""
        raise NotImplementedError

    # --- shared ---

    def _ask(self, system: str, contents: str, schema: type[BaseModel], step: str, usage: UsageTracker) -> tuple[Reply, int]:
        less = False
        for attempt in range(1, self._max_retries + 1):
            usage.raise_if_stopped()
            try:
                return self._send(system, contents, schema, less_thinking=less, usage=usage), attempt
            except RunStopped:
                raise
            except Exception as exc:
                failure = self._failure(exc)
                logger.warning("%s %s failed (HTTP %s, attempt %s): %s", self.provider, step, failure.status, attempt,
                               failure.message or f"{type(exc).__name__}: {exc}")
                if failure.message or not failure.retryable or attempt == self._max_retries:
                    raise self._error(step, exc, failure) from exc
                # WHY: a request that timed out tends to hang the same way again in hidden thinking (ADR-011).
                think_less = failure.timed_out and self._can_think_less()
                less = less or think_less
                usage.retrying(step, _retry_message(self.provider, failure.status, attempt + 1, self._max_retries, less_thinking=think_less))
                usage.wait(max(failure.wait, min(30.0, 2.0 * 2 ** (attempt - 1))))
        raise AssertionError("unreachable: the last attempt returns or raises")

    def _error(self, step: str, exc: Exception, failure: Failure) -> LLMError:
        details = {"failure_kind": failure.kind or (FAILURE_UNAVAILABLE if failure.retryable else FAILURE_API), **failure.details}
        if failure.status is None:
            return LLMError(failure.message or f"{self.provider} request failed during {step}: {type(exc).__name__}: {exc}", details=details)
        return LLMError(failure.message or f"{self.provider} API error during {step} (HTTP {failure.status}): {exc}",
                        details={"http_status": failure.status, **details})

    def generate_structured(self, *, system: str, prompt: str, schema: type[T], step: str, usage: UsageTracker) -> T:
        contents = prompt
        for validation_attempt in range(2):
            started = time.perf_counter()
            reply, attempts = self._ask(system, contents, schema, step, usage)
            usage.record(
                CallRecord(
                    step=step,
                    model=self.model_name,
                    prompt_tokens=reply.prompt_tokens,
                    output_tokens=reply.output_tokens,
                    thinking_tokens=reply.thinking_tokens,
                    total_tokens=reply.total_tokens,
                    latency_ms=round((time.perf_counter() - started) * 1000, 1),
                    attempts=attempts,
                )
            )
            if reply.unusable:
                raise LLMError(f"{self.provider} {reply.unusable} during {step}.", details={"failure_kind": FAILURE_SCHEMA})
            if isinstance(reply.parsed, schema):
                return reply.parsed
            try:
                return schema.model_validate_json(reply.text)
            except ValidationError as exc:
                if validation_attempt == 1:
                    raise LLMError(f"{self.provider} returned output that does not match the {schema.__name__} schema during {step}.",
                                   details={"failure_kind": FAILURE_SCHEMA}) from exc
                contents = (
                    f"{prompt}\n\nYour previous response did not match the required JSON schema. "
                    f"Validation errors: {exc.errors()[:5]}. Respond again with valid JSON only."
                )
        raise AssertionError("unreachable: the second attempt returns or raises")


def account_failure(provider: str, model: str, status: int | None, *, no_credit: bool, unknown_model: bool) -> Failure | None:
    """Errors that only the account's owner can fix, in plain words; None for anything else."""
    where = get_settings().llm_settings_place
    if no_credit:
        return Failure(status, retryable=False, kind=FAILURE_QUOTA,
                       message=f"The {provider} account behind this API key has no credit left or reached its spending limit. Check its billing page.")
    if status == 401:
        return Failure(status, retryable=False, message=f"{provider} did not accept the API key. Check the key in {where}.")
    if unknown_model:
        return Failure(status, retryable=False, message=f"{provider} has no model named {model} for this API key. Choose another model in {where}.")
    if status == 403:
        return Failure(status, retryable=False, message=f"{provider} does not allow this API key to use {model} from here (HTTP 403).")
    return None


def http_failure(provider: str, status: int | None, headers: Any = None) -> Failure:
    """Any other HTTP error: retried if it is temporary and the server does not ask for a long wait."""
    try:
        wait = max(0.0, float((headers or {}).get("retry-after") or 0))
    except ValueError:  # an HTTP date; the normal back-off is good enough
        wait = 0.0
    if wait > MAX_WAIT_SECONDS:
        return Failure(status, retryable=False, kind=FAILURE_QUOTA, details={"retry_after_seconds": int(wait)},
                       message=f"{provider} is limiting this API key and asks to wait {round(wait / 60) or 1} min. Try again later.")
    return Failure(status, retryable=status is None or status in RETRYABLE_STATUS, timed_out=status in TIMEOUT_STATUS, wait=wait)


class GeminiClient(StructuredClient):
    provider = "Gemini"

    def __init__(self, api_key: str, model_name: str, temperature: float, timeout_seconds: int, max_retries: int) -> None:
        from google import genai
        from google.genai import errors, types

        super().__init__(model_name, max_retries)
        self._types = types
        self._errors = errors
        self._temperature = temperature
        self._client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=timeout_seconds * 1000))

    def _can_think_less(self) -> bool:
        # WHY: Gemini 3 can stay in its hidden thinking until the deadline and send nothing. Measured on one
        # draft: no output in 120 s, twice; with low thinking the same request finished in 10 s.
        return self.model_name.startswith("gemini-3")

    def _send(self, system: str, contents: str, schema: type[BaseModel], *, less_thinking: bool, usage: UsageTracker) -> Reply:
        config = self._types.GenerateContentConfig(
            system_instruction=system,
            temperature=self._temperature,
            response_mime_type="application/json",
            response_schema=schema,
        )
        if less_thinking:
            config.thinking_config = self._types.ThinkingConfig(thinking_level=self._types.ThinkingLevel.LOW)
        response = self._client.models.generate_content(model=self.model_name, contents=contents, config=config)
        meta = response.usage_metadata
        return Reply(
            text=response.text or "",
            parsed=response.parsed if isinstance(response.parsed, BaseModel) else None,
            prompt_tokens=(meta.prompt_token_count or 0) if meta else 0,
            output_tokens=(meta.candidates_token_count or 0) if meta else 0,
            thinking_tokens=(meta.thoughts_token_count or 0) if meta else 0,
            total_tokens=(meta.total_token_count or 0) if meta else 0,
        )

    def _failure(self, exc: Exception) -> Failure:
        if not isinstance(exc, self._errors.APIError):  # network errors, timeouts
            return Failure(timed_out="timeout" in type(exc).__name__.lower())
        delay = server_retry_delay(str(exc))
        if exc.code == 429 and delay is not None and delay > MAX_WAIT_SECONDS:
            # WHY: a daily quota (free tier: 20 requests/day/model) resets in hours;
            # retrying only makes the user wait for the same answer.
            return Failure(429, retryable=False, kind=FAILURE_QUOTA,
                           message=f"Gemini quota exhausted for model {self.model_name} (the API says retry in "
                                   f"{delay // 3600}h{(delay % 3600) // 60:02d}m). Set FORGE_GEMINI_MODEL to another model "
                                   "or enable billing on the Google AI project.",
                           details={"retry_after_seconds": delay, "quota_limit": quota_limit(str(exc))})
        return Failure(exc.code, retryable=exc.code in RETRYABLE_STATUS, timed_out=exc.code in TIMEOUT_STATUS)


_client_lock = threading.Lock()
_client: LLMClient | None = None


def get_llm_client() -> LLMClient:
    global _client
    with _client_lock:
        if _client is None:
            settings = get_settings()
            if not settings.llm_configured:
                raise ServiceUnavailableError("No LLM is configured. " + settings.llm_setup_hint)
            common: dict[str, Any] = {
                "api_key": settings.llm_api_key,
                "model_name": settings.llm_model,
                "timeout_seconds": settings.llm_timeout_seconds,
                "max_retries": settings.llm_max_retries,
            }
            if settings.llm_provider == "openai":
                from app.llm.openai_client import OpenAIClient

                _client = OpenAIClient(**common)
            elif settings.llm_provider == "anthropic":
                from app.llm.anthropic_client import AnthropicClient

                _client = AnthropicClient(**common)
            else:
                _client = GeminiClient(**common, temperature=settings.llm_temperature)
        return _client


def set_llm_client_for_testing(client: LLMClient | None) -> None:
    global _client
    with _client_lock:
        _client = client
