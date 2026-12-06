"""Code review (Module 5a).

Confirmed vs potential is decided by evidence, not by the model's say-so:
* Confirmed problems: deterministic AST rule matches (Python), and LLM findings that the model marked
  confirmed AND whose quoted code really is at the cited lines AND that the judge rated supported.
* Potential risks: everything else (depends on context the reviewer cannot see), each with its
  verification status shown.
"""

from __future__ import annotations

import re
import textwrap
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.agents.tasks.base import Claim, IntakeResult, RepoFacts, TaskProfile
from app.agents.verification import Issue
from app.core.errors import ValidationFailedError
from app.core.paths import normalize_relative_path, resolve_within
from app.parsing.python_analysis import run_static_rules
from app.retrieval.context import Evidence
from app.tools.schemas import PlannedToolCall, ToolName

SNIPPET_PATH = "<user_snippet>"
MAX_REVIEW_LINES = 400
PIECE_LINES = 120
_WS_RE = re.compile(r"\s+")

Category = Literal["logic", "assumption", "error_handling", "security", "performance", "maintainability", "edge_case"]


class ReviewFinding(BaseModel):
    title: str
    category: Category
    severity: Literal["high", "medium", "low"]
    status: Literal["confirmed", "potential"] = Field(
        description="confirmed only if the reviewed code itself shows the problem; potential if it depends on unseen context"
    )
    file_path: str = Field(description=f"Path of the reviewed file, or {SNIPPET_PATH} for a pasted snippet")
    start_line: int
    end_line: int
    code_quote: str = Field(description="Code copied verbatim from the cited lines (no line-number prefixes)")
    explanation: str
    suggestion: str
    evidence_ids: list[str]


class ReviewDraft(BaseModel):
    summary: str
    findings: list[ReviewFinding]
    insufficient_evidence: bool = False


