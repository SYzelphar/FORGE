"""Debugging evaluation on injected bugs: direct-RAG baseline vs the LangGraph debug workflow.

Each case changes one line of a real library and comes with a trigger test that passes before the change and
fails after it (datasets/debug_requests_v2_32_3). The failing test's traceback, produced in the Docker
sandbox, is what the user pastes. Because the bug was put there on purpose, its location is known exactly:
nothing is labelled by judgement.

Both systems get the same description and error text and the same model:
* baseline: one retrieval (auto, top 8) over description + error text, then ONE draft call with the debug
  schema and instructions. No frame reading, no caller tracing, no verification loop.
* workflow: FORGE's debug task as shipped (stack-frame intake, LLM planner, tools, drafter, verifier with
  re-research).

Scored per answer (all deterministic):
* evidence_at_bug:        some retrieved evidence overlaps the bug's lines (did it look in the right place?)
* root_cause_at_bug:      the FIRST root cause cites evidence overlapping the bug
* any_root_cause_at_bug:  some root cause does
* edit_at_bug:            some applicable proposed edit overlaps the bug
* fix_applies:            at least one edit, and every edit applies exactly (FORGE's edit check)
* fix_works:              the applicable edits, applied to a copy of the buggy source, make the trigger
                          test pass in the Docker sandbox
plus LLM calls, tokens and latency. Infrastructure failures are never scored (same rule as answer_eval).
"""

from __future__ import annotations

import json
import re
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.agents.edits import apply_edits
from app.agents.graph import run_graph
from app.agents.state import AgentContext, MemoryEventSink
from app.agents.tasks.base import RepoFacts
from app.agents.tasks.debug import DebugDraft, DebugTask
from app.core.config import get_settings
from app.core.errors import LLMError
from app.evaluation.answer_eval import RecordingLLM, is_infrastructure_failure
from app.evaluation.metrics import Location, overlaps
from app.llm.client import LLMClient, UsageTracker
from app.llm.prompts import DRAFT_TEMPLATE, SYSTEM_PROMPT
from app.retrieval.context import Evidence, build_context, merge_evidence
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.tools.repo_tools import ToolContext

SYSTEMS = ("baseline", "workflow")
BASELINE_TOP_K = 8

# Runs one case's trigger test against a source tree; returns "passed" | "failed" | "error" | "timeout".
TriggerRunner = Callable[[str, Path], str]


@dataclass(frozen=True)
class DebugCase:
    id: str
    category: str
    file: str
    original: str
    mutated: str
    trigger: str
    description: str

    def request(self, error_text: str) -> dict[str, Any]:
        return {"task_type": "debug", "description": self.description, "error_text": error_text}


def load_cases(dataset_dir: Path) -> tuple[dict[str, Any], list[DebugCase]]:
    data = json.loads((dataset_dir / "cases.json").read_text(encoding="utf-8"))
    return data, [DebugCase(**case) for case in data["cases"]]


def apply_mutation(src_root: Path, case: DebugCase) -> Location:
    """Inject the case's bug into a copy of the source. Returns the bug's location (1-based, inclusive)."""
    path = src_root / case.file
    text = path.read_text(encoding="utf-8")
    count = text.count(case.original)
    if count != 1:
        raise ValueError(f"{case.id}: the original line occurs {count} times in {case.file}; it must be unique")
    start = text.index(case.original)
    path.write_text(text.replace(case.original, case.mutated), encoding="utf-8", newline="")
    first = text.count("\n", 0, start) + 1
    return Location(case.file, first, first + case.mutated.count("\n"))


_SECTION_END = re.compile(r"^(={5,}|_{5,}|-{5,} Captured|FAILED |ERROR )", re.MULTILINE)


_FRAME_LINE = re.compile(r'^  File "(?P<file>[^"]+)", line \d+')
# pytest's own runner frames, which a user running their code directly would never see.
_RUNNER_FRAMES = ("/_pytest/", "/pluggy/")


def _drop_runner_frames(block: str) -> str:
    """Remove frames from pytest's runner (with their source and caret lines); keep everything else verbatim."""
    kept: list[str] = []
    skipping = False
    for line in block.splitlines():
        frame = _FRAME_LINE.match(line)
        if frame:
            skipping = any(marker in frame.group("file") for marker in _RUNNER_FRAMES)
        elif not line.startswith("    "):
            skipping = False  # a header, the exception line, or "During handling..." ends a frame
        if not skipping:
            kept.append(line)
    return "\n".join(kept)


def extract_traceback(pytest_output: str) -> str | None:
    """The traceback of a failing test (pytest --tb=native) as the user's own run would print it.

    WHY the runner frames are dropped: pytest's native traceback starts with ~15 frames of its own machinery
    (runner, pluggy). A user running their code directly never sees them, and they would fill the
    baseline's 2,000-character search query with noise. The test's frame, the library's frames and the
    exception are kept verbatim.
    """
    start = pytest_output.find("Traceback (most recent call last):")
    if start == -1:
        return None
    match = _SECTION_END.search(pytest_output, start)
    block = pytest_output[start: match.start() if match else len(pytest_output)]
    return _drop_runner_frames(block).strip() or None


