"""Do the ONNX Runtime models compute what the PyTorch ones do? (ADR-028)

Runs both runtimes, from the same pinned weights, on real inputs from the indexed psf/requests repository:
* embeddings for every chunk (path + symbol + code) and for the 40 evaluation queries;
* reranker scores for each query against its 20 nearest chunks (the reranker's real job);
* the resulting rankings: top-10 by embedding similarity, and the reranked order.

Writes docs/eval/onnx_parity.{json,md}. Needs both runtimes installed (PyTorch + onnxruntime).

    backend\\.venv\\Scripts\\python.exe scripts\\check_onnx_parity.py
"""

from __future__ import annotations

import json
import sys
import time

import numpy as np

import _bootstrap
from _bootstrap import PROJECT_ROOT

from app.core.config import get_settings
from app.core.utils import utc_now
from app.evaluation.retrieval_eval import load_dataset
from app.models import repository_store as store
from app.models.database import init_db, transaction
from app.retrieval.models_runtime import BGEEmbedder, BGEReranker, OnnxBGEEmbedder, OnnxBGEReranker

DATASET = _bootstrap.BACKEND_DIR / "app" / "evaluation" / "datasets" / "requests_v2_32_3.json"
OUT = PROJECT_ROOT / "docs" / "eval"
CANDIDATES = 20


def main() -> int:
    settings = get_settings()
    init_db()
    dataset = load_dataset(DATASET)
    with transaction() as conn:
        repo = next(r for r in store.list_repositories(conn) if r["name"] == dataset["name"] and r["status"] == "ready")
        rows = conn.execute(
            """SELECT f.path, s.qualified_name, c.content FROM chunks c JOIN files f ON f.id = c.file_id
               LEFT JOIN symbols s ON s.id = c.symbol_id WHERE c.repo_id = ? ORDER BY c.id""", (repo["id"],)).fetchall()
    texts = ["\n".join(part for part in (r[0], r[1]) if part) + "\n" + r[2] for r in rows]
    queries = [q["query"] for q in dataset["questions"]]
    print(f"{len(texts)} chunks, {len(queries)} queries", flush=True)

    timings: dict[str, float] = {}

    def timed(name, fn):
        started = time.perf_counter()
        value = fn()
        timings[name] = round(time.perf_counter() - started, 2)
        print(f"{name}: {timings[name]} s", flush=True)
        return value

    torch_e = BGEEmbedder(settings.embedding_model, "cpu")
    onnx_e = OnnxBGEEmbedder(settings.embedding_model, settings.embedding_model_revision)
    docs_t = timed("embed_chunks_torch", lambda: torch_e.embed_documents(texts, settings.embedding_batch_size))
    docs_o = timed("embed_chunks_onnx", lambda: onnx_e.embed_documents(texts, settings.embedding_batch_size))
    q_t = np.vstack([torch_e.embed_query(q) for q in queries])
    q_o = np.vstack([onnx_e.embed_query(q) for q in queries])

    doc_cos = np.sum(docs_t * docs_o, axis=1)
    q_cos = np.sum(q_t * q_o, axis=1)
    top_t = np.argsort(-(q_t @ docs_t.T), axis=1)[:, :10]
    top_o = np.argsort(-(q_o @ docs_o.T), axis=1)[:, :10]
    same_top10_order = int(sum(np.array_equal(a, b) for a, b in zip(top_t, top_o)))
    same_top10_set = int(sum(set(a) == set(b) for a, b in zip(top_t, top_o)))
    same_top1 = int(sum(a[0] == b[0] for a, b in zip(top_t, top_o)))

    torch_r = BGEReranker(settings.reranker_model, "cpu")
    onnx_r = OnnxBGEReranker(settings.reranker_model, settings.reranker_model_revision)
    candidates = np.argsort(-(q_t @ docs_t.T), axis=1)[:, :CANDIDATES]
    pairs = [(q, [texts[i] for i in idx]) for q, idx in zip(queries, candidates)]
    s_t = timed("rerank_torch", lambda: [torch_r.score(q, docs) for q, docs in pairs])
    s_o = timed("rerank_onnx", lambda: [onnx_r.score(q, docs) for q, docs in pairs])
    diffs = np.abs(np.array(s_t) - np.array(s_o))
    same_rerank_order = int(sum(np.array_equal(np.argsort(-np.array(a)), np.argsort(-np.array(b))) for a, b in zip(s_t, s_o)))
    same_rerank_top1 = int(sum(int(np.argmax(a)) == int(np.argmax(b)) for a, b in zip(s_t, s_o)))

    results = {
        "generated_at": utc_now(),
        "models": {"embedding": [settings.embedding_model, settings.embedding_model_revision],
                   "reranker": [settings.reranker_model, settings.reranker_model_revision]},
        "inputs": {"chunks": len(texts), "queries": len(queries), "rerank_candidates_per_query": CANDIDATES},
        "embeddings": {
            "chunk_cosine_min": round(float(doc_cos.min()), 6), "chunk_cosine_mean": round(float(doc_cos.mean()), 6),
            "query_cosine_min": round(float(q_cos.min()), 6),
            "max_abs_component_diff": float(np.max(np.abs(docs_t - docs_o))),
            "queries_same_top1": same_top1, "queries_same_top10_set": same_top10_set,
            "queries_same_top10_order": same_top10_order,
        },
        "reranker": {
            "max_abs_score_diff": float(diffs.max()), "mean_abs_score_diff": float(diffs.mean()),
            "queries_same_order_of_all_candidates": same_rerank_order, "queries_same_top1": same_rerank_top1,
        },
        "timings_s": timings,
    }
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "onnx_parity.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    e, r, n = results["embeddings"], results["reranker"], len(queries)
    md = [
        "# ONNX Runtime vs PyTorch: same models, same results? (ADR-028)", "",
        f"Generated {results['generated_at']} by `scripts/check_onnx_parity.py` on the indexed `psf/requests` v2.32.3.",
        f"Embedding `{settings.embedding_model}` @ `{settings.embedding_model_revision[:7]}`, reranker "
        f"`{settings.reranker_model}` @ `{settings.reranker_model_revision[:7]}`.", "",
        "| Check | Result |", "|---|---|",
        f"| Chunk embeddings: cosine(torch, onnx), min / mean over {len(texts)} | {e['chunk_cosine_min']} / {e['chunk_cosine_mean']} |",
        f"| Query embeddings: cosine, min over {n} | {e['query_cosine_min']} |",
        f"| Largest difference in any embedding component | {e['max_abs_component_diff']:.2e} |",
        f"| Same top-1 / same top-10 set / same top-10 order (dense search) | {e['queries_same_top1']}/{n} / {e['queries_same_top10_set']}/{n} / {e['queries_same_top10_order']}/{n} |",
        f"| Reranker scores: largest / mean absolute difference ({n} x {CANDIDATES} pairs) | {r['max_abs_score_diff']:.2e} / {r['mean_abs_score_diff']:.2e} |",
        f"| Same reranked order of all {CANDIDATES} candidates / same top-1 | {r['queries_same_order_of_all_candidates']}/{n} / {r['queries_same_top1']}/{n} |",
        "", "Timings (s, CPU): " + ", ".join(f"{k} {v}" for k, v in timings.items()) + ".",
    ]
    (OUT / "onnx_parity.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({k: results[k] for k in ("embeddings", "reranker")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
