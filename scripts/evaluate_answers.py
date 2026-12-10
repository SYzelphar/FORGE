"""Answer-quality evaluation: direct RAG baseline vs the LangGraph workflow (needs GEMINI_API_KEY).

Usage (PowerShell, from the project root, after evaluate_retrieval.py has indexed the sample repo):
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_answers.py --limit 10            # run / resume
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_answers.py --limit 10 --report   # tables only, no API calls

Resumable: every finished unit (one system answering one question) is appended to
docs/eval/answer_progress_<model>.jsonl at once. On a daily quota the run stops cleanly; run the same
command the next day and it continues where it stopped. API failures (quota, outages) are never scored:
the interrupted unit is simply run again later (see app/evaluation/answer_eval.py).

Writes docs/eval/answer_results_<model>.json and .md from the questions where BOTH systems finished.
Without an API key it exits with an explanation and runs nothing; results are never estimated.

--tag NAME keeps a run with a different configuration apart (its own progress and results files), e.g.
    scripts\\evaluate_answers.py --limit 10 --tag v2
The report records the settings that shape answers and the git commit, so a table can be traced to code.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import _bootstrap
from _bootstrap import PROJECT_ROOT

from app.agents.tasks.base import RepoFacts
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.utils import utc_now
from app.evaluation.answer_eval import SYSTEMS, EvalInterrupted, evaluate_system, summarise
from app.evaluation.answer_progress import ProgressStore, progress_path, run_slug
from app.evaluation.retrieval_eval import load_dataset, resolve_expected
from app.llm.client import FAILURE_API, FAILURE_QUOTA, get_llm_client
from app.models import repository_store as store
from app.models.database import init_db, transaction

DATASET = _bootstrap.BACKEND_DIR / "app" / "evaluation" / "datasets" / "requests_v2_32_3.json"
OUT = PROJECT_ROOT / "docs" / "eval"
MAX_UNAVAILABLE_IN_A_ROW = 3  # sustained outage: stop instead of burning quota on retries

SUMMARY_KEYS = ("grounded_rate", "citation_precision", "supported_rate", "check_errors_per_answer", "unanswerable_acknowledged",
                "completed_rate", "llm_calls_mean", "tokens_mean", "latency_ms_mean")
WORKFLOW_ONLY_KEYS = ("rounds_mean", "tool_call_validity")


def pick_questions(dataset: dict, limit: int) -> list[dict]:
    """A spread across categories, then the unanswerable questions. Deterministic, so resumes see the same set."""
    by_category: dict[str, list[dict]] = {}
    for q in dataset["questions"]:
        by_category.setdefault(q["category"], []).append(q)
    chosen: list[dict] = []
    while len(chosen) < limit and any(by_category.values()):
        for items in by_category.values():
            if items and len(chosen) < limit:
                chosen.append(items.pop(0))
    return chosen + [{**u, "expected": [], "category": "unanswerable"} for u in dataset["unanswerable"]]


def _fmt(value: object) -> str:
    return "—" if value is None else str(value)


def run_environment() -> dict:
    """Settings that change answers, plus the commit, so every table can be traced to the code that made it."""
    settings = get_settings()
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=PROJECT_ROOT, capture_output=True,
                                text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        commit = None
    keys = ("gemini_model", "agent_search_mode", "retrieval_code_first", "ask_fast_path", "fast_path_top_k",
            "max_research_rounds", "max_tool_calls_per_round", "max_evidence_items", "context_char_budget")
    return {"commit": commit, **{key: getattr(settings, key) for key in keys}}


def _describe(environments: list[dict | None]) -> str:
    if not environments:
        return "Settings: no units run yet."
    if environments == [None]:
        return "Settings: not recorded (this run predates per-unit settings; see EVALUATION.md §7)."
    if len(environments) > 1:
        return "**Warning: units in this table ran under different settings**: " + " | ".join(
            ", ".join(f"{k}={v}" for k, v in (env or {"recorded": False}).items()) for env in environments) + "."
    return "Settings the units ran with: " + ", ".join(f"{k}={v}" for k, v in environments[0].items()) + "."


def write_report(model: str, tag: str | None, dataset_name: str, rows: list[dict], pending: list[str], total: int,
                 environments: list[dict | None]) -> dict:
    slug = run_slug(model, tag)
    summary = summarise(rows) if rows else None
    results = {"generated_at": utc_now(), "model": model, "tag": tag, "environments": environments, "dataset": dataset_name,
               "questions_total": total, "questions_complete": len(rows), "pending_questions": pending, "summary": summary,
               "rows": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"answer_results_{slug}.json").write_text(json.dumps(results, indent=2, default=str, ensure_ascii=False), encoding="utf-8")

    status = "complete" if not pending else f"**partial: {len(rows)} of {total} questions complete** (pending: {', '.join(pending)})"
    title = f"`{model}`" + (f" — run `{tag}`" if tag else "")
    lines = [f"# Answer evaluation — {dataset_name} — {title}", "", f"Generated {results['generated_at']}; {status}.",
             "Only questions answered by both systems are scored. Units interrupted by API failures (quota, outages) are",
             "re-run, never scored. The claim judge is the same model as the writer (a known bias).", "",
             _describe(environments), ""]
    if summary:
        q = summary["questions"]
        lines += [f"{q['answerable']} answerable + {q['unanswerable']} unanswerable questions.", "",
                  "| Metric | Direct RAG baseline | LangGraph workflow |", "|---|---|---|"]
        lines += [f"| {key} | {_fmt(summary['baseline'].get(key))} | {_fmt(summary['workflow'].get(key))} |" for key in SUMMARY_KEYS]
        lines += [f"| {key} | — | {_fmt(summary['workflow'].get(key))} |" for key in WORKFLOW_ONLY_KEYS]
        lines += ["", "## Per question", "",
                  "| id | category | baseline grounded | baseline supported | workflow grounded | workflow supported | rounds | confidence |",
                  "|---|---|---|---|---|---|---|---|"]
        for r in rows:
            b, w = r["baseline"], r["workflow"]
            lines.append(f"| {r['id']} | {r['category']} | {_fmt(b['grounded'])} | {_fmt(b['supported_rate'])} | "
                         f"{_fmt(w['grounded'])} | {_fmt(w['supported_rate'])} | {_fmt(w['rounds'])} | {_fmt(w['confidence'])} |")
    (OUT / f"answer_results_{slug}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, default=10, help="answerable questions to include (plus all unanswerable ones)")
    parser.add_argument("--workers", type=int, default=1, help="units in parallel (1 wastes the least quota when it runs out)")
    parser.add_argument("--max-units", type=int, default=None, help="stop after this many finished units (to keep some quota)")
    parser.add_argument("--report", action="store_true", help="only rebuild the tables from saved progress; no API calls")
    parser.add_argument("--tag", default=None, help="name for a run with a different configuration (separate files)")
    args = parser.parse_args()
    configure_logging()
    settings = get_settings()
    model = settings.gemini_model
    if not args.report and not settings.llm_configured:
        print("GEMINI_API_KEY is not set (see .env.example). Answer evaluation needs a real model; nothing was run.")
        return 2
    init_db()
    dataset = load_dataset(DATASET)
    with transaction() as conn:
        repo = next((r for r in store.list_repositories(conn) if r["name"] == dataset["name"] and r["status"] == "ready"), None)
    if repo is None:
        print("Index the evaluation repository first: scripts/evaluate_retrieval.py")
        return 2

    questions = pick_questions(dataset, args.limit)
    gold = resolve_expected(repo["id"], [q for q in questions if q["expected"]])
    answerable = {q["id"]: bool(gold.get(q["id"])) for q in questions}
    progress = ProgressStore(progress_path(OUT, model, args.tag), model=model, dataset=dataset["name"], tag=args.tag,
                             environment=run_environment())
    done = progress.load()
    todo = [(q, system) for q in questions for system in SYSTEMS if (q["id"], system) not in done]
    print(f"Model {model}: {len(questions)} questions, {len(questions) * len(SYSTEMS) - len(todo)} of "
          f"{len(questions) * len(SYSTEMS)} units already done, {len(todo)} to run.", flush=True)

    stop_reason: str | None = None
    finished = 0
    calls_used = 0
    if not args.report and todo:
        llm = get_llm_client()
        facts = RepoFacts.load(repo["id"])
        stop = threading.Event()
        lock = threading.Lock()
        unavailable_in_a_row = 0
        started = time.perf_counter()

        def run_unit(item: tuple[dict, str]) -> None:
            nonlocal stop_reason, finished, calls_used, unavailable_in_a_row
            q, system = item
            if stop.is_set():
                return
            try:
                result = evaluate_system(system, llm, repo["id"], repo["name"], q, gold.get(q["id"], []), facts)
            except EvalInterrupted as exc:
                with lock:
                    print(f"interrupted {q['id']}/{system}: {exc.kind}: {exc.message[:160]}", flush=True)
                    if exc.kind in (FAILURE_QUOTA, FAILURE_API):
                        limit = exc.details.get("quota_limit")
                        stop_reason = exc.message + (f" Reported quota: {limit} requests." if limit else "")
                        stop.set()
                    else:
                        unavailable_in_a_row += 1
                        if unavailable_in_a_row >= MAX_UNAVAILABLE_IN_A_ROW:
                            stop_reason = f"{MAX_UNAVAILABLE_IN_A_ROW} units in a row failed with the API unavailable; try later."
                            stop.set()
                return
            progress.append(q["id"], system, result)
            with lock:
                unavailable_in_a_row = 0
                finished += 1
                calls_used += result["llm_calls"]
                print(f"done {q['id']}/{system}: status={result['status']} grounded={result['grounded']} "
                      f"supported={_fmt(result['supported_rate'])} calls={result['llm_calls']}", flush=True)
                if args.max_units and finished >= args.max_units:
                    stop_reason = f"--max-units {args.max_units} reached."
                    stop.set()

        try:
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                list(pool.map(run_unit, todo))
        except KeyboardInterrupt:
            stop_reason = "interrupted by the user (finished units are saved)."
        print(f"\nThis run: {finished} units finished, {calls_used} successful LLM calls, "
              f"{round(time.perf_counter() - started)} s.", flush=True)

    rows, pending = progress.rows(questions, answerable)
    results = write_report(model, args.tag, dataset["name"], rows, pending, len(questions), progress.environments())
    print(f"Report: {results['questions_complete']} of {len(questions)} questions complete -> docs/eval/answer_results_*.md")
    if stop_reason:
        print(f"Stopped: {stop_reason}")
    if pending:
        print("Run the same command again (e.g. tomorrow, after the quota resets) to continue.")
    elif results["summary"]:
        print(json.dumps(results["summary"], indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
