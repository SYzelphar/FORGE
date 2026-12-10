"""The debugging-evaluation harness (scripted LLM, fake sandbox: no API key or Docker needed).

The fixture repository already contains a planted bug: Cart.apply_discount divides by 10 instead of 100
(shopapp/cart.py line 21). These tests treat it as an injected bug with a known location.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.agents.tasks.base import JudgeOutput, PlanOutput
from app.core.errors import LLMError
from app.evaluation.answer_eval import EvalInterrupted
from app.evaluation.debug_eval import DebugCase, apply_mutation, evaluate_case, extract_traceback, summarise
from app.evaluation.metrics import Location
from app.ingestion.pipeline import repo_source_dir
from tests.fakes import ScriptedLLM, evidence_ids_for

BUG = "        return self.subtotal() * (1 - percent / 10)"
FIX = "        return self.subtotal() * (1 - percent / 100)"
CASE = DebugCase(id="t1", category="crash_elsewhere", file="shopapp/cart.py", original=FIX, mutated=BUG,
                 trigger="test_t1.py", description="Checkout total is negative with a 20% discount")
GOLD = Location("shopapp/cart.py", 21, 21)
TRACE = ('Traceback (most recent call last):\n  File "/srv/shop/shopapp/api.py", line 22, in checkout\n'
         '    total = cart.apply_discount(request.get("discount", 0))\n'
         '  File "/srv/shop/shopapp/cart.py", line 21, in apply_discount\n'
         '    return self.subtotal() * (1 - percent / 10)\nAssertionError: total -80.0 is negative')


def _draft(edit_original: str = BUG):
    def draft(prompt: str) -> dict[str, Any]:
        cart = evidence_ids_for(prompt, "shopapp/cart.py")
        assert cart, "cart.py must be in the evidence"
        return {
            "problem_summary": "A 20% discount produces a negative total.",
            "relevant_locations": [{"evidence_id": cart[0], "why_relevant": "discount formula"}],
            "root_causes": [{"hypothesis": "percent is divided by 10", "likelihood": "high", "reasoning": "20/10 = 2",
                             "evidence_ids": [cart[0]]}],
            "proposed_edits": [{"file_path": "shopapp/cart.py", "original_code": edit_original,
                                "replacement_code": FIX, "explanation": "use a percentage"}],
            "fix_explanation": "Divide by 100.", "side_effects": [], "verification_steps": [],
            "claims": [{"statement": "apply_discount divides by 10", "kind": "fact", "evidence_ids": [cart[0]]}],
            "insufficient_evidence": False, "missing_information": [],
        }
    return draft


def _llm(**overrides) -> ScriptedLLM:
    return ScriptedLLM({
        "PlanOutput": lambda _p: PlanOutput(understanding="u", steps=["s"], tool_calls=[]),
        "DebugDraft": _draft(),
        "JudgeOutput": lambda _p: JudgeOutput(verdicts=[], missing_information=[], follow_up_tool_calls=[]),
        **overrides,
    })


class FakeSandbox:
    """Stands in for the Docker trigger run: 'passes' when the copy contains the fix."""

    def __init__(self) -> None:
        self.runs: list[tuple[str, str]] = []

    def __call__(self, trigger: str, src: Path) -> str:
        text = (src / "shopapp" / "cart.py").read_text()
        self.runs.append((trigger, text))
        return "passed" if "percent / 100)" in text else "failed"


@pytest.mark.parametrize("system,calls", [("baseline", 1), ("workflow", 3)])
def test_both_systems_are_scored_and_the_fix_is_tested_on_a_copy(sample_repo_id: str, tmp_path: Path, system: str, calls: int) -> None:
    sandbox = FakeSandbox()
    result = evaluate_case(system, _llm(), sample_repo_id, "sample-shop", CASE, TRACE, GOLD, tmp_path / "fix", sandbox)
    assert result["status"] == "completed" and result["llm_calls"] == calls
    assert result["evidence_at_bug"] and result["root_cause_at_bug"] and result["edit_at_bug"]
    assert result["fix_applies"] and result["fix_works"] and result["fix_trigger_status"] == "passed"
    assert sandbox.runs and sandbox.runs[0][0] == "test_t1.py"
    # The fix went to a throwaway copy: the indexed repository is untouched and the copy is gone.
    assert BUG in (repo_source_dir(sample_repo_id) / "shopapp" / "cart.py").read_text()
    assert not (tmp_path / "fix").exists()


def test_an_edit_that_does_not_apply_is_never_run(sample_repo_id: str, tmp_path: Path) -> None:
    sandbox = FakeSandbox()
    llm = _llm(DebugDraft=_draft(edit_original="        return total * 0.9"))  # not in the file
    result = evaluate_case("baseline", llm, sample_repo_id, "sample-shop", CASE, TRACE, GOLD, tmp_path / "fix", sandbox)
    assert result["root_cause_at_bug"] and not result["fix_applies"] and not result["edit_at_bug"]
    assert not result["fix_works"] and result["fix_trigger_status"] == "no applicable edit" and sandbox.runs == []


def test_api_failures_interrupt_instead_of_scoring(sample_repo_id: str, tmp_path: Path) -> None:
    failing = _llm(DebugDraft=lambda _p: LLMError("simulated quota", details={"failure_kind": "quota"}))
    with pytest.raises(EvalInterrupted) as raised:
        evaluate_case("baseline", failing, sample_repo_id, "sample-shop", CASE, TRACE, GOLD, tmp_path / "fix", FakeSandbox())
    assert raised.value.kind == "quota"


def test_mutation_location_and_traceback_extraction(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "m.py").write_text("a = 1\nb = 2\nc = 3\n")
    case = DebugCase(id="x", category="wrong_result", file="pkg/m.py", original="b = 2", mutated="b = 7", trigger="t", description="d")
    assert apply_mutation(tmp_path, case) == Location("pkg/m.py", 2, 2)
    assert (tmp_path / "pkg" / "m.py").read_text() == "a = 1\nb = 7\nc = 3\n"
    with pytest.raises(ValueError):
        apply_mutation(tmp_path, case)  # the original line is gone now: never mutate ambiguously
    output = ("=== FAILURES ===\n___ test_x ___\nTraceback (most recent call last):\n  File \"/workspace/repo/src/a.py\", line 3, in f\n"
              "    raise ValueError('bad')\nValueError: bad\n=========================== short test summary info ===\nFAILED t.py::test_x")
    assert extract_traceback(output) == ("Traceback (most recent call last):\n  File \"/workspace/repo/src/a.py\", line 3, in f\n"
                                         "    raise ValueError('bad')\nValueError: bad")
    assert extract_traceback("1 passed") is None
    # pytest's own runner frames are dropped; the test's and the library's frames stay verbatim.
    noisy = ('Traceback (most recent call last):\n'
             '  File "/usr/local/lib/python3.12/site-packages/_pytest/runner.py", line 361, in from_call\n'
             '    result: TResult | None = func()\n                             ^^^^^^\n'
             '  File "/usr/local/lib/python3.12/site-packages/pluggy/_caller.py", line 197, in __call__\n'
             '    return self._hookexec(\n'
             '  File "/workspace/forge_tests/test_b08.py", line 6, in test_x\n'
             '    assert prepared.headers["Content-Length"] == "6"\n'
             '  File "/workspace/repo/src/requests/structures.py", line 52, in __getitem__\n'
             '    return self._store[key.lower()][1]\n'
             "KeyError: 'content-length'\n=========== short test summary info ===")
    assert extract_traceback(noisy) == ('Traceback (most recent call last):\n'
                                        '  File "/workspace/forge_tests/test_b08.py", line 6, in test_x\n'
                                        '    assert prepared.headers["Content-Length"] == "6"\n'
                                        '  File "/workspace/repo/src/requests/structures.py", line 52, in __getitem__\n'
                                        '    return self._store[key.lower()][1]\n'
                                        "KeyError: 'content-length'")


def test_summary_reports_rates_overall_and_by_category() -> None:
    def unit(hit: bool, works: bool) -> dict[str, Any]:
        return {"status": "completed", "evidence_at_bug": hit, "root_cause_at_bug": hit, "any_root_cause_at_bug": hit,
                "edit_at_bug": hit, "fix_applies": works, "fix_works": works, "llm_calls": 1, "tokens": 10, "latency_ms": 5.0}
    rows = [{"id": "a", "category": "crash_at_bug", "baseline": unit(True, False), "workflow": unit(True, True)},
            {"id": "b", "category": "wrong_result", "baseline": unit(False, False), "workflow": unit(True, True)}]
    summary = summarise(rows)
    assert summary["baseline"]["root_cause_at_bug"] == 0.5 and summary["workflow"]["fix_works"] == 1.0
    assert summary["by_category"]["wrong_result"] == {"baseline": {"root_cause_at_bug": 0.0, "fix_works": 0.0},
                                                      "workflow": {"root_cause_at_bug": 1.0, "fix_works": 1.0}, "cases": 1}
