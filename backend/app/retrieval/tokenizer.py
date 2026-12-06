"""Code-aware tokenization for BM25.

Code identifiers carry meaning in their parts: `resolve_redirects`, `HTTPAdapter`, `getUserById`.
Every identifier is emitted twice — whole (exact-match precision) and split into lower-cased parts
(so the question "how are redirects resolved" matches `resolve_redirects`):

    "HTTPAdapter.send"  -> ["httpadapter", "http", "adapter", "send"]
    "resolve_redirects" -> ["resolve_redirects", "resolve", "redirect"]

A light plural stemmer (redirects -> redirect) is applied identically to documents and queries.
"""

from __future__ import annotations

import re

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+")
_CAMEL_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

# English function words only. Words that are also common code vocabulary (get, set, find, show, run...)
# are deliberately NOT stopwords: `Session.get` or `find_user` must stay searchable.
STOPWORDS = frozenset(
    """a an and are as at be by can could did do does for from had has have how i if in into is it its
    me my no of on or our should so than that the their them then there these they this those to
    was we were what when where which who why will with would you your about after any also each""".split()
)


def _stem(token: str) -> str:
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def split_identifier(identifier: str) -> list[str]:
    parts: list[str] = []
    for piece in identifier.split("_"):
        if piece:
            parts.extend(p.lower() for p in _CAMEL_PART_RE.findall(piece))
    return parts


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for raw in _IDENTIFIER_RE.findall(text):
        whole = raw.lower()
        if len(whole) < 2 or whole in STOPWORDS:
            continue
        tokens.append(_stem(whole))
        parts = split_identifier(raw)
        if len(parts) > 1:
            tokens.extend(_stem(p) for p in parts if len(p) > 1 and p not in STOPWORDS)
    return tokens