def _norm(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


def load_review_target(repo_id: str, source_root: Any, request: dict[str, Any]) -> dict[str, Any]:
    """Resolve what is being reviewed: a pasted snippet, a whole file, or a line range of a file."""
    if request.get("code"):
        code = request["code"]
        return {"path": SNIPPET_PATH, "start_line": 1, "end_line": len(code.splitlines()), "text": code,
                "file_text": code, "language": request.get("language") or "unknown"}
    path = normalize_relative_path(request["path"])
    facts = RepoFacts.load(repo_id)
    if path not in facts.paths:
        raise ValidationFailedError(f"{path} is not an indexed file of this repository.")
    file_text = resolve_within(source_root, path).read_text(encoding="utf-8", errors="replace").lstrip("﻿")
    lines = file_text.splitlines()
    start = max(1, request.get("start_line") or 1)
    end = min(len(lines), request.get("end_line") or len(lines))
    if end < start:
        raise ValidationFailedError("end_line must be >= start_line.")
    if end - start + 1 > MAX_REVIEW_LINES:
        raise ValidationFailedError(f"Select at most {MAX_REVIEW_LINES} lines to review (this file has {len(lines)}).")
    language = "python" if path.endswith((".py", ".pyi")) else path.rsplit(".", 1)[-1]
    return {"path": path, "start_line": start, "end_line": end, "text": "\n".join(lines[start - 1 : end]),
            "file_text": file_text, "language": language}


class ReviewTask(TaskProfile):
    name = "review"
    draft_schema = ReviewDraft
    planner_guidance = (
        "Goal: review the target code (already provided as the first evidence items). Gather the context "
        "needed to judge it: definitions of functions it calls, its callers, and related code. Do not "
        "request the target code again."
    )

    def request_text(self, request: dict[str, Any]) -> str:
        if request.get("code"):
            focus = f" Focus: {request['focus']}" if request.get("focus") else ""
            return f"Review the pasted code snippet.{focus}"
        span = f" lines {request['start_line']}-{request['end_line']}" if request.get("start_line") else ""
        focus = f" Focus: {request['focus']}" if request.get("focus") else ""
        return f"Review {request['path']}{span}.{focus}"

    def intake(self, state: Any, ctx: Any) -> IntakeResult:
        target = load_review_target(state["repo_id"], ctx.tools.source_root, state["request"])
        seed: list[Evidence] = []
        lines = target["text"].splitlines()
        for offset in range(0, len(lines), PIECE_LINES):
            piece_start = target["start_line"] + offset
            piece = lines[offset : offset + PIECE_LINES]
            seed.append(Evidence(
                file_path=target["path"], start_line=piece_start, end_line=piece_start + len(piece) - 1,
                content="\n".join(piece), kind="review_target", source="review_target",
                language=target["language"],
            ))

        static: list[dict[str, Any]] = []
        syntax_error = None
        if target["language"] == "python" or (target["path"] == SNIPPET_PATH and target["language"] in ("python", "unknown")):
            source = target["file_text"] if target["path"] != SNIPPET_PATH else textwrap.dedent(target["text"])
            findings, syntax_error = run_static_rules(source)
            static = [
                f.to_dict() for f in findings
                if target["start_line"] <= f.start_line <= target["end_line"]
            ]
            if target["path"] == SNIPPET_PATH and syntax_error and target["language"] == "unknown":
                syntax_error = None  # probably not Python; no static rules apply

        seed_calls = []
        if target["path"] != SNIPPET_PATH:
            seed_calls.append(PlannedToolCall(tool=ToolName.GET_FILE_DEPENDENCIES, path=target["path"], reason="Who depends on the reviewed file"))
        signals = {
            "target": {k: target[k] for k in ("path", "start_line", "end_line", "language")},
            "static_findings": static,
            "syntax_error": syntax_error,
        }
        summary = f"Reviewing {target['path']} ({len(lines)} lines); {len(static)} static-rule finding(s)"
        return IntakeResult(signals=signals, seed_evidence=seed, seed_calls=seed_calls, summary=summary)

    def draft_instructions(self, state: Any) -> str:
        target = state["signals"]["target"]
        return (
            f"Review the target code: {target['path']} lines {target['start_line']}-{target['end_line']} "
            "(evidence items marked review_target). Other evidence is context.\n"
            "Look for: logic errors, incorrect assumptions, error-handling problems, security issues, "
            "performance problems, maintainability problems and missing edge cases.\n"
            "- For each finding give file_path, the exact line range and code_quote copied verbatim from "
            "those lines; FORGE rejects quotes that are not found there.\n"
            "- status 'confirmed' only when the code itself demonstrates the problem; 'potential' when it "
            "depends on inputs, callers or configuration you cannot see.\n"
            "- Static-analysis findings in the signals are already confirmed by FORGE; do not repeat them "
            "unless you add a different problem.\n"
            "- Do not report style nits. Prefer fewer, well-evidenced findings."
        )

    def claims(self, draft: ReviewDraft) -> list[Claim]:
        return [
            Claim(
                statement=f"{f.title}: {f.explanation} (at {f.file_path}:{f.start_line}-{f.end_line})",
                kind="fact" if f.status == "confirmed" else "hypothesis",
                evidence_ids=f.evidence_ids,
            )
            for f in draft.findings
        ]

    def response_text(self, draft: ReviewDraft) -> str:
        return draft.summary + "\n" + "\n".join(f"{f.title} {f.explanation} {f.suggestion}" for f in draft.findings)

    def check(self, draft: ReviewDraft, state: Any, ctx: Any, facts: RepoFacts) -> tuple[list[Issue], dict[str, Any]]:
        target = state["signals"]["target"]
        issues: list[Issue] = []
        quote_checks = []
        if target["path"] == SNIPPET_PATH:
            source_lines = state["request"]["code"].splitlines()
        else:
            source_lines = resolve_within(ctx.tools.source_root, target["path"]).read_text(encoding="utf-8", errors="replace").lstrip("﻿").splitlines()
        for index, finding in enumerate(draft.findings, start=1):
            if finding.file_path not in (target["path"], SNIPPET_PATH) and finding.file_path not in facts.paths:
                issues.append(Issue("quote", "error", f"Finding {index} cites `{finding.file_path}`, which is not in the repository."))
                quote_checks.append({"finding": index, "quote_verified": False, "reason": "unknown file"})
                continue
            lines = source_lines
            if finding.file_path not in (target["path"], SNIPPET_PATH):
                lines = resolve_within(ctx.tools.source_root, finding.file_path).read_text(encoding="utf-8", errors="replace").splitlines()
            if not (1 <= finding.start_line <= finding.end_line <= len(lines)):
                issues.append(Issue("line_range", "error", f"Finding {index} cites lines {finding.start_line}-{finding.end_line}, outside the file."))
                quote_checks.append({"finding": index, "quote_verified": False, "reason": "line range outside file"})
                continue
            window = "\n".join(lines[max(0, finding.start_line - 3) : finding.end_line + 2])
            verified = bool(_norm(finding.code_quote)) and _norm(finding.code_quote) in _norm(window)
            if not verified:
                issues.append(Issue("quote", "error", f"Finding {index}: quoted code was not found at {finding.file_path}:{finding.start_line}-{finding.end_line}."))
            quote_checks.append({"finding": index, "quote_verified": verified, "reason": None if verified else "quote not found at cited lines"})
        return issues, {"quote_checks": quote_checks}

    def build_result(self, draft: ReviewDraft, state: Any, ctx: Any) -> dict[str, Any]:
        verification = state.get("verification") or {}
        quote_checks = {q["finding"]: q for q in verification.get("extra", {}).get("quote_checks", [])}
        verdicts = {v["claim_index"]: v for v in verification.get("verdicts", [])}
        confirmed, potential = [], []
        for static in state["signals"].get("static_findings", []):
            confirmed.append({**static, "source": "static_rule", "quote_verified": True, "verdict": "supported",
                              "file_path": state["signals"]["target"]["path"], "status": "confirmed"})
        for index, finding in enumerate(draft.findings, start=1):
            quote_ok = quote_checks.get(index, {}).get("quote_verified", False)
            verdict = verdicts.get(index, {}).get("verdict")
            entry = {**finding.model_dump(), "source": "llm_review", "quote_verified": quote_ok, "verdict": verdict,
                     "verdict_explanation": verdicts.get(index, {}).get("explanation")}
            if finding.status == "confirmed" and quote_ok and verdict == "supported":
                confirmed.append(entry)
            else:
                if finding.status == "confirmed":
                    entry["downgraded_reason"] = (
                        "quoted code not found at the cited lines" if not quote_ok else f"verifier verdict: {verdict or 'not judged'}"
                    )
                entry["status"] = "potential"
                potential.append(entry)
        return {
            "summary": draft.summary,
            "target": state["signals"]["target"],
            "syntax_error": state["signals"].get("syntax_error"),
            "confirmed_findings": confirmed,
            "potential_risks": potential,
        }
