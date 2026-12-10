# Debugging evaluation — debug-requests-v2.32.3 — `gemini-3.7-flash`

Generated 2026-12-10T19:45:04.732+00:00; complete. Only cases finished by both systems are scored; API
failures are re-run, never scored. "fix works" = the proposed edits, applied to a copy of the buggy
code, make the trigger test pass in the Docker sandbox.

Settings the units ran with: commit=23bdecf, gemini_model=gemini-3.7-flash, agent_search_mode=auto, retrieval_code_first=True, max_research_rounds=3, max_tool_calls_per_round=8, max_evidence_items=16, context_char_budget=28000, runner_image=forge-runner:py312.

| Metric | Direct RAG baseline | LangGraph workflow |
|---|---|---|
| evidence_at_bug | 0.4 | 0.9 |
| root_cause_at_bug | 0.4 | 0.9 |
| any_root_cause_at_bug | 0.4 | 0.9 |
| edit_at_bug | 0.4 | 0.9 |
| fix_applies | 0.4 | 0.9 |
| fix_works | 0.4 | 0.9 |
| completed_rate | 1.0 | 1.0 |
| llm_calls_mean | 1.0 | 3.4 |
| tokens_mean | 9764.0 | 27009.4 |
| latency_ms_mean | 56607.5 | 88613.9 |

| Category | cases | baseline root cause | workflow root cause | baseline fix works | workflow fix works |
|---|---|---|---|---|---|
| crash_at_bug | 1 | 0.0 | 1.0 | 0.0 | 1.0 |
| crash_elsewhere | 4 | 0.5 | 1.0 | 0.5 | 1.0 |
| wrong_result | 5 | 0.4 | 0.8 | 0.4 | 0.8 |

## Per case

| id | category | baseline: evidence / root cause / fix works | workflow: evidence / root cause / fix works | workflow rounds |
|---|---|---|---|---|
| b01 | crash_at_bug | False / False / False | True / True / True | 1 |
| b02 | crash_elsewhere | True / True / True | True / True / True | 1 |
| b03 | crash_elsewhere | False / False / False | True / True / True | 1 |
| b04 | wrong_result | False / False / False | True / True / True | 1 |
| b05 | wrong_result | True / True / True | True / True / True | 1 |
| b06 | wrong_result | False / False / False | False / False / False | 3 |
| b07 | wrong_result | True / True / True | True / True / True | 1 |
| b08 | crash_elsewhere | True / True / True | True / True / True | 1 |
| b09 | wrong_result | False / False / False | True / True / True | 1 |
| b10 | crash_elsewhere | False / False / False | True / True / True | 1 |
