"""Argument schemas for every allowlisted tool.

These are the backend's independent validation of what the model asked for: lengths, ranges and
identifier shapes are enforced here, regardless of what the LLM's JSON schema claimed.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator

from app.core.paths import normalize_relative_path

MAX_READ_SPAN = 200


class ToolName(StrEnum):
    SEARCH_CODE = "search_code"
    FIND_SYMBOL = "find_symbol"
    READ_FILE_RANGE = "read_file_range"
    GET_FILE_OUTLINE = "get_file_outline"
    FIND_CALLERS = "find_callers"
    GET_FILE_DEPENDENCIES = "get_file_dependencies"


_IDENTIFIER = r"^[A-Za-z_$][A-Za-z0-9_$]*(\.[A-Za-z_$][A-Za-z0-9_$]*){0,5}$"


class _PathArgs(BaseModel):
    path: str = Field(min_length=1, max_length=500)

    @field_validator("path")
    @classmethod
    def _safe_path(cls, value: str) -> str:
        return normalize_relative_path(value)  # raises UnsafeInputError on traversal/absolute paths


class SearchCodeArgs(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    top_k: int = Field(default=6, ge=1, le=12)


class FindSymbolArgs(BaseModel):
    name: str = Field(min_length=1, max_length=200, pattern=_IDENTIFIER)


class ReadFileRangeArgs(_PathArgs):
    start_line: int = Field(ge=1, le=1_000_000)
    end_line: int = Field(ge=1, le=1_000_000)

    @model_validator(mode="after")
    def _check_range(self) -> ReadFileRangeArgs:
        if self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line")
        if self.end_line - self.start_line + 1 > MAX_READ_SPAN:
            raise ValueError(f"A single read is limited to {MAX_READ_SPAN} lines")
        return self


class GetFileOutlineArgs(_PathArgs):
    pass


class FindCallersArgs(BaseModel):
    symbol: str = Field(min_length=1, max_length=200, pattern=_IDENTIFIER)


class GetFileDependenciesArgs(_PathArgs):
    pass


class PlannedToolCall(BaseModel):
    """A tool request as the LLM expresses it (flat, so it fits Gemini's JSON-schema subset).

    Only the fields relevant to `tool` are used; `registry.execute_tool` maps them onto the tool's own
    argument model, which is where validation actually happens.
    """

    tool: ToolName
    reason: str = Field(default="", description="Why this call helps the investigation")
    query: str | None = Field(default=None, description="search_code: natural language or keywords")
    top_k: int | None = Field(default=None, description="search_code: number of results, 1-12 (default 6)")
    name: str | None = Field(default=None, description="find_symbol / find_callers: function, class or method name")
    path: str | None = Field(default=None, description="read_file_range / get_file_outline / get_file_dependencies")
    start_line: int | None = None
    end_line: int | None = None
