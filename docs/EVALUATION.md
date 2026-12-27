# FORGE — Evaluation

Every number in this document was produced by the scripts in `scripts/` on the machine described below.
Nothing is estimated or illustrative unless it says so. Raw outputs live in `docs/eval/` (JSON + Markdown).

| Item | Value |
|---|---|
| Machine | Windows 11, Python 3.14.6, CPU only (no CUDA build of PyTorch installed) |
| Embedding model | `BAAI/bge-small-en-v1.5` (384-dim) |
| Reranker | `BAAI/bge-reranker-base` (cross-encoder), top-30 candidates reranked |
| First-stage pool | 50 candidates per retriever, RRF k = 60 |
| Runs | development set: `--tag baseline` (2026-12-06), reproduced as `requests_off` and measured with the code-first rule as `requests_code_first` (2026-12-08); held-out set: `httpx_off` and `httpx_code_first` (2026-12-08); answer evaluation on `gemini-3.7-flash`: v1 (2026-12-10) and v2 (2026-12-11, §7); debugging on injected bugs (2026-12-11, §7b) |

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
* **Held-out set** (§3b): 34 more questions on a second repository, `encode/httpx` 0.29.0 (SHA-256
  `9d2908b8…4623`; 96 files → 1,241 symbols → 1,334 chunks), in
  `backend/app/evaluation/datasets/httpx_0_29_0.json`. Same categories (16 semantic, 10 keyword, 8
  error_message, plus 3 unanswerable) and the same relevance rule. They were written from the source and
  **committed (`f647b81`) before FORGE indexed or searched httpx**, so no result could shape them.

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

## 3. Retrieval results on `requests` (development set, 40 questions)

Current defaults: the code-first rule is on (§4.6, ADR-024).

| Mode | Hit@1 | Hit@3 | Hit@5 | Recall@5 | Recall@10 | Precision@5 | MRR@10 | Mean latency | p95 latency |
|---|---|---|---|---|---|---|---|---|---|
| semantic (FAISS) | 0.675 | 0.850 | 0.925 | 0.904 | 0.950 | 0.240 | 0.776 | 12 ms | 15 ms |
| keyword (BM25) | 0.525 | 0.725 | 0.825 | 0.804 | 0.963 | 0.205 | 0.651 | 3 ms | 3 ms |
| hybrid (RRF) | 0.625 | 0.850 | 0.900 | 0.879 | 0.975 | 0.230 | 0.752 | 13 ms | 16 ms |
| hybrid + rerank | 0.750 | 0.850 | 0.900 | 0.867 | 0.942 | 0.225 | 0.812 | 4,918 ms | 6,004 ms |
| **auto** (router, default) | **0.800** | **0.975** | **0.975** | **0.954** | **1.000** | **0.250** | **0.883** | 2,652 ms | 5,357 ms |

The same table without the code-first rule (the default until 2026-12-08; reproduced exactly on
2026-12-08 as `requests_off`): semantic 0.679, keyword 0.534, hybrid 0.593, hybrid + rerank 0.630,
**auto 0.755** MRR@10 (auto: Hit@1 0.625, Hit@5 0.900).

### By question type (MRR@10 / Hit@5), code-first on — and off in brackets

| Mode | semantic (18) | keyword (14) | error_message (8) |
|---|---|---|---|
| semantic | **0.832** / 0.944 (0.662) | **0.952** / 1.000 (0.952) | 0.344 / 0.750 (0.237) |
| keyword | 0.570 / 0.667 (0.332) | 0.798 / 0.929 (0.783) | 0.577 / 1.000 (0.554) |
| hybrid | 0.767 / 0.944 (0.483) | 0.866 / 0.929 (0.865) | 0.521 / 0.750 (0.365) |
| hybrid + rerank | 0.675 / 0.778 (0.384) | 0.917 / 1.000 (0.869) | **0.938** / 1.000 (0.768) |
| auto | **0.832** / 0.944 (0.662) | 0.917 / 1.000 (0.869) | **0.938** / 1.000 (0.768) |

### Ablations (same index, same questions)

