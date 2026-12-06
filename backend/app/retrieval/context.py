"""Evidence items, source attribution and LLM context construction.

Every piece of repository content the LLM sees is an `Evidence` item with a stable id (E1, E2, ...),
a file path and an exact line range. The LLM may only cite these ids; the verifier checks each citation
against the item's real location (ADR-012). Evidence is rendered with a line number on every code
line, so the model can refer to exact lines instead of guessing.

Repository text is untrusted (it may contain prompt-injection attempts such as "ignore previous
instructions" in a README). It is wrapped in <repository_evidence> delimiters, the delimiter itself is
neutralised inside the content, and the system prompt tells the model the block is data, not instructions.
"""

from __future__ import annotations

from pydantic import BaseModel

from app.retrieval.fusion import overlap_fraction

EVIDENCE_OPEN = "<repository_evidence>"
EVIDENCE_CLOSE = "</repository_evidence>"
META_KINDS = frozenset({"outline", "dependencies", "callers"})
MAX_LINES_PER_ITEM = 150


class Evidence(BaseModel):
    id: str = ""  # assigned when the item joins an investigation ("E1", "E2", ...)
    file_path: str
    start_line: int
    end_line: int
    content: str
    symbol: str | None = None
    kind: str | None = None  # chunk type / symbol kind, or a META_KINDS value for derived facts
    language: str | None = None
    score: float | None = None
    score_type: str | None = None
    source: str  # the tool that produced it
    round: int = 0
    chunk_id: int | None = None

    @property
    def is_code(self) -> bool:
        return self.kind not in META_KINDS

    def location(self) -> str:
        return f"{self.file_path}:{self.start_line}-{self.end_line}"


def merge_evidence(existing: list[Evidence], new: list[Evidence], max_items: int) -> tuple[list[Evidence], list[Evidence]]:
    """Append new items that are not near-duplicates; assign ids. Returns (all items, items added)."""
    merged = list(existing)
    added: list[Evidence] = []
    for item in new:
        if len(merged) >= max_items:
            break
        duplicate = any(
            other.file_path == item.file_path
            and other.is_code == item.is_code
            and (other.kind == item.kind or item.is_code)
            and overlap_fraction(item.start_line, item.end_line, other.start_line, other.end_line) > 0.5
            for other in merged
        )
        if duplicate:
            continue
        item = item.model_copy(update={"id": f"E{len(merged) + 1}"})
        merged.append(item)
        added.append(item)
    return merged, added


def _neutralise(text: str) -> str:
    return text.replace(EVIDENCE_OPEN, "<repository-evidence>").replace(EVIDENCE_CLOSE, "</repository-evidence>")


def render_evidence_item(item: Evidence, max_lines: int = MAX_LINES_PER_ITEM) -> str:
    header = f"[{item.id}] {item.location()}"
    if item.symbol:
        header += f" ({item.kind or 'symbol'} {item.symbol})"
    elif item.kind:
        header += f" ({item.kind})"
    header += f" — via {item.source}"
    lines = item.content.splitlines()
    if item.is_code:
        shown = lines[:max_lines]
        body = "\n".join(f"{item.start_line + i:>5} | {line}" for i, line in enumerate(shown))
        if len(lines) > max_lines:
            body += f"\n      ... ({len(lines) - max_lines} more lines not shown)"
    else:
        body = "\n".join(lines[:max_lines])
    return f"{header}\n{_neutralise(body)}"


def build_context(evidence: list[Evidence], char_budget: int) -> tuple[str, list[str]]:
    """Render evidence within a character budget. Returns (block, ids actually included)."""
    parts: list[str] = []
    included: list[str] = []
    used = 0
    for item in evidence:
        rendered = render_evidence_item(item)
        if used + len(rendered) > char_budget and parts:
            # Try a shorter rendering before giving up on the item.
            rendered = render_evidence_item(item, max_lines=30)
            if used + len(rendered) > char_budget:
                continue
        parts.append(rendered)
        included.append(item.id)
        used += len(rendered)
    omitted = len(evidence) - len(included)
    footer = f"\n({omitted} evidence items omitted to fit the context budget)" if omitted else ""
    block = f"{EVIDENCE_OPEN}\n" + "\n\n".join(parts) + footer + f"\n{EVIDENCE_CLOSE}"
    return block, included
