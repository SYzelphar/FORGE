"""Small shared helpers."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any


def utc_now() -> str:
    """ISO-8601 UTC timestamp, the only timestamp format stored in the database."""
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    """Short, URL-safe, prefixed identifier such as `repo_3f9a1c2b7d4e`."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def from_json(value: str | None, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    return json.loads(value)


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 20)] + f"\n... [truncated {len(text) - limit + 20} chars]"
