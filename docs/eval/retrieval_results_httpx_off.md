# Retrieval evaluation — httpx-0.29.0

Generated 2026-12-08T14:32:06.839+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 34 labelled questions. Configuration tag: `httpx_off` (fusion_query_aware=False, rerank_fusion=False).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| semantic | 0.559 | 0.912 | 0.848 | 0.892 | 0.229 | 0.730 | 13.1 | 15.0 |
| keyword | 0.441 | 0.765 | 0.711 | 0.794 | 0.176 | 0.574 | 3.0 | 3.8 |
| hybrid | 0.588 | 0.912 | 0.853 | 0.868 | 0.224 | 0.713 | 14.7 | 16.5 |
| hybrid_rerank | 0.588 | 0.824 | 0.745 | 0.848 | 0.194 | 0.695 | 4964.9 | 6222.8 |
| auto | 0.529 | 0.912 | 0.848 | 0.907 | 0.224 | 0.721 | 2323.5 | 5021.5 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.750 | 0.688 | 0.625 |
| keyword | 0.875 | 0.812 | 0.506 |
| hybrid | 1.000 | 0.938 | 0.650 |
| hybrid_rerank | 0.750 | 0.688 | 0.646 |
| auto | 0.750 | 0.688 | 0.646 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 1.000 | 1.000 | 0.950 |
| keyword | 1.000 | 0.967 | 0.883 |
| hybrid | 1.000 | 1.000 | 1.000 |
| hybrid_rerank | 1.000 | 1.000 | 0.950 |
| auto | 1.000 | 1.000 | 0.900 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.938 | 0.833 | 0.646 |
| keyword | 0.562 | 0.500 | 0.415 |
| hybrid | 0.812 | 0.719 | 0.565 |
| hybrid_rerank | 0.750 | 0.615 | 0.560 |
| auto | 0.938 | 0.833 | 0.646 |
