"""Stack-trace signals, AST review rules, generated-test validation, edits/diffs, verification checks."""

from __future__ import annotations

from app.agents.edits import check_edits
from app.agents.stacktrace import extract_error_signals
from app.agents.tasks.base import Claim
from app.agents.verification import (
    Issue,
    check_claim_citations,
    check_identifiers,
    check_path_mentions,
    check_text_references,
    compute_confidence,
)
from app.parsing.python_analysis import run_static_rules, top_level_names, validate_generated_tests
from app.retrieval.context import Evidence

TRACE = '''Traceback (most recent call last):
  File "/home/dev/shop/shopapp/api.py", line 22, in checkout
    total = cart.apply_discount(request.get("discount", 0))
  File "/home/dev/shop/shopapp/cart.py", line 21, in apply_discount
    return self.subtotal() * (1 - percent / 10)
  File "/usr/lib/python3.12/site-packages/thing.py", line 5, in x
ValueError: total became negative for 'apply_discount'
'''


def test_python_traceback_signals() -> None:
    signals = extract_error_signals(TRACE, {"shopapp/api.py", "shopapp/cart.py"})
    assert signals.exception_type == "ValueError"
    assert "negative" in (signals.exception_message or "")
    assert [f.repo_path for f in signals.repo_frames] == ["shopapp/api.py", "shopapp/cart.py"]
    assert signals.frames[-1].external
    assert "apply_discount" in signals.identifiers


def test_traceback_exception_needs_no_error_suffix() -> None:
    trace = (
        "KeyError: 'accept'\n\nDuring handling of the above exception, another exception occurred:\n\n"
        "Traceback (most recent call last):\n"
        '  File "/app/src/requests/utils.py", line 1051, in _validate_header_part\n'
        "    raise InvalidHeader(\n        ^^^^^\n"
        "requests.exceptions.InvalidHeader: Header part (None) must be of type str\nSecond line of the message\n"
    )
    for text in (trace, trace.replace("\n", "\r\n"), "\n".join("    " + line for line in trace.splitlines())):
        signals = extract_error_signals(text, {"src/requests/utils.py"})
        assert signals.exception_type == "requests.exceptions.InvalidHeader"
        assert signals.exception_message == "Header part (None) must be of type str"
    cut_off = extract_error_signals('Traceback (most recent call last):\n  File "/app/a.py", line 1, in f\n    g()\n', {"a.py"})
    assert cut_off.exception_type is None and cut_off.exception_message is None


def test_js_stack_signals() -> None:
    trace = "TypeError: x is undefined\n    at render (C:\\proj\\web\\client.ts:17:12)\n    at main (/app/web/utils.js:3:5)"
    signals = extract_error_signals(trace, {"web/client.ts", "web/utils.js"})
    assert [(f.repo_path, f.line, f.function) for f in signals.frames] == [("web/client.ts", 17, "render"), ("web/utils.js", 3, "main")]
    assert signals.exception_type == "TypeError"


def test_static_rules_detect_known_problems() -> None:
    source = (
        "import subprocess, pickle, yaml\n"
        "def f(a, items=[]):\n"
        "    try:\n        eval(a)\n    except:\n        pass\n"
        "    try:\n        x = 1\n    except Exception:\n        pass\n"
        "    subprocess.run(a, shell=True)\n    pickle.loads(a)\n    yaml.load(a)\n"
        "    if a == None:\n        return 1\n"
    )
    findings, error = run_static_rules(source)
    assert error is None
    rules = {f.rule for f in findings}
    assert rules == {"mutable-default", "eval-exec", "bare-except", "swallowed-exception", "shell-true", "pickle-load", "yaml-load", "none-equality"}
    assert next(f for f in findings if f.rule == "bare-except").start_line == 5


def test_static_rules_report_syntax_errors() -> None:
    assert run_static_rules("def (:\n")[1].startswith("SyntaxError")


def test_generated_test_validation_catches_invented_names() -> None:
    module = {"shopapp.cart": top_level_names("class Cart: pass\ndef load_cart(d): pass\n")}
    good = "from shopapp.cart import Cart\n\ndef test_a():\n    assert Cart\n"
    bad = "from shopapp.cart import Cart, total_with_tax\n\ndef helper():\n    pass\n"
    ok = validate_generated_tests(good, module.get)
    assert ok.ok and ok.test_functions == ["test_a"] and ok.repo_imports == ["shopapp.cart"]
    broken = validate_generated_tests(bad, module.get)
    assert not broken.ok
    assert any("total_with_tax" in e for e in broken.errors) and any("No test functions" in e for e in broken.errors)
    assert not validate_generated_tests("def test(:", module.get).ok


