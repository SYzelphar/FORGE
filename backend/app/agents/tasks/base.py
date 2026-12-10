"""What differs between investigation types, behind one small interface.

The graph (planner -> researcher -> drafter -> verifier -> finalizer) is identical for every task. A
`TaskProfile` supplies only the task-specific parts:
* `intake`          deterministic pre-analysis -> signals, seed evidence, seed tool calls
* `draft_schema`    the structured output the drafter must produce
* `instructions`    task wording for planner and drafter prompts
* `claims`          which statements the LLM judge must verify
* `check`           task-specific deterministic verification (edits apply, quotes exist, tests parse...)
* `build_result`    the task's final, user-facing sections
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from pydantic import BaseModel, Field, field_validator

from app.models import repository_store as store
from app.models.database import transaction
from app.retrieval.context import Evidence
from app.tools.schemas import PlannedToolCall

if TYPE_CHECKING:
    from app.agents.state import AgentContext, InvestigationState
    from app.agents.verification import Issue


class Claim(BaseModel):
    statement: str
    # "absence" = something asked about is not in the retrieved evidence. It is the one kind that may cite
    # nothing: absence has no line to point at (ADR-025). It is scoped to what was searched, never to
    # the whole repository.
    kind: Literal["fact", "inference", "hypothesis", "absence"]
    evidence_ids: list[str] = Field(default_factory=list, description="Evidence ids such as E1 that support it")

    @field_validator("evidence_ids", mode="before")
    @classmethod
    def _split_combined_ids(cls, value: Any) -> Any:
        # WHY: real models sometimes put several ids in one entry ("E1, E4, E6" or "[E2]"); the same
        # combined form is already accepted in answer text. Seen in the 2026-12-10 v2 answer evaluation,
        # where it was counted as a citation of unknown evidence.
        if not isinstance(value, list):
            return value
        ids: list[str] = []
        for item in value:
            for part in re.split(r"[,\s]+", str(item).strip().strip("[]")):
                part = part.strip("[]")
                if part and part not in ids:
                    ids.append(part)
        return ids


class PlanOutput(BaseModel):
    understanding: str = Field(description="One or two sentences restating what must be found out")
    steps: list[str] = Field(description="Investigation steps in order")
    tool_calls: list[PlannedToolCall] = Field(description="Read-only tool calls to gather evidence")


class JudgeVerdict(BaseModel):
    claim_index: int = Field(description="1-based index of the claim being judged")
    verdict: Literal["supported", "partially_supported", "unsupported"]
    explanation: str


class JudgeOutput(BaseModel):
    verdicts: list[JudgeVerdict]
    missing_information: list[str]
    follow_up_tool_calls: list[PlannedToolCall]


@dataclass
class IntakeResult:
    signals: dict[str, Any] = field(default_factory=dict)
    seed_evidence: list[Evidence] = field(default_factory=list)
    seed_calls: list[PlannedToolCall] = field(default_factory=list)
    summary: str = ""


@dataclass
class RepoFacts:
    """Facts about the repository that verification needs, loaded once per verification."""

    paths: set[str]
    line_counts: dict[str, int]
    symbol_names: set[str]

    @classmethod
    def load(cls, repo_id: str) -> RepoFacts:
        with transaction() as conn:
            files = store.list_files(conn, repo_id)
            names = {r[0] for r in conn.execute("SELECT DISTINCT name FROM symbols WHERE repo_id = ?", (repo_id,))}
        return cls({f["path"] for f in files}, {f["path"]: f["line_count"] for f in files}, names)


class TaskProfile:
    name: ClassVar[str]
    draft_schema: ClassVar[type[BaseModel]]
    use_judge: ClassVar[bool] = True
    planner_guidance: ClassVar[str] = ""

    def request_text(self, request: dict[str, Any]) -> str:
        raise NotImplementedError

    def title(self, request: dict[str, Any]) -> str:
        text = " ".join(self.request_text(request).split())
        return text[:90] + ("…" if len(text) > 90 else "")

    def intake(self, state: InvestigationState, ctx: AgentContext) -> IntakeResult:
        return IntakeResult()

    def direct_plan(self, state: InvestigationState, ctx: AgentContext) -> PlanOutput | None:
        """A deterministic plan that replaces the LLM planner, or None to plan with the LLM (default)."""
        return None

    def draft_instructions(self, state: InvestigationState) -> str:
        raise NotImplementedError

    def claims(self, draft: Any) -> list[Claim]:
        return list(getattr(draft, "claims", []))

    def response_text(self, draft: Any) -> str:
        """All free text of the draft, for path / citation / identifier checks."""
        return json.dumps(draft.model_dump(mode="json"))

    def insufficient(self, draft: Any) -> bool:
        return bool(getattr(draft, "insufficient_evidence", False))

    def check(self, draft: Any, state: InvestigationState, ctx: AgentContext, facts: RepoFacts) -> tuple[list[Issue], dict[str, Any]]:
        return [], {}

    def build_result(self, draft: Any, state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
        raise NotImplementedError

    def trace_calls(self, state: InvestigationState, new_evidence: list[Evidence], round_no: int) -> list[PlannedToolCall]:
        """Extra relationship-tracing calls the researcher makes automatically (default: none)."""
        return []


def signals_text(signals: dict[str, Any]) -> str:
    if not signals:
        return "(none)"
    return json.dumps(signals, indent=1, default=str)[:6000]
