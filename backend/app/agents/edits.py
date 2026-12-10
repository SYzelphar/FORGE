"""Turn proposed snippet edits into verified unified diffs (ADR-013).

The LLM never writes a diff. It proposes `{file_path, original_code, replacement_code}`; this module
checks the original snippet occurs exactly once in the real file and then computes the diff with
`difflib`. A diff shown to the user is therefore always one that applies to the indexed file.
FORGE never writes the change to disk.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import asdict, dataclass

_LINE_PREFIX_RE = re.compile(r"^\s*\d+ \| ?")


@dataclass
class EditCheck:
    file_path: str
    applied: bool
    reason: str | None
    start_line: int | None
    end_line: int | None
    diff: str | None
    explanation: str

    def to_dict(self) -> dict:
        return asdict(self)


def strip_line_number_prefixes(snippet: str) -> str:
    """Remove `  42 | ` prefixes if the model copied them from the evidence rendering."""
    lines = snippet.splitlines()
    if lines and all(_LINE_PREFIX_RE.match(line) or not line.strip() for line in lines):
        return "\n".join(_LINE_PREFIX_RE.sub("", line, count=1) for line in lines)
    return snippet


def _locate(file_text: str, snippet: str) -> tuple[int, int] | str:
    """Return (start_offset, end_offset) of the unique occurrence, or a reason string."""
    count = file_text.count(snippet)
    if count == 1:
        start = file_text.index(snippet)
        return start, start + len(snippet)
    if count > 1:
        return f"the original snippet occurs {count} times; it must be unique"
    # Tolerate trailing-whitespace differences only (never indentation or content differences).
    file_lines = file_text.splitlines(keepends=True)
    want = [line.rstrip() for line in snippet.strip("\n").splitlines()]
    if not want:
        return "the original snippet is empty"
    matches = []
    for i in range(len(file_lines) - len(want) + 1):
        if all(file_lines[i + j].rstrip() == want[j] for j in range(len(want))):
            matches.append(i)
    if len(matches) == 1:
        start = sum(len(line) for line in file_lines[: matches[0]])
        end = start + sum(len(line) for line in file_lines[matches[0] : matches[0] + len(want)])
        return start, end
    if len(matches) > 1:
        return f"the original snippet occurs {len(matches)} times; it must be unique"
    return "the original snippet was not found verbatim in the file"


def check_edits(path: str, file_text: str, edits: list[tuple[str, str, str]]) -> list[EditCheck]:
    """Apply (original, replacement, explanation) edits to one file in order; one diff per edit."""
    return apply_edits(path, file_text, edits)[1]


def apply_edits(path: str, file_text: str, edits: list[tuple[str, str, str]]) -> tuple[str, list[EditCheck]]:
    """Like check_edits, but also returns the file text with every applicable edit applied.

    FORGE itself never writes this text anywhere; the debugging evaluation applies it to a throwaway copy
    to test whether a proposed fix works.
    """
    results: list[EditCheck] = []
    current = file_text
    for original, replacement, explanation in edits:
        original = strip_line_number_prefixes(original)
        replacement = strip_line_number_prefixes(replacement)
        located = _locate(current, original)
        if isinstance(located, str):
            results.append(EditCheck(path, False, located, None, None, None, explanation))
            continue
        start, end = located
        start_line = current.count("\n", 0, start) + 1
        end_line = current.count("\n", 0, max(start, end - 1)) + 1
        replaced = current[:start] + replacement.rstrip("\n") + ("\n" if current[start:end].endswith("\n") else "") + current[end:]
        diff = "".join(
            difflib.unified_diff(
                current.splitlines(keepends=True),
                replaced.splitlines(keepends=True),
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
                n=3,
            )
        )
        if not diff:
            results.append(EditCheck(path, False, "the replacement is identical to the original", start_line, end_line, None, explanation))
            continue
        results.append(EditCheck(path, True, None, start_line, end_line, diff, explanation))
        current = replaced
    return current, results
