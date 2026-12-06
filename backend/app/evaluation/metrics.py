"""Ranking metrics for retrieval evaluation.

Definitions (K = cut-off, "relevant" = overlaps an expected location):
* Hit@K       1 if any of the top-K results is relevant, else 0.
* Recall@K    fraction of the expected locations covered by at least one top-K result.
* Precision@K fraction of the top-K results that are relevant (divides by K, not by the number of
              results returned, so returning fewer results is not rewarded).
* MRR@K       1 / rank of the first relevant result within the top K (0 if none). Averaged over
              questions this is the Mean Reciprocal Rank.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Location:
    path: str
    start_line: int
    end_line: int


def overlaps(hit: Location, expected: Location) -> bool:
    return hit.path == expected.path and hit.start_line <= expected.end_line and expected.start_line <= hit.end_line


def relevance(hits: list[Location], expected: list[Location]) -> list[bool]:
    return [any(overlaps(h, e) for e in expected) for h in hits]


def hit_at_k(hits: list[Location], expected: list[Location], k: int) -> float:
    return 1.0 if any(relevance(hits[:k], expected)) else 0.0


def recall_at_k(hits: list[Location], expected: list[Location], k: int) -> float:
    if not expected:
        return 0.0
    top = hits[:k]
    covered = sum(1 for e in expected if any(overlaps(h, e) for h in top))
    return covered / len(expected)


def precision_at_k(hits: list[Location], expected: list[Location], k: int) -> float:
    return sum(relevance(hits[:k], expected)) / k


def reciprocal_rank(hits: list[Location], expected: list[Location], k: int) -> float:
    for rank, is_relevant in enumerate(relevance(hits[:k], expected), start=1):
        if is_relevant:
            return 1.0 / rank
    return 0.0


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(pct / 100 * (len(ordered) - 1))))
    return ordered[index]
