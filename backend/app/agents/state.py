"""Shared state and runtime context for the investigation StateGraph (ADR-010).

`InvestigationState` is the single dict every node reads and partially updates (LangGraph merges each
node's returned keys into it). It holds only JSON-serialisable data, so the full state of any run can be
logged, persisted and replayed. Live objects (LLM client, tool context, event sink) are not state; they
are passed separately as the graph's runtime context (`AgentContext`).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypedDict

from app.core.config import Settings
from app.llm.client import LLMClient, UsageTracker
from app.tools.repo_tools import ToolContext


class InvestigationState(TypedDict, total=False):
    investigation_id: str
    repo_id: str
    repo_name: str
    task_type: str  # ask | debug | review | testgen
    request: dict[str, Any]
    signals: dict[str, Any]  # deterministic facts extracted at intake (stack frames, static findings...)
    seed_calls: list[dict[str, Any]]  # tool calls implied by the signals
    plan: dict[str, Any]
    pending_calls: list[dict[str, Any]]  # tool calls for the next research round
    executed_calls: list[dict[str, Any]]  # every tool call so far, with outcome
    evidence: list[dict[str, Any]]  # Evidence items, ids E1..En
    research_round: int
    draft: dict[str, Any] | None
    verification: dict[str, Any] | None
    verification_history: list[dict[str, Any]]
    final: dict[str, Any] | None
    error: str | None


class EventSink:
    """Receives human-readable workflow events (rendered as the UI's agent activity panel)."""

    def emit(self, node: str, event_type: str, message: str, data: dict[str, Any] | None = None) -> None:
        raise NotImplementedError


class MemoryEventSink(EventSink):
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    def emit(self, node: str, event_type: str, message: str, data: dict[str, Any] | None = None) -> None:
        self.events.append({"node": node, "event_type": event_type, "message": message, "data": data})


@dataclass
class AgentContext:
    llm: LLMClient
    tools: ToolContext
    events: EventSink
    usage: UsageTracker
    settings: Settings
