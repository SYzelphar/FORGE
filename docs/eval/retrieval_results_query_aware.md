# Retrieval evaluation — requests-v2.32.3

Generated 2026-12-06T09:37:43.572+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 40 labelled questions. Configuration tag: `query_aware` (fusion_query_aware=True, rerank_fusion=False).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| hybrid | 0.475 | 0.825 | 0.767 | 0.904 | 0.200 | 0.635 | 14.7 | 17.9 |
| hybrid_rerank | 0.500 | 0.800 | 0.733 | 0.842 | 0.185 | 0.630 | 4829.8 | 5883.1 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid | 0.750 | 0.750 | 0.365 |
| hybrid_rerank | 0.875 | 0.875 | 0.768 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid | 0.929 | 0.929 | 0.865 |
| hybrid_rerank | 1.000 | 1.000 | 0.869 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid | 0.778 | 0.648 | 0.577 |
| hybrid_rerank | 0.611 | 0.463 | 0.384 |