def _hits(locations: list[Location], gold: Location) -> bool:
    return any(overlaps(location, gold) for location in locations)


def _ev_location(item: Any) -> Location:
    if isinstance(item, Evidence):
        return Location(item.file_path, item.start_line, item.end_line)
    return Location(item["file_path"], item["start_line"], item["end_line"])


def fixed_copy(buggy_src: Path, draft: DebugDraft, destination: Path, repo_paths: set[str]) -> tuple[bool, list[dict]]:
    """Copy the buggy source and apply the draft's edits the way FORGE checks them.

    Returns (any edit applied, per-edit results). Edits to unknown files count as rejected, as in DebugTask.check.
    """
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(buggy_src, destination)
    by_file: dict[str, list[tuple[str, str, str]]] = {}
    results: list[dict] = []
    for edit in draft.proposed_edits:
        path = edit.file_path.strip().lstrip("./")
        if path not in repo_paths:
            results.append({"file_path": edit.file_path, "applied": False, "reason": "file not in repository"})
            continue
        by_file.setdefault(path, []).append((edit.original_code, edit.replacement_code, edit.explanation))
    for path, edits in by_file.items():
        target = destination / path
        text = target.read_text(encoding="utf-8", errors="replace").lstrip("﻿")
        new_text, checks = apply_edits(path, text, edits)
        target.write_text(new_text, encoding="utf-8", newline="")
        results += [{"file_path": c.file_path, "applied": c.applied, "reason": c.reason,
                     "start_line": c.start_line, "end_line": c.end_line, "diff": c.diff} for c in checks]
    return any(r["applied"] for r in results), results


def _baseline(llm: LLMClient, repo_id: str, request: dict[str, Any]) -> dict[str, Any]:
    usage = UsageTracker()
    started = time.perf_counter()
    task = DebugTask()
    query = request["description"] + "\n" + request["error_text"]
    outcome = search_repository(repo_id, query, RetrievalMode.AUTO, BASELINE_TOP_K)
    raw = [Evidence(file_path=h.path, start_line=h.start_line, end_line=h.end_line, content=h.content, symbol=h.symbol,
                    kind=h.symbol_kind or h.chunk_type, source="search_code", chunk_id=h.chunk_id) for h in outcome.hits]
    evidence, _ = merge_evidence([], raw, 16)
    block, _ = build_context(evidence, get_settings().context_char_budget)
    prompt = DRAFT_TEMPLATE.format(task_type="debug", task_instructions=task.draft_instructions(None),
                                   request_text=task.request_text(request), signals="(none)", evidence=block, revision_note="")
    draft, error = None, None
    try:
        draft = llm.generate_structured(system=SYSTEM_PROMPT, prompt=prompt, schema=DebugDraft, step="baseline.debug", usage=usage)
    except LLMError as exc:
        if is_infrastructure_failure(exc):
            raise
        error = exc.message  # off-schema: a failed answer, scored as such
    return {"draft": draft, "error": error, "evidence": list(evidence), "usage": usage.summary(), "rounds": None, "tool_calls": None,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1)}


def _workflow(llm: LLMClient, repo_id: str, repo_name: str, request: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    usage = UsageTracker()
    context = AgentContext(
        llm=llm,
        tools=ToolContext(repo_id=repo_id, source_root=_source_root(repo_id), search_mode=RetrievalMode(settings.agent_search_mode)),
        events=MemoryEventSink(), usage=usage, settings=settings,
    )
    started = time.perf_counter()
    state = run_graph({"investigation_id": "eval", "repo_id": repo_id, "repo_name": repo_name, "task_type": "debug",
                       "request": request}, context)
    final = state.get("final") or {}
    draft = DebugDraft.model_validate(state["draft"]) if state.get("draft") else None
    return {"draft": draft, "error": final.get("error"), "evidence": final.get("evidence", []), "usage": usage.summary(),
            "rounds": final.get("rounds"), "tool_calls": len(final.get("tool_calls", [])),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1)}


def _source_root(repo_id: str) -> Path:
    from app.ingestion.pipeline import repo_source_dir

    return repo_source_dir(repo_id)


