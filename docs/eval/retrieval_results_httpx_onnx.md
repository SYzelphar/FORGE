# Retrieval evaluation — httpx-0.29.0

Generated 2026-12-11T20:26:58.749+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 34 labelled questions. Configuration tag: `httpx_onnx` (fusion_query_aware=False, rerank_fusion=False, code_first=True, model_runtime=onnx).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| semantic | 0.765 | 0.971 | 0.917 | 0.961 | 0.247 | 0.852 | 8.4 | 10.4 |
| keyword | 0.588 | 0.912 | 0.838 | 0.877 | 0.218 | 0.722 | 3.1 | 3.7 |
| hybrid | 0.794 | 0.912 | 0.853 | 0.926 | 0.224 | 0.853 | 9.3 | 11.8 |
| hybrid_rerank | 0.676 | 0.912 | 0.858 | 0.858 | 0.229 | 0.779 | 5256.3 | 5667.4 |
| auto | 0.765 | 0.971 | 0.917 | 0.946 | 0.247 | 0.865 | 2568.0 | 5542.5 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 1.000 | 0.938 | 0.667 |
| keyword | 1.000 | 0.875 | 0.681 |
| hybrid | 1.000 | 0.938 | 0.875 |
| hybrid_rerank | 1.000 | 0.938 | 0.781 |
| auto | 1.000 | 0.938 | 0.781 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 1.000 | 1.000 | 1.000 |
| keyword | 1.000 | 1.000 | 0.900 |
| hybrid | 1.000 | 1.000 | 1.000 |
| hybrid_rerank | 1.000 | 1.000 | 0.950 |
| auto | 1.000 | 1.000 | 0.950 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.938 | 0.854 | 0.853 |
| keyword | 0.812 | 0.719 | 0.630 |
| hybrid | 0.812 | 0.719 | 0.749 |
| hybrid_rerank | 0.812 | 0.729 | 0.672 |
| auto | 0.938 | 0.854 | 0.853 |
