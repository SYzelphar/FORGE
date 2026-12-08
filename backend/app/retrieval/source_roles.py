"""What role a file plays in a repository (implementation, test, documentation), and a ranking rule using it.

WHY: in code search, tests and docs describe the same behaviour as the implementation, often in plainer
English (`test_http_303_changes_post_to_get` vs `rebuild_method`). On prose questions they outrank the
implementation: on requests-v2.32.3 tests and docs held 48% of the `auto` top-5 while no labelled answer
was a test or doc (scripts/analyze_retrieval_results.py). `code_first` is a deliberately parameter-free
fix — no weight to fit to one evaluation set — and is validated on a held-out set (docs/EVALUATION.md).
"""

from __future__ import annotations

import re
from typing import Protocol, TypeVar

_TEST_DIR = re.compile(r"(^|/)(tests?|testing|__tests__|spec)/")
_TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test\.py|conftest\.py|[^/]*\.(test|spec)\.[jt]sx?)$")
_DOC_DIR = re.compile(r"(^|/)(docs?|documentation)/")
_DOC_EXT = (".md", ".rst", ".txt", ".adoc")

# A query that asks about tests, docs or usage examples wants exactly what code_first would demote.
_WANTS_NON_CODE = re.compile(r"\b(tests?|testing|unit ?tests?|pytest|fixtures?|docs?|documentation|readme|examples?|tutorial|guide)\b", re.I)


def source_role(path: str) -> str:
    """'test', 'doc' or 'code' (everything else: implementation, config, scripts)."""
    if _TEST_DIR.search(path) or _TEST_FILE.search(path):
        return "test"
    if _DOC_DIR.search(path) or path.lower().endswith(_DOC_EXT):
        return "doc"
    return "code"


def wants_tests_or_docs(query: str) -> bool:
    return bool(_WANTS_NON_CODE.search(query))


class _HasPath(Protocol):
    path: str


H = TypeVar("H", bound=_HasPath)


def code_first(hits: list[H], query: str) -> list[H]:
    """Stable partition: implementation code before tests and docs, each group keeping its order.

    Applied to the whole candidate list before the top-k cut, so code ranked below k can surface.
    Unchanged when the query itself asks for tests, docs or examples.
    """
    if wants_tests_or_docs(query):
        return hits
    code = [h for h in hits if source_role(h.path) == "code"]
    rest = [h for h in hits if source_role(h.path) != "code"]
    return code + rest
