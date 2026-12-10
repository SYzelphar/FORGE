# Answer evaluation — requests-v2.32.3 — `gemini-3.7-flash`

Generated 2026-12-10T15:55:43.798+00:00; complete.
Only questions answered by both systems are scored. Units interrupted by API failures (quota, outages) are
re-run, never scored. The claim judge is the same model as the writer (a known bias).

10 answerable + 3 unanswerable questions.

| Metric | Direct RAG baseline | LangGraph workflow |
|---|---|---|
| grounded_rate | 1.0 | 1.0 |
| citation_precision | 0.722 | 0.636 |
| supported_rate | 0.946 | 0.949 |
| check_errors_per_answer | 0.0 | 0.154 |
| unanswerable_acknowledged | 1.0 | 1.0 |
| completed_rate | 1.0 | 1.0 |
| llm_calls_mean | 2.0 | 3.154 |
| tokens_mean | 13378.231 | 18336.308 |
| latency_ms_mean | 21583.969 | 39909.331 |
| rounds_mean | — | 1.077 |
| tool_call_validity | — | 1.0 |

## Per question

| id | category | baseline grounded | baseline supported | workflow grounded | workflow supported | rounds | confidence |
|---|---|---|---|---|---|---|---|
| s01 | semantic | True | 0.9090909090909091 | True | 1.0 | 1 | high |
| k01 | keyword | True | 1.0 | True | 1.0 | 1 | high |
| e01 | error_message | True | 1.0 | True | 1.0 | 1 | high |
| s02 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| k02 | keyword | True | 1.0 | True | 1.0 | 1 | high |
| e02 | error_message | True | 0.75 | True | 1.0 | 1 | high |
| s03 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| k03 | keyword | True | 0.8888888888888888 | True | 1.0 | 1 | high |
| e03 | error_message | True | 0.75 | True | 0.8333333333333334 | 1 | medium |
| s04 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| u01 | unanswerable | — | 1.0 | — | 1.0 | 2 | low |
| u02 | unanswerable | — | 1.0 | — | 0.75 | 1 | low |
| u03 | unanswerable | — | 1.0 | — | 0.75 | 1 | low |
