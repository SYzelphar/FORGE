"""Debugging evaluation on injected bugs: direct-RAG baseline vs the LangGraph debug workflow.

Needs Docker (the sandbox) and, for the run step, an LLM API key. Usage (PowerShell, from the project root):
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_debugging.py --prepare      # once: build + validate cases
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_debugging.py --workers 3    # run / resume
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_debugging.py --report       # tables only, no API calls

--prepare (no model involved):
  1. checks the requests v2.32.3 archive's SHA-256 and extracts it under data/eval/debug_requests/;
  2. installs requests' four runtime dependencies (wheels only) into the sandbox, the one networked step;
  3. runs every trigger test on the ORIGINAL code: each must pass;
  4. injects each bug into its own copy, runs its trigger: it must fail, and its traceback becomes the case's
     error text; the bug's exact location is recorded;
  5. indexes each buggy copy with FORGE's normal pipeline.
  It writes backend/app/evaluation/datasets/debug_requests_v2_32_3/built.json (error texts + locations), which
  is committed before any model run.

The run step is resumable and never scores API failures (same protocol as evaluate_answers.py). Each unit also
applies the proposed fix to a throwaway copy and runs the trigger in the sandbox: "fix works" is measured,
not judged. Results: docs/eval/debug_results_<model>[_<tag>].{json,md}.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import _bootstrap
from _bootstrap import PROJECT_ROOT
from index_repository import index

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.utils import new_id, utc_now
from app.evaluation.answer_eval import EvalInterrupted
from app.evaluation.answer_progress import ProgressStore, run_slug
from app.evaluation.debug_eval import SYSTEMS, apply_mutation, evaluate_case, extract_traceback, load_cases, sandbox_runner, summarise
from app.evaluation.metrics import Location
from app.evaluation.run_environment import DEBUG_KEYS, run_environment
from app.execution.sandbox import install_dependencies, run_pytest
from app.ingestion.pipeline import AcquireSpec, repo_source_dir
from app.llm.client import FAILURE_API, FAILURE_QUOTA, get_llm_client
from app.models import repository_store as store
from app.models.database import init_db, transaction
from app.services.execution_service import sandbox_status

DATASET_DIR = _bootstrap.BACKEND_DIR / "app" / "evaluation" / "datasets" / "debug_requests_v2_32_3"
TRIGGERS = DATASET_DIR / "triggers"
BUILT = DATASET_DIR / "built.json"
WORK = PROJECT_ROOT / "data" / "eval" / "debug_requests"
OUT = PROJECT_ROOT / "docs" / "eval"
MAX_UNAVAILABLE_IN_A_ROW = 3


def _sandbox_dirs() -> tuple[Path, Path]:
    work_dir = get_settings().sandbox_dir / "debug_eval"
    return work_dir, work_dir / "deps"


def _require_docker() -> None:
    status = sandbox_status()
    if not status.get("available") or not status.get("runner_image_present"):
        raise SystemExit(f"The Docker sandbox is not ready ({status.get('error') or 'runner image missing'}). Start Docker Desktop; "
                         f"build the image if needed: {status.get('build_command')}")


def _extract_base(dataset: dict) -> Path:
    info = dataset["base"]
    archive = PROJECT_ROOT / info["local_zip"]
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != info["sha256"]:
        raise SystemExit(f"SHA-256 mismatch for {archive}: expected {info['sha256']}, got {digest}")
    base = WORK / "base"
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    with zipfile.ZipFile(archive) as zf:
        for member in zf.infolist():
            parts = Path(member.filename).parts[1:]  # drop the archive's top-level folder
            if not parts or member.is_dir():
                continue
            if any(p in ("..", "") for p in parts) or Path(member.filename).is_absolute():
                raise SystemExit(f"Unsafe path in archive: {member.filename}")
            target = base.joinpath(*parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(member))
    return base


def _run_trigger(settings, src: Path, trigger: str, work_dir: Path, deps_dir: Path, roots: list[str]):
    return run_pytest(settings=settings, run_id=new_id("prep"), repo_src=src, work_dir=work_dir,
                      target=f"/workspace/forge_tests/{trigger}", tests_dir=TRIGGERS, sys_path_roots=roots, deps_dir=deps_dir)


def prepare(dataset: dict, cases: list) -> int:
    settings = get_settings()
    _require_docker()
    work_dir, deps_dir = _sandbox_dirs()
    roots = dataset["base"]["sys_path_roots"]
    print("1/5 extracting the verified archive", flush=True)
    base = _extract_base(dataset)

    installed: list[str] = []
    if not (deps_dir.is_dir() and any(deps_dir.iterdir())):
        print(f"2/5 installing runtime dependencies (wheels only): {', '.join(dataset['base']['runtime_requirements'])}", flush=True)
        outcome = install_dependencies(settings=settings, run_id=new_id("deps"), work_dir=work_dir,
                                       requirements=dataset["base"]["runtime_requirements"])
        if outcome.status != "passed":
            print(outcome.stdout[-2000:], outcome.stderr[-2000:])
            raise SystemExit("Dependency installation failed; nothing else was done.")
        match = re.search(r"Successfully installed (.+)", outcome.stdout)
        installed = match.group(1).split() if match else []
    else:
        print("2/5 runtime dependencies already installed", flush=True)
    installed = installed or sorted(p.name for p in deps_dir.glob("*.dist-info"))

    print("3/5 every trigger must PASS on the original code", flush=True)
    for case in cases:
        outcome = _run_trigger(settings, base, case.trigger, work_dir, deps_dir, roots)
        print(f"   {case.id} original: {outcome.status}", flush=True)
        if outcome.status != "passed":
            print(outcome.stdout[-3000:])
            raise SystemExit(f"{case.id}: the trigger does not pass on the original code; fix the case, not the results.")

    print("4/5 every trigger must FAIL on its buggy copy; its traceback becomes the error text", flush=True)
    built: dict = {"generated_at": utc_now(), "base_sha256": dataset["base"]["sha256"], "runner_image": settings.runner_image,
                   "dependencies": installed, "cases": {}}
    for case in cases:
        src = WORK / case.id / "src"
        if src.exists():
            shutil.rmtree(src)
        shutil.copytree(base, src)
        gold = apply_mutation(src, case)
        outcome = _run_trigger(settings, src, case.trigger, work_dir, deps_dir, roots)
        error_text = extract_traceback(outcome.stdout)
        print(f"   {case.id} buggy: {outcome.status}; bug at {gold.path}:{gold.start_line}", flush=True)
        if outcome.status != "failed" or not error_text:
            print(outcome.stdout[-3000:])
            raise SystemExit(f"{case.id}: the trigger must fail with a traceback on the buggy copy.")
        built["cases"][case.id] = {"gold": [gold.path, gold.start_line, gold.end_line], "error_text": error_text,
                                   "buggy_file_sha256": hashlib.sha256((src / case.file).read_bytes()).hexdigest()}
    BUILT.write_text(json.dumps(built, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"   wrote {BUILT.relative_to(PROJECT_ROOT)}", flush=True)

    print("5/5 indexing each buggy copy with FORGE's pipeline", flush=True)
    for case in cases:
        name = f"debug-requests-{case.id}"
        existing = _repo(name)
        if existing and (repo_source_dir(existing["id"]) / case.file).read_bytes() == (WORK / case.id / "src" / case.file).read_bytes():
            print(f"   {name}: already indexed", flush=True)
            continue
        started = time.perf_counter()
        repo = index("local", str(WORK / case.id / "src"), name, AcquireSpec(kind="existing", archive_path=(WORK / case.id / "src").resolve()))
        print(f"   {name}: {repo.get('status')} in {time.perf_counter() - started:.0f} s", flush=True)
        if repo.get("status") != "ready":
            raise SystemExit(f"Indexing {name} failed: {repo.get('error')}")
    print("Prepared. Commit built.json before running any model.")
    return 0


def _repo(name: str) -> dict | None:
    with transaction() as conn:
        ready = [r for r in store.list_repositories(conn) if r["name"] == name and r["status"] == "ready"]
    return ready[-1] if ready else None


def _fmt(value: object) -> str:
    return "—" if value is None else str(value)


def write_report(model: str, tag: str | None, dataset_name: str, rows: list[dict], pending: list[str], total: int,
                 environments: list) -> dict:
    slug = run_slug(model, tag)
    summary = summarise(rows) if rows else None
    results = {"generated_at": utc_now(), "model": model, "tag": tag, "environments": environments, "dataset": dataset_name,
               "cases_total": total, "cases_complete": len(rows), "pending_cases": pending, "summary": summary, "rows": rows}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"debug_results_{slug}.json").write_text(json.dumps(results, indent=2, default=str, ensure_ascii=False), encoding="utf-8")
    status = "complete" if not pending else f"**partial: {len(rows)} of {total} cases complete** (pending: {', '.join(pending)})"
    lines = [f"# Debugging evaluation — {dataset_name} — `{model}`" + (f" — run `{tag}`" if tag else ""), "",
             f"Generated {results['generated_at']}; {status}. Only cases finished by both systems are scored; API",
             "failures are re-run, never scored. \"fix works\" = the proposed edits, applied to a copy of the buggy",
             "code, make the trigger test pass in the Docker sandbox.", ""]
    if len(environments) == 1 and environments[0]:
        lines += ["Settings the units ran with: " + ", ".join(f"{k}={v}" for k, v in environments[0].items()) + ".", ""]
    elif environments:
        lines += ["**Warning: units ran under different settings.**", ""]
    if summary:
        keys = ("evidence_at_bug", "root_cause_at_bug", "any_root_cause_at_bug", "edit_at_bug", "fix_applies", "fix_works",
                "completed_rate", "llm_calls_mean", "tokens_mean", "latency_ms_mean")
        lines += ["| Metric | Direct RAG baseline | LangGraph workflow |", "|---|---|---|"]
        lines += [f"| {k} | {_fmt(summary['baseline'][k])} | {_fmt(summary['workflow'][k])} |" for k in keys]
        lines += ["", "| Category | cases | baseline root cause | workflow root cause | baseline fix works | workflow fix works |",
                  "|---|---|---|---|---|---|"]
        for category, values in summary["by_category"].items():
            lines.append(f"| {category} | {values['cases']} | {_fmt(values['baseline']['root_cause_at_bug'])} | "
                         f"{_fmt(values['workflow']['root_cause_at_bug'])} | {_fmt(values['baseline']['fix_works'])} | "
                         f"{_fmt(values['workflow']['fix_works'])} |")
        lines += ["", "## Per case", "",
                  "| id | category | baseline: evidence / root cause / fix works | workflow: evidence / root cause / fix works | workflow rounds |",
                  "|---|---|---|---|---|"]
        for r in rows:
            b, w = r["baseline"], r["workflow"]
            lines.append(f"| {r['id']} | {r['category']} | {b['evidence_at_bug']} / {b['root_cause_at_bug']} / {b['fix_works']} | "
                         f"{w['evidence_at_bug']} / {w['root_cause_at_bug']} / {w['fix_works']} | {_fmt(w['rounds'])} |")
    (OUT / f"debug_results_{slug}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--prepare", action="store_true", help="build, validate and index the cases (no model calls)")
    parser.add_argument("--report", action="store_true", help="only rebuild the tables from saved progress")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--tag", default=None)
    args = parser.parse_args()
    configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    init_db()
    dataset, cases = load_cases(DATASET_DIR)
    if args.prepare:
        return prepare(dataset, cases)

    if not BUILT.exists():
        print("Run --prepare first (it builds the cases and their error texts).")
        return 2
    built = json.loads(BUILT.read_text(encoding="utf-8"))
    model = settings.llm_model
    progress = ProgressStore(OUT / f"debug_progress_{run_slug(model, args.tag)}.jsonl", model=model, dataset=dataset["name"],
                             tag=args.tag, environment=run_environment(DEBUG_KEYS))
    questions = [{"id": c.id, "query": c.description, "category": c.category} for c in cases]
    done = progress.load()
    todo = [(c, s) for c in cases for s in SYSTEMS if (c.id, s) not in done]
    print(f"Model {model}: {len(cases)} cases, {len(cases) * len(SYSTEMS) - len(todo)} units done, {len(todo)} to run.", flush=True)

    stop_reason = None
    if not args.report and todo:
        if not settings.llm_configured:
            print(f"No LLM is configured. {settings.llm_setup_hint} Nothing was run.")
            return 2
        _require_docker()
        work_dir, deps_dir = _sandbox_dirs()
        runner = sandbox_runner(settings, work_dir, TRIGGERS, deps_dir, dataset["base"]["sys_path_roots"])
        repos = {c.id: _repo(f"debug-requests-{c.id}") for c in cases}
        missing = [cid for cid, repo in repos.items() if repo is None]
        if missing:
            print(f"Not indexed: {', '.join(missing)}. Run --prepare first.")
            return 2
        llm = get_llm_client()
        stop = threading.Event()
        lock = threading.Lock()
        state = {"finished": 0, "calls": 0, "unavailable": 0}
        started = time.perf_counter()

        def run_unit(item) -> None:
            nonlocal stop_reason
            case, system = item
            if stop.is_set():
                return
            info = built["cases"][case.id]
            gold = Location(*info["gold"])
            repo = repos[case.id]
            scratch = WORK / "fixes" / f"{case.id}_{system}_{new_id('fx')}"
            try:
                result = evaluate_case(system, llm, repo["id"], repo["name"], case, info["error_text"], gold, scratch, runner)
            except EvalInterrupted as exc:
                with lock:
                    print(f"interrupted {case.id}/{system}: {exc.kind}: {exc.message[:160]}", flush=True)
                    if exc.kind in (FAILURE_QUOTA, FAILURE_API):
                        stop_reason = exc.message
                        stop.set()
                    else:
                        state["unavailable"] += 1
                        if state["unavailable"] >= MAX_UNAVAILABLE_IN_A_ROW:
                            stop_reason = f"{MAX_UNAVAILABLE_IN_A_ROW} units in a row failed with the API unavailable."
                            stop.set()
                return
            progress.append(case.id, system, result)
            with lock:
                state["unavailable"] = 0
                state["finished"] += 1
                state["calls"] += result["llm_calls"]
                print(f"done {case.id}/{system}: root_cause_at_bug={result['root_cause_at_bug']} fix_works={result['fix_works']} "
                      f"({result['fix_trigger_status']}) calls={result['llm_calls']}", flush=True)

        try:
            with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
                list(pool.map(run_unit, todo))
        except KeyboardInterrupt:
            stop_reason = "interrupted by the user (finished units are saved)."
        print(f"\nThis run: {state['finished']} units, {state['calls']} successful LLM calls, "
              f"{round(time.perf_counter() - started)} s.", flush=True)

    rows, pending = progress.rows(questions, {c.id: True for c in cases})
    results = write_report(model, args.tag, dataset["name"], rows, pending, len(cases), progress.environments())
    print(f"Report: {results['cases_complete']} of {len(cases)} cases complete -> docs/eval/debug_results_*.md")
    if stop_reason:
        print(f"Stopped: {stop_reason}")
    if results["summary"] and not pending:
        print(json.dumps({s: results["summary"][s] for s in SYSTEMS}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