FILE = "def a():\n    return 1\n\n\ndef b():\n    return 2   \n"


def test_edit_applies_and_produces_diff() -> None:
    [result] = check_edits("m.py", FILE, [("def b():\n    return 2", "def b():\n    return 3", "fix")])
    assert result.applied and result.start_line == 5
    assert "-    return 2" in result.diff and "+    return 3" in result.diff and result.diff.startswith("--- a/m.py")


def test_edit_strips_line_number_prefixes() -> None:
    [result] = check_edits("m.py", FILE, [("    1 | def a():\n    2 |     return 1", "def a():\n    return 10", "x")])
    assert result.applied


def test_edit_rejects_missing_and_ambiguous_snippets() -> None:
    missing, ambiguous = check_edits("m.py", FILE + "\n\ndef c():\n    return 1\n", [
        ("return 99", "return 0", "x"),
        ("    return 1", "    return 0", "y"),
    ])
    assert not missing.applied and "not found" in missing.reason
    assert not ambiguous.applied and "2 times" in ambiguous.reason


def test_citation_and_reference_checks() -> None:
    claims = [Claim(statement="a", kind="fact", evidence_ids=["E1"]), Claim(statement="b", kind="fact", evidence_ids=[]),
              Claim(statement="c", kind="inference", evidence_ids=["E9"])]
    issues = check_claim_citations(claims, {"E1", "E2"})
    assert len(issues) == 2 and all(i.severity == "error" for i in issues)
    assert check_text_references("see [E1] and [E7]", {"E1"})[0].message.endswith("E7.")
    # Real models also write combined citations.
    assert check_text_references("see [E1, E5]", {"E1", "E5"}) == []
    assert check_text_references("see [E1, E9]", {"E1"})[0].message.endswith("E9.")


def test_combined_evidence_ids_in_one_entry_are_split() -> None:
    # Seen live: a model wrote ["E1, E4, E6"] as one list entry (v2 answer evaluation).
    claim = Claim(statement="x", kind="inference", evidence_ids=["E1, E4, E6", "[E7]", "E4"])
    assert claim.evidence_ids == ["E1", "E4", "E6", "E7"]
    assert check_claim_citations([claim], {"E1", "E4", "E6", "E7"}) == []


def test_absence_claims_may_cite_nothing_but_not_unknown_evidence() -> None:
    # A correct "not in the retrieved code" answer has nothing to point at (EVALUATION §7, ADR-025).
    assert check_claim_citations([Claim(statement="No retrieved code caches responses on disk.", kind="absence")], {"E1"}) == []
    assert check_claim_citations([Claim(statement="Closest match is atomic_open.", kind="absence", evidence_ids=["E1"])], {"E1"}) == []
    issues = check_claim_citations([Claim(statement="x", kind="absence", evidence_ids=["E9"])], {"E1"})
    assert len(issues) == 1 and "unknown evidence E9" in issues[0].message


def test_path_and_identifier_checks() -> None:
    paths = {"shopapp/cart.py", "shopapp/api.py"}
    issues, unknown = check_path_mentions("In cart.py:21 and shopapp/api.py:999 and auth/missing.py", paths, {"shopapp/cart.py": 31, "shopapp/api.py": 23})
    assert unknown == ["auth/missing.py"]
    assert {i.check for i in issues} == {"line_range", "path"}
    evidence = [Evidence(file_path="shopapp/cart.py", start_line=1, end_line=3, content="def apply_discount(): pass", source="t")]
    warnings = check_identifiers("calls `apply_discount()` and `compute_tax`", evidence, set())
    assert [w.message for w in warnings] == ["`compute_tax` does not appear in the retrieved evidence."]


def test_confidence_levels() -> None:
    supported = [{"verdict": "supported"}]
    assert compute_confidence(verdicts=supported, issues=[], insufficient_evidence=False, code_evidence=2, judge_ran=True)["level"] == "high"
    assert compute_confidence(verdicts=[{"verdict": "partially_supported"}], issues=[], insufficient_evidence=False, code_evidence=2, judge_ran=True)["level"] == "medium"
    assert compute_confidence(verdicts=[{"verdict": "unsupported"}], issues=[], insufficient_evidence=False, code_evidence=2, judge_ran=True)["level"] == "low"
    assert compute_confidence(verdicts=supported, issues=[Issue("path", "error", "x")], insufficient_evidence=False, code_evidence=2, judge_ran=True)["level"] == "low"
    assert compute_confidence(verdicts=supported, issues=[], insufficient_evidence=False, code_evidence=0, judge_ran=True)["level"] == "low"
