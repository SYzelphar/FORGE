"""The LangGraph investigation workflow, driven by a scripted LLM (no API key needed).

These tests check the workflow's control flow and the deterministic verification around the LLM:
routing, the bounded re-investigation loop, tool validation, diff generation, quote checks and
confidence — not the quality of a real model's answers (see docs/EVALUATION.md for that).
"""

from __future__ import annotations

import re
from typing import Any

from app.agents.graph import run_graph
from app.agents.state import AgentContext, MemoryEventSink
from app.agents.tasks.base import JudgeOutput, PlanOutput
from app.core.config import get_settings
from app.core.errors import LLMError
from app.ingestion.pipeline import repo_source_dir
from app.llm.client import UsageTracker
from app.retrieval.hybrid import RetrievalMode
from app.tools.repo_tools import ToolContext
from tests.fakes import ScriptedLLM, all_evidence_ids, evidence_ids_for


def _run(repo_id: str, request: dict[str, Any], llm: ScriptedLLM, *, fast_path: bool = False) -> tuple[dict[str, Any], MemoryEventSink, UsageTracker]:
    # Most tests here exercise the LLM-planned workflow, so the ask fast path (ADR-025) is off unless a
    # test turns it on.
    events, usage = MemoryEventSink(), UsageTracker()
    context = AgentContext(
        llm=llm,
        tools=ToolContext(repo_id=repo_id, source_root=repo_source_dir(repo_id), search_mode=RetrievalMode.HYBRID),
        events=events,
        usage=usage,
        settings=get_settings().model_copy(update={"ask_fast_path": fast_path}),
    )
    state = run_graph({"investigation_id": "inv_test", "repo_id": repo_id, "repo_name": "sample-shop",
                       "task_type": request["task_type"], "request": request}, context)
    return state, events, usage


def _plan(*calls: dict[str, Any]) -> PlanOutput:
    return PlanOutput(understanding="test plan", steps=["look"], tool_calls=list(calls))


_CLAIM_LINE = re.compile(r"^\d+\. \[(fact|inference|hypothesis|absence)\]", re.MULTILINE)


def _all_supported(prompt: str) -> JudgeOutput:
    count = len(_CLAIM_LINE.findall(prompt))
    return JudgeOutput(verdicts=[{"claim_index": i, "verdict": "supported", "explanation": "shown"} for i in range(1, count + 1)],
                       missing_information=[], follow_up_tool_calls=[])


def test_ask_happy_path_produces_grounded_answer(sample_repo_id: str) -> None:
    def draft(prompt: str) -> dict[str, Any]:
        cart = evidence_ids_for(prompt, "shopapp/cart.py")
        assert cart, "the researcher must have retrieved cart.py"
        return {
            "answer_markdown": f"Discounts are applied in `Cart.apply_discount` in shopapp/cart.py [{cart[0]}].",
            "claims": [{"statement": "Cart.apply_discount applies the discount", "kind": "fact", "evidence_ids": [cart[0]]}],
            "insufficient_evidence": False,
            "missing_information": [],
        }

    llm = ScriptedLLM({
        "PlanOutput": lambda _p: _plan({"tool": "search_code", "query": "apply discount to cart"},
                                       {"tool": "find_symbol", "name": "apply_discount"}),
        "AnswerDraft": draft,
        "JudgeOutput": _all_supported,
    })
    state, events, usage = _run(sample_repo_id, {"task_type": "ask", "question": "Where are discounts applied?"}, llm)
    final = state["final"]
    assert final["status"] == "completed" and final["confidence"]["level"] == "high", final["confidence"]
    assert final["rounds"] == 1 and final["verification"]["issues"] == []
    assert any(e["cited"] and e["file_path"] == "shopapp/cart.py" for e in final["evidence"])
    nodes = [e["node"] for e in events.events if e["event_type"] == "node_start"]
    assert nodes == ["intake", "planner", "researcher", "drafter", "verifier", "finalizer"]
    assert [c["schema"] for c in llm.calls] == ["PlanOutput", "AnswerDraft", "JudgeOutput"]
    assert usage.summary()["llm_calls"] == 3
    # The system prompt tells the model repository content is untrusted data.
    assert "untrusted" in llm.calls[0]["system"]


