"""Answer-quality and workflow evaluation (requires a Gemini API key; nothing here is simulated).

Two systems answer the same questions over the same index and retrieval:
* baseline  — "direct RAG": retrieve top-8 (auto mode), one LLM call with the AnswerDraft schema, no
              planning, no verification loop.
* workflow  — the full LangGraph investigation (planner → researcher → drafter → verifier → finalizer).
Both outputs are then scored identically:
* grounded@cite      a cited evidence item overlaps a labelled ground-truth location
* citation precision cited evidence items overlapping ground truth / all cited items
* check errors       deterministic verification errors (bad ids, invented paths, out-of-range lines)
* supported rate     share of claims the LLM judge rates "supported" (same judge prompt for both systems;
                     the judge is the same model family, a known bias reported with the results)
* unanswerable       for questions whose answer is not in the repository: did the system say so
                     (insufficient_evidence, or low confidence for the workflow)?
plus tokens, LLM calls, latency, research rounds and tool-call validity for the workflow.

Infrastructure failures are not scored. The workflow degrades gracefully when an LLM call fails (fallback
plan, unjudged claims), which is right in production but would turn a quota hit or an outage into a
"worse answer" here. Every system run goes through `RecordingLLM`; if any call failed for an
infrastructure reason (quota, unavailable, API error), the run raises `EvalInterrupted`, nothing is
recorded, and the unit is retried on the next run. A schema failure is model behaviour and is scored.
Each answer's text, claims and evidence locations are kept with its scores, for auditing and rescoring.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from app.agents.graph import run_graph
from app.agents.state import AgentContext, MemoryEventSink
from app.agents.tasks.ask import AnswerDraft
from app.agents.tasks.base import JudgeOutput, RepoFacts
from app.agents.verification import check_claim_citations, check_path_mentions, check_text_references
from app.core.config import get_settings
from app.core.errors import LLMError
from app.evaluation.metrics import Location, overlaps
from app.ingestion.pipeline import repo_source_dir
from app.llm.client import FAILURE_API, FAILURE_QUOTA, INFRASTRUCTURE_FAILURES, LLMClient, UsageTracker
from app.llm.prompts import DRAFT_TEMPLATE, JUDGE_TEMPLATE, SYSTEM_PROMPT
from app.retrieval.context import Evidence, build_context, merge_evidence
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.tools.registry import describe_tools
from app.tools.repo_tools import ToolContext


SYSTEMS = ("baseline", "workflow")


def is_infrastructure_failure(exc: LLMError) -> bool:
    # An error without a kind is treated as infrastructure: never score what cannot be classified.
    return exc.details.get("failure_kind", FAILURE_API) in INFRASTRUCTURE_FAILURES


class EvalInterrupted(Exception):
    """An infrastructure failure happened during a system run: nothing about the system was measured."""

    def __init__(self, kind: str, message: str, details: dict[str, Any]) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.details = details


class RecordingLLM:
    """Delegates to the real client and remembers infrastructure failures, including ones the workflow absorbs."""

    _SEVERITY = {FAILURE_QUOTA: 0, FAILURE_API: 1}  # report the most decisive failure first

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.failures: list[LLMError] = []
        self._lock = threading.Lock()

    def generate_structured(self, **kwargs: Any) -> Any:
        try:
            return self.inner.generate_structured(**kwargs)
        except LLMError as exc:
            if is_infrastructure_failure(exc):
                with self._lock:
                    self.failures.append(exc)
            raise

    def raise_if_interrupted(self) -> None:
        if not self.failures:
            return
        first = min(self.failures, key=lambda e: self._SEVERITY.get(e.details.get("failure_kind", FAILURE_API), 2))
        raise EvalInterrupted(first.details.get("failure_kind", FAILURE_API), first.message, first.details)


def _judge(llm: LLMClient, usage: UsageTracker, claims: list[Any], evidence: list[Evidence]) -> list[str]:
    if not claims:
        return []
    block, _ = build_context(evidence, get_settings().context_char_budget)
    listed = "\n".join(f"{i}. [{c.kind}] {c.statement} (cites: {', '.join(c.evidence_ids) or 'nothing'})" for i, c in enumerate(claims, 1))
    judged = llm.generate_structured(
        system=SYSTEM_PROMPT, prompt=JUDGE_TEMPLATE.format(max_calls=0, tools=describe_tools(), claims=listed, evidence=block),
        schema=JudgeOutput, step="eval.judge", usage=usage,
    )
    return [v.verdict for v in judged.verdicts]


def _score(claims: list[Any], evidence: list[Evidence], gold: list[Location], text: str, facts: RepoFacts) -> dict[str, Any]:
    by_id = {e.id: e for e in evidence}
    cited = [by_id[eid] for c in claims for eid in c.evidence_ids if eid in by_id]
    relevant = [e for e in cited if any(overlaps(Location(e.file_path, e.start_line, e.end_line), g) for g in gold)]
    ids = set(by_id)
    issues = check_claim_citations(claims, ids) + check_text_references(text, ids) + check_path_mentions(text, facts.paths, facts.line_counts)[0]
    return {
        "grounded": bool(relevant) if gold else None,
        "citation_precision": (len(relevant) / len(cited)) if (gold and cited) else None,
        "check_errors": sum(1 for i in issues if i.severity == "error"),
    }


def run_baseline(llm: LLMClient, repo_id: str, question: str) -> dict[str, Any]:
    usage = UsageTracker()
    started = time.perf_counter()
    outcome = search_repository(repo_id, question, RetrievalMode.AUTO, 8)
    raw = [Evidence(file_path=h.path, start_line=h.start_line, end_line=h.end_line, content=h.content, symbol=h.symbol,
                    kind=h.symbol_kind or h.chunk_type, source="search_code", chunk_id=h.chunk_id) for h in outcome.hits]
    evidence, _ = merge_evidence([], raw, 16)
    block, _ = build_context(evidence, get_settings().context_char_budget)
    from app.agents.tasks.ask import AskTask

    prompt = DRAFT_TEMPLATE.format(task_type="ask", task_instructions=AskTask().draft_instructions(None), request_text=question,
                                   signals="(none)", evidence=block, revision_note="")
    draft, error = None, None
    try:
        draft = llm.generate_structured(system=SYSTEM_PROMPT, prompt=prompt, schema=AnswerDraft, step="baseline.draft", usage=usage)
    except LLMError as exc:
        if is_infrastructure_failure(exc):
            raise
        error = exc.message  # a schema failure is a failed answer, scored like a failed workflow run
    answer_latency = (time.perf_counter() - started) * 1000
    verdicts: list[str] = []
    if draft is not None:
        try:
            verdicts = _judge(llm, usage, draft.claims, evidence)
        except LLMError as exc:
            if is_infrastructure_failure(exc):
                raise
            # Same as the workflow's verifier: a judge that answers off-schema leaves claims unjudged.
    # WHY two numbers: the workflow's latency includes its verifier's judge call, so the like-for-like
    # figure is the baseline including its judge. Runs before 2026-12-11 recorded only the answer time.
    return {"draft": draft, "error": error, "evidence": evidence, "verdicts": verdicts, "usage": usage.summary(),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1), "answer_latency_ms": round(answer_latency, 1)}


def run_workflow(llm: LLMClient, repo_id: str, repo_name: str, question: str) -> dict[str, Any]:
    settings = get_settings()
    usage = UsageTracker()
    context = AgentContext(
        llm=llm,
        tools=ToolContext(repo_id=repo_id, source_root=repo_source_dir(repo_id), search_mode=RetrievalMode(settings.agent_search_mode)),
        events=MemoryEventSink(), usage=usage, settings=settings,
    )
    started = time.perf_counter()
    state = run_graph({"investigation_id": "eval", "repo_id": repo_id, "repo_name": repo_name, "task_type": "ask",
                       "request": {"task_type": "ask", "question": question}}, context)
    latency = (time.perf_counter() - started) * 1000
    final = state.get("final") or {}
    draft = AnswerDraft.model_validate(state["draft"]) if state.get("draft") else None
    evidence = [Evidence(**{k: v for k, v in e.items() if k != "cited"}) for e in final.get("evidence", [])]
    return {"final": final, "draft": draft, "evidence": evidence, "usage": usage.summary(), "latency_ms": round(latency, 1)}


def _answer_record(draft: AnswerDraft | None, evidence: list[Evidence], verdicts: list[str | None]) -> dict[str, Any]:
    """What the system actually said, kept next to its scores (evidence content omitted, locations kept)."""
    claims = draft.claims if draft else []
    cited = {eid for c in claims for eid in c.evidence_ids}
    return {
        "answer_markdown": draft.answer_markdown if draft else None,
        "claims": [{"statement": c.statement, "kind": c.kind, "evidence_ids": c.evidence_ids,
                    "verdict": verdicts[i] if i < len(verdicts) else None} for i, c in enumerate(claims)],
        "evidence": [{"id": e.id, "path": e.file_path, "lines": [e.start_line, e.end_line], "cited": e.id in cited} for e in evidence],
    }


def _baseline_result(llm: LLMClient, repo_id: str, question: str, gold: list[Location], facts: RepoFacts) -> dict[str, Any]:
    base = run_baseline(llm, repo_id, question)
    draft = base["draft"]
    scores = _score(draft.claims if draft else [], base["evidence"], gold, draft.answer_markdown if draft else "", facts)
    return {
        **scores,
        "status": "completed" if draft else "failed",
        "error": base["error"],
        "supported_rate": (base["verdicts"].count("supported") / len(base["verdicts"])) if base["verdicts"] else None,
        "acknowledged_insufficient": bool(draft and draft.insufficient_evidence),
        "llm_calls": base["usage"]["llm_calls"], "tokens": base["usage"]["total_tokens"], "latency_ms": base["latency_ms"],
        "answer_latency_ms": base["answer_latency_ms"],
        "answer": _answer_record(draft, base["evidence"], list(base["verdicts"])),
    }


def _workflow_result(llm: LLMClient, repo_id: str, repo_name: str, question: str, gold: list[Location], facts: RepoFacts) -> dict[str, Any]:
    flow = run_workflow(llm, repo_id, repo_name, question)
    final = flow["final"]
    claims = flow["draft"].claims if flow["draft"] else []
    scores = _score(claims, flow["evidence"], gold, flow["draft"].answer_markdown if flow["draft"] else "", facts)
    verdicts = [c.get("verdict") for c in final.get("claims", [])]
    calls = final.get("tool_calls", [])
    return {
        **scores,
        "status": final.get("status"),
        "error": final.get("error"),
        "supported_rate": (verdicts.count("supported") / len(verdicts)) if verdicts else None,
        "acknowledged_insufficient": bool(final.get("insufficient_evidence")) or (final.get("confidence", {}).get("level") == "low"),
        "confidence": final.get("confidence", {}).get("level"),
        "rounds": final.get("rounds"),
        "tool_calls": len(calls),
        "rejected_tool_calls": sum(1 for c in calls if not c.get("ok")),
        "llm_calls": flow["usage"]["llm_calls"], "tokens": flow["usage"]["total_tokens"], "latency_ms": flow["latency_ms"],
        "answer": _answer_record(flow["draft"], flow["evidence"], verdicts),
    }


def evaluate_system(system: str, llm: LLMClient, repo_id: str, repo_name: str, question: dict[str, Any],
                    gold: list[Location], facts: RepoFacts) -> dict[str, Any]:
    """One unit of work: one system answering one question. Raises EvalInterrupted on infrastructure failure."""
    recorder = RecordingLLM(llm)
    try:
        if system == "baseline":
            result = _baseline_result(recorder, repo_id, question["query"], gold, facts)
        elif system == "workflow":
            result = _workflow_result(recorder, repo_id, repo_name, question["query"], gold, facts)
        else:
            raise ValueError(f"unknown system {system!r}")
    except LLMError:
        recorder.raise_if_interrupted()  # infrastructure: report as interrupted, never as a score
        raise
    recorder.raise_if_interrupted()  # catches failures the workflow absorbed (fallback plan, unjudged claims)
    return result


def evaluate_question(llm: LLMClient, repo_id: str, repo_name: str, question: dict[str, Any], gold: list[Location], facts: RepoFacts) -> dict[str, Any]:
    row: dict[str, Any] = {"id": question["id"], "query": question["query"], "answerable": bool(gold)}
    for system in SYSTEMS:
        row[system] = evaluate_system(system, llm, repo_id, repo_name, question, gold, facts)
    return row


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(values: list[float | None]) -> float | None:
        clean = [v for v in values if v is not None]
        return round(sum(clean) / len(clean), 3) if clean else None

    summary: dict[str, Any] = {}
    answerable = [r for r in rows if r["answerable"]]
    unanswerable = [r for r in rows if not r["answerable"]]
    for system in ("baseline", "workflow"):
        s = {
            "grounded_rate": mean([1.0 if r[system]["grounded"] else 0.0 for r in answerable]),
            "citation_precision": mean([r[system]["citation_precision"] for r in answerable]),
            "supported_rate": mean([r[system]["supported_rate"] for r in rows]),
            "check_errors_per_answer": mean([float(r[system]["check_errors"]) for r in rows]),
            "unanswerable_acknowledged": mean([1.0 if r[system]["acknowledged_insufficient"] else 0.0 for r in unanswerable]),
            "llm_calls_mean": mean([float(r[system]["llm_calls"]) for r in rows]),
            "tokens_mean": mean([float(r[system]["tokens"]) for r in rows]),
            "latency_ms_mean": mean([float(r[system]["latency_ms"]) for r in rows]),
            "completed_rate": mean([1.0 if r[system].get("status", "completed") == "completed" else 0.0 for r in rows]),
        }
        if system == "workflow":
            s["rounds_mean"] = mean([float(r[system]["rounds"] or 0) for r in rows])
            total_calls = sum(r[system]["tool_calls"] for r in rows)
            s["tool_call_validity"] = round(1 - sum(r[system]["rejected_tool_calls"] for r in rows) / total_calls, 3) if total_calls else None
        summary[system] = s
    summary["questions"] = {"answerable": len(answerable), "unanswerable": len(unanswerable)}
    return summary
