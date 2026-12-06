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
"""

from __future__ import annotations

import time
from typing import Any

from app.agents.graph import run_graph
from app.agents.state import AgentContext, MemoryEventSink
from app.agents.tasks.ask import AnswerDraft
from app.agents.tasks.base import JudgeOutput, RepoFacts
from app.agents.verification import check_claim_citations, check_path_mentions, check_text_references
from app.core.config import get_settings
from app.evaluation.metrics import Location, overlaps
from app.ingestion.pipeline import repo_source_dir
from app.llm.client import LLMClient, UsageTracker
from app.llm.prompts import DRAFT_TEMPLATE, JUDGE_TEMPLATE, SYSTEM_PROMPT
from app.retrieval.context import Evidence, build_context, merge_evidence
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.tools.registry import describe_tools
from app.tools.repo_tools import ToolContext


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
    draft = llm.generate_structured(system=SYSTEM_PROMPT, prompt=prompt, schema=AnswerDraft, step="baseline.draft", usage=usage)
    answer_latency = (time.perf_counter() - started) * 1000
    verdicts = _judge(llm, usage, draft.claims, evidence)
    return {"draft": draft, "evidence": evidence, "verdicts": verdicts, "usage": usage.summary(), "latency_ms": round(answer_latency, 1)}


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


def evaluate_question(llm: LLMClient, repo_id: str, repo_name: str, question: dict[str, Any], gold: list[Location], facts: RepoFacts) -> dict[str, Any]:
    row: dict[str, Any] = {"id": question["id"], "query": question["query"], "answerable": bool(gold)}
    base = run_baseline(llm, repo_id, question["query"])
    b_scores = _score(base["draft"].claims, base["evidence"], gold, base["draft"].answer_markdown, facts)
    row["baseline"] = {
        **b_scores,
        "supported_rate": (base["verdicts"].count("supported") / len(base["verdicts"])) if base["verdicts"] else None,
        "acknowledged_insufficient": base["draft"].insufficient_evidence,
        "llm_calls": base["usage"]["llm_calls"], "tokens": base["usage"]["total_tokens"], "latency_ms": base["latency_ms"],
    }
    flow = run_workflow(llm, repo_id, repo_name, question["query"])
    final = flow["final"]
    claims = flow["draft"].claims if flow["draft"] else []
    w_scores = _score(claims, flow["evidence"], gold, flow["draft"].answer_markdown if flow["draft"] else "", facts)
    verdicts = [c.get("verdict") for c in final.get("claims", [])]
    calls = final.get("tool_calls", [])
    row["workflow"] = {
        **w_scores,
        "status": final.get("status"),
        "supported_rate": (verdicts.count("supported") / len(verdicts)) if verdicts else None,
        "acknowledged_insufficient": bool(final.get("insufficient_evidence")) or (final.get("confidence", {}).get("level") == "low"),
        "confidence": final.get("confidence", {}).get("level"),
        "rounds": final.get("rounds"),
        "tool_calls": len(calls),
        "rejected_tool_calls": sum(1 for c in calls if not c.get("ok")),
        "llm_calls": flow["usage"]["llm_calls"], "tokens": flow["usage"]["total_tokens"], "latency_ms": flow["latency_ms"],
    }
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
        }
        if system == "workflow":
            s["rounds_mean"] = mean([float(r[system]["rounds"] or 0) for r in rows])
            total_calls = sum(r[system]["tool_calls"] for r in rows)
            s["tool_call_validity"] = round(1 - sum(r[system]["rejected_tool_calls"] for r in rows) / total_calls, 3) if total_calls else None
            s["completed_rate"] = mean([1.0 if r[system]["status"] == "completed" else 0.0 for r in rows])
        summary[system] = s
    summary["questions"] = {"answerable": len(answerable), "unanswerable": len(unanswerable)}
    return summary
