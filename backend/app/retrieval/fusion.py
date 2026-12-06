"""Combining ranked lists (Reciprocal Rank Fusion) and removing overlapping results (ADR-008).

RRF: each retriever contributes 1 / (k + rank) for every document it returns (rank starts at 1):

    RRF(d) = Σ_r  1 / (k + rank_r(d))

Only ranks are used, so BM25's unbounded scores and cosine similarities never need calibrating against
each other. k (=60, the value from the original RRF paper) damps the advantage of the very top ranks:
being #1 in one list (1/61 ≈ 0.0164) is worth less than being #3 in both (2/63 ≈ 0.0317).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def reciprocal_rank_fusion(
    ranked_lists: dict[str, Sequence[int]], k: int = 60, weights: dict[str, float] | None = None
) -> list[tuple[int, float, dict[str, int]]]:
    """Fuse lists of document ids. Returns (doc_id, rrf_score, {retriever: rank}) best first.

    Optional `weights` scale each retriever's contribution (weighted RRF); default weight is 1.
    """
    scores: dict[int, float] = {}
    ranks: dict[int, dict[str, int]] = {}
    for name, doc_ids in ranked_lists.items():
        weight = (weights or {}).get(name, 1.0)
        for rank, doc_id in enumerate(doc_ids, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + weight / (k + rank)
            ranks.setdefault(doc_id, {})[name] = rank
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [(doc_id, score, ranks[doc_id]) for doc_id, score in ordered]


def overlap_fraction(a_start: int, a_end: int, b_start: int, b_end: int) -> float:
    """Fraction of range A's lines that are also inside range B."""
    overlap = min(a_end, b_end) - max(a_start, b_start) + 1
    return max(0, overlap) / (a_end - a_start + 1)


def deduplicate_overlaps(candidates: list[dict[str, Any]], max_overlap: float = 0.5) -> list[dict[str, Any]]:
    """Keep candidates in order, dropping one whose lines are mostly covered by a better-ranked one.

    Typical duplicates: two overlapping windows of the same long function, or a method chunk and the
    class chunk that contains it. Candidates need `path`, `start_line`, `end_line`.
    """
    kept: list[dict[str, Any]] = []
    for candidate in candidates:
        duplicate = any(
            other["path"] == candidate["path"]
            and overlap_fraction(candidate["start_line"], candidate["end_line"], other["start_line"], other["end_line"])
            > max_overlap
            for other in kept
        )
        if not duplicate:
            kept.append(candidate)
    return kept