def _cart_draft(prompt: str) -> dict[str, Any]:
    cart = evidence_ids_for(prompt, "shopapp/cart.py")
    assert cart, "the direct search must have retrieved cart.py"
    return {"answer_markdown": f"Discounts are applied in shopapp/cart.py [{cart[0]}].",
            "claims": [{"statement": "Cart.apply_discount applies the discount", "kind": "fact", "evidence_ids": [cart[0]]}],
            "insufficient_evidence": False, "missing_information": []}


def test_ask_fast_path_skips_the_llm_planner(sample_repo_id: str) -> None:
    # No PlanOutput script: if the planner called the LLM, ScriptedLLM would fail the run.
    llm = ScriptedLLM({"AnswerDraft": _cart_draft, "JudgeOutput": _all_supported})
    state, events, usage = _run(sample_repo_id, {"task_type": "ask", "question": "Where are discounts applied?"}, llm, fast_path=True)
    final = state["final"]
    assert final["status"] == "completed" and final["confidence"]["level"] == "high", final["confidence"]
    assert [c["schema"] for c in llm.calls] == ["AnswerDraft", "JudgeOutput"] and usage.summary()["llm_calls"] == 2
    assert final["plan"]["understanding"].startswith("Fast path")
    first = final["tool_calls"][0]
    assert first["tool"] == "search_code" and first["args"]["top_k"] == get_settings().fast_path_top_k
    # The UI's activity line still shows every station.
    assert [e["node"] for e in events.events if e["event_type"] == "node_start"][:3] == ["intake", "planner", "researcher"]


def test_ask_fast_path_still_reinvestigates_when_verification_fails(sample_repo_id: str) -> None:
    judged = {"n": 0}

    def judge(prompt: str) -> JudgeOutput:
        judged["n"] += 1
        if judged["n"] == 1:  # first draft rejected, with a follow-up the direct search did not make
            return JudgeOutput(verdicts=[{"claim_index": 1, "verdict": "unsupported", "explanation": "not shown"}],
                               missing_information=["the discount code"],
                               follow_up_tool_calls=[{"tool": "find_symbol", "name": "apply_discount"}])
        return _all_supported(prompt)

    llm = ScriptedLLM({"AnswerDraft": _cart_draft, "JudgeOutput": judge})
    state, _, _ = _run(sample_repo_id, {"task_type": "ask", "question": "Where are discounts applied?"}, llm, fast_path=True)
    final = state["final"]
    assert final["rounds"] == 2 and final["confidence"]["level"] == "high"
    assert [c["tool"] for c in final["tool_calls"]] == ["search_code", "find_symbol"]


def test_unsupported_claims_trigger_bounded_reinvestigation(sample_repo_id: str) -> None:
    def draft(prompt: str) -> dict[str, Any]:
        first = all_evidence_ids(prompt)[0]
        return {"answer_markdown": f"Users are stored in PostgreSQL [{first}].",
                "claims": [{"statement": "Users are stored in PostgreSQL", "kind": "fact", "evidence_ids": [first]}],
                "insufficient_evidence": False, "missing_information": []}

    rounds_judged = {"n": 0}

    def judge(_prompt: str) -> JudgeOutput:
        rounds_judged["n"] += 1  # a fresh follow-up each round, so only the round limit can stop the loop
        return JudgeOutput(
            verdicts=[{"claim_index": 1, "verdict": "unsupported", "explanation": "no database code shows PostgreSQL"}],
            missing_information=["where users are stored"],
            follow_up_tool_calls=[{"tool": "search_code", "query": f"user storage database attempt {rounds_judged['n']}"}],
        )

    llm = ScriptedLLM({"PlanOutput": lambda _p: _plan({"tool": "search_code", "query": "where are users stored"}),
                       "AnswerDraft": draft, "JudgeOutput": judge})
    state, events, _ = _run(sample_repo_id, {"task_type": "ask", "question": "Where are users stored?"}, llm)
    final = state["final"]
    max_rounds = get_settings().max_research_rounds
    assert final["rounds"] == max_rounds, "the loop runs until the round limit, then stops"
    assert [c["schema"] for c in llm.calls].count("AnswerDraft") == max_rounds
    assert final["confidence"]["level"] == "low"
    assert final["unverified_claims"][0]["statement"] == "Users are stored in PostgreSQL"
    assert any("round limit reached" in e["message"] for e in events.events if e["event_type"] == "verification")
    # Later drafts are told why the previous one was rejected.
    assert "rejected by the verifier" in [c for c in llm.calls if c["schema"] == "AnswerDraft"][1]["prompt"]


