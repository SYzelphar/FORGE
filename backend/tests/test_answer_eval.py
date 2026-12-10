"""The answer-evaluation harness logic (scored with a scripted LLM; real results need an API key)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.agents.tasks.base import JudgeOutput, PlanOutput, RepoFacts
from app.core.errors import LLMError
from app.evaluation.answer_eval import EvalInterrupted, evaluate_question, evaluate_system, run_workflow, summarise
from app.evaluation.answer_progress import ProgressStore, progress_path
from app.evaluation.metrics import Location
from tests.fakes import ScriptedLLM, evidence_ids_for

CLAIM = re.compile(r"^\d+\. \[(fact|inference|hypothesis|absence)\]", re.M)


def _llm(**overrides) -> ScriptedLLM:
    def draft(prompt: str):
        ids = evidence_ids_for(prompt, "shopapp/auth.py")
        if not ids:
            return {"answer_markdown": "Not found in the retrieved code.", "claims": [], "insufficient_evidence": True,
                    "missing_information": ["no relevant code"]}
        return {"answer_markdown": f"`login` verifies passwords [{ids[0]}].",
                "claims": [{"statement": "login calls verify_password", "kind": "fact", "evidence_ids": [ids[0]]}],
                "insufficient_evidence": False, "missing_information": []}

    return ScriptedLLM({
        "PlanOutput": lambda _p: PlanOutput(understanding="u", steps=["s"], tool_calls=[{"tool": "find_symbol", "name": "login"}]),
        "AnswerDraft": draft,
        "JudgeOutput": lambda p: JudgeOutput(verdicts=[{"claim_index": i, "verdict": "supported", "explanation": "ok"} for i in range(1, len(CLAIM.findall(p)) + 1)],
                                             missing_information=[], follow_up_tool_calls=[]),
        **overrides,
    })


def _fails(kind: str):
    return lambda _p: LLMError(f"simulated {kind} failure", details={"failure_kind": kind})


QUESTION = {"id": "q", "query": "How does login verify the password?"}
GOLD = [Location("shopapp/auth.py", 19, 26)]


def test_evaluate_question_scores_both_systems(sample_repo_id: str) -> None:
    facts = RepoFacts.load(sample_repo_id)
    gold = [Location("shopapp/auth.py", 19, 26)]
    row = evaluate_question(_llm(), sample_repo_id, "sample-shop", {"id": "q", "query": "How does login verify the password?"}, gold, facts)
    assert row["baseline"]["grounded"] is True and row["workflow"]["grounded"] is True
    assert row["workflow"]["supported_rate"] == 1.0 and row["workflow"]["rounds"] == 1
    assert row["workflow"]["rejected_tool_calls"] == 0 and row["baseline"]["llm_calls"] == 2
    summary = summarise([row])
    assert summary["workflow"]["grounded_rate"] == 1.0 and summary["questions"] == {"answerable": 1, "unanswerable": 0}


def test_quota_hit_absorbed_by_the_workflow_is_not_scored(sample_repo_id: str) -> None:
    facts = RepoFacts.load(sample_repo_id)
    # On its own the workflow survives a judge failure (claims left unjudged) and still "completes"...
    # (the judge, not the planner: with the ask fast path the planner makes no LLM call, ADR-025)
    absorbed = run_workflow(_llm(JudgeOutput=_fails("quota")), sample_repo_id, "sample-shop", QUESTION["query"])
    assert absorbed["final"]["status"] == "completed"
    # ...so the harness must notice: that answer was produced by a degraded system, not measured.
    with pytest.raises(EvalInterrupted) as raised:
        evaluate_system("workflow", _llm(JudgeOutput=_fails("quota")), sample_repo_id, "sample-shop", QUESTION, GOLD, facts)
    assert raised.value.kind == "quota"


def test_unavailable_judge_interrupts_the_baseline(sample_repo_id: str) -> None:
    facts = RepoFacts.load(sample_repo_id)
    with pytest.raises(EvalInterrupted) as raised:
        evaluate_system("baseline", _llm(JudgeOutput=_fails("unavailable")), sample_repo_id, "sample-shop", QUESTION, GOLD, facts)
    assert raised.value.kind == "unavailable"


def test_off_schema_answers_are_scored_as_failures_for_both_systems(sample_repo_id: str) -> None:
    facts = RepoFacts.load(sample_repo_id)
    llm = _llm(AnswerDraft=_fails("schema"))
    base = evaluate_system("baseline", llm, sample_repo_id, "sample-shop", QUESTION, GOLD, facts)
    flow = evaluate_system("workflow", llm, sample_repo_id, "sample-shop", QUESTION, GOLD, facts)
    assert base["status"] == "failed" and base["grounded"] is False and base["answer"]["answer_markdown"] is None
    assert flow["status"] == "failed" and flow["grounded"] is False
    assert summarise([{"id": "q", "query": "", "answerable": True, "baseline": base, "workflow": flow}])["baseline"]["completed_rate"] == 0.0


def test_progress_resumes_and_keeps_models_apart(tmp_path: Path) -> None:
    path = progress_path(tmp_path, "gemini/x 1")
    assert path.name == "answer_progress_gemini_x_1.jsonl"
    store = ProgressStore(path, model="gemini/x 1", dataset="d")
    store.append("q1", "baseline", {"llm_calls": 2})
    store.append("q1", "workflow", {"llm_calls": 3})
    store.append("q2", "baseline", {"llm_calls": 2})
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"question_id": "q2", "system": "workfl')  # a crash in the middle of a write
    assert set(store.load()) == {("q1", "baseline"), ("q1", "workflow"), ("q2", "baseline")}
    questions = [{"id": "q1", "query": "a", "category": "keyword"}, {"id": "q2", "query": "b", "category": "keyword"}]
    rows, pending = store.rows(questions, {"q1": True, "q2": True})
    assert [r["id"] for r in rows] == ["q1"] and pending == ["q2"], "half-done questions are not scored"
    assert rows[0]["workflow"] == {"llm_calls": 3}
    assert ProgressStore(path, model="another-model", dataset="d").load() == {}
    assert json.loads(path.read_text(encoding="utf-8").splitlines()[0])["model"] == "gemini/x 1"


def test_run_tags_keep_configurations_apart(tmp_path: Path) -> None:
    untagged = progress_path(tmp_path, "m")
    tagged = progress_path(tmp_path, "m", "v2")
    assert untagged.name == "answer_progress_m.jsonl" and tagged.name == "answer_progress_m_v2.jsonl"
    ProgressStore(untagged, model="m", dataset="d").append("q1", "baseline", {"llm_calls": 2})
    v2 = ProgressStore(tagged, model="m", dataset="d", tag="v2")
    v2.append("q1", "workflow", {"llm_calls": 2})
    assert set(v2.load()) == {("q1", "workflow")}
    # Even in one file, a record is only read back by the run (tag) that wrote it.
    assert ProgressStore(tagged, model="m", dataset="d").load() == {}
    assert "tag" not in json.loads(untagged.read_text(encoding="utf-8"))
    # Settings travel with each unit, so a report describes the run, not today's settings.
    assert v2.environments() == [None]
    ProgressStore(tagged, model="m", dataset="d", tag="v2", environment={"ask_fast_path": True}).append("q1", "baseline", {})
    assert v2.environments() == [None, {"ask_fast_path": True}]