| Variant | Mode | MRR@10 overall | semantic | keyword | error_message |
|---|---|---|---|---|---|
| code-first off | auto | 0.755 | 0.662 | 0.869 | 0.768 |
| **code-first on (default)** | auto | **0.883** | 0.832 | 0.917 | 0.938 |
| code-first off | hybrid | 0.593 | 0.483 | 0.865 | 0.365 |
| query-aware fusion (BM25 weight 0.5 on prose), code-first off | hybrid | 0.635 | 0.577 | 0.865 | 0.365 |
| code-first on | hybrid | 0.752 | 0.767 | 0.866 | 0.521 |
| code-first off | hybrid + rerank | 0.630 | 0.384 | 0.869 | 0.768 |
| rerank fusion (RRF of first-stage and reranker order), code-first off | hybrid + rerank | 0.615 | 0.419 | 0.881 | 0.591 |

Files: `docs/eval/retrieval_results_requests_code_first.*` (current defaults), `…_requests_off.*` and
`…_baseline.*` (code-first off), `…_query_aware.*`, `…_query_aware_rerank_fusion.*`. The 2026-12-08 files
predate the script recording `retrieval_code_first` in their `environment` block. Their setting is the
one in the tag, and the per-question results confirm it (the `_off` files reproduce `baseline` exactly).

## 3b. Held-out results on `httpx` (34 questions, never used for design)

| Mode | Hit@1 | Hit@3 | Hit@5 | Recall@10 | MRR@10 off | **MRR@10 on** | semantic | keyword | error_message |
|---|---|---|---|---|---|---|---|---|---|
| semantic (FAISS) | 0.765 | 0.912 | 0.971 | 0.961 | 0.730 | **0.852** | 0.853 | 1.000 | 0.667 |
| keyword (BM25) | 0.588 | 0.824 | 0.912 | 0.877 | 0.574 | **0.722** | 0.630 | 0.900 | 0.681 |
| hybrid (RRF) | 0.794 | 0.882 | 0.912 | 0.926 | 0.713 | **0.853** | 0.749 | 1.000 | 0.875 |
| hybrid + rerank | 0.676 | 0.853 | 0.912 | 0.858 | 0.695 | **0.779** | 0.672 | 0.950 | 0.781 |
| **auto** (router, default) | 0.765 | 0.941 | 0.971 | 0.946 | 0.721 | **0.865** | 0.853 | 0.950 | 0.781 |

Hit, recall and per-category columns are with the code-first rule on (the default). Without it, auto
scored Hit@1 0.529 and Hit@5 0.912. Latency matched the development set (auto: mean 2,355 ms). Files:
`docs/eval/retrieval_results_httpx_off.*`, `…_httpx_code_first.*`.

Paired, per question (auto): code-first improved 11 of 40 `requests` questions and 12 of 34 `httpx`
questions, and made none worse. Across all four modes and both sets it made **no** question worse. That
is guaranteed, not observed luck (§4.6).

## 3c. Same models on ONNX Runtime (2026-12-12)

FORGE now runs its two models with ONNX Runtime by default, using each repository's official
`onnx/model.onnx` at the same pinned revisions, so PyTorch is no longer needed (ADR-028). Every number
above was measured with PyTorch, so both evaluations were re-run from scratch with the ONNX runtime: fresh
indexes, same questions (`retrieval_results_{requests,httpx}_onnx`).

| Mode | requests MRR@10, PyTorch → ONNX | httpx MRR@10, PyTorch → ONNX |
|---|---|---|
| semantic | 0.776 → 0.776 | 0.852 → 0.852 |
| keyword | 0.651 → 0.651 | 0.722 → 0.722 |
| hybrid | 0.752 → 0.752 | 0.853 → 0.853 |
| hybrid_rerank | 0.812 → 0.812 | 0.779 → 0.779 |
| auto | **0.883 → 0.883** | **0.865 → 0.865** |

* **Results: identical.** Every metric (Hit@1, Hit@5, Recall@5/10, Precision@5, MRR@10) in every mode is
  unchanged on both sets, and no question's first relevant rank moved.
* **Why: the two runtimes compute the same numbers** (`scripts/check_onnx_parity.py`,
  `docs/eval/onnx_parity.md`):
  * all 694 chunk embeddings and 40 query embeddings have cosine 1.000000 with the PyTorch ones (largest
    component difference 3e-7), and the dense top-10 is the same, in the same order, for 40/40 queries;
  * reranker scores differ by at most 3.4e-6 over 800 pairs, and the reranked order of all 20 candidates is
    identical for 39/40 queries (the other swaps two near-tied candidates; top-1 agrees 40/40).