def test_repeated_follow_ups_stop_the_loop_early(sample_repo_id: str) -> None:
    def judge(_prompt: str) -> JudgeOutput:
        return JudgeOutput(
            verdicts=[{"claim_index": 1, "verdict": "unsupported", "explanation": "not shown"}],
            missing_information=["x"],
            follow_up_tool_calls=[{"tool": "find_symbol", "name": "Database"}],  # identical every round
        )

    llm = ScriptedLLM({
        "PlanOutput": lambda _p: _plan({"tool": "search_code", "query": "users"}),
        "AnswerDraft": lambda p: {"answer_markdown": f"Stored in PostgreSQL [{all_evidence_ids(p)[0]}].",
                                  "claims": [{"statement": "PostgreSQL", "kind": "fact", "evidence_ids": [all_evidence_ids(p)[0]]}],
                                  "insufficient_evidence": False, "missing_information": []},
        "JudgeOutput": judge,
    })
    state, events, _ = _run(sample_repo_id, {"task_type": "ask", "question": "Where are users stored?"}, llm)
    assert state["final"]["rounds"] == 2, "round 2 ran the new call; round 3 would only repeat it"
    assert any("no new research possible" in e["message"] for e in events.events if e["event_type"] == "verification")


def test_invalid_citations_and_invented_paths_are_caught(sample_repo_id: str) -> None:
    llm = ScriptedLLM({
        "PlanOutput": lambda _p: _plan({"tool": "search_code", "query": "login"}),
        "AnswerDraft": lambda _p: {"answer_markdown": "Login lives in shopapp/session_manager.py [E42].",
                                   "claims": [{"statement": "login is in session_manager", "kind": "fact", "evidence_ids": ["E42"]}],
                                   "insufficient_evidence": False, "missing_information": []},
        "JudgeOutput": _all_supported,
    })
    state, _, _ = _run(sample_repo_id, {"task_type": "ask", "question": "Where is login implemented?"}, llm)
    checks = {i["check"] for i in state["final"]["verification"]["issues"]}
    assert {"citation", "path"} <= checks
    assert state["final"]["confidence"]["level"] == "low"


def test_rejected_tool_calls_are_reported_not_executed(sample_repo_id: str) -> None:
    llm = ScriptedLLM({
        "PlanOutput": lambda _p: _plan({"tool": "read_file_range", "path": "../../etc/passwd", "start_line": 1, "end_line": 5},
                                       {"tool": "search_code", "query": "password hashing"}),
        "AnswerDraft": lambda p: {"answer_markdown": "Insufficient.", "claims": [], "insufficient_evidence": True,
                                  "missing_information": ["x"]},
        "JudgeOutput": _all_supported,
    })
    state, events, _ = _run(sample_repo_id, {"task_type": "ask", "question": "How are passwords hashed?"}, llm)
    calls = state["final"]["tool_calls"]
    rejected = [c for c in calls if not c["ok"]]
    assert len(rejected) == 1 and "traversal" in rejected[0]["error"].lower()
    assert any(e["event_type"] == "warning" and "Rejected" in e["message"] for e in events.events)


def test_llm_failures_degrade_gracefully(sample_repo_id: str) -> None:
    llm = ScriptedLLM({"PlanOutput": lambda _p: LLMError("rate limited"),
                       "AnswerDraft": lambda _p: LLMError("model unavailable"),
                       "JudgeOutput": _all_supported})
    state, events, _ = _run(sample_repo_id, {"task_type": "ask", "question": "How does checkout work?"}, llm)
    assert any("fallback plan" in e["message"] for e in events.events)
    assert state["final"]["status"] == "failed" and "model unavailable" in state["final"]["error"]
    assert state["final"]["evidence"], "evidence gathered before the failure is still returned"


