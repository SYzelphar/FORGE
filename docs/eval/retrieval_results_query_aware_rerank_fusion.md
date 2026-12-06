# Retrieval evaluation — requests-v2.32.3

Generated 2026-12-06T09:41:08.224+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 40 labelled questions. Configuration tag: `query_aware_rerank_fusion` (fusion_query_aware=True, rerank_fusion=True).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| hybrid_rerank | 0.450 | 0.800 | 0.742 | 0.892 | 0.190 | 0.615 | 4744.3 | 5609.8 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid_rerank | 0.875 | 0.875 | 0.591 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid_rerank | 1.000 | 1.000 | 0.881 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| hybrid_rerank | 0.611 | 0.481 | 0.419 |
