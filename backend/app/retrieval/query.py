"""Query preprocessing: one user question becomes inputs tailored to each retriever.

* Semantic retriever: the cleaned question as-is (the embedder adds the BGE query instruction).
* BM25: code-aware tokens, with tokens that come from identifiers in the question (`resolve_redirects`,
  `HTTPAdapter`, `auth.py`, anything in backticks) weighted 2x — an explicitly named identifier is the
  strongest keyword signal a developer can give.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.retrieval.tokenizer import tokenize

MAX_QUERY_CHARS = 2000
IDENTIFIER_WEIGHT = 2.0

_BACKTICK_RE = re.compile(r"`([^`]{1,200})`")
# snake_case, camelCase/PascalCase with an inner capital, dotted.paths, file names with extensions
_IDENTIFIER_RE = re.compile(
    r"\b(?:[A-Za-z_][A-Za-z0-9]*_[A-Za-z0-9_]+"
    r"|[a-z]+[A-Z][A-Za-z0-9]*"
    r"|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*"
    r"|[A-Z]{2,}[a-z][A-Za-z0-9]*"
    r"|[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+)\b"
)


_EXACT_TEXT_RE = re.compile(r"""['"][^'"]{2,}['"]|\b\w*(?:Error|Exception|Warning)\b|Traceback|:\d+""")


@dataclass
class ProcessedQuery:
    original: str
    text: str
    identifiers: list[str] = field(default_factory=list)
    bm25_weights: dict[str, float] = field(default_factory=dict)
    # True when the query names something exact (an identifier, a quoted string, an error/exception
    # message) — the situations where keyword matching is most reliable.
    has_exact_terms: bool = False


def preprocess_query(query: str) -> ProcessedQuery:
    text = " ".join(query.split())[:MAX_QUERY_CHARS]
    identifiers: list[str] = []
    for match in _BACKTICK_RE.findall(text) + _IDENTIFIER_RE.findall(text):
        if match not in identifiers:
            identifiers.append(match)

    weights: dict[str, float] = {}
    for token in tokenize(text):
        weights[token] = 1.0
    for identifier in identifiers:
        for token in tokenize(identifier):
            weights[token] = IDENTIFIER_WEIGHT
    exact = bool(identifiers) or bool(_EXACT_TEXT_RE.search(text))
    return ProcessedQuery(original=query, text=text, identifiers=identifiers, bm25_weights=weights, has_exact_terms=exact)