def test_debug_produces_verified_diff_and_impact(sample_repo_id: str) -> None:
    trace = ('Traceback (most recent call last):\n  File "/srv/shop/shopapp/api.py", line 22, in checkout\n'
             '    total = cart.apply_discount(request.get("discount", 0))\n'
             '  File "/srv/shop/shopapp/cart.py", line 21, in apply_discount\n'
             '    return self.subtotal() * (1 - percent / 10)\nAssertionError: total -80.0 is negative')

    def draft(prompt: str) -> dict[str, Any]:
        cart = evidence_ids_for(prompt, "shopapp/cart.py")
        return {
            "problem_summary": "A 20% discount produces a negative total.",
            "relevant_locations": [{"evidence_id": cart[0], "why_relevant": "discount formula"}],
            "root_causes": [{"hypothesis": "percent is divided by 10 instead of 100", "likelihood": "high",
                             "reasoning": "20/10 = 2 so the multiplier is -1", "evidence_ids": [cart[0]]}],
            "proposed_edits": [
                {"file_path": "shopapp/cart.py", "original_code": "        return self.subtotal() * (1 - percent / 10)",
                 "replacement_code": "        return self.subtotal() * (1 - percent / 100)", "explanation": "use a percentage"},
                {"file_path": "shopapp/cart.py", "original_code": "return total * 0.9", "replacement_code": "x",
                 "explanation": "hallucinated snippet"},
            ],
            "fix_explanation": "Dividing by 100 converts the percentage correctly.",
            "side_effects": ["Callers that relied on the old behaviour get different totals."],
            "verification_steps": ["Call apply_discount(20) on a 100.0 subtotal and expect 80.0"],
            "claims": [{"statement": "apply_discount divides percent by 10", "kind": "fact", "evidence_ids": [cart[0]]}],
            "insufficient_evidence": False, "missing_information": [],
        }

    llm = ScriptedLLM({"PlanOutput": lambda _p: _plan(), "DebugDraft": draft, "JudgeOutput": _all_supported})
    state, events, _ = _run(sample_repo_id, {"task_type": "debug", "description": "Checkout total is negative with a 20% discount",
                                             "error_text": trace}, llm)
    final = state["final"]
    assert [f["repo_path"] for f in final["signals"]["frames"]] == ["shopapp/api.py", "shopapp/cart.py"]
    [edit] = final["proposed_fix"]["edits"]
    assert edit["start_line"] == 21 and "+        return self.subtotal() * (1 - percent / 100)" in edit["diff"]
    assert final["proposed_fix"]["rejected_edits"][0]["reason"].startswith("the original snippet was not found")
    assert final["proposed_fix"]["applied_to_repository"] is False
    affected = {a["path"]: a["reasons"] for a in final["affected_files"]}
    assert "shopapp/api.py" in affected and any("apply_discount" in r for r in affected["shopapp/api.py"])
    # Seed calls from the stack trace ran before anything the planner asked for; callers were traced.
    tools = [c["tool"] for c in final["tool_calls"]]
    assert tools[:2] == ["read_file_range", "read_file_range"] and "find_callers" in tools
    assert final["confidence"]["level"] == "low", "a rejected edit is a failed deterministic check"
    # The repository file was not modified.
    assert "percent / 10)" in (repo_source_dir(sample_repo_id) / "shopapp" / "cart.py").read_text()


