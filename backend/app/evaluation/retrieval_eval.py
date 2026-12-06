"""Retrieval evaluation: run every labelled question through each retrieval mode and score it.

Everything reported comes from real searches against a real index; nothing is estimated. Models are
warmed up with one throw-away query per mode before timing, so latencies measure steady-state search
rather than model loading (model loading time is reported separately).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from app.evaluation.metrics import (
    Location,
    hit_at_k,
    mean,
    percentile,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.models.database import transaction
from app.retrieval.hybrid import RetrievalMode, search_repository

KS = (1, 3, 5, 10)
MAX_K = 10


def load_dataset(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_expected(repo_id: str, questions: list[dict[str, Any]]) -> dict[str, list[Location]]:
    """Map each question's (path, symbol) labels to line ranges using FORGE's symbol table."""
    resolved: dict[str, list[Location]] = {}
    missing: list[str] = []
    with transaction() as conn:
        for question in questions:
            locations = []
            for exp in question["expected"]:
                row = conn.execute(
                    """SELECT s.start_line, s.end_line FROM symbols s JOIN files f ON f.id = s.file_id
                       WHERE s.repo_id = ? AND f.path = ? AND s.qualified_name = ?""",
                    (repo_id, exp["path"], exp["symbol"]),
                ).fetchone()
                if row is None:
                    missing.append(f"{question['id']}: {exp['path']}::{exp['symbol']}")
                    continue
                locations.append(Location(exp["path"], row[0], row[1]))
            resolved[question["id"]] = locations
    if missing:
        raise ValueError("Dataset labels not found in the index (dataset/repository mismatch): " + "; ".join(missing))
    return resolved


def _summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {"questions": len(rows)}
    for k in KS:
        summary[f"hit@{k}"] = round(mean([r["metrics"][f"hit@{k}"] for r in rows]), 4)
        summary[f"recall@{k}"] = round(mean([r["metrics"][f"recall@{k}"] for r in rows]), 4)
        summary[f"precision@{k}"] = round(mean([r["metrics"][f"precision@{k}"] for r in rows]), 4)
    summary["mrr@10"] = round(mean([r["metrics"]["mrr@10"] for r in rows]), 4)
    latencies = [r["latency_ms"] for r in rows]
    summary["latency_ms_mean"] = round(mean(latencies), 1)
    summary["latency_ms_p50"] = round(percentile(latencies, 50), 1)
    summary["latency_ms_p95"] = round(percentile(latencies, 95), 1)
    return summary


def evaluate_mode(repo_id: str, questions: list[dict[str, Any]], expected: dict[str, list[Location]], mode: RetrievalMode) -> dict[str, Any]:
    warmup_started = time.perf_counter()
    search_repository(repo_id, "warm up the models", mode, 3)
    warmup_ms = round((time.perf_counter() - warmup_started) * 1000, 1)

    rows = []
    for question in questions:
        started = time.perf_counter()
        outcome = search_repository(repo_id, question["query"], mode, MAX_K)
        latency = (time.perf_counter() - started) * 1000
        hits = [Location(h.path, h.start_line, h.end_line) for h in outcome.hits]
        gold = expected[question["id"]]
        metrics = {}
        for k in KS:
            metrics[f"hit@{k}"] = hit_at_k(hits, gold, k)
            metrics[f"recall@{k}"] = recall_at_k(hits, gold, k)
            metrics[f"precision@{k}"] = precision_at_k(hits, gold, k)
        metrics["mrr@10"] = reciprocal_rank(hits, gold, MAX_K)
        rows.append(
            {
                "id": question["id"],
                "category": question["category"],
                "query": question["query"],
                "latency_ms": round(latency, 1),
                "metrics": metrics,
                "top5": [
                    f"{h.path}:{h.start_line}-{h.end_line} {h.symbol or h.chunk_type}" for h in outcome.hits[:5]
                ],
            }
        )

    categories = sorted({q["category"] for q in questions})
    return {
        "mode": mode.value,
        "warmup_ms": warmup_ms,
        "overall": _summarise(rows),
        "by_category": {c: _summarise([r for r in rows if r["category"] == c]) for c in categories},
        "per_question": rows,
    }


def run_retrieval_evaluation(repo_id: str, dataset: dict[str, Any], modes: list[RetrievalMode]) -> dict[str, Any]:
    questions = dataset["questions"]
    expected = resolve_expected(repo_id, questions)
    return {
        "dataset": dataset["name"],
        "repo_id": repo_id,
        "questions": len(questions),
        "ks": list(KS),
        "modes": [evaluate_mode(repo_id, questions, expected, mode) for mode in modes],
    }
