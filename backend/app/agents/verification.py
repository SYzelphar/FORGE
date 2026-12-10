"""Deterministic verification shared by all tasks (ADR-012), plus the confidence rule.

These checks need no LLM and cannot be argued with:
* every cited evidence id exists, and every fact/inference cites something (absence claims may not);
* every file path mentioned in the response exists in the repository, and any line numbers given are
  inside that file;
* identifiers written in `backticks` appear somewhere in the evidence or the symbol table
  (a warning, not an error: they may be standard-library names).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Literal

from app.retrieval.context import Evidence

# Matches [E3] and the combined form real models also produce: [E1, E5].
_EVIDENCE_REF_RE = re.compile(r"\[(E\d+(?:\s*,\s*E\d+)*)\]")
_PATH_RE = re.compile(
    r"(?<![\w/.\-])((?:[\w.\-]+/)*[\w.\-]+\.(?:py|pyi|js|jsx|ts|tsx|mjs|cjs|md|rst|toml|ya?ml|json|cfg|ini|html|css|sh))"
    r"(?::(\d+)(?:-(\d+))?)?(?![\w/])"
)
_BACKTICK_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_.]{2,80})(?:\(\))?`")


@dataclass
class Issue:
    check: str
    severity: Literal["error", "warning"]
    message: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_claim_citations(claims: list[Any], evidence_ids: set[str]) -> list[Issue]:
    issues = []
    for index, claim in enumerate(claims, start=1):
        unknown = [eid for eid in claim.evidence_ids if eid not in evidence_ids]
        if unknown:
            issues.append(Issue("citation", "error", f"Claim {index} cites unknown evidence {', '.join(unknown)}."))
        # WHY: "absence" is deliberately exempt: a correct "X is not in the retrieved code" has nothing to
        # cite. Before the kind existed, such answers were written as uncited facts and flagged here
        # (EVALUATION §7, 2026-12-10).
        if claim.kind in ("fact", "inference") and not claim.evidence_ids:
            issues.append(Issue("citation", "error", f"Claim {index} is stated as a {claim.kind} but cites no evidence."))
    return issues


def check_text_references(text: str, evidence_ids: set[str]) -> list[Issue]:
    cited = {ref.strip() for group in _EVIDENCE_REF_RE.findall(text) for ref in group.split(",")}
    unknown = sorted(ref for ref in cited if ref not in evidence_ids)
    return [Issue("citation", "error", f"Response cites unknown evidence {', '.join(unknown)}.")] if unknown else []


def resolve_path_mention(mention: str, repo_paths: set[str]) -> str | None:
    if mention in repo_paths:
        return mention
    matches = [p for p in repo_paths if p.endswith("/" + mention)]
    return matches[0] if len(matches) == 1 else (matches[0] if matches else None)


def check_path_mentions(text: str, repo_paths: set[str], line_counts: dict[str, int]) -> tuple[list[Issue], list[str]]:
    """Return issues plus the unknown path mentions (used to request follow-up searches)."""
    issues: list[Issue] = []
    unknown: list[str] = []
    for mention, start, end in _PATH_RE.findall(text):
        if mention.startswith(("http", "www.")) or mention == "<user_snippet>":
            continue
        resolved = resolve_path_mention(mention, repo_paths)
        if resolved is None:
            if mention not in unknown:
                unknown.append(mention)
                issues.append(Issue("path", "error", f"Mentions `{mention}`, which is not a file in this repository."))
            continue
        last_line = int(end or start or 0)
        if last_line and last_line > line_counts.get(resolved, 10**9):
            issues.append(
                Issue("line_range", "error", f"`{mention}:{start}{'-' + end if end else ''}` is outside the file ({line_counts[resolved]} lines).")
            )
    return issues, unknown


def check_identifiers(text: str, evidence: list[Evidence], symbol_names: set[str]) -> list[Issue]:
    corpus = "\n".join(e.content for e in evidence)
    issues = []
    for identifier in sorted(set(_BACKTICK_RE.findall(text))):
        last = identifier.split(".")[-1]
        if identifier in corpus or last in corpus or last in symbol_names:
            continue
        issues.append(Issue("identifier", "warning", f"`{identifier}` does not appear in the retrieved evidence."))
    return issues


def compute_confidence(
    *,
    verdicts: list[dict[str, Any]],
    issues: list[Issue],
    insufficient_evidence: bool,
    code_evidence: int,
    judge_ran: bool,
) -> dict[str, Any]:
    """Deterministic confidence level from verification results (the model's self-assessment is not used)."""
    reasons: list[str] = []
    unsupported = sum(1 for v in verdicts if v["verdict"] == "unsupported")
    partial = sum(1 for v in verdicts if v["verdict"] == "partially_supported")
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    if code_evidence == 0:
        reasons.append("No source code was retrieved as evidence.")
    if insufficient_evidence:
        reasons.append("The response itself reports insufficient evidence.")
    if unsupported:
        reasons.append(f"{unsupported} claim(s) were judged unsupported by the evidence.")
    if errors:
        reasons.append(f"{len(errors)} deterministic check(s) failed.")
    if partial:
        reasons.append(f"{partial} claim(s) are only partially supported.")
    if warnings:
        reasons.append(f"{len(warnings)} warning(s) from deterministic checks.")
    if not judge_ran:
        reasons.append("Claims were not independently judged (verifier LLM call unavailable).")

    if code_evidence == 0 or insufficient_evidence or unsupported or errors:
        level = "low"
    elif partial or warnings or not judge_ran:
        level = "medium"
    else:
        level = "high"
        reasons.append("All claims supported by cited evidence and all deterministic checks passed.")
    return {"level": level, "reasons": reasons}
