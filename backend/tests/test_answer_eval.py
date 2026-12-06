"""The answer-evaluation harness logic (scored with a scripted LLM; real results need an API key)."""

from __future__ import annotations

import re

from app.agents.tasks.base import JudgeOutput, PlanOutput, RepoFacts
from app.evaluation.answer_eval import evaluate_question, summarise
from app.evaluation.metrics import Location
from tests.fakes import ScriptedLLM, evidence_ids_for

CLAIM = re.compile(r"^\d+\. \[(fact|inference|hypothesis)\]", re.M)


def _llm() -> ScriptedLLM:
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
    })


def test_evaluate_question_scores_both_systems(sample_repo_id: str) -> None:
    facts = RepoFacts.load(sample_repo_id)
    gold = [Location("shopapp/auth.py", 19, 26)]
    row = evaluate_question(_llm(), sample_repo_id, "sample-shop", {"id": "q", "query": "How does login verify the password?"}, gold, facts)
    assert row["baseline"]["grounded"] is True and row["workflow"]["grounded"] is True
    assert row["workflow"]["supported_rate"] == 1.0 and row["workflow"]["rounds"] == 1
    assert row["workflow"]["rejected_tool_calls"] == 0 and row["baseline"]["llm_calls"] == 2
    summary = summarise([row])
    assert summary["workflow"]["grounded_rate"] == 1.0 and summary["questions"] == {"answerable": 1, "unanswerable": 0}