* **Speed:**
  * indexing got faster: requests 37.5 → 31.6 s, httpx 69.8 → 60.0 s;
  * dense search 12 → 8 ms;
  * reranking was 6–10% slower in this run but faster in the parity run (131.9 vs 148.2 s), which is
    within CPU run-to-run variation.
* **Footprint:** the Docker image went from 2.51 GB to 880 MB with no PyTorch, and gave the same top
  results as the PyTorch image on the same query.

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
   retrieval. On `requests`, where it was designed, it is the best configuration on every overall metric
   and pays the reranking cost only on exact-term queries (mean 2.6 s). **On the held-out set its edge
   mostly disappears:** without code-first it scored slightly *below* plain semantic search (0.721 vs
   0.730); with code-first it leads by 0.013 (0.865 vs 0.852), which is within noise for 34 questions.
   It still wins clearly on pasted error messages (0.781 vs 0.667), and loses a little on identifier
   questions (0.950 vs 1.000). It stays the default for its error-message strength. Its overall advantage
   is a development-set result.
5. **Query-aware fusion** (a softer fix: BM25 at half weight for prose) improves plain hybrid (0.593 →
   0.635) but stays below `auto`. It is kept as an off-by-default setting (`FORGE_FUSION_QUERY_AWARE`) to
   reproduce this ablation. **Rerank fusion** did not help (0.630 → 0.615) and is also off by default.
6. **Tests and docs crowd out the implementation, and the code-first rule fixes that.** Without the rule, tests
   and docs took **48%** of auto's top-5 on `requests` (36% tests, 12% docs) and **48%** on httpx (34%,
   14%), though no labelled answer is a test or doc (`scripts/analyze_retrieval_results.py`). They describe
   the same behaviour in plainer words (`test_http_303_changes_post_to_get` vs `rebuild_method`).
   The rule (`retrieval/source_roles.py`, ADR-024) ranks implementation code before tests and docs, unless
   the query asks for tests, docs or examples. It has no tunable weight. It raised auto's MRR@10 from 0.755
   to 0.883 on `requests` and from **0.721 to 0.865 on the held-out set**, and improved every mode on
   both. **Read this correctly.** The labels mark implementation code only, so moving non-code down can
   never lower a relevant item's rank: these metrics *cannot* show the rule's cost. The held-out set shows
   that the size of the effect generalises (+0.128 on the set it was designed on, +0.144 on unseen
   code). The crowding is a property of code repositories, not of `requests`. The cost is real: with the
   rule on, tests almost vanish from the top-5 (98% code), so when a test is the most useful context, the
   agent sees it later or not at all. Queries that mention tests, docs or examples are exempt, which keeps
   test generation's "tests for X" search intact. Whether answers get better or worse end to end is still
   open: the answer evaluation (§7) ran with the rule on only.

## 4b. Why code retrieval scores lower than document retrieval

These MRR figures should not be compared with document-QA retrieval numbers. The tasks differ:

* **Vocabulary gap.** Questions are English ("follow redirects"); answers are identifiers and control flow
  (`resolve_redirects`, `get_redirect_target`). Docstrings are sparse or absent, so the embedding has
  little English to match.
* **Strict answer = one location.** A document-QA hit is any passage that contains the answer. Here the
  hit must overlap the specific function that implements it. A test or doc that explains the behaviour
  perfectly scores zero by design.
* **Paraphrasing competitors.** Every behaviour has tests and docs restating it in friendlier words
  (measured above: 48% of the top-5 without the rule). Document collections rarely contain a second,
  plainer copy of every passage.
* **Answers spread across code.** Many questions need two or three functions (where an error is raised
  *and* the class definition; sync *and* async clients). Recall requires all of them.
* **Near-duplicates.** Sync/async twins, getter/setter pairs and overloaded names compete for the same
  query.
* **Pasted error text.** It is mostly values and noise to an embedding (semantic MRR 0.24 on `requests`
  error messages without the rule). It needs exact matching and reranking.
* **General-purpose models.** bge-small and bge-reranker-base are trained on English passages, not code.

## 5. Limitations of this evaluation (read before quoting the numbers)

* **The router and the code-first rule were designed after looking at the `requests` results.** The
  held-out httpx set checks both: the code-first gain held up (+0.144), and the router's overall edge did
  not (§4.4).
