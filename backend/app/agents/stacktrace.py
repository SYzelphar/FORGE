"""Deterministic extraction of signals from error messages and stack traces (debugging intake).

Before any LLM call, FORGE pulls out what can be known for certain from the text the user pasted:
frames (file, line, function), the exception type and message, and identifiers mentioned in the
message. Frame paths come from the user's machine (`/home/me/proj/app/auth.py`), so they are mapped
onto repository paths by longest matching path suffix. Library frames (site-packages, node_modules)
are kept but marked external.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import asdict, dataclass

_PY_FRAME_RE = re.compile(r'File "(?P<file>[^"]+)", line (?P<line>\d+)(?:, in (?P<func>[^\s]+))?')
_JS_FRAME_RE = re.compile(r"at (?:(?P<func>[^\s(]+) )?\(?(?P<file>(?:[A-Za-z]:)?[^():\s]+):(?P<line>\d+):(?P<col>\d+)\)?")
_EXCEPTION_RE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*(?:Error|Exception|Warning|Exit|Interrupt|Fault))(?::\s*(?P<msg>.*))?$")
# Where a traceback says the exception is, its name needs no "Error" suffix: requests raises InvalidHeader.
_NAMED_EXCEPTION_RE = re.compile(r"^(?P<type>[A-Za-z_][\w.]*)(?::\s*(?P<msg>.*))?$")
_QUOTED_RE = re.compile(r"['\"`]([A-Za-z_][A-Za-z0-9_.]{1,80})['\"`]")
_EXTERNAL_MARKERS = ("site-packages", "dist-packages", "node_modules", "/lib/python", "\\lib\\python", "<frozen", "internal/")


@dataclass
class Frame:
    raw_path: str
    line: int
    function: str | None
    repo_path: str | None  # mapped repository path, None if not found
    external: bool


@dataclass
class ErrorSignals:
    exception_type: str | None
    exception_message: str | None
    frames: list[Frame]
    identifiers: list[str]

    def to_dict(self) -> dict:
        return asdict(self)

    @property
    def repo_frames(self) -> list[Frame]:
        return [f for f in self.frames if f.repo_path and not f.external]


def map_to_repo_path(raw_path: str, repo_paths: set[str]) -> str | None:
    """Longest path suffix of `raw_path` that is a repository file."""
    parts = [p for p in raw_path.replace("\\", "/").split("/") if p and p != "."]
    for start in range(len(parts)):
        candidate = "/".join(parts[start:])
        if candidate in repo_paths:
            return candidate
    return None


def _traceback_exception(text: str) -> re.Match[str] | None:
    """The exception of the last Python traceback: the first unindented line after its frames."""
    lines = textwrap.dedent(text).splitlines()
    starts = [i for i, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")]
    if not starts:
        return None
    end = next((line for line in lines[starts[-1] + 1 :] if line.strip() and not line[0].isspace()), "")
    return _NAMED_EXCEPTION_RE.match(end.rstrip())


def extract_error_signals(text: str, repo_paths: set[str]) -> ErrorSignals:
    frames: list[Frame] = []
    for match in _PY_FRAME_RE.finditer(text):
        raw = match.group("file")
        frames.append(
            Frame(raw, int(match.group("line")), match.group("func"), map_to_repo_path(raw, repo_paths),
                  any(m in raw for m in _EXTERNAL_MARKERS))
        )
    for match in _JS_FRAME_RE.finditer(text):
        raw = match.group("file")
        frames.append(
            Frame(raw, int(match.group("line")), match.group("func"), map_to_repo_path(raw, repo_paths),
                  any(m in raw for m in _EXTERNAL_MARKERS))
        )

    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    named = _traceback_exception(text) or next(filter(None, map(_EXCEPTION_RE.match, reversed(lines))), None)
    exception_type = named.group("type") if named else None
    exception_message = ((named.group("msg") or "").strip() or None) if named else None

    identifiers: list[str] = []
    for source in (exception_message or "", text[:2000]):
        for name in _QUOTED_RE.findall(source):
            if name not in identifiers:
                identifiers.append(name)
    for frame in frames:
        if frame.function and frame.function not in identifiers and not frame.function.startswith("<"):
            identifiers.append(frame.function)
    return ErrorSignals(exception_type, exception_message, frames, identifiers[:15])
