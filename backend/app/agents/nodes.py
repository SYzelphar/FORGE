"""The workflow steps of the investigation graph.

    intake ─▶ planner ─▶ researcher ─▶ drafter ─▶ verifier ─┬─▶ finalizer
                              ▲                             │
                              └──── follow-up research ─────┘   (bounded by FORGE_MAX_RESEARCH_ROUNDS)

Roles (ADR-010): planner = LLM; researcher = deterministic tool execution; verifier = deterministic
checks + LLM judge. intake / drafter / finalizer are ordinary steps.

Every node receives the shared state and the runtime context, returns only the keys it changes, and
reports what it is doing through `ctx.events` — those events are the UI's agent activity panel.
Any exception becomes `state["error"]` and routes straight to the finalizer, so a failure never leaves
an investigation hanging.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from langgraph.runtime import Runtime

from app.agents.state import AgentContext, InvestigationState
from app.agents.tasks import TASKS
from app.agents.tasks.base import JudgeOutput, PlanOutput, RepoFacts, signals_text
from app.agents.verification import (
    Issue,
    check_claim_citations,
    check_identifiers,
    check_path_mentions,
    check_text_references,
    compute_confidence,
)
from app.core.errors import ForgeError, LLMError, RunStopped
from app.llm.prompts import DRAFT_TEMPLATE, JUDGE_TEMPLATE, PLANNER_TEMPLATE, SYSTEM_PROMPT
from app.retrieval.context import Evidence, build_context, merge_evidence
from app.tools.registry import describe_tools, execute_tool
from app.tools.schemas import PlannedToolCall, ToolName

logger = logging.getLogger(__name__)

# Phase labels shown in the UI's activity panel, per tool.
TOOL_PHASE = {
    ToolName.SEARCH_CODE: ("searching", "Searching repository"),
    ToolName.FIND_SYMBOL: ("retrieving", "Retrieving relevant code"),
    ToolName.READ_FILE_RANGE: ("retrieving", "Retrieving relevant code"),
    ToolName.GET_FILE_OUTLINE: ("retrieving", "Inspecting file structure"),
    ToolName.FIND_CALLERS: ("tracing", "Tracing dependencies"),
    ToolName.GET_FILE_DEPENDENCIES: ("tracing", "Tracing dependencies"),
}


def _evidence(state: InvestigationState) -> list[Evidence]:
    return [Evidence(**item) for item in state.get("evidence", [])]


def node(name: str, label: str, phase: str) -> Callable:
    """Wrap a step: start/end events with timing, and errors converted into state['error']."""

    def decorate(fn: Callable[[InvestigationState, AgentContext], dict[str, Any]]) -> Callable:
        def run(state: InvestigationState, runtime: Runtime[AgentContext]) -> dict[str, Any]:
            ctx = runtime.context
            ctx.events.emit(name, "node_start", label, {"phase": phase})
            started = time.perf_counter()
            try:
                update = fn(state, ctx) or {}
            except RunStopped:
                raise  # not a failure of this step: it ends the whole run
            except ForgeError as exc:
                ctx.events.emit(name, "error", exc.message, {"phase": phase})
                update = {"error": exc.message}
            except Exception as exc:  # unexpected: keep the run alive long enough to report it
                logger.exception("Node %s failed", name)
                message = f"{name} failed: {type(exc).__name__}: {exc}"
                ctx.events.emit(name, "error", message, {"phase": phase})
                update = {"error": message}
            duration = round((time.perf_counter() - started) * 1000, 1)
            ctx.events.emit(name, "node_end", f"{label}: done", {"phase": phase, "duration_ms": duration})
            return update

        run.__name__ = fn.__name__
        return run

    return decorate


# --- intake -------------------------------------------------------------------------------------


@node("intake", "Understanding the request", "planning")
def intake(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    result = task.intake(state, ctx)
    evidence, added = merge_evidence([], result.seed_evidence, ctx.settings.max_evidence_items)
    if result.summary:
        ctx.events.emit("intake", "info", result.summary, {"phase": "planning", "signals": result.signals})
    if added:
        ctx.events.emit("intake", "info", f"Loaded target code as {', '.join(e.id for e in added)}",
                        {"phase": "retrieving", "evidence": [e.location() for e in added]})
    return {
        "signals": result.signals,
        "seed_calls": [c.model_dump(mode="json") for c in result.seed_calls],
        "evidence": [e.model_dump() for e in evidence],
        "research_round": 0,
        "executed_calls": [],
        "verification_history": [],
    }


# --- planner ------------------------------------------------------------------------------------


def _call_key(call: PlannedToolCall) -> tuple:
    return (call.tool.value, (call.query or "").strip().lower(), call.name, call.path, call.start_line, call.end_line)


def _dedupe_calls(calls: list[PlannedToolCall], limit: int) -> list[PlannedToolCall]:
    seen, unique = set(), []
    for call in calls:
        key = _call_key(call)
        if key not in seen:
            seen.add(key)
            unique.append(call)
    return unique[:limit]


@node("planner", "Planning investigation", "planning")
def planner(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    seed_calls = [PlannedToolCall(**c) for c in state.get("seed_calls", [])]
    seed_note = (
        "FORGE will already run these calls from the signals (do not repeat them):\n"
        + "\n".join(f"- {c.tool.value} {c.model_dump(exclude_none=True, exclude={'tool', 'reason'})}" for c in seed_calls)
        if seed_calls else ""
    )
    prompt = PLANNER_TEMPLATE.format(
        repo_name=state["repo_name"],
        task_type=state["task_type"],
        task_guidance=task.planner_guidance,
        request_text=task.request_text(state["request"]),
        signals=signals_text(state.get("signals", {})),
        seed_note=seed_note,
        tools=describe_tools(),
        max_calls=ctx.settings.max_tool_calls_per_round,
    )
    direct = task.direct_plan(state, ctx)
    try:
        if direct is not None:
            plan = direct  # deterministic plan (fast path, ADR-025): no LLM call
        else:
            plan = ctx.llm.generate_structured(system=SYSTEM_PROMPT, prompt=prompt, schema=PlanOutput, step="planner", usage=ctx.usage)
    except LLMError as exc:
        # Degrade gracefully: a keyword+semantic search for the request still gathers useful evidence.
        ctx.events.emit("planner", "warning", f"LLM planning failed ({exc.message}); using a fallback plan", {"phase": "planning"})
        plan = PlanOutput(
            understanding="Fallback plan (LLM planner unavailable).",
            steps=["Search the repository for the request text."],
            tool_calls=[PlannedToolCall(tool=ToolName.SEARCH_CODE, query=task.request_text(state["request"])[:400], reason="fallback")],
        )
    calls = _dedupe_calls(seed_calls + plan.tool_calls, ctx.settings.max_tool_calls_per_round)
    ctx.events.emit(
        "planner", "plan", plan.understanding,
        {"phase": "planning", "steps": plan.steps, "tool_calls": [c.model_dump(mode="json", exclude_none=True) for c in calls]},
    )
    return {"plan": plan.model_dump(mode="json"), "pending_calls": [c.model_dump(mode="json") for c in calls]}


# --- researcher ---------------------------------------------------------------------------------


@node("researcher", "Researching the repository", "searching")
def researcher(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    round_no = state.get("research_round", 0) + 1
    ctx.tools.round = round_no
    executed = list(state.get("executed_calls", []))
    seen = {e["key"] for e in executed}
    gathered: list[Evidence] = []

    def run_call(call: PlannedToolCall) -> None:
        key = "|".join(str(part) for part in _call_key(call))
        if key in seen:
            ctx.events.emit("researcher", "info", f"Skipped repeated call {call.tool.value}", {"phase": "searching"})
            return
        seen.add(key)
        phase, label = TOOL_PHASE[call.tool]
        ctx.events.emit("researcher", "tool_call", f"{label}: {call.tool.value}",
                        {"phase": phase, "call": call.model_dump(mode="json", exclude_none=True)})
        result = execute_tool(ctx.tools, call)
        event_type = "tool_result" if result.ok else "warning"
        ctx.events.emit("researcher", event_type, result.summary if result.ok else f"{result.summary}: {result.error}",
                        {"phase": phase, **result.to_event()})
        executed.append({**result.to_event(), "key": key, "round": round_no})
        gathered.extend(result.evidence)

    for call in [PlannedToolCall(**c) for c in state.get("pending_calls", [])][: ctx.settings.max_tool_calls_per_round]:
        run_call(call)
    for call in task.trace_calls(state, gathered, round_no):
        run_call(call)

    merged, added = merge_evidence(_evidence(state), gathered, ctx.settings.max_evidence_items)
    ctx.events.emit(
        "researcher", "info",
        f"Round {round_no}: {len(added)} new evidence item(s), {len(merged)} total",
        {"phase": "retrieving", "added": [f"{e.id} {e.location()}" for e in added]},
    )
    return {
        "evidence": [e.model_dump() for e in merged],
        "executed_calls": executed,
        "pending_calls": [],
        "research_round": round_no,
    }


# --- drafter ------------------------------------------------------------------------------------


@node("drafter", "Drafting findings", "drafting")
def drafter(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    evidence = _evidence(state)
    block, included = build_context(evidence, ctx.settings.context_char_budget)
    revision_note = ""
    previous = state.get("verification")
    if previous:
        problems = [i["message"] for i in previous.get("issues", []) if i["severity"] == "error"]
        problems += [f"Claim {v['claim_index']} judged {v['verdict']}: {v['explanation']}" for v in previous.get("verdicts", []) if v["verdict"] != "supported"]
        if problems:
            revision_note = (
                "A previous draft was rejected by the verifier for these reasons; new evidence has been added. "
                "Fix them, and drop any statement the evidence still does not support:\n- " + "\n- ".join(problems[:12])
            )
    prompt = DRAFT_TEMPLATE.format(
        task_type=state["task_type"],
        task_instructions=task.draft_instructions(state),
        request_text=task.request_text(state["request"]),
        signals=signals_text(state.get("signals", {})),
        evidence=block,
        revision_note=revision_note,
    )
    ctx.events.emit("drafter", "info", f"Writing findings from {len(included)} evidence item(s)", {"phase": "drafting"})
    draft = ctx.llm.generate_structured(
        system=SYSTEM_PROMPT, prompt=prompt, schema=task.draft_schema,
        step=f"drafter.round{state.get('research_round', 1)}", usage=ctx.usage,
    )
    return {"draft": draft.model_dump(mode="json")}


# --- verifier -----------------------------------------------------------------------------------


@node("verifier", "Verifying evidence", "verifying")
def verifier(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    draft = task.draft_schema.model_validate(state["draft"])
    evidence = _evidence(state)
    evidence_ids = {e.id for e in evidence}
    facts = RepoFacts.load(state["repo_id"])
    claims = task.claims(draft)
    text = task.response_text(draft)

    issues: list[Issue] = []
    issues += check_claim_citations(claims, evidence_ids)
    issues += check_text_references(text, evidence_ids)
    path_issues, unknown_paths = check_path_mentions(text, facts.paths, facts.line_counts)
    issues += path_issues
    issues += check_identifiers(text, evidence, facts.symbol_names)
    task_issues, extra = task.check(draft, state, ctx, facts)
    issues += task_issues

    verdicts: list[dict[str, Any]] = []
    missing: list[str] = list(getattr(draft, "missing_information", []) or [])
    follow_ups: list[PlannedToolCall] = [
        PlannedToolCall(tool=ToolName.SEARCH_CODE, query=path.rsplit("/", 1)[-1], reason="Look for a file the draft mentioned")
        for path in unknown_paths[:2]
    ]
    judge_ran = False
    if task.use_judge and claims:
        block, _ = build_context(evidence, ctx.settings.context_char_budget)
        listed = "\n".join(
            f"{i}. [{c.kind}] {c.statement} (cites: {', '.join(c.evidence_ids) or 'nothing'})" for i, c in enumerate(claims, start=1)
        )
        prompt = JUDGE_TEMPLATE.format(max_calls=4, tools=describe_tools(), claims=listed, evidence=block)
        try:
            judged = ctx.llm.generate_structured(
                system=SYSTEM_PROMPT, prompt=prompt, schema=JudgeOutput,
                step=f"verifier.round{state.get('research_round', 1)}", usage=ctx.usage,
            )
            judge_ran = True
            by_index = {v.claim_index: v for v in judged.verdicts if 1 <= v.claim_index <= len(claims)}
            verdicts = [
                {"claim_index": i, "verdict": by_index[i].verdict, "explanation": by_index[i].explanation}
                for i in sorted(by_index)
            ]
            missing += [m for m in judged.missing_information if m not in missing]
            follow_ups += judged.follow_up_tool_calls
        except LLMError as exc:
            ctx.events.emit("verifier", "warning", f"Judge unavailable ({exc.message}); claims left unjudged", {"phase": "verifying"})

    unsupported = [v for v in verdicts if v["verdict"] == "unsupported"]
    errors = [i for i in issues if i.severity == "error"]
    rounds_left = state.get("research_round", 1) < ctx.settings.max_research_rounds
    problems = bool(unsupported or errors or task.insufficient(draft))
    # WHY: a follow-up identical to a call already executed cannot add evidence; another round would
    # only repeat the draft/judge LLM calls (observed in a real trace, where a third round re-ran the
    # same two calls; guarded by test_repeated_follow_ups_stop_the_loop_early).
    already_run = {e["key"] for e in state.get("executed_calls", [])}
    follow_ups = [c for c in _dedupe_calls(follow_ups, ctx.settings.max_tool_calls_per_round)
                  if "|".join(str(part) for part in _call_key(c)) not in already_run]
    needs_more = rounds_left and problems and bool(follow_ups)

    verification = {
        "round": state.get("research_round", 1),
        "issues": [i.to_dict() for i in issues],
        "verdicts": verdicts,
        "judge_ran": judge_ran,
        "missing_information": missing,
        "follow_up_calls": [c.model_dump(mode="json", exclude_none=True) for c in follow_ups] if needs_more else [],
        "needs_more_research": needs_more,
        "extra": extra,
    }
    supported = sum(1 for v in verdicts if v["verdict"] == "supported")
    summary = (
        f"{supported}/{len(claims)} claims supported, {len(unsupported)} unsupported, "
        f"{len(errors)} failed check(s), {len(issues) - len(errors)} warning(s)"
    )
    if needs_more:
        summary += f" → requesting {len(follow_ups)} follow-up call(s)"
    elif problems and not rounds_left:
        summary += " → research round limit reached; reporting with lowered confidence"
    elif problems:
        summary += " → no new research possible; reporting with lowered confidence"
    ctx.events.emit("verifier", "verification", summary, {"phase": "verifying", "issues": verification["issues"], "verdicts": verdicts})
    history = list(state.get("verification_history", [])) + [
        {"round": verification["round"], "summary": summary, "needs_more_research": needs_more}
    ]
    return {
        "verification": verification,
        "verification_history": history,
        "pending_calls": [c.model_dump(mode="json") for c in follow_ups] if needs_more else [],
    }


# --- finalizer ----------------------------------------------------------------------------------


@node("finalizer", "Preparing findings", "finalizing")
def finalizer(state: InvestigationState, ctx: AgentContext) -> dict[str, Any]:
    task = TASKS[state["task_type"]]
    evidence = _evidence(state)
    base: dict[str, Any] = {
        "task_type": state["task_type"],
        "rounds": state.get("research_round", 0),
        "tool_calls": state.get("executed_calls", []),
        "verification_history": state.get("verification_history", []),
        "plan": state.get("plan"),
    }
    if not state.get("draft"):
        return {"final": {
            **base,
            "status": "failed",
            "error": state.get("error") or "No findings were produced.",
            "evidence": [e.model_dump() for e in evidence],
            "confidence": {"level": "low", "reasons": ["The investigation did not complete."]},
        }}

    draft = task.draft_schema.model_validate(state["draft"])
    verification = state.get("verification") or {}
    claims = task.claims(draft)
    verdict_by_index = {v["claim_index"]: v for v in verification.get("verdicts", [])}
    claim_rows = []
    for i, claim in enumerate(claims, start=1):
        verdict = verdict_by_index.get(i)
        claim_rows.append({**claim.model_dump(), "verdict": verdict["verdict"] if verdict else None,
                           "verdict_explanation": verdict["explanation"] if verdict else None})
    unverified = [c for c in claim_rows if c["verdict"] == "unsupported"]
    issues = [Issue(**i) for i in verification.get("issues", [])]
    cited = {eid for c in claims for eid in c.evidence_ids}
    confidence = compute_confidence(
        verdicts=verification.get("verdicts", []),
        issues=issues,
        insufficient_evidence=task.insufficient(draft),
        code_evidence=sum(1 for e in evidence if e.is_code),
        judge_ran=bool(verification.get("judge_ran")),
    )
    final = {
        **base,
        "status": "completed",
        **task.build_result(draft, state, ctx),
        "claims": claim_rows,
        "unverified_claims": unverified,
        "confidence": confidence,
        "verification": {k: verification.get(k) for k in ("issues", "verdicts", "judge_ran", "missing_information")},
        "evidence": [{**e.model_dump(), "cited": e.id in cited} for e in evidence],
        "insufficient_evidence": task.insufficient(draft),
    }
    if state.get("error"):
        final["warnings"] = [state["error"]]
    ctx.events.emit("finalizer", "info", f"Confidence: {confidence['level']}", {"phase": "finalizing", "confidence": confidence})
    return {"final": final}
