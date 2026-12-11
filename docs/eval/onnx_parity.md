# ONNX Runtime vs PyTorch: same models, same results? (ADR-028)

Generated 2026-12-11T20:14:33.819+00:00 by `scripts/check_onnx_parity.py` on the indexed `psf/requests` v2.32.3.
Embedding `BAAI/bge-small-en-v1.5` @ `5c38ec7`, reranker `BAAI/bge-reranker-base` @ `2cfc18c`.

| Check | Result |
|---|---|
| Chunk embeddings: cosine(torch, onnx), min / mean over 694 | 1.0 / 1.0 |
| Query embeddings: cosine, min over 40 | 1.0 |
| Largest difference in any embedding component | 2.98e-07 |
| Same top-1 / same top-10 set / same top-10 order (dense search) | 40/40 / 40/40 / 40/40 |
| Reranker scores: largest / mean absolute difference (40 x 20 pairs) | 3.40e-06 / 2.50e-07 |
| Same reranked order of all 20 candidates / same top-1 | 39/40 / 40/40 |

Timings (s, CPU): embed_chunks_torch 22.88, embed_chunks_onnx 21.74, rerank_torch 148.19, rerank_onnx 131.88.