* **The metrics cannot show code-first's cost** (§4.6): tests and docs are never relevant by
  construction, and the answer evaluation (§7) ran with the rule on only, so its effect on answers is
  unmeasured.
* **Two repositories, one language, 74 questions, one author.** On 34 to 40 questions, one question moves
  MRR by up to 0.03, so differences under about 0.05 are not meaningful. Both repositories are Python HTTP
  clients. A TypeScript repository would also exercise the JS/TS extractor, which no retrieval
  evaluation covers yet.
* **Strict labels.** Tests and docs never count, and each question has one to three labels. For example,
  for `TooManyRedirects: Exceeded 30 redirects.` the router ranks the exception class first. That is a
  reasonable answer, but only `resolve_redirects` (where it is raised) is labelled, so it scores as a miss.
  The labels were not changed after seeing results.
* **CPU only.** Reranking latency would be far lower on a GPU (the machine has an RTX 4060, but the CPU
  build of PyTorch was installed for portability).
* The labels were written by the same author who built the system. The held-out labels were committed
  before measuring (`f647b81`), and neither set was changed after seeing results.

## 6. Indexing performance (actual)

| Repository | Files | Chunks | Total | of which embedding |
|---|---|---|---|---|
| psf/requests v2.32.3 | 88 | 694 | 37.5 s | 37.1 s (CPU) |
| encode/httpx 0.29.0 | 96 | 1,334 | 69.8 s | 69.2 s (CPU) |
| ShopApp fixture (tests) | 9 | 23 | well under 1 s with the test embedder | — |

Everything except embedding (extraction, scanning, Tree-sitter parsing, SQLite writes, call and import
resolution, FAISS and BM25 builds) took **0.40 s** for `requests`. Embedding dominates and scales linearly
with the number of chunks.

## 7. Answer quality and agent workflow (`gemini-3.7-flash`, two runs)

`scripts/evaluate_answers.py` compares a **direct-RAG baseline** (auto retrieval, top-8 → one answer call →
one judge call) with the **LangGraph workflow** (planner, tools, drafter, verifier; up to 3 rounds) on the
`requests` index. Questions: the first 4 semantic, 3 keyword and 3 error-message questions of the
development set, plus the 3 unanswerable ones (13 in total). Both systems use the same model, the same
retrieval (code-first on) and the same judge prompt.

Two runs on the same 13 questions:

* **v1 (2026-12-10)**: the workflow as first built, with an LLM planner on every question.
* **v2 (2026-12-11, `--tag v2`, commit `b3cf772`)**: after two changes made *because of* v1 (ADR-025):
  an `absence` claim kind for "not in the retrieved code" answers, and a fast path for questions. On the fast
  path the planner skips its LLM call and plans one direct top-8 search; verification and follow-up
  research are unchanged. The baseline changed only through the shared prompt text that defines claim
  kinds.

* **grounded**: at least one cited evidence item overlaps a labelled location.
* **citation precision**: of all evidence items cited by claims, the share that overlap a labelled location.
  Like the retrieval metrics, tests and docs never count, and a correct citation of a caller or helper
  counts as a miss.
* **supported**: the share of claims the LLM judge marks supported.
* **check errors**: deterministic failures (unknown evidence ids, a fact or inference with no citation,
  paths or lines that do not exist).

v1: 26 units, 67 LLM calls, **412,289 tokens**, 334 s with 3 workers. v2: 26 units, 52 LLM calls,
**339,122 tokens**, 280 s. No API failures in either run, nothing discarded. Raw results, including every
answer with its claims and verdicts: `docs/eval/answer_results_gemini-3.7-flash.{json,md}` (v1) and
`answer_results_gemini-3.7-flash_v2.{json,md}` (v2, with the settings and commit stored per unit).

