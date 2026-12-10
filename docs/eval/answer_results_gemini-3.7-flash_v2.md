# Answer evaluation — requests-v2.32.3 — `gemini-3.7-flash` — run `v2`

Generated 2026-12-10T19:04:51.339+00:00; complete.
Only questions answered by both systems are scored. Units interrupted by API failures (quota, outages) are
re-run, never scored. The claim judge is the same model as the writer (a known bias).

Settings the units ran with: commit=b3cf772, gemini_model=gemini-3.7-flash, agent_search_mode=auto, retrieval_code_first=True, ask_fast_path=True, fast_path_top_k=8, max_research_rounds=3, max_tool_calls_per_round=8, max_evidence_items=16, context_char_budget=28000.

10 answerable + 3 unanswerable questions.

| Metric | Direct RAG baseline | LangGraph workflow |
|---|---|---|
| grounded_rate | 1.0 | 1.0 |
| citation_precision | 0.689 | 0.661 |
| supported_rate | 0.981 | 1.0 |
| check_errors_per_answer | 0.0 | 0.077 |
| unanswerable_acknowledged | 1.0 | 1.0 |
| completed_rate | 1.0 | 1.0 |
| llm_calls_mean | 2.0 | 2.0 |
| tokens_mean | 12780.154 | 13306.154 |
| latency_ms_mean | 18147.915 | 32614.469 |
| rounds_mean | — | 1.0 |
| tool_call_validity | — | 1.0 |

## Per question

| id | category | baseline grounded | baseline supported | workflow grounded | workflow supported | rounds | confidence |
|---|---|---|---|---|---|---|---|
| s01 | semantic | True | 1.0 | True | 1.0 | 1 | medium |
| k01 | keyword | True | 1.0 | True | 1.0 | 1 | high |
| e01 | error_message | True | 1.0 | True | 1.0 | 1 | high |
| s02 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| k02 | keyword | True | 1.0 | True | 1.0 | 1 | high |
| e02 | error_message | True | 1.0 | True | 1.0 | 1 | high |
| s03 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| k03 | keyword | True | 1.0 | True | 1.0 | 1 | high |
| e03 | error_message | True | 0.75 | True | 1.0 | 1 | high |
| s04 | semantic | True | 1.0 | True | 1.0 | 1 | high |
| u01 | unanswerable | — | 1.0 | — | 1.0 | 1 | low |
| u02 | unanswerable | — | 1.0 | — | 1.0 | 1 | low |
| u03 | unanswerable | — | 1.0 | — | 1.0 | 1 | low |