def score(run: dict[str, Any], gold: Location, buggy_src: Path, scratch: Path, repo_paths: set[str],
          case: DebugCase, run_trigger: TriggerRunner) -> dict[str, Any]:
    draft: DebugDraft | None = run["draft"]
    evidence = run["evidence"]
    by_id = {(e.id if isinstance(e, Evidence) else e["id"]): e for e in evidence}

    def cited(ids: list[str]) -> list[Location]:
        return [_ev_location(by_id[i]) for i in ids if i in by_id]

    causes = draft.root_causes if draft else []
    applied, edits = (fixed_copy(buggy_src, draft, scratch, repo_paths) if draft else (False, []))
    fix_status = run_trigger(case.trigger, scratch) if applied else "no applicable edit"
    if scratch.exists():
        shutil.rmtree(scratch, ignore_errors=True)
    return {
        "status": "completed" if draft else "failed",
        "error": run["error"],
        "evidence_at_bug": _hits([_ev_location(e) for e in evidence], gold),
        "root_cause_at_bug": bool(causes) and _hits(cited(causes[0].evidence_ids), gold),
        "any_root_cause_at_bug": any(_hits(cited(c.evidence_ids), gold) for c in causes),
        "edit_at_bug": _hits([Location(e["file_path"], e["start_line"], e["end_line"]) for e in edits if e["applied"]], gold),
        "fix_applies": bool(edits) and all(e["applied"] for e in edits),
        "fix_works": fix_status == "passed",
        "fix_trigger_status": fix_status,
        "insufficient_evidence": bool(draft and draft.insufficient_evidence),
        "llm_calls": run["usage"]["llm_calls"], "tokens": run["usage"]["total_tokens"], "latency_ms": run["latency_ms"],
        "rounds": run["rounds"], "tool_calls": run["tool_calls"],
        "answer": {
            "problem_summary": draft.problem_summary if draft else None,
            "root_causes": [c.model_dump() for c in causes],
            "edits": edits,
            "evidence": [{"id": i, "location": f"{loc.path}:{loc.start_line}-{loc.end_line}"}
                         for i, loc in ((i, _ev_location(e)) for i, e in by_id.items())],
        },
    }


def evaluate_case(system: str, llm: LLMClient, repo_id: str, repo_name: str, case: DebugCase, error_text: str,
                  gold: Location, scratch: Path, run_trigger: TriggerRunner) -> dict[str, Any]:
    """One unit: one system debugging one case. Raises EvalInterrupted on infrastructure failure."""
    recorder = RecordingLLM(llm)
    request = case.request(error_text)
    try:
        if system == "baseline":
            run = _baseline(recorder, repo_id, request)
        elif system == "workflow":
            run = _workflow(recorder, repo_id, repo_name, request)
        else:
            raise ValueError(f"unknown system {system!r}")
    except LLMError:
        recorder.raise_if_interrupted()
        raise
    recorder.raise_if_interrupted()  # failures the workflow absorbed (fallback plan, unjudged claims)
    facts = RepoFacts.load(repo_id)
    return score(run, gold, _source_root(repo_id), scratch, facts.paths, case, run_trigger)


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def rate(values: list[bool]) -> float | None:
        return round(sum(values) / len(values), 3) if values else None

    def mean(values: list[float]) -> float | None:
        return round(sum(values) / len(values), 1) if values else None

    summary: dict[str, Any] = {}
    for system in SYSTEMS:
        units = [r[system] for r in rows]
        s = {key: rate([bool(u[key]) for u in units]) for key in
             ("evidence_at_bug", "root_cause_at_bug", "any_root_cause_at_bug", "edit_at_bug", "fix_applies", "fix_works")}
        s["completed_rate"] = rate([u["status"] == "completed" for u in units])
        s["llm_calls_mean"] = mean([float(u["llm_calls"]) for u in units])
        s["tokens_mean"] = mean([float(u["tokens"]) for u in units])
        s["latency_ms_mean"] = mean([float(u["latency_ms"]) for u in units])
        summary[system] = s
    categories = sorted({r["category"] for r in rows})
    summary["by_category"] = {
        category: {system: {key: rate([bool(r[system][key]) for r in rows if r["category"] == category])
                            for key in ("root_cause_at_bug", "fix_works")} for system in SYSTEMS}
        | {"cases": sum(1 for r in rows if r["category"] == category)}
        for category in categories
    }
    return summary


def sandbox_runner(settings: Any, work_dir: Path, tests_dir: Path, deps_dir: Path, sys_path_roots: list[str]) -> TriggerRunner:
    """A TriggerRunner that runs the trigger test in FORGE's Docker sandbox (no network, read-only source)."""
    from app.core.utils import new_id
    from app.execution.sandbox import run_pytest

    def run(trigger: str, src: Path) -> str:
        outcome = run_pytest(settings=settings, run_id=new_id("dbg"), repo_src=src, work_dir=work_dir,
                             target=f"/workspace/forge_tests/{trigger}", tests_dir=tests_dir,
                             sys_path_roots=sys_path_roots, deps_dir=deps_dir)
        return outcome.status

    return run


__all__ = ["SYSTEMS", "DebugCase", "apply_mutation", "evaluate_case", "extract_traceback", "fixed_copy", "load_cases",
           "sandbox_runner", "score", "summarise"]