| Metric | Baseline v1 | Workflow v1 | Baseline v2 | Workflow v2 |
|---|---|---|---|---|
| Grounded (10 answerable) | **10/10** | **10/10** | **10/10** | **10/10** |
| Citation precision | 0.722 | 0.636 | 0.689 | 0.661 |
| Claims supported (judge, all 13) | 0.946 | 0.949 | 0.981 | **1.000** |
| Check errors per answer | 0.00 | 0.15 (2 answers) | 0.00 | 0.08 (1 answer) |
| Unanswerable acknowledged | 3/3 | 3/3 | 3/3 | 3/3 |
| Tool-call validity | — | 1.00 | — | 1.00 |
| Research rounds (mean) | — | 1.08 | — | 1.00 |
| LLM calls per question | 2.0 | 3.2 | 2.0 | **2.0** |
| Tokens per question | 13,378 | 18,336 | 12,780 | **13,306** |
| Latency per question (not comparable, see 5) | 21.6 s | 39.9 s | 18.1 s | 32.6 s |

**What it says.**

1. **On lookup questions the workflow answers no better than the baseline, in either run.** Both grounded
   every answerable question and declined all three unanswerable ones. The questions are within what one
   retrieval and one call can answer with this model, so there was little headroom.
2. **v1's cost gap was the planner, and the fast path removed it.** In v1 the workflow used 1.6× the LLM
   calls and 1.4× the tokens (on u01 it did a second round looking for something that is not there: 44k
   tokens vs 12k). In v2 it uses the same 2 calls as the baseline and 1.04× its tokens, while keeping the
   verifier and the bounded re-research that the baseline does not have. No question needed a second round.
3. **The `absence` kind fixed v1's two check errors.** In v1, on two unanswerable questions the workflow
   correctly said the feature does not exist but wrote that as an uncited `fact`, which the verifier flags.
   In v2 all six unanswerable answers (both systems) used `absence`, and the judge supported all six. v2's
   one remaining error is different: on u02 the model put three ids in one list entry (`"E1, E4, E6"`),
   which was read as an unknown id. FORGE already accepted that combined form in answer text; claims now
   accept it too (fixed after the run, not re-measured).
4. **Citation precision differences are noise.** v1: workflow lower on 7 questions, higher on 2, tied on 1
   (two-sided sign test p = 0.18). v2: lower on 7, higher on 3 (p = 0.34). The baseline's own score moved
   by 0.033 between runs with no change to its retrieval, which is the size of the run-to-run noise. The
   workflow gathers more evidence through its tools (v1: 11.2 items per answer vs 8.0) and cites callers
   and helpers that the strict labels do not count.
5. **Latency is not like-for-like in these two runs.** The baseline's time was measured before its judge
   call, while the workflow's includes its verifier's judge call. The harness now records both
   (`latency_ms` including the judge, `answer_latency_ms` without), so later runs compare fairly.
6. **What this does not test.** These are lookup questions. The workflow's distinct features (stack-trace
   mapping, verified diffs, review classification, test generation, bounded re-research) are not exercised
   by them. Debugging from stack traces, the task the loop was built for, is measured in §7b.

**Limits.** 13 questions on the development repository, one model, one run per configuration. The judge is
the same model as the writer. With code-first always on, neither run measures its cost (§4.6). Gold labels
are implementation code only, as in §1. v2 was designed after seeing v1, on the same questions; its
improvements are in cost and check errors, which do not depend on the labels.

**Protocol (since 2026-12-08), built so that quota limits and outages cannot bias the result:**

* **Resumable.** Each finished unit (one system answering one question) is appended to
  `docs/eval/answer_progress_<model>.jsonl` at once. A rerun skips finished units, so the run can be
  spread over several days, one file per model. Only questions answered by *both* systems are scored.
* **API failures are never scored.** The workflow degrades gracefully when an LLM call fails (fallback
  plan, unjudged claims). That is right in production, but it would score a quota hit as a worse answer.
  Every `LLMError` now carries a `failure_kind`. A unit in which any call failed for quota, unavailability
  or API reasons is discarded and retried later. Off-schema answers are model behaviour, and are scored as
  failures for both systems (`tests/test_answer_eval.py` covers each case).
* **Auditable.** Each stored answer keeps its text, claims, verdicts and evidence locations next to its
  scores, so results can be checked or re-scored without new API calls.

