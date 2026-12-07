# FORGE — Evaluation

Every number in this document was produced by the scripts in `scripts/` on the machine described below.
Nothing is estimated or illustrative unless it says so. Raw outputs live in `docs/eval/` (JSON + Markdown).

| Item | Value |
|---|---|
| Machine | Windows 11, Python 3.14.6, CPU only (no CUDA build of PyTorch installed) |
| Embedding model | `BAAI/bge-small-en-v1.5` (384-dim) |
| Reranker | `BAAI/bge-reranker-base` (cross-encoder), top-30 candidates reranked |
| First-stage pool | 50 candidates per retriever, RRF k = 60 |
| Run | `scripts/evaluate_retrieval.py --reindex --tag baseline`, 2026-12-06, 304 s |

## 1. Dataset

* **Repository:** `psf/requests` at tag **v2.32.3**, the GitHub source archive, SHA-256
  `ce709c9c…2b3` (checked by the script). FORGE indexed **88 files → 753 symbols → 694 chunks
  (15,559 lines)**.
* **Questions:** 40, hand-labelled in `backend/app/evaluation/datasets/requests_v2_32_3.json`:
  * **semantic** (18): plain-English questions with no identifiers ("How does the library follow HTTP
    redirects returned by the server?");
  * **keyword** (14): questions naming identifiers ("`HTTPAdapter.send`", "where is `TooManyRedirects` raised");
  * **error_message** (8): runtime error text copied the way a user would paste it, with concrete values
    ("`requests.exceptions.MissingSchema: Invalid URL 'example.com/api': No scheme supplied…`").
* **Labels:** each question lists one to three `(path, qualified symbol)` locations, checked against the
  source by hand. At run time they resolve to line ranges through FORGE's symbol table, so the labels
  survive chunking changes. The script aborts if any label no longer resolves.
* **Relevance rule:** a retrieved chunk is relevant if it is in the same file and its lines overlap an
  expected symbol's lines. **Tests and docs never count as relevant**, because every question asks where
  behaviour is *implemented*. This rule is strict on purpose (see §5).
* **Unanswerable questions** (3, used by the answer evaluation only): HTTP/3 over QUIC, password storage in
  a database, an on-disk response cache. None of these exists in `requests`.

## 2. Metrics

For cut-off K, with "relevant" as defined above:

* **Hit@K**: 1 if any of the top K results is relevant.
* **Recall@K**: the fraction of a question's expected locations covered within the top K.
* **Precision@K**: relevant results in the top K, divided by K. Because most questions have one or two
  expected locations, the ceiling is low (0.2–0.4 at K = 5).
* **MRR@10**: the mean over questions of 1/rank of the first relevant result (0 if none in the top 10).
* **Latency**: wall time of `search_repository()` per query, after a warm-up query per mode. Model loading is
  excluded; it is reported separately as warm-up time.

Implementation: `backend/app/evaluation/metrics.py` (unit-tested in `tests/test_retrieval_units.py`).

## 3. Retrieval results (final code, all 40 questions)

| Mode | Hit@1 | Hit@3 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency | p95 latency |
|---|---|---|---|---|---|---|---|---|---|
| semantic (FAISS) | 0.550 | 0.775 | 0.875 | 0.829 | 0.892 | 0.215 | 0.679 | 14 ms | 17 ms |
| keyword (BM25) | 0.425 | 0.625 | 0.650 | 0.592 | 0.767 | 0.150 | 0.534 | 3 ms | 4 ms |
| hybrid (RRF) | 0.400 | 0.725 | 0.800 | 0.742 | 0.929 | 0.195 | 0.593 | 15 ms | 18 ms |
| hybrid + rerank | 0.500 | 0.750 | 0.800 | 0.733 | 0.842 | 0.185 | 0.630 | 4,789 ms | 5,788 ms |
| **auto** (router, default) | **0.625** | **0.900** | **0.900** | **0.867** | **0.942** | **0.225** | **0.755** | 2,597 ms | 5,256 ms |

### By question type (MRR@10 / Hit@5)

| Mode | semantic (18) | keyword (14) | error_message (8) |
|---|---|---|---|
| semantic | **0.662** / 0.833 | **0.952** / 1.000 | 0.237 / 0.750 |
| keyword | 0.332 / 0.444 | 0.783 / 0.857 | 0.554 / 0.750 |
| hybrid | 0.483 / 0.722 | 0.865 / 0.929 | 0.365 / 0.750 |
| hybrid + rerank | 0.384 / 0.611 | 0.869 / 1.000 | **0.768** / 0.875 |
| auto | **0.662** / 0.833 | 0.869 / 1.000 | **0.768** / 0.875 |

### Ablations (same index, same questions)

| Variant | Mode | MRR@10 overall | semantic | keyword | error_message |
|---|---|---|---|---|---|
| baseline | hybrid | 0.593 | 0.483 | 0.865 | 0.365 |
| query-aware fusion (BM25 weight 0.5 on prose questions) | hybrid | 0.635 | 0.577 | 0.865 | 0.365 |
| baseline | hybrid + rerank | 0.630 | 0.384 | 0.869 | 0.768 |
| rerank fusion (RRF of first-stage and reranker order) | hybrid + rerank | 0.615 | 0.419 | 0.881 | 0.591 |

Files: `docs/eval/retrieval_results_baseline.{json,md}`, `…_query_aware.*`, `…_query_aware_rerank_fusion.*`.

## 4. What the numbers say

1. **No single retriever wins everywhere.** Dense retrieval (bge-small) is best on prose questions and
   strong on identifier questions, because every chunk is embedded with its file path and symbol name.
   It is weakest on pasted error messages (MRR 0.237): a long error string is mostly noise to an embedding.
2. **BM25 alone is noisy on prose.** On prose questions BM25 mostly matches docs and test functions that share
   English words with the question ("redirect", "header"). Fused with RRF it *lowers* prose MRR from 0.662 to
   0.483. It is the right tool for exact strings.
3. **The cross-encoder helps exact queries and hurts prose ones.** bge-reranker-base is trained on
   natural-language passages. On prose questions it promotes documentation and test chunks over the
   implementation (for "Where is the response body streamed in chunks?" its top four were all `.rst` docs).
   On pasted error messages it is the best stage by far (0.768 vs 0.365 without it). It costs about 4.7 s
   per query on this CPU.
4. **Hence `auto`:** a deterministic router (`retrieval/hybrid.py::resolve_mode`) sends queries containing
   identifiers, quoted strings or error/exception text to hybrid + rerank, and everything else to dense
   retrieval. It is the best configuration on every overall metric (MRR 0.755, Hit@5 0.900) and pays the
   reranking cost only on exact-term queries (mean 2.6 s).
5. **Query-aware fusion** (a softer fix: BM25 at half weight for prose) improves plain hybrid (0.593 →
   0.635) but stays below `auto`. It is kept as an off-by-default setting (`FORGE_FUSION_QUERY_AWARE`) to
   reproduce this ablation. **Rerank fusion** did not help (0.630 → 0.615) and is also off by default.

## 5. Limitations of this evaluation (read before quoting the numbers)

* **The router was designed after looking at these results**, and is evaluated on the same 40 questions.
  Its advantage is therefore optimistic. The categories correlate with the router's feature by
  construction: prose questions contain no identifiers. A held-out question set, ideally on a second
  repository, is the next step before claiming the advantage generalises.
* **One repository, one language, 40 questions.** One question changes MRR by up to 0.025, so differences
  under about 0.05 are not meaningful.
* **Strict labels.** Tests and docs never count, and each question has one to three labels. For example,
  for `TooManyRedirects: Exceeded 30 redirects.` the router ranks the exception class first. That is a
  reasonable answer, but only `resolve_redirects` (where it is raised) is labelled, so it scores as a miss.
  The labels were not changed after seeing results.
* **CPU only.** Reranking latency would be far lower on a GPU (the machine has an RTX 4060, but the CPU
  build of PyTorch was installed for portability).
* The labels were written by the same author who built the system.

## 6. Indexing performance (actual)

| Repository | Files | Chunks | Total | of which embedding |
|---|---|---|---|---|
| psf/requests v2.32.3 | 88 | 694 | 37.5 s | 37.1 s (CPU) |
| ShopApp fixture (tests) | 9 | 23 | well under 1 s with the test embedder | — |

Everything except embedding (extraction, scanning, Tree-sitter parsing, SQLite writes, call and import
resolution, FAISS and BM25 builds) took **0.40 s** for `requests`. Embedding dominates and scales linearly
with the number of chunks.

## 7. Answer quality and agent workflow (**not completed**)

`scripts/evaluate_answers.py` compares a **direct-RAG baseline** (retrieve top-8 → one answer call) with the
**LangGraph workflow** on 10 labelled + 3 unanswerable questions. It measures grounded citations,
citation precision, judge-supported claims, deterministic check errors, acknowledgement of unanswerable
questions, tool-call validity, research rounds, LLM calls, tokens and latency.

**Status: attempted, stopped, no numbers.** A run started on 2026-12-06 with `gemini-3.7-flash` was stopped
deliberately. The API key is on Gemini's **free tier: 20 generate requests per day per model**. One full
run needs about 90–100 calls (baseline 2 per question, workflow 3–7 per question), so it would have hit the
cap partway through and mixed real answers with quota failures. Nothing was written to `docs/eval/`. Running
it needs a billed project, or about five days of free quota on one model (mixing models would confound the
comparison). The scoring logic is tested with a scripted LLM (`backend/tests/test_answer_eval.py`).

### One live investigation (a smoke test, not an evaluation)

To show the live path works end to end, one real investigation was run on the `requests` index through the
HTTP API with `gemini-3.7-flash` (investigation `inv_ea90f63c1881`):

| Question | "How does requests decide whether to strip the Authorization header when following a redirect?" |
|---|---|
| Result | completed, **high** confidence; 6/6 claims judged supported; 0 failed deterministic checks |
| Tool calls | 4 (2 `search_code`, 2 `find_symbol`), 0 rejected; 1 research round |
| Cost | 3 LLM calls, 14,277 tokens |
| Wall time | 241 s, of which ~223 s was Gemini API latency (one call retried after a 503 "high demand") |

The answer correctly identified `SessionRedirectMixin.should_strip_auth` and `rebuild_auth` and their
conditions, each cited (the author checked it against the source). One question proves the path works; it
says nothing about average quality.

Earlier attempt on `gemini-3.5-flash`: the planner succeeded, but the drafter failed after 5 attempts with
sustained 503 errors. FORGE reported it as a failed investigation with its evidence kept (the designed
failure path).

```powershell
backend\.venv\Scripts\python.exe scripts\check_gemini.py
backend\.venv\Scripts\python.exe scripts\evaluate_answers.py --limit 10 --workers 3   # needs ~100 requests of quota
```

Known bias to report alongside future results: the claim judge is the same model family as the writer.

## 8. Software tests (actual)

```
backend\.venv\Scripts\python.exe -m pytest backend -q   →   113 passed, 1 skipped (3.6 s)
```

The skipped test needs symlink creation, which Windows allows only with Developer Mode or admin rights.
The suite covers path and archive security, Git URL hardening, file filtering, Tree-sitter extraction,
chunking, import resolution, BM25 maths, RRF, deduplication, the context builder, metrics, stack-trace
parsing, AST rules, generated-test validation, edit and diff verification, verification checks, the
indexing pipeline, every agent tool (including rejected arguments), the full LangGraph workflow driven by
a scripted LLM (happy path, bounded re-investigation loop, invalid citations, rejected tool calls, LLM
failure fallback, debug diffs, review classification, test validation), the HTTP API, and sandbox
command construction, pytest exit-code mapping and JUnit parsing. These tests do not need Docker.

**Frontend:** `npm run build` (TypeScript type-check plus the Vite production build) passes. There is no
automated browser test suite. The UI was verified manually in a browser against the live backend:
indexing, search, and the history, debug, review and test views at 1440 px, 800 px and 375 px widths,
including a generated test's sandbox results after a page reload.

### Docker sandbox (live)

Docker Desktop 29.10.1 (WSL2 kernel 6.18, cgroup v2), runner image `forge-runner:py312` (210 MB), default limits
(1 GiB memory, 1 CPU, 256 processes, 120 s).

| Check | Result |
|---|---|
| Isolation probe, run through `sandbox.run_pytest` like a generated test (`scripts/verify_sandbox.py`) | **10/10 escape attempts blocked:** outbound TCP to a literal IP, DNS, any interface but loopback, writes to the repository mount and the root filesystem, running as root, capabilities (CapEff = 0), privilege escalation (NoNewPrivs = 1), executing a file written to `/tmp`; cgroup limits present (memory.max = 1 GiB, pids.max = 256) |
| Negative control: same probe under Docker's defaults, network still off | 7/10 fail, exactly the 7 non-network checks, so the probe detects missing hardening rather than passing regardless |
| Timeout probe (limit set to 10 s) | killed after 10.09 s, reported as `timeout`, no container left behind |
| ShopApp's own test suite (`POST /test-runs`) | 1 passed, 0.69 s |
| Generated tests for `Cart.apply_discount`, original prompt | 5/5 passed: the tests copied the planted bug (below) |
| Same target, contract-based prompt (ADR-023) | 3 passed, 2 failed (`assert 0.0 == 90.0`, `assert -900.0 == 0.0`): the bug is exposed |

**Defects found by running it live, all fixed:**

1. A run where every test passed was summarised as "unexpected exit code". `exit_code or -1` treats exit
   code 0 as missing. Fixed, with a parametrised regression test. The stored summary of that first run
   still shows the old text.
2. Generated tests copied the implementation. `Cart.apply_discount` is documented as "a percentage discount
   (0-100)" but computes `1 - percent / 10`. Told that "every assertion must follow from code in the
   evidence", the model asserted `50.0 * (1 - 100 / 10)`, so the tests passed and hid the bug. Expected
   values now come from the contract, and contradictions are reported as `suspected_bugs` (ADR-023).
   Re-run: `gemini-3.5-flash-lite`, 3 LLM calls, 6,019 tokens, 38 s, high confidence. The model named the
   cause correctly but misstated the effect: it said a 10 % discount becomes 1 %, when it becomes 100 %.
   One target, one run before and one after. This shows the failure mode and the fix, not a rate.
3. After a page reload, the Tests view said "Not executed yet" although a sandbox run existed. It now loads
   the latest run.

Not covered: a deliberate memory or fork bomb (the limits were read from the cgroup, not exhausted), the
opt-in dependency install step (the only sandbox call with network access), and Docker on Linux or macOS
hosts.

```powershell
backend\.venv\Scripts\python.exe scripts\verify_sandbox.py --control   # needs Docker and the runner image
```

## 9. How to reproduce

```powershell
backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --reindex --tag baseline
$env:FORGE_FUSION_QUERY_AWARE="true"; backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --tag query_aware --modes hybrid hybrid_rerank
$env:FORGE_RERANK_FUSION="true"; backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --tag query_aware_rerank_fusion --modes hybrid_rerank
```

The script downloads the pinned archive if it is missing and verifies its SHA-256.
