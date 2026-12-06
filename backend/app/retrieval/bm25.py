"""BM25 Okapi keyword retrieval, implemented in-house (ADR-007).

For a query Q with terms q_i and a document D:

    score(D, Q) = Σ_i  w_i · IDF(q_i) · tf(q_i, D) · (k1 + 1) / ( tf(q_i, D) + k1 · (1 − b + b · |D| / avgdl) )

    IDF(q) = ln( (N − n(q) + 0.5) / (n(q) + 0.5) + 1 )

* tf: how often the term occurs in the document; saturates through k1 (a 10th occurrence adds little).
* |D| / avgdl: long documents are penalised (b controls how much), so a 400-line chunk does not win
  just by containing more words.
* IDF: rare terms (an identifier used in 2 chunks) count far more than common ones (`self`, `return`).
  The "+1" inside the log (Lucene's variant) keeps IDF positive even for very common terms.
* w_i: optional per-term query weight (identifiers in the question are weighted higher).

Index layout: an inverted index `term -> [[doc, tf], ...]` plus document lengths, persisted as JSON.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path


class BM25Index:
    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.doc_lengths: list[int] = []
        self.postings: dict[str, list[list[int]]] = {}
        self.avgdl = 0.0

    @property
    def n_docs(self) -> int:
        return len(self.doc_lengths)

    @classmethod
    def build(cls, documents: list[list[str]], k1: float = 1.5, b: float = 0.75) -> BM25Index:
        index = cls(k1, b)
        for doc_id, tokens in enumerate(documents):
            index.doc_lengths.append(len(tokens))
            for term, tf in Counter(tokens).items():
                index.postings.setdefault(term, []).append([doc_id, tf])
        index.avgdl = (sum(index.doc_lengths) / index.n_docs) if index.n_docs else 0.0
        return index

    def idf(self, term: str) -> float:
        df = len(self.postings.get(term, ()))
        return math.log((self.n_docs - df + 0.5) / (df + 0.5) + 1.0)

    def scores(self, query_weights: dict[str, float]) -> dict[int, float]:
        """Score every document that contains at least one query term."""
        results: dict[int, float] = {}
        if not self.n_docs or self.avgdl == 0:
            return results
        for term, weight in query_weights.items():
            postings = self.postings.get(term)
            if not postings:
                continue
            idf = self.idf(term)
            for doc_id, tf in postings:
                norm = tf + self.k1 * (1 - self.b + self.b * self.doc_lengths[doc_id] / self.avgdl)
                results[doc_id] = results.get(doc_id, 0.0) + weight * idf * tf * (self.k1 + 1) / norm
        return results

    def top_k(self, query_weights: dict[str, float], k: int) -> list[tuple[int, float]]:
        scored = self.scores(query_weights)
        return sorted(scored.items(), key=lambda item: (-item[1], item[0]))[:k]

    # --- persistence ----------------------------------------------------------------------------
    def save(self, path: Path) -> None:
        payload = {"k1": self.k1, "b": self.b, "doc_lengths": self.doc_lengths, "postings": self.postings}
        path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> BM25Index:
        payload = json.loads(path.read_text(encoding="utf-8"))
        index = cls(payload["k1"], payload["b"])
        index.doc_lengths = payload["doc_lengths"]
        index.postings = payload["postings"]
        index.avgdl = (sum(index.doc_lengths) / index.n_docs) if index.n_docs else 0.0
        return index