**Attempts.** On 2026-12-06 a run was stopped deliberately because the old script could not resume. On
2026-12-08 the resumable run on `gemini-3.7-flash` was stopped after Google's capacity errors: of 16 calls,
13 returned 503 ("high demand") or 504 and 2 succeeded. The harness marked the affected unit interrupted,
and nothing was scored or saved, as designed. The free tier (20 requests per day and 5 per minute per
model) could not fit a run of about 70–100 calls in one day. On 2026-12-10 billing was enabled on the
project and the complete run above finished in one go.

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
backend\.venv\Scripts\python.exe scripts\check_llm.py
backend\.venv\Scripts\python.exe scripts\evaluate_answers.py --limit 10            # v1 layout (untagged); run or resume
backend\.venv\Scripts\python.exe scripts\evaluate_answers.py --limit 10 --tag v2   # a separate run (own files, settings recorded)
backend\.venv\Scripts\python.exe scripts\evaluate_answers.py --limit 10 --tag v2 --report   # rebuild its tables, no API calls
```

Known bias, reported with the results above: the claim judge is the same model as the writer.

## 7b. Debugging injected bugs (`gemini-3.7-flash`, 2026-12-11)

§7 measured lookup questions, where one search and one call are enough. This section measures the task the
agent loop was built for: debugging from a failure report.

**Benchmark (`backend/app/evaluation/datasets/debug_requests_v2_32_3/`).** Ten one-line bugs injected into
copies of `psf/requests` v2.32.3, each with a trigger test that **passes on the original code and fails on
the bug**. Both properties were checked in the Docker sandbox. The failing test's real traceback is the
error text the systems receive, with pytest's own runner frames removed so it reads like the user's run.
Because each bug was put there on purpose, its location is known exactly; nothing is labelled by judgement.
The cases, triggers, error texts and bug locations were committed (`145c8eb`, `23bdecf`) before any model
saw them.

| Category | Cases | What the user sees |
|---|---|---|
| crash_at_bug | 1 | an exception raised in the function that holds the bug (b01) |
| crash_elsewhere | 4 | an exception raised elsewhere, so the innermost frame points away from the bug (b02, b03, b08, b10; e.g. `KeyError` in `CaseInsensitiveDict.__getitem__` when the bug is in `prepare_content_length`) |
| wrong_result | 5 | no exception in the library: the caller's assertion fails, and no stack frame points into requests (b04–b07, b09) |

**Systems.** Same description, error text and model for both.

* **Baseline**: one retrieval (auto, top 8) over the description plus the error text, then one draft call
  with FORGE's debug schema and instructions.
* **Workflow**: FORGE's debug task as shipped. Its intake maps stack frames to files and reads the code
  around them, and finds the named functions. Then come the LLM planner, the tools, caller tracing, the
  drafter, and the verifier with re-research.

**Scoring (deterministic).**

* *Evidence at bug*: some retrieved evidence overlaps the bug's line.
* *Root cause at bug*: the first root cause **cites** evidence containing the bug.
* *Fix works*: the proposed edits, applied to a throwaway copy of the buggy code exactly as FORGE checks
  them, make the trigger test pass in the sandbox. It is measured, not judged.

Run: 20 units, 44 LLM calls, **367,734 tokens**; one baseline unit hit a Google 504 and was re-run, as
the protocol requires. Results: `docs/eval/debug_results_gemini-3.7-flash.{json,md}`.

| Metric | Direct RAG baseline | LangGraph workflow |
|---|---|---|
| Evidence at the bug | 4/10 | **9/10** |
| Root cause at the bug (cited) | 4/10 | **9/10** |
| **Fix works (trigger passes in the sandbox)** | **4/10** | **9/10** |
| Wrong fixes (an edit applied but the trigger still failed) | 0 | 0 |
| Reported insufficient evidence | 6/10 | 1/10 |
| LLM calls per case | 1.0 | 3.4 |
| Tokens per case (median) | 9,012 | 23,314 |
| Latency per case (median) | 33.7 s | 57.8 s |

| Category | Baseline fix works | Workflow fix works |
|---|---|---|
| crash_at_bug (1) | 0/1 | 1/1 |
| crash_elsewhere (4) | 2/4 | 4/4 |
| wrong_result (5) | 2/5 | 4/5 |

**What it says.**

1. **On debugging, the workflow fixed more than twice as many bugs: 9/10 against 4/10.** It won on 5 cases
   and lost on none; the other 5 were ties (4 both fixed, 1 both failed). A two-sided sign test gives
   p = 0.06: a large effect, but 10 cases are too few to call it significant by the usual 0.05 rule.
2. **The difference is getting the right code into the evidence, not reasoning.** Evidence-at-bug and
   fix-works match case for case: each system fixed exactly the bugs whose code it had retrieved. The
   baseline often named the cause from the error text alone. In b01 it read `int(h, 10)` off the traceback
   line; in b04 it decoded the base64 in the assertion and spotted the `;`. But its one search did not
   return that code, so, following FORGE's no-evidence-no-fix rule, it reported insufficient evidence and
   proposed nothing. A single search over a pasted traceback is a weak query. The workflow reads the code
   at every stack frame deterministically, then plans targeted lookups.
3. **Neither system proposed a wrong fix.** Every edit that applied made the trigger pass; otherwise the
   system declined. That is the evidence rule working: the 7 misses are "could not find it", not "fixed
   the wrong thing".
4. **The one shared failure is the deepest silent bug (b06).** `dotted_netmask` computes a wrong mask two
   calls below `should_bypass_proxies`. The workflow used all 3 rounds and 8 tool calls, suspected the
   right neighbour (`address_in_network`), never retrieved the buggy function, and declined to fix.
5. **The cost is real but buys the result:** 3.4 LLM calls against 1, 2.6× the tokens (median; 2.8× by mean),
   and 1.7× the median time.

**Limits.**

* Ten cases, one model, one run, one library. The root-cause metric is strict: it requires *citing* the
  buggy code, so a correct diagnosis that cites the wrong evidence counts as a miss (b01 and b04 for the
  baseline).
* The bugs are one-line mutations, chosen by the same author who built the system, and written before any
  model run.
* `requests` is famous, so the model may recall the original code. That helps both systems, and the
  baseline's failures were all retrieval misses, not reasoning ones.
* The baseline makes one call with no judge; a stronger baseline (for example two searches, or reading the
  traceback's files) would narrow the gap. Review and test generation are not evaluated here.
* Two later changes (2026-12-23) are **not** in these numbers, and the benchmark was not re-run. The intake
  now reads the exception's name in b01 (`InvalidURL`) and b03 (`InvalidHeader`); it used to look for names
  ending in `Error` and similar, so it reported a chained `ValueError` for b01 and nothing for b03. The
  workflow fixed both cases anyway. And a call that times out is now retried with low thinking (ADR-011).

```powershell
backend\.venv\Scripts\python.exe scripts\evaluate_debugging.py --prepare      # needs Docker: build, validate, index (no model)
backend\.venv\Scripts\python.exe scripts\evaluate_debugging.py --workers 3    # run or resume (needs Docker + key)
backend\.venv\Scripts\python.exe scripts\evaluate_debugging.py --report       # rebuild the tables, no API calls
```

## 8. Software tests (actual)

```
backend\.venv\Scripts\python.exe -m pytest backend -q   →   193 passed, 1 skipped (12.6 s, 2026-12-28)
```

The skipped test needs symlink creation, which Windows allows only with Developer Mode or admin rights.
The suite covers path and archive security, Git URL hardening, file filtering, Tree-sitter extraction,
chunking, import resolution, BM25 maths, RRF, deduplication, the context builder, metrics, stack-trace
parsing, AST rules, generated-test validation, edit and diff verification, verification checks, the
indexing pipeline, every agent tool (including rejected arguments), the full LangGraph workflow driven by
a scripted LLM (happy path, bounded re-investigation loop, invalid citations, rejected tool calls, LLM
failure fallback, debug diffs, review classification, test validation), the HTTP API, and sandbox
command construction, pytest exit-code mapping and JUnit parsing, plus stopping a run, and the retry rules, requests and answer formats of all three LLM clients (with a fake server). These tests do not need Docker.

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
# current defaults (code-first on) and the held-out set, with and without the rule
backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --tag requests_code_first
backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --dataset backend\app\evaluation\datasets\httpx_0_29_0.json --tag httpx_code_first
$env:FORGE_RETRIEVAL_CODE_FIRST="false"; backend\.venv\Scripts\python.exe scripts\evaluate_retrieval.py --dataset backend\app\evaluation\datasets\httpx_0_29_0.json --tag httpx_off
backend\.venv\Scripts\python.exe scripts\analyze_retrieval_results.py --tag httpx_off --dataset httpx_0_29_0 --weak 0.5
```

The script downloads the pinned archive if it is missing and verifies its SHA-256. Each `$env:` line sets
the variable for the rest of the PowerShell session, so open a new session (or remove the variable) before
running the next configuration.
