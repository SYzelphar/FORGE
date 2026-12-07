"""Unit-test generation (Module 5b). Generation only; execution is a separate, user-approved step.

Intake: the target symbol's implementation becomes the first evidence; its import path is computed from
the repository layout so the generated test imports it correctly inside the sandbox.
Verify: the generated module must parse, contain test functions, and import only names that actually
exist in the repository modules it imports (checked by parsing those modules with `ast`). Behaviour
claims ("returns None for empty input") are judged against the evidence.
Nothing is executed here; the result is explicitly marked "not run".
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.tasks.base import Claim, IntakeResult, RepoFacts, TaskProfile
from app.agents.verification import Issue
from app.core.errors import NotFoundError, ValidationFailedError
from app.core.paths import resolve_within
from app.models import repository_store as store
from app.models.database import transaction
from app.parsing.import_resolver import ImportResolver, importable_module_name
from app.parsing.python_analysis import top_level_names, validate_generated_tests
from app.retrieval.context import Evidence
from app.tools.schemas import PlannedToolCall, ToolName

PIECE_LINES = 120
MAX_TARGET_LINES = 360


class TestCasePlan(BaseModel):
    name: str
    category: Literal["normal", "edge", "error"]
    description: str


class TestGenDraft(BaseModel):
    target_summary: str = Field(description="What the target does, based on the evidence")
    test_cases: list[TestCasePlan]
    test_code: str = Field(description="A complete pytest module")
    assumptions: list[str] = Field(description="Assumptions the tests make that the evidence does not prove")
    claims: list[Claim] = Field(description="Expected behaviours the tests assert, with supporting evidence ids")
    suspected_bugs: list[str] = Field(
        default_factory=list,
        description="Places where the implementation appears to contradict its documented or implied contract",
    )
    insufficient_evidence: bool = False


def load_target_symbol(repo_id: str, symbol_id: int) -> dict[str, Any]:
    with transaction() as conn:
        symbol = store.get_symbol(conn, repo_id, symbol_id)
    if symbol is None:
        raise NotFoundError(f"Symbol {symbol_id} not found in this repository.")
    if symbol["language"] != "python":
        raise ValidationFailedError("Test generation currently supports Python functions, methods and classes only.")
    if symbol["kind"] not in ("function", "method", "class"):
        raise ValidationFailedError("Select a function, method or class.")
    return symbol


class TestGenTask(TaskProfile):
    name = "testgen"
    draft_schema = TestGenDraft
    planner_guidance = (
        "Goal: write unit tests for the target (its implementation is already the first evidence items). "
        "Gather what the tests need: definitions of functions/classes it calls, how callers use it, and "
        "existing tests for it or its module (to reuse fixtures and conventions)."
    )

    def request_text(self, request: dict[str, Any]) -> str:
        text = f"Generate pytest unit tests for symbol #{request['symbol_id']}"
        if request.get("target_name"):
            text = f"Generate pytest unit tests for {request['target_name']}"
        if request.get("instructions"):
            text += f". Extra instructions: {request['instructions']}"
        return text

    def intake(self, state: Any, ctx: Any) -> IntakeResult:
        symbol = load_target_symbol(state["repo_id"], state["request"]["symbol_id"])
        facts = RepoFacts.load(state["repo_id"])
        module, sys_path_root = importable_module_name(symbol["path"], facts.paths)
        lines = resolve_within(ctx.tools.source_root, symbol["path"]).read_text(encoding="utf-8", errors="replace").lstrip("﻿").splitlines()
        end = min(symbol["end_line"], symbol["start_line"] + MAX_TARGET_LINES - 1)
        seed: list[Evidence] = []
        for piece_start in range(symbol["start_line"], end + 1, PIECE_LINES):
            piece_end = min(end, piece_start + PIECE_LINES - 1)
            seed.append(Evidence(
                file_path=symbol["path"], start_line=piece_start, end_line=piece_end,
                content="\n".join(lines[piece_start - 1 : piece_end]), symbol=symbol["qualified_name"],
                kind=symbol["kind"], source="test_target", language="python",
            ))
        top_level = symbol["qualified_name"].split(".")[0]
        target = {
            "symbol_id": symbol["id"],
            "qualified_name": symbol["qualified_name"],
            "kind": symbol["kind"],
            "path": symbol["path"],
            "start_line": symbol["start_line"],
            "end_line": symbol["end_line"],
            "signature": symbol["signature"],
            "module": module,
            "sys_path_root": sys_path_root,
            "import_statement": f"from {module} import {top_level}",
        }
        seed_calls = [
            PlannedToolCall(tool=ToolName.FIND_CALLERS, name=symbol["name"], reason="How callers use the target"),
            PlannedToolCall(tool=ToolName.SEARCH_CODE, query=f"tests for {symbol['qualified_name']}", reason="Existing tests and fixtures"),
        ]
        return IntakeResult(
            signals={"target": target},
            seed_evidence=seed,
            seed_calls=seed_calls,
            summary=f"Target {symbol['qualified_name']} ({symbol['kind']}) in {symbol['path']}; import as `{target['import_statement']}`",
        )

    def draft_instructions(self, state: Any) -> str:
        target = state["signals"]["target"]
        extra = state["request"].get("instructions")
        return (
            f"Write a pytest module testing `{target['qualified_name']}` ({target['kind']}).\n"
            f"- Import it exactly as: `{target['import_statement']}` (the repository is on sys.path).\n"
            "- Cover normal behaviour, edge cases and error cases.\n"
            "- Expected values must come from the target's CONTRACT: its docstring, name, parameter names, "
            "and how callers in the evidence use the result. Never compute an expected value by copying the "
            "implementation's own expression: a test that repeats the code cannot catch a bug in that code.\n"
            "- If the implementation contradicts its contract (e.g. the docstring says one thing, the "
            "arithmetic does another), test the documented behaviour, let that test fail, and describe the "
            "contradiction in suspected_bugs.\n"
            "- List the expected behaviours as claims citing the evidence that states them (docstring, callers).\n"
            "- Only call functions, classes and attributes that appear in the evidence. Do not invent APIs.\n"
            "- Tests run in an isolated sandbox without network access: no real HTTP calls, no sleeps; use "
            "tmp_path for files and unittest.mock / monkeypatch for collaborators.\n"
            "- Do not claim the tests pass; they have not been run.\n"
            + (f"- User instructions: {extra}\n" if extra else "")
        )

    def response_text(self, draft: TestGenDraft) -> str:
        return draft.target_summary + "\n" + "\n".join(c.statement for c in draft.claims)

    def check(self, draft: TestGenDraft, state: Any, ctx: Any, facts: RepoFacts) -> tuple[list[Issue], dict[str, Any]]:
        resolver = ImportResolver(sorted(facts.paths))
        cache: dict[str, set[str] | None] = {}

        def module_names(name: str) -> set[str] | None:
            if name not in cache:
                candidates = resolver.python_modules.get(name)
                if not candidates:
                    cache[name] = None
                else:
                    source = resolve_within(ctx.tools.source_root, candidates[0]).read_text(encoding="utf-8", errors="replace")
                    cache[name] = top_level_names(source)
            return cache[name]

        validation = validate_generated_tests(draft.test_code, module_names)
        issues = [Issue("test_code", "error", e) for e in validation.errors]
        issues += [Issue("test_code", "warning", w) for w in validation.warnings]
        target = state["signals"]["target"]
        if target["module"] not in validation.repo_imports:
            issues.append(Issue("test_code", "warning", f"Tests do not import the target module `{target['module']}`."))
        safe = re.sub(r"[^A-Za-z0-9_]", "_", target["qualified_name"].lower())[:60]
        return issues, {"validation": validation.to_dict(), "file_name": f"test_forge_{safe}.py"}

    def build_result(self, draft: TestGenDraft, state: Any, ctx: Any) -> dict[str, Any]:
        extra = (state.get("verification") or {}).get("extra", {})
        return {
            "target": state["signals"]["target"],
            "target_summary": draft.target_summary,
            "test_cases": [c.model_dump() for c in draft.test_cases],
            "test_code": draft.test_code,
            "file_name": extra.get("file_name", "test_forge_generated.py"),
            "validation": extra.get("validation", {}),
            "assumptions": draft.assumptions,
            "suspected_bugs": draft.suspected_bugs,
            "execution": {"status": "not_run", "note": "These tests have not been executed. Review them, then run them in the Docker sandbox."},
        }
