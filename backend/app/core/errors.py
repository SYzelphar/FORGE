"""Domain errors with a stable machine-readable code.

Services raise these; `app.main` converts them into the single API error shape:
    {"error": {"code": "...", "message": "...", "details": {...}}}
"""

from __future__ import annotations

from typing import Any


class ForgeError(Exception):
    status_code: int = 400
    code: str = "bad_request"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}


class NotFoundError(ForgeError):
    status_code = 404
    code = "not_found"


class ValidationFailedError(ForgeError):
    status_code = 422
    code = "validation_error"


class ConflictError(ForgeError):
    status_code = 409
    code = "conflict"


class LimitExceededError(ForgeError):
    status_code = 413
    code = "limit_exceeded"


class UnsafeInputError(ForgeError):
    """Input rejected for security reasons (path traversal, zip bombs, disallowed hosts...)."""

    status_code = 400
    code = "unsafe_input"


class ServiceUnavailableError(ForgeError):
    """A required external capability (LLM key, Docker) is not available."""

    status_code = 503
    code = "unavailable"


class RunStopped(Exception):
    """The user stopped this investigation. Not a ForgeError: a step must not report it as a failure."""


class LLMError(ForgeError):
    status_code = 502
    code = "llm_error"
