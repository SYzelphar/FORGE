# Retrieval evaluation — requests-v2.32.3

Generated 2026-12-08T14:26:38.958+00:00 by `scripts/evaluate_retrieval.py` on Windows 11 / Python 3.14.6 (device: cpu). 40 labelled questions. Configuration tag: `requests_code_first` (fusion_query_aware=False, rerank_fusion=False).

| Mode | Hit@1 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency (ms) | p95 (ms) |
|---|---|---|---|---|---|---|---|---|
| semantic | 0.675 | 0.925 | 0.904 | 0.950 | 0.240 | 0.776 | 12.5 | 15.4 |
| keyword | 0.525 | 0.825 | 0.804 | 0.963 | 0.205 | 0.651 | 2.6 | 2.9 |
| hybrid | 0.625 | 0.900 | 0.879 | 0.975 | 0.230 | 0.752 | 13.3 | 15.5 |
| hybrid_rerank | 0.750 | 0.900 | 0.867 | 0.942 | 0.225 | 0.812 | 4918.3 | 6003.8 |
| auto | 0.800 | 0.975 | 0.954 | 1.000 | 0.250 | 0.883 | 2652.5 | 5357.1 |

### Category: error_message

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.750 | 0.750 | 0.344 |
| keyword | 1.000 | 1.000 | 0.577 |
| hybrid | 0.750 | 0.750 | 0.521 |
| hybrid_rerank | 1.000 | 1.000 | 0.938 |
| auto | 1.000 | 1.000 | 0.938 |

### Category: keyword

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 1.000 | 1.000 | 0.952 |
| keyword | 0.929 | 0.929 | 0.798 |
| hybrid | 0.929 | 0.929 | 0.866 |
| hybrid_rerank | 1.000 | 1.000 | 0.917 |
| auto | 1.000 | 1.000 | 0.917 |

### Category: semantic

| Mode | Hit@5 | Recall@5 | MRR@10 |
|---|---|---|---|
| semantic | 0.944 | 0.898 | 0.832 |
| keyword | 0.667 | 0.620 | 0.570 |
| hybrid | 0.944 | 0.898 | 0.767 |
| hybrid_rerank | 0.778 | 0.704 | 0.675 |
| auto | 0.944 | 0.898 | 0.832 |
