# Retrieval evaluation — requests-v2.32.3

Generated 2026-12-08T14:21:20.514+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 40 labelled questions. Configuration tag: `requests_off` (fusion_query_aware=False, rerank_fusion=False).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| semantic | 0.550 | 0.875 | 0.829 | 0.892 | 0.215 | 0.679 | 12.7 | 15.3 |
| keyword | 0.425 | 0.650 | 0.592 | 0.767 | 0.150 | 0.534 | 2.7 | 3.2 |
| hybrid | 0.400 | 0.800 | 0.742 | 0.929 | 0.195 | 0.593 | 13.5 | 16.7 |
| hybrid_rerank | 0.500 | 0.800 | 0.733 | 0.842 | 0.185 | 0.630 | 4804.2 | 5785.3 |
| auto | 0.625 | 0.900 | 0.867 | 0.942 | 0.225 | 0.755 | 2638.3 | 5298.8 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.750 | 0.750 | 0.237 |
| keyword | 0.750 | 0.750 | 0.554 |
| hybrid | 0.750 | 0.750 | 0.365 |
| hybrid_rerank | 0.875 | 0.875 | 0.768 |
| auto | 0.875 | 0.875 | 0.768 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 1.000 | 0.964 | 0.952 |
| keyword | 0.857 | 0.821 | 0.783 |
| hybrid | 0.929 | 0.929 | 0.865 |
| hybrid_rerank | 1.000 | 1.000 | 0.869 |
| auto | 1.000 | 1.000 | 0.869 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.833 | 0.759 | 0.662 |
| keyword | 0.444 | 0.343 | 0.332 |
| hybrid | 0.722 | 0.593 | 0.483 |
| hybrid_rerank | 0.611 | 0.463 | 0.384 |
| auto | 0.833 | 0.759 | 0.662 |
