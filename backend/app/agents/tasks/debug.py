"""Debugging and root-cause analysis (Module 4).

Intake (deterministic): parse the stack trace / error message, map frames to repository files, and seed
the investigation with the code around each repository frame plus a search for the error message.
Draft (LLM): problem summary, ranked root-cause hypotheses with evidence, a fix as exact-snippet edits,
side effects and how to verify.
Verify (deterministic + judge): edits must apply exactly once to the real file (then FORGE computes the
diff); root causes and claims are judged against the evidence.
Result: diffs for user review (never applied), plus files affected by the fix from the call/import graph.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.edits import check_edits
from app.agents.impact import affected_by_change, summarise_impact
from app.agents.stacktrace import extract_error_signals
from app.agents.tasks.base import Claim, IntakeResult, RepoFacts, TaskProfile
from app.agents.verification import Issue
from app.core.paths import resolve_within
from app.retrieval.context import Evidence
from app.tools.schemas import PlannedToolCall, ToolName

FRAME_CONTEXT_LINES = 15
MAX_SEED_FRAMES = 4


class RelevantLocation(BaseModel):
    evidence_id: str
    why_relevant: str


class RootCause(BaseModel):
    hypothesis: str
    likelihood: Literal["high", "medium", "low"]
    reasoning: str = Field(description="How the evidence leads to this cause, step by step")
    evidence_ids: list[str]


class ProposedEdit(BaseModel):
    file_path: str = Field(description="Repository path of a file that appears in the evidence")
    original_code: str = Field(description="Exact contiguous lines copied verbatim from the evidence, without line-number prefixes")
    replacement_code: str = Field(description="The code that should replace original_code")
    explanation: str


class DebugDraft(BaseModel):
    problem_summary: str
    relevant_locations: list[RelevantLocation]
    root_causes: list[RootCause] = Field(description="Most likely first")
    proposed_edits: list[ProposedEdit] = Field(description="Minimal fix; empty if the evidence does not justify one")
    fix_explanation: str = Field(description="Why the proposed edits should resolve the problem")
    side_effects: list[str]
    verification_steps: list[str] = Field(description="How a developer can confirm the diagnosis and the fix")
    claims: list[Claim]
    insufficient_evidence: bool
    missing_information: list[str]


class DebugTask(TaskProfile):
    name = "debug"
    draft_schema = DebugDraft
    planner_guidance = (
        "Goal: find the root cause of a reported bug. Inspect the code at the stack frames, the functions "
        "involved and their callers, and where the failing values come from. Prefer read_file_range for "
        "known frame locations and find_symbol for functions named in the trace."
    )

    def request_text(self, request: dict[str, Any]) -> str:
        text = request["description"]
        if request.get("error_text"):
            text += "\n\nError / stack trace:\n" + request["error_text"]
        return text

    def title(self, request: dict[str, Any]) -> str:
        return super().title({"description": request["description"]})

    def intake(self, state: Any, ctx: Any) -> IntakeResult:
        facts = RepoFacts.load(state["repo_id"])
        request = state["request"]
        signals = extract_error_signals(
            (request.get("error_text") or "") + "\n" + request["description"], facts.paths
        )
        seed_calls: list[PlannedToolCall] = []
        # Python tracebacks list the innermost frame last; that is where the error surfaced.
        for frame in list(reversed(signals.repo_frames))[:MAX_SEED_FRAMES]:
            seed_calls.append(
                PlannedToolCall(
                    tool=ToolName.READ_FILE_RANGE,
                    path=frame.repo_path,
                    start_line=max(1, frame.line - FRAME_CONTEXT_LINES),
                    end_line=frame.line + FRAME_CONTEXT_LINES,
                    reason=f"Code around stack frame {frame.repo_path}:{frame.line} ({frame.function})",
                )
            )
        for name in [f.function for f in reversed(signals.repo_frames) if f.function and not f.function.startswith("<")][:2]:
            seed_calls.append(PlannedToolCall(tool=ToolName.FIND_SYMBOL, name=name, reason="Function named in the stack trace"))
        if signals.exception_message:
            seed_calls.append(
                PlannedToolCall(tool=ToolName.SEARCH_CODE, query=signals.exception_message[:300], reason="Code related to the error message")
            )
        mapped = len(signals.repo_frames)
        summary = (
            f"Exception: {signals.exception_type or 'not identified'}; {len(signals.frames)} stack frame(s), "
            f"{mapped} mapped to repository files"
        )
        return IntakeResult(signals=signals.to_dict(), seed_calls=seed_calls, summary=summary)

    def draft_instructions(self, state: Any) -> str:
        return (
            "Diagnose the reported problem using only the evidence.\n"
            "- problem_summary: what fails, where, and under which input/state.\n"
            "- root_causes: ranked hypotheses; each must cite evidence and explain the causal chain. Label "
            "uncertain ones low likelihood rather than presenting them as fact.\n"
            "- proposed_edits: a minimal fix. original_code MUST be copied character-for-character from one "
            "evidence item (drop the '  42 | ' line-number prefixes) and must be unique in that file; FORGE "
            "rejects edits whose original text is not found. Leave empty if the evidence does not justify a fix.\n"
            "- side_effects: behaviour the fix could change for other callers.\n"
            "- claims: every factual statement with evidence ids (hypotheses as kind 'hypothesis').\n"
            "- If the relevant code was not retrieved, set insufficient_evidence=true and say what to look for."
        )

    def claims(self, draft: DebugDraft) -> list[Claim]:
        causes = [
            Claim(statement=f"Root cause ({c.likelihood} likelihood): {c.hypothesis}. {c.reasoning}", kind="hypothesis", evidence_ids=c.evidence_ids)
            for c in draft.root_causes
        ]
        return causes + list(draft.claims)

    def response_text(self, draft: DebugDraft) -> str:
        parts = [draft.problem_summary, draft.fix_explanation, *draft.side_effects]
        parts += [c.hypothesis + " " + c.reasoning for c in draft.root_causes]
        parts += [c.statement for c in draft.claims]
        return "\n".join(parts)

    def check(self, draft: DebugDraft, state: Any, ctx: Any, facts: RepoFacts) -> tuple[list[Issue], dict[str, Any]]:
        issues: list[Issue] = []
        evidence_paths = {e["file_path"] for e in state.get("evidence", [])}
        by_file: dict[str, list[tuple[str, str, str]]] = {}
        rejected = []
        for edit in draft.proposed_edits:
            path = edit.file_path.strip().lstrip("./")
            if path not in facts.paths:
                issues.append(Issue("edit", "error", f"Proposed edit targets `{edit.file_path}`, which is not in the repository."))
                rejected.append({"file_path": edit.file_path, "reason": "file not in repository", "explanation": edit.explanation})
                continue
            if path not in evidence_paths:
                issues.append(Issue("edit", "warning", f"Proposed edit to `{path}` was made without that file in the evidence."))
            by_file.setdefault(path, []).append((edit.original_code, edit.replacement_code, edit.explanation))

        checked = []
        for path, edits in by_file.items():
            text = resolve_within(ctx.tools.source_root, path).read_text(encoding="utf-8", errors="replace").lstrip("﻿")
            for result in check_edits(path, text, edits):
                if result.applied:
                    checked.append(result.to_dict())
                else:
                    issues.append(Issue("edit", "error", f"Edit to `{path}` cannot be applied: {result.reason}."))
                    rejected.append({"file_path": path, "reason": result.reason, "explanation": result.explanation})
        return issues, {"edits": checked, "rejected_edits": rejected}

    def build_result(self, draft: DebugDraft, state: Any, ctx: Any) -> dict[str, Any]:
        verification = state.get("verification") or {}
        extra = verification.get("extra", {})
        edits = extra.get("edits", [])
        impact = summarise_impact(
            [affected_by_change(state["repo_id"], e["file_path"], e["start_line"], e["end_line"]) for e in edits]
        )
        evidence = {e["id"]: e for e in state.get("evidence", [])}
        return {
            "problem_summary": draft.problem_summary,
            "signals": state.get("signals", {}),
            "relevant_locations": [
                {
                    "evidence_id": loc.evidence_id,
                    "location": (
                        f"{evidence[loc.evidence_id]['file_path']}:{evidence[loc.evidence_id]['start_line']}-{evidence[loc.evidence_id]['end_line']}"
                        if loc.evidence_id in evidence else None
                    ),
                    "why_relevant": loc.why_relevant,
                }
                for loc in draft.relevant_locations
            ],
            "root_causes": [c.model_dump() for c in draft.root_causes],
            "proposed_fix": {
                "explanation": draft.fix_explanation,
                "edits": edits,
                "rejected_edits": extra.get("rejected_edits", []),
                "applied_to_repository": False,
            },
            "affected_files": impact,
            "side_effects": draft.side_effects,
            "verification_steps": draft.verification_steps,
            "missing_information": draft.missing_information,
        }

    def trace_calls(self, state: Any, new_evidence: list[Evidence], round_no: int) -> list[PlannedToolCall]:
        # Round 1: trace who calls the innermost failing function (data that reached the bug came from somewhere).
        if round_no != 1:
            return []
        frames = (state.get("signals") or {}).get("frames", [])
        repo_frames = [f for f in frames if f.get("repo_path") and not f.get("external") and f.get("function")]
        if not repo_frames:
            return []
        name = repo_frames[-1]["function"]
        if name.startswith("<"):
            return []
        return [PlannedToolCall(tool=ToolName.FIND_CALLERS, name=name, reason="Trace callers of the failing function")]
