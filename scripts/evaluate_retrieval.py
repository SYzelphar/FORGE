"""Reproducible retrieval evaluation (semantic vs keyword vs hybrid vs hybrid+rerank).

Usage (PowerShell, from the project root):
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_retrieval.py            # index if needed, evaluate
    backend\\.venv\\Scripts\\python.exe scripts\\evaluate_retrieval.py --reindex  # force a fresh index

Steps:
1. Ensure the pinned sample repository archive exists (download from the dataset's source URL if not)
   and verify its SHA-256.
2. Reuse an indexed repository with the dataset's name, or index the archive through the normal pipeline
   (indexing time is recorded).
3. Run every labelled question in every mode; write docs/eval/retrieval_results.json and .md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import _bootstrap
from _bootstrap import PROJECT_ROOT

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.utils import new_id, utc_now
from app.evaluation.retrieval_eval import load_dataset, run_retrieval_evaluation
from app.ingestion.pipeline import AcquireSpec, run_indexing
from app.models import repository_store as store
from app.models.database import init_db, transaction
from app.retrieval.hybrid import RetrievalMode
from app.services.repository_service import delete_repository

DEFAULT_DATASET = _bootstrap.BACKEND_DIR / "app" / "evaluation" / "datasets" / "requests_v2_32_3.json"
OUTPUT_DIR = PROJECT_ROOT / "docs" / "eval"


def ensure_archive(dataset: dict) -> Path:
    info = dataset["repository"]
    archive = PROJECT_ROOT / info["local_zip"]
    if not archive.is_file():
        archive.parent.mkdir(parents=True, exist_ok=True)
        print(f"Downloading {info['source_url']} ...")
        with urllib.request.urlopen(info["source_url"], timeout=120) as response, open(archive, "wb") as sink:  # noqa: S310 - fixed https URL from the dataset
            shutil.copyfileobj(response, sink)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != info["sha256"]:
        raise SystemExit(f"SHA-256 mismatch for {archive}: expected {info['sha256']}, got {digest}")
    return archive


def ensure_indexed(dataset: dict, archive: Path, reindex: bool) -> tuple[str, dict]:
    name = dataset["name"]
    with transaction() as conn:
        existing = [r for r in store.list_repositories(conn) if r["name"] == name]
    if reindex:
        for repo in existing:
            if repo["status"] not in ("pending", "indexing"):
                delete_repository(repo["id"])
        existing = []
    ready = [r for r in existing if r["status"] == "ready"]
    if ready:
        return ready[0]["id"], ready[0]
    repo_id = new_id("repo")
    with transaction() as conn:
        store.create_repository(conn, repo_id, name, "zip", archive.name)
    copy = get_settings().uploads_dir / f"eval_{archive.name}"
    shutil.copyfile(archive, copy)
    print(f"Indexing {archive.name} as {repo_id} ...")
    run_indexing(repo_id, AcquireSpec(kind="zip", archive_path=copy))
    with transaction() as conn:
        repo = store.get_repository(conn, repo_id)
    if not repo or repo["status"] != "ready":
        raise SystemExit(f"Indexing failed: {repo and repo.get('error')}")
    return repo_id, repo


def write_markdown(results: dict, path: Path) -> None:
    lines = [
        f"# Retrieval evaluation — {results['dataset']}",
        "",
        f"Generated {results['generated_at']} by `scripts/evaluate_retrieval.py` on {results['environment']['platform']} "
        f"(device: {results['environment']['device']}). {results['questions']} labelled questions. "
        f"Configuration tag: `{results['tag']}` (fusion_query_aware={results['environment']['fusion_query_aware']}, "
        f"rerank_fusion={results['environment']['rerank_fusion']}, "
        f"code_first={results['environment'].get('retrieval_code_first', 'not recorded')}, "
        f"model_runtime={results['environment'].get('model_runtime', 'torch (not recorded)')}).",
        "",
        "| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for mode in results["modes"]:
        o = mode["overall"]
        lines.append(
            f"| {mode['mode']} | {o['hit@1']:.3f} | {o['hit@5']:.3f} | {o['recall@5']:.3f} | {o['recall@10']:.3f} | "
            f"{o['precision@5']:.3f} | {o['mrr@10']:.3f} | {o['latency_ms_mean']:.1f} | {o['latency_ms_p95']:.1f} |"
        )
    for category in sorted(results["modes"][0]["by_category"]):
        lines += ["", f"### Category: {category}", "", "| Mode | Hit@5 | Recall@5 | MRR@10 |", "|---|---|---|---|"]
        for mode in results["modes"]:
            c = mode["by_category"][category]
            lines.append(f"| {mode['mode']} | {c['hit@5']:.3f} | {c['recall@5']:.3f} | {c['mrr@10']:.3f} |")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--reindex", action="store_true")
    parser.add_argument("--modes", nargs="+", default=[m.value for m in RetrievalMode], choices=[m.value for m in RetrievalMode])
    parser.add_argument("--tag", default="", help="Suffix for the output files, e.g. 'baseline' -> retrieval_results_baseline.json")
    args = parser.parse_args()

    configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    init_db()

    dataset = load_dataset(args.dataset)
    archive = ensure_archive(dataset)
    repo_id, repo = ensure_indexed(dataset, archive, args.reindex)

    from app.retrieval.models_runtime import resolve_device

    started = time.perf_counter()
    results = run_retrieval_evaluation(repo_id, dataset, [RetrievalMode(m) for m in args.modes])
    results["evaluation_seconds"] = round(time.perf_counter() - started, 1)
    results["generated_at"] = utc_now()
    results["index_stats"] = {
        k: repo["stats"].get(k) for k in ("files_indexed", "chunks", "symbols", "total_lines", "timings", "embedding_model")
    }
    results["environment"] = {
        "platform": f"{platform.system()} {platform.release()} / Python {platform.python_version()}",
        "device": resolve_device(settings.device),
        "embedding_model": settings.embedding_model,
        "reranker_model": settings.reranker_model,
        "model_runtime": settings.model_runtime,
        "model_revisions": [settings.embedding_model_revision, settings.reranker_model_revision],
        "rerank_candidates": settings.rerank_candidates,
        "retrieval_candidates": settings.retrieval_candidates,
        "fusion_query_aware": settings.fusion_query_aware,
        "keyword_weight_prose": settings.keyword_weight_prose,
        "rerank_fusion": settings.rerank_fusion,
        "retrieval_code_first": settings.retrieval_code_first,
    }
    results["tag"] = args.tag or "default"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"retrieval_results_{args.tag}" if args.tag else "retrieval_results"
    (OUTPUT_DIR / f"{stem}.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    write_markdown(results, OUTPUT_DIR / f"{stem}.md")
    for mode in results["modes"]:
        o = mode["overall"]
        print(f"{mode['mode']:>14}: hit@1={o['hit@1']:.3f} hit@5={o['hit@5']:.3f} recall@5={o['recall@5']:.3f} "
              f"precision@5={o['precision@5']:.3f} mrr@10={o['mrr@10']:.3f} mean={o['latency_ms_mean']:.0f}ms")
    print(f"Wrote {OUTPUT_DIR / (stem + '.json')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
