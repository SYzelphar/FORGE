"""Answer-quality evaluation: direct RAG baseline vs the LangGraph workflow (needs GEMINI_API_KEY).

Usage (PowerShell, from the project root, after evaluate_retrieval.py has indexed the sample repo):
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_answers.py --limit 10
Writes docs/eval/answer_results.json and .md. Without an API key it exits with an explanation and
writes nothing — results are never estimated.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import _bootstrap
from _bootstrap import PROJECT_ROOT

from app.agents.tasks.base import RepoFacts
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.utils import utc_now
from app.evaluation.answer_eval import evaluate_question, summarise
from app.evaluation.retrieval_eval import load_dataset, resolve_expected
from app.llm.client import get_llm_client
from app.models import repository_store as store
from app.models.database import init_db, transaction

DATASET = _bootstrap.BACKEND_DIR / "app" / "evaluation" / "datasets" / "requests_v2_32_3.json"
OUT = PROJECT_ROOT / "docs" / "eval"


def pick_questions(dataset: dict, limit: int) -> list[dict]:
    """A spread across categories, then the unanswerable questions."""
    by_category: dict[str, list[dict]] = {}
    for q in dataset["questions"]:
        by_category.setdefault(q["category"], []).append(q)
    chosen: list[dict] = []
    while len(chosen) < limit and any(by_category.values()):
        for items in by_category.values():
            if items and len(chosen) < limit:
                chosen.append(items.pop(0))
    return chosen + [{**u, "expected": []} for u in dataset["unanswerable"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=10, help="answerable questions to run (plus all unanswerable ones)")
    parser.add_argument("--workers", type=int, default=1, help="questions evaluated in parallel")
    args = parser.parse_args()
    configure_logging()
    settings = get_settings()
    if not settings.llm_configured:
        print("GEMINI_API_KEY is not set (see .env.example). Answer evaluation needs a real model; nothing was run.")
        return 2
    init_db()
    dataset = load_dataset(DATASET)
    with transaction() as conn:
        repo = next((r for r in store.list_repositories(conn) if r["name"] == dataset["name"] and r["status"] == "ready"), None)
    if repo is None:
        print("Index the evaluation repository first: scripts/evaluate_retrieval.py")
        return 2
    llm = get_llm_client()
    questions = pick_questions(dataset, args.limit)
    gold = resolve_expected(repo["id"], [q for q in questions if q["expected"]])
    facts = RepoFacts.load(repo["id"])
    started = time.perf_counter()

    def run_one(q: dict) -> dict:
        try:
            row = evaluate_question(llm, repo["id"], repo["name"], q, gold.get(q["id"], []), facts)
        except Exception as exc:  # record failures rather than dropping questions silently
            row = {"id": q["id"], "query": q["query"], "error": f"{type(exc).__name__}: {exc}"}
        print(f"done {q['id']}: {'ERROR ' + row['error'][:80] if 'error' in row else 'ok'}", flush=True)
        return row

    # Questions are independent; a few in parallel hides API latency (results keep question order).
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        rows = list(pool.map(run_one, questions))
    scored = [r for r in rows if "error" not in r]
    results = {
        "generated_at": utc_now(), "model": settings.gemini_model, "repo_id": repo["id"],
        "evaluation_seconds": round(time.perf_counter() - started, 1),
        "summary": summarise(scored), "failed_questions": [r for r in rows if "error" in r], "rows": scored,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "answer_results.json").write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    s = results["summary"]
    lines = [f"# Answer evaluation — {dataset['name']}", "", f"Generated {results['generated_at']} with `{settings.gemini_model}`; "
             f"{s['questions']['answerable']} answerable + {s['questions']['unanswerable']} unanswerable questions.", "",
             "| Metric | Direct RAG baseline | LangGraph workflow |", "|---|---|---|"]
    for key in ("grounded_rate", "citation_precision", "supported_rate", "check_errors_per_answer", "unanswerable_acknowledged",
                "llm_calls_mean", "tokens_mean", "latency_ms_mean"):
        lines.append(f"| {key} | {s['baseline'].get(key)} | {s['workflow'].get(key)} |")
    for key in ("rounds_mean", "tool_call_validity", "completed_rate"):
        lines.append(f"| {key} | — | {s['workflow'].get(key)} |")
    (OUT / "answer_results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(s, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
