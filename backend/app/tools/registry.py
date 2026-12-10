"""The tool allowlist and the single place where model-requested actions are validated and run.

Flow for every tool call the planner or verifier requests:
    PlannedToolCall (LLM output) ─▶ tool name in allowlist? ─▶ map fields to the tool's args model
        ─▶ Pydantic validation (types, ranges, safe paths) ─▶ handler (read-only) ─▶ ToolResult
Rejected calls are not exceptions: they come back as `ok=False` results with the reason, are logged as
agent events, and count towards the "rejected tool call" metric used in evaluation.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.errors import ForgeError
from app.retrieval.context import Evidence
from app.tools import repo_tools
from app.tools.repo_tools import ToolContext, ToolOutput
from app.tools.schemas import (
    FindCallersArgs,
    FindSymbolArgs,
    GetFileDependenciesArgs,
    GetFileOutlineArgs,
    PlannedToolCall,
    ReadFileRangeArgs,
    SearchCodeArgs,
    ToolName,
)


@dataclass(frozen=True)
class ToolSpec:
    args_model: type[BaseModel]
    handler: Callable[[ToolContext, Any], ToolOutput]
    description: str
    # How to build raw args from the flat PlannedToolCall fields.
    to_args: Callable[[PlannedToolCall], dict[str, Any]]


TOOLS: dict[ToolName, ToolSpec] = {
    ToolName.SEARCH_CODE: ToolSpec(
        SearchCodeArgs, repo_tools.search_code,
        "Hybrid semantic + keyword search over code chunks. Args: query, optional top_k (1-12).",
        lambda c: {"query": c.query, **({"top_k": c.top_k} if c.top_k is not None else {})},
    ),
    ToolName.FIND_SYMBOL: ToolSpec(
        FindSymbolArgs, repo_tools.find_symbol,
        "Look up where a function/class/method is defined and return its code. Args: name.",
        lambda c: {"name": c.name},
    ),
    ToolName.READ_FILE_RANGE: ToolSpec(
        ReadFileRangeArgs, repo_tools.read_file_range,
        "Read specific lines of an indexed file (max 200 lines). Args: path, start_line, end_line.",
        lambda c: {"path": c.path, "start_line": c.start_line, "end_line": c.end_line},
    ),
    ToolName.GET_FILE_OUTLINE: ToolSpec(
        GetFileOutlineArgs, repo_tools.get_file_outline,
        "List a file's functions, classes and imports with line numbers. Args: path.",
        lambda c: {"path": c.path},
    ),
    ToolName.FIND_CALLERS: ToolSpec(
        FindCallersArgs, repo_tools.find_callers,
        "Find call sites of a function/method (who calls it). Args: name.",
        lambda c: {"symbol": c.name},
    ),
    ToolName.GET_FILE_DEPENDENCIES: ToolSpec(
        GetFileDependenciesArgs, repo_tools.get_file_dependencies,
        "Show which repository files a file imports and which files import it. Args: path.",
        lambda c: {"path": c.path},
    ),
}


@dataclass
class ToolResult:
    tool: str
    args: dict[str, Any]
    ok: bool
    summary: str
    evidence: list[Evidence] = field(default_factory=list)
    error: str | None = None
    duration_ms: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    def to_event(self) -> dict[str, Any]:
        return {
            "tool": self.tool,
            "args": self.args,
            "ok": self.ok,
            "summary": self.summary,
            "error": self.error,
            "evidence": [e.location() for e in self.evidence],
            "duration_ms": self.duration_ms,
        }


def describe_tools() -> str:
    return "\n".join(f"- {name.value}: {spec.description}" for name, spec in TOOLS.items())


def execute_tool(ctx: ToolContext, call: PlannedToolCall) -> ToolResult:
    started = time.perf_counter()
    spec = TOOLS.get(call.tool)
    if spec is None:  # unreachable with the enum, kept as an explicit allowlist check
        return ToolResult(str(call.tool), {}, False, "Tool not allowed", error="not_allowlisted")
    raw_args = {k: v for k, v in spec.to_args(call).items() if v is not None}
    try:
        args = spec.args_model.model_validate(raw_args)
    except (ValidationError, ForgeError) as exc:
        message = exc.message if isinstance(exc, ForgeError) else "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        return ToolResult(call.tool.value, raw_args, False, "Rejected: invalid arguments", error=message)
    try:
        output = spec.handler(ctx, args)
    except ForgeError as exc:
        return ToolResult(call.tool.value, args.model_dump(), False, "Tool failed", error=exc.message)
    duration = round((time.perf_counter() - started) * 1000, 1)
    return ToolResult(
        call.tool.value, args.model_dump(), True, output.summary, output.evidence, None, duration, output.data
    )