def test_review_separates_confirmed_from_potential(sample_repo_id: str) -> None:
    def draft(prompt: str) -> dict[str, Any]:
        target = evidence_ids_for(prompt, "shopapp/cart.py")[0]
        return {"summary": "Discount math is wrong; loader hides errors.", "insufficient_evidence": False, "findings": [
            {"title": "Discount divides by 10", "category": "logic", "severity": "high", "status": "confirmed",
             "file_path": "shopapp/cart.py", "start_line": 21, "end_line": 21,
             "code_quote": "return self.subtotal() * (1 - percent / 10)", "explanation": "20% gives a negative multiplier",
             "suggestion": "divide by 100", "evidence_ids": [target]},
            {"title": "Invented problem", "category": "security", "severity": "high", "status": "confirmed",
             "file_path": "shopapp/cart.py", "start_line": 5, "end_line": 6, "code_quote": "os.system(user_input)",
             "explanation": "made up", "suggestion": "n/a", "evidence_ids": [target]},
            {"title": "Owner may be None", "category": "edge_case", "severity": "low", "status": "potential",
             "file_path": "shopapp/cart.py", "start_line": 5, "end_line": 6, "code_quote": "self.owner = owner",
             "explanation": "callers could pass None", "suggestion": "validate", "evidence_ids": [target]},
        ]}

    llm = ScriptedLLM({"PlanOutput": lambda _p: _plan(), "ReviewDraft": draft, "JudgeOutput": _all_supported})
    state, _, _ = _run(sample_repo_id, {"task_type": "review", "path": "shopapp/cart.py"}, llm)
    final = state["final"]
    confirmed = {(f["source"], f.get("rule") or f["title"]) for f in final["confirmed_findings"]}
    assert ("static_rule", "mutable-default") in confirmed and ("static_rule", "bare-except") in confirmed
    assert ("llm_review", "Discount divides by 10") in confirmed
    potential = {f["title"]: f for f in final["potential_risks"]}
    assert potential["Invented problem"]["downgraded_reason"] == "quoted code not found at the cited lines"
    assert potential["Owner may be None"]["quote_verified"] is True


def test_testgen_validates_generated_code(sample_repo_id: str) -> None:
    from app.models.database import transaction

    with transaction() as conn:
        symbol_id = conn.execute("SELECT id FROM symbols WHERE qualified_name = 'Cart.apply_discount'").fetchone()[0]

    def draft(prompt: str) -> dict[str, Any]:
        target = evidence_ids_for(prompt, "shopapp/cart.py")[0]
        assert "from shopapp.cart import Cart" in prompt, "the import path is computed by FORGE, not guessed"
        return {
            "target_summary": "Applies a percentage discount.",
            "test_cases": [{"name": "test_rejects_out_of_range", "category": "error", "description": "percent > 100"}],
            "test_code": ("import pytest\nfrom shopapp.cart import Cart, discount_helper\n\n\n"
                          "def test_rejects_out_of_range():\n    with pytest.raises(ValueError):\n        Cart('a', []).apply_discount(101)\n"),
            "assumptions": [], "insufficient_evidence": False,
            "suspected_bugs": ["apply_discount divides percent by 10 though the docstring says 0-100"],
            "claims": [{"statement": "percent above 100 raises ValueError", "kind": "fact", "evidence_ids": [target]}],
        }

    llm = ScriptedLLM({"PlanOutput": lambda _p: _plan(), "TestGenDraft": draft, "JudgeOutput": _all_supported})
    state, _, _ = _run(sample_repo_id, {"task_type": "testgen", "symbol_id": symbol_id}, llm)
    final = state["final"]
    assert final["target"]["import_statement"] == "from shopapp.cart import Cart"
    assert final["file_name"] == "test_forge_cart_apply_discount.py"
    assert any("discount_helper" in e for e in final["validation"]["errors"]), "invented import is caught"
    assert final["execution"]["status"] == "not_run"
    assert final["suspected_bugs"] == ["apply_discount divides percent by 10 though the docstring says 0-100"]


def test_testgen_instructions_take_expected_values_from_the_contract() -> None:
    from app.agents.tasks.testgen import TestGenTask

    state = {"signals": {"target": {"qualified_name": "Cart.apply_discount", "kind": "method",
                                    "import_statement": "from shopapp.cart import Cart"}}, "request": {}}
    text = TestGenTask().draft_instructions(state)
    # Regression guard: deriving expected values from the code under test makes tests copy its bugs
    # (observed in the first live run, where generated tests asserted the buggy `percent / 10`).
    assert "CONTRACT" in text and "suspected_bugs" in text
    assert "must follow from code" not in text
