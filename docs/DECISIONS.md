# FORGE — Architecture Decision Records

Each ADR records: the problem, the options considered, the choice, why it won *for FORGE specifically*,
the trade-offs and limitations, how it affects extensibility, and when to revisit it.
Status values: **Accepted** (in the code), **Superseded** (replaced; the replacing ADR is linked).

All entries are dated 2026-12-06 unless stated otherwise.

---

## ADR-001 — Modular monolith: React SPA + one FastAPI process

**Problem.** FORGE needs a UI, an HTTP API, a long-running indexing pipeline, an agent workflow and a
sandboxed executor. These could be separate services or one deployable.

**Options.**
1. Microservices (API gateway, indexer service, agent service, executor service, message broker).
2. **One FastAPI process with clear internal packages** (`ingestion`, `parsing`, `retrieval`, `agents`,
   `tools`, `execution`, `services`, `api`) plus a separate React SPA.
3. A server-rendered app (e.g. Streamlit/Gradio) with no separate frontend.

**Choice.** Option 2.

**Why.** FORGE is single-user and runs on one laptop. Every module shares the same SQLite database and
on-disk indexes, so splitting them would add network hops, serialization and deployment work while
solving no real scaling problem. Package boundaries give the same separation of concerns for reading
and testing. A real SPA (not Streamlit) is needed for the multi-panel workspace (streaming agent
activity, evidence panel, diffs), which Streamlit-style tools make awkward.

**Trade-offs / limitations.** Indexing and agent runs share the API process's CPU and memory; a heavy
index build slows queries. One crashed process takes everything down.

**Extensibility.** Route handlers only call `app/services/*`; services only call domain packages. A module
can be moved into its own service later by putting an HTTP/queue boundary at the service layer.

**Revisit if.** More than a handful of concurrent users, or indexing must run on separate hardware.

---

## ADR-002 — SQLite through the standard-library `sqlite3` module (no ORM)

**Problem.** Store repository metadata, files, symbols, chunks, import/call relationships,
investigations, agent events, generated tests and test runs.

**Options.** PostgreSQL; SQLite via SQLAlchemy/SQLModel; **SQLite via stdlib `sqlite3` with hand-written SQL**;
a graph database for relationships.

**Choice.** SQLite with stdlib `sqlite3`, WAL mode, one short-lived connection per unit of work.

**Why.** Zero install, a single file under `data/`, transactional, fast enough for tens of thousands of
rows. The schema is small (10 tables) so an ORM would add a dependency and a layer to explain without
removing much code. Relationships (imports, calls) are simple edge tables; the queries we need
(callers of X, importers of file Y, 2-hop impact) are a couple of joins, not graph algorithms, so a graph
database would be over-engineering.

**Trade-offs.** No migrations framework (schema is created with `CREATE TABLE IF NOT EXISTS`); single
writer at a time; hand-written SQL must be kept in sync with the Pydantic schemas.

**Revisit if.** Multi-user deployment (→ PostgreSQL), or deep multi-hop graph queries become central.

---

## ADR-003 — Tree-sitter for parsing, Python `ast` for Python-specific analysis

**Problem.** Extract functions, classes, methods, imports and call sites with exact line numbers from
several languages.

**Options.** Regular expressions; per-language compilers (Python `ast`, TypeScript compiler API);
**Tree-sitter grammars**; a language server (LSP) per language.

**Choice.** Tree-sitter (Python, JavaScript, TypeScript, TSX grammars) for symbol/import/call extraction
in every supported language. Python's `ast` is used where Python semantics matter: deterministic review
rules (bare `except`, mutable defaults, `eval`, `shell=True`, …) and validating generated test code
before it can be executed.

**Why.** Tree-sitter gives one API across languages, is error-tolerant (it still produces a tree for files
with syntax errors, which matters for repositories under debugging), and reports exact byte/row
positions. Regexes cannot reliably find where a function *ends*. Language servers give better semantic
information (types, cross-file references) but need a running server per language — too heavy for an MVP.

**Trade-offs.** Tree-sitter is syntactic: no type information, so call resolution is name-based and can be
ambiguous (see ADR-006 limitations). Supporting a new language means adding a grammar and a node-type
mapping in `app/parsing/languages.py`.

**Revisit if.** Accurate cross-file references become a requirement → add LSP/SCIP indexing.

---

## ADR-004 — Syntax-aware chunking with windowed fallback

**Problem.** Retrieval units must be meaningful: a hit should be "the function that does X", not lines
37–86 of a file cut mid-statement.

**Options.** Fixed-size text chunks with overlap; **one chunk per syntactic unit (function / method /
small class), with structure-aware splitting of large units and fixed windows only as a fallback**.

**Choice.** `app/parsing/chunker.py`:
* top-level function → one chunk; small class (≤ `CHUNK_MAX_LINES`) → one chunk;
* large class → a class-header chunk plus one chunk per method;
* any unit longer than `CHUNK_MAX_LINES` → overlapping windows that keep exact line ranges;
* module-level code not covered by any unit (imports, constants, route registrations) → windowed
  "module" chunks;
* files without a supported grammar (Markdown, YAML, other languages) → windowed "text" chunks.
Each chunk's indexed text is prefixed with its file path and qualified symbol name.

**Why.** Functions are the unit developers ask about, so whole-function chunks make citations precise and
let the LLM see complete logic. The path/symbol prefix lets both BM25 and embeddings match on names
such as `auth.py` or `resolve_redirects`.

**Trade-offs.** Chunk sizes vary a lot. The embedding model reads at most 512 tokens, so the tail of a
long function only reaches the vector index through its overlapping windows; BM25 always sees the
whole chunk text.

**Revisit if.** Retrieval evaluation shows long-function recall problems → smaller windows or
summary-augmented chunks.

---

## ADR-005 — Embedding model `BAAI/bge-small-en-v1.5` via sentence-transformers

**Problem.** Turn code chunks and questions into vectors for semantic search, locally and cheaply.

**Options.** Hosted embedding APIs (Gemini/OpenAI embeddings); code-specific models (e.g. larger code
embedders); **bge-small-en-v1.5 (33M params, 384-dim)**; bge-base/large.

**Choice.** bge-small-en-v1.5 through `sentence-transformers`, L2-normalized outputs, the BGE query
instruction prefix for queries only. Device configurable (`FORGE_DEVICE`), CPU by default.

**Why.** Specified by the project brief and a sensible fit: it runs on a laptop CPU, the 384-dim vectors
keep the FAISS index small, and indexing never sends source code to a third party. It is a general English
text model, not a code model — hybrid retrieval with BM25 (ADR-007/008) compensates for identifiers it
does not understand well.

**Trade-offs.** Weaker on code semantics than code-specialised models; 512-token input limit;
first run downloads ~127 MB.

**Revisit if.** Retrieval evaluation shows semantic-only recall is the bottleneck → evaluate a code
embedding model behind the same `Embedder` interface.

---

## ADR-006 — FAISS `IndexFlatIP` (exact search) per repository

**Problem.** Nearest-neighbour search over chunk vectors.

**Options.** **FAISS flat inner-product index**; FAISS IVF/HNSW (approximate); a vector database
(Chroma, Qdrant, pgvector); NumPy brute force.

**Choice.** One `faiss.IndexFlatIP` per repository over L2-normalized vectors (so inner product equals
cosine similarity), saved to `data/indexes/<repo_id>/vectors.faiss` with a parallel `chunk_ids.json`.

**Why.** FORGE's limits (≤ 5,000 files, typically < 30,000 chunks) mean exact search costs well under
10 ms; approximate indexes would add training and recall loss for no benefit. A vector database would
add a service (ADR-001). FAISS is still worth using over NumPy because the brief asks for it and it
gives a clear upgrade path to IVF/HNSW by changing one constructor.

**Trade-offs.** Rebuilding is all-or-nothing (no incremental updates); index lives in memory per loaded repo.

**Revisit if.** Repositories exceed ~200k chunks → `IndexHNSWFlat`; incremental indexing → `IndexIDMap`.

---

## ADR-007 — BM25 implemented in-house with a code-aware tokenizer

**Problem.** Keyword retrieval for exact identifiers, error strings and file names — the queries
embeddings are worst at.

**Options.** `rank-bm25` library (last release 2022, pickled persistence); `bm25s`; a search engine
(Elasticsearch/Tantivy); **a ~100-line BM25 Okapi in `app/retrieval/bm25.py`**.

**Choice.** In-house BM25 Okapi (k1 = 1.5, b = 0.75) with JSON persistence and a tokenizer
(`app/retrieval/tokenizer.py`) that splits `camelCase`, `snake_case`, dotted paths and punctuation while
also keeping whole identifiers.

**Why.** The algorithm is small and is something to explain in an interview anyway; owning it makes
tokenization and persistence explicit, avoids loading pickles, and removes an unmaintained dependency.
It is unit-tested against hand-computed scores.

**Trade-offs.** Pure Python scoring is O(query terms × postings); fine at FORGE's scale, slower than
`bm25s` on very large corpora.

**Revisit if.** Query latency from BM25 exceeds ~100 ms on target repositories.

---

## ADR-008 — Hybrid retrieval with Reciprocal Rank Fusion (RRF)

**Problem.** Combine semantic and keyword results whose scores live on different scales
(cosine ∈ [−1, 1] vs unbounded BM25).

**Options.** Weighted sum of normalized scores; **Reciprocal Rank Fusion**; learning-to-rank.

**Choice.** RRF: `score(d) = Σ_r 1 / (k + rank_r(d))`, k = 60, over the top-50 of each retriever, then
deduplication of overlapping chunks from the same file (a candidate is dropped if more than half of its
lines are already covered by a better-ranked candidate).

**Why.** RRF needs no score calibration and no training data, has one well-known parameter, and is robust
when one retriever returns nothing useful (e.g. BM25 on a paraphrased question).

**Trade-offs.** Ignores score magnitudes (a near-perfect BM25 hit and a marginal one at the same rank
count equally).

**Revisit if.** A labelled dataset large enough to tune weighted fusion exists.

---

## ADR-009 — Cross-encoder reranking with `BAAI/bge-reranker-base`

**Problem.** First-stage retrievers optimise recall; the LLM context needs the *most relevant* few chunks.

**Options.** No reranking; LLM-based reranking; **cross-encoder reranker**.

**Choice.** Rerank the top-30 fused candidates with bge-reranker-base (query and chunk read jointly),
keep the top-k (default 8). Configurable via `FORGE_RERANKER_MODEL`; can be disabled per request
(`mode=hybrid`) for evaluation.

**Why.** A cross-encoder sees query and code together, so it can judge relevance far better than
comparing two independently computed vectors, and it is much cheaper and more deterministic than asking
the LLM to rerank.

**Trade-offs.** Adds latency (≈ seconds on CPU for 30 pairs) and a ~1 GB model download. Not
code-specialised.

**Revisit if.** Evaluation shows reranking does not improve MRR on the target repositories, or latency
matters more than precision.

**Outcome after evaluation (2026-12-06).** Measured on 40 labelled questions (docs/EVALUATION.md):
reranking raised MRR@10 on pasted error messages from 0.365 to **0.768** but *lowered* it on prose
questions from 0.483 to **0.384**, and cost about 4.7 s per query on CPU. The prose-trained
cross-encoder ranks documentation and test chunks above implementation code. Reranking stays implemented,
but it is used only where it helps, through the `auto` router (ADR-019). Status: **Accepted, narrowed by
ADR-019.**

---

## ADR-010 — LangGraph `StateGraph` with three logical roles and deterministic steps

**Problem.** Investigations need planning, evidence gathering, checking and a bounded retry loop —
observable step by step.

**Options.** One big prompt (retrieve → answer); a free-form ReAct agent loop; many specialised agents;
**an explicit LangGraph state machine**.

**Choice.** `app/agents/graph.py` builds a `StateGraph` over a shared `InvestigationState`:
`intake → planner → researcher → drafter → verifier → (researcher | finalizer)`.
* **Planner** (LLM): turns the request into a structured plan of allowlisted tool calls.
* **Repository Researcher** (deterministic): validates and executes those tool calls, then expands the
  top hits with call/import relationships. It does not call the LLM.
* **Verifier** (deterministic checks + LLM judge): checks citations, paths, line ranges, quoted code and
  proposed edits against the real repository, asks the LLM whether each claim is supported, and requests
  follow-up research when it is not.
* `intake`, `drafter` and `finalizer` are ordinary steps (signal extraction, response drafting, assembly).
The loop is bounded by `FORGE_MAX_RESEARCH_ROUNDS` and LangGraph's `recursion_limit`.

**Why.** The workflow is known in advance, so a state machine is more predictable, cheaper and easier
to test than an open-ended agent loop. Keeping the researcher deterministic means every tool call is
traceable and repeatable, and the LLM spends tokens only on planning, writing and judging.

**Trade-offs.** Less flexible than a free-form agent: the researcher cannot improvise new strategies
mid-round; it gets new instructions only from the verifier's follow-up requests.

**Revisit if.** Tasks emerge that need open-ended exploration (e.g. multi-step refactors).

---

## ADR-011 — Gemini via the official `google-genai` SDK with structured JSON outputs

**Problem.** Call the LLM reliably and get machine-checkable output.

**Options.** LangChain's Gemini wrapper; **official `google-genai` SDK directly**; native function
calling with an agent loop.

**Choice.** `app/llm/client.py` wraps `google-genai`. Every LLM step requests JSON constrained by a
Pydantic schema (`response_schema`), validates it with Pydantic, records token usage, and retries
transient failures. The planner *requests* tool calls as data; the backend validates and executes them
(no native function calling). The model is configurable (`FORGE_GEMINI_MODEL`).

**Why.** Fewer layers to explain; structured outputs make every LLM result checkable by code; keeping
tool execution in our code is what makes the allowlist and argument validation enforceable.

**Trade-offs.** Tied to Gemini's schema subset; switching providers means a new `LLMClient` implementation
(the rest of the code only depends on the `LLMClient` protocol).
*(2026-12-23: OpenAI and Anthropic were added that way, see ADR-033.)*

**Implementation note (2026-12-06, first live runs).** The planned default `gemini-2.5-flash` returned HTTP 404
("no longer available to new users"). `gemini-3.5-flash` worked but returned sustained 503 "high demand"
errors, and one live investigation failed in its drafter after every retry, which FORGE reported as a clean
failure. Single-attempt availability probes: `gemini-3.7-flash` 3/3, `gemini-3.5-flash-lite` 3/3,
`gemini-3.8-flash` 1/3. The default is now **`gemini-3.7-flash`**, and transient errors get 5 attempts with
exponential backoff instead of 3. The model stays a one-line setting (`FORGE_GEMINI_MODEL`). On the first
successful live investigation, about 223 of 241 s of wall time was Gemini API latency.

**Update (2026-12-23, timeouts).** One debug draft timed out every time it was sent: Gemini returned HTTP 504
after 120 s, and a streamed copy of the same request produced no output at all in 120 s. With
`thinking_level` low, the same request started answering after about 5 s and finished in 10 s. So after a
timeout the retry now asks for low thinking, instead of repeating a request that hangs. First attempts are
unchanged, and so are retries after other errors and models before Gemini 3, which reject the setting. Each
retry is also shown in the activity list. *Rejected:* low thinking for every call, because every published
result was measured with the default and the effect on answer quality is unmeasured; a shorter timeout,
because slow calls that do finish would be cut off. *Limit:* found and checked on one request.

---

## ADR-012 — Verification: deterministic checks first, LLM judge second

**Problem.** LLMs produce confident text with wrong file names, wrong lines and unsupported claims.

**Choice.** `app/agents/verification.py` runs checks that code can decide for certain — evidence IDs
exist, cited paths exist, line ranges are inside the file, quoted code actually appears at the cited
lines, proposed edits apply exactly once, generated tests parse and import real symbols — before an LLM
judge rates each claim as supported / partially supported / unsupported against the evidence.
Unsupported claims trigger follow-up research (bounded); if they survive the last round they are moved
into an explicit "Unverified" section and lower the computed confidence.

**Why.** Code checks are free, deterministic and cannot be talked out of the truth. The LLM judge covers
what code cannot (does this code *support* this statement?).

**Trade-offs.** The judge is the same model family as the writer and can share its blind spots; the
deterministic layer limits the damage to semantic errors.

---

## ADR-013 — Proposed fixes as exact-snippet edits; the backend computes the diff

**Problem.** LLM-written unified diffs often have wrong line numbers or context and do not apply.

**Choice.** The drafter proposes edits as `{file_path, original_code, replacement_code}`. The verifier
checks `original_code` occurs exactly once in the real file, then `difflib` produces the unified diff
shown to the user. FORGE never writes to repository files.

**Why.** Guarantees every diff shown is real and applicable to the indexed version of the file.

**Trade-offs.** Edits that need many scattered changes become several snippets; whitespace-mismatched
snippets are rejected rather than fuzzily applied.

---

## ADR-014 — Docker-only sandboxed execution, driven through the Docker CLI

**Problem.** Running repository tests and generated tests means executing untrusted code.

**Options.** Run pytest on the host in a subprocess; **Docker container per run**; gVisor/Firecracker VMs.

**Choice.** `app/execution/docker_runner.py` builds a fixed argument list for `docker run`:
`--network none`, memory/CPU/PID limits, read-only root filesystem, `--cap-drop ALL`,
`no-new-privileges`, non-root user, the repository mounted read-only, a host-side timeout that kills the
container. Execution happens only when the user clicks *Run*, never on model output. There is no
unsandboxed fallback: without Docker the API returns a clear "Docker required" error. Optional
dependency installation is a separate, user-triggered step that is the only one allowed network access.

**Why.** Containers are the strongest isolation available on a developer laptop without extra
infrastructure. Using the CLI keeps the exact sandbox flags visible in one list (and in the UI).

**Trade-offs.** Containers share the host kernel (weaker than a VM); Docker Desktop is a heavy
prerequisite; installed dependencies come from the internet.

---

## ADR-015 — Background work in-process; state and events in SQLite

**Problem.** Indexing and investigations take seconds to minutes; the UI needs progress.

**Options.** Celery/RQ + Redis; **`ThreadPoolExecutor` inside the API process**; asyncio tasks.

**Choice.** A small job runner (`app/services/jobs.py`) submits work to bounded thread pools. Indexing
progress is written to the `repositories` row and polled. Agent events are appended to
`investigation_events` and streamed to the browser with Server-Sent Events that tail the table.

**Why.** No broker to install; events survive page reloads because they are in the database; the event
log doubles as the investigation's audit trail.

**Trade-offs.** Jobs die with the process (they are marked failed on restart); polling the event table
every ~250 ms is less efficient than pub/sub.

---

## ADR-016 — Git ingestion via the git CLI with a host allowlist

**Problem.** Cloning user-supplied URLs can be abused (SSRF to internal hosts, local `file://` reads,
huge repositories, credential prompts).

**Choice.** `app/ingestion/git_clone.py` accepts only `https://` URLs on `FORGE_GIT_ALLOWED_HOSTS`, rejects
embedded credentials, and runs `git clone --depth 1 --single-branch --no-recurse-submodules` with
`protocol.allow=never`, `protocol.https.allow=always`, `http.followRedirects=false`,
`core.symlinks=false`, no terminal prompts, LFS smudging disabled and a timeout; the result is size-checked.

**Why.** The allowlist closes SSRF and local-file reads; the git CLI is already required to work with
repositories and avoids a GitPython dependency.

**Trade-offs.** Self-hosted Git servers need their host added to the allowlist; renamed GitHub repos that
redirect fail.

---

## ADR-017 — PDF handbook generated by ReportLab from Markdown sources

**Status: withdrawn (2026-12-09).** The handbook and its generator are no longer part of this
repository; `ARCHITECTURE.md`, `EVALUATION.md` and these ADRs are the public documentation. The
record is kept so the ADR numbering stays stable.

**Problem.** The handbook must be reproducible and stay in sync with the docs.

**Options.** Pandoc + LaTeX; WeasyPrint (needs GTK on Windows); headless browser printing;
**ReportLab + markdown-it-py**.

**Choice.** `scripts/generate_handbook.py` parses `docs/handbook/*.md` (and embeds `docs/DECISIONS.md`,
evaluation results) with markdown-it-py and renders ReportLab flowables, with architecture diagrams
drawn as ReportLab vector graphics.

**Why.** Pure-Python, installs from wheels on every OS, no system packages; the Markdown sources stay the
single source of truth.

**Trade-offs.** Only the Markdown subset we render (headings, paragraphs, lists, code, tables, quotes)
is supported.

---

## ADR-018 — Frontend: Vite + React + TypeScript + Tailwind, no router or state library

**Problem.** A multi-panel developer workspace with streaming updates.

**Choice.** Vite build, React function components and hooks, Tailwind v4 for styling,
`react-markdown` + `remark-gfm` to render answers (no raw HTML, so model output cannot inject markup),
plain `fetch`/`EventSource` in `src/services/api.ts`. Navigation is local state (one workspace with tabs),
so no router; server state lives in a few hooks, so no Redux/React Query.

**Why.** The smallest stack that delivers the workspace; every piece is mainstream.

**Trade-offs.** No URL deep-links to investigations; hand-rolled data fetching (no caching/dedup).

---

## ADR-019 — Query-adaptive retrieval router (`auto` mode) as the agent's default

**Problem.** Evaluation (docs/EVALUATION.md) showed that no single configuration wins: dense retrieval
is best on prose questions (MRR 0.662) and poor on pasted error messages (0.237); hybrid + rerank is the
reverse (0.384 / 0.768). The brief's intended default, hybrid + rerank everywhere, measured 0.630 overall.

**Options.** (1) hybrid + rerank everywhere; (2) semantic everywhere (0.679, but fails exact strings, which
debugging depends on); (3) weighted RRF tuned to the data (overfits 40 questions); (4) **a deterministic
router on a query feature available at runtime**.

**Choice.** `retrieval/hybrid.py::resolve_mode`: a query containing identifiers (snake_case, camelCase,
dotted names), quoted strings or error/exception text runs hybrid + rerank; anything else runs dense
retrieval. Every hit records which mode actually ran (`resolved_mode`).

**Why.** It follows the measured mechanism (BM25 and the reranker are reliable on exact terms, noisy on
prose), has no tuned weights, is explainable in one sentence, and pays the reranking latency only when it
helps. It measured best on every overall metric: MRR@10 0.755, Hit@5 0.900, mean latency 2.6 s.

**Trade-offs / limitations.** It was designed after seeing the results and evaluated on the same set, so
its margin is optimistic until a held-out set confirms it. A prose question that happens to contain one
identifier is routed to rerank.

**Revisit if.** A held-out or second-repository evaluation disagrees, or a code-specialised reranker
removes the prose penalty.

**Update 2026-12-08 (held-out check).** On the held-out httpx set the router's overall edge did not
hold. Without code-first it scored 0.721 against 0.730 for plain semantic search; with code-first it
leads by 0.013, within noise. It still clearly wins on pasted error messages (0.781 vs 0.667), which is
the case it was built for, so it stays the default. The "best on every metric" claim above holds for
`requests` only (EVALUATION §4.4).

---

## ADR-020 — Exclude changelogs from indexing

**Problem.** `HISTORY.md` / `CHANGELOG.md` mention almost every feature by name, so they dominated BM25
results in the first evaluation run (e.g. top hit for "basic authentication header"), while saying nothing
about how the code works.

**Choice.** `file_filter.is_excluded_file` skips `changelog*`, `history*`, `changes*` and `release-notes*`
files with `.md`, `.rst` or `.txt` extensions. Other documentation stays indexed.

**Trade-offs.** Questions about release history cannot be answered from FORGE's index. **Revisit if** users
ask history questions (index them separately with a lower prior).

---

## ADR-021 — Test the agent workflow with a scripted LLM double

**Problem.** Agent tests that call a real LLM are slow, cost money, need a key and are non-deterministic,
so they cannot pin control flow (routing, loop bounds, verification).

**Choice.** `tests/fakes.py::ScriptedLLM` implements the same `LLMClient` protocol and returns structured
outputs scripted per schema, built from the real evidence ids in each prompt. It lives only in `tests/`.
It is never selectable in the application, and the UI-verification harness that used it ran in an
isolated scratch data directory.

**Why.** It tests what FORGE's own code is responsible for (the graph, tool validation, deterministic
checks, diff generation, confidence) deterministically. Model quality is measured separately by
`scripts/evaluate_answers.py` with a real model.

**Trade-offs.** These tests say nothing about answer quality; that evaluation has not been run yet (no key).

---

## ADR-022 — Python 3.14, CPU PyTorch, portable Node

**Problem.** The development machine started without Python, Node, Git or Docker, so the toolchain had to be
chosen and installed before any code ran.

**Choice.** All pinned dependencies install from wheels on CPython 3.14 / Windows (verified). PyTorch is the
**CPU** build for portability (the GPU would speed up embedding and reranking; see EVALUATION §5). Node.js
26 LTS was installed from the official portable zip (SHA-256 verified) into the user's programs folder,
without changing PATH and without needing an admin prompt.

**Revisit if.** GPU acceleration matters: install the CUDA build of torch and set `FORGE_DEVICE=cuda`.

---

## ADR-023 — Generated tests take expected values from the contract, not the implementation

*Dated 2026-12-08.*

**Problem.** The first live sandbox run of a generated test exposed an oracle problem. The fixture's
`Cart.apply_discount` is documented as "a percentage discount (0-100)" but computes `1 - percent / 10` (a
planted bug). The drafting instruction said "every assertion must follow from code in the evidence", so the
model derived expected values from the implementation (`assert result == 50.0 * (1 - 100 / 10)`). All five
tests passed in the sandbox and the bug went unnoticed: a test that restates the code cannot catch a bug in it.

**Options.**
1. Keep implementation-derived assertions (regression tests that pin current behaviour, bugs included).
2. **Derive expected values from the contract** (docstring, name, parameter names, how callers use the
   result); when the implementation contradicts it, test the documented behaviour, let that test fail, and
   report the contradiction in a `suspected_bugs` field.
3. Property-based tests (Hypothesis) generated from the contract.

**Choice.** Option 2. The draft schema gained `suspected_bugs`; the UI shows them above the test file with a
note that tests for the documented behaviour are expected to fail until the code is fixed.

**Why.** Testing what code is *supposed* to do is the point of a generated test. Re-run on the same target,
two of five tests failed in the sandbox (`assert 0.0 == 90.0`, `assert -900.0 == 0.0`), exposing the bug,
and the model named the cause (`/ 10` instead of `/ 100`). Option 1 is useful only once behaviour is known
correct; option 3 needs a dependency in the runner image and contracts precise enough to state properties.

**Trade-offs.** The oracle is now the model's reading of the contract. A vague or wrong docstring yields wrong
expected values, so a failing generated test means "code and contract disagree", not "code is wrong". The
model's explanation can be wrong too: in the run above it misstated the bug's effect (it called a 10 %
discount a 1 % one; it is 100 %). Evidence: one target, one run before and one after (EVALUATION §8), which
shows the failure mode and the fix, not a rate.

**Revisit if.** Users want characterisation tests for legacy code (offer option 1 as an explicit mode), or
the runner image gains Hypothesis (option 3 for pure functions).

---

## ADR-024 — Rank implementation code before tests and docs ("code first")

*Dated 2026-12-08.*

**Problem.** In code search, tests and docs restate the behaviour they cover, often in plainer English than
the implementation (`test_http_303_changes_post_to_get` vs `rebuild_method`). Before this change they took
48% of auto's top-5 on both evaluation repositories, while every question asked where behaviour is
implemented (`scripts/analyze_retrieval_results.py`). 7 of the 8 weakest `requests` questions failed that
way.

**Options.**
1. Leave ranking alone and count tests and docs as partly relevant. That changes the labels after seeing
   results, which moves the goalposts.
2. A tuned score penalty or rank offset for tests and docs. It works in any mode, but its weight would be
   fitted to 40 questions.
3. **A parameter-free stable partition**: implementation code first, then tests and docs, each group in
   its original order, applied to the whole candidate list before the top-k cut. Skipped when the query
   asks for tests, docs or examples.
4. Separate indexes per role, with the agent choosing which to search. More flexible, but it adds a
   decision the model can get wrong on every call.

**Choice.** Option 3: `retrieval/source_roles.py::code_first`, on by default
(`FORGE_RETRIEVAL_CODE_FIRST`).

**Why.** It follows the measured mechanism, has nothing to fit, and is explainable in one sentence.
Auto's MRR@10 went from 0.755 to 0.883 on `requests`, and from 0.721 to 0.865 on the held-out httpx
set, whose labels were committed before FORGE first indexed it. Every mode improved on both sets.

**Trade-offs.** The labels mark implementation code only, so the rule *cannot* lower these metrics, and
its zero regressions are guaranteed rather than observed. The held-out result shows the effect's *size*
generalises. It does not show the rule is free. Tests almost vanish from the top-5 (98% code). When a test
is the most useful context (usage examples, expected behaviour), the agent sees it later or not at all,
unless the query mentions tests, docs or examples. Test generation's "tests for X" search is exempt for
that reason. The rule is also path-based, so a repository with unusual layout conventions gets partial
benefit.

**Revisit if.** The answer evaluation shows lower grounded or supported rates with the rule on; users
asking behaviour questions say they miss tests or examples; or a repository uses test or doc
conventions the path rules miss.

---

## ADR-025 — An "absence" claim kind, and a fast path for questions

*Dated 2026-12-11.*

**Problem.** The first answer evaluation (EVALUATION §7, v1) found two things. (a) On unanswerable
questions the workflow correctly said "this does not exist", but the claim schema had only fact,
inference and hypothesis, so it wrote that as an uncited `fact`. The verifier flags every uncited fact.
(b) On lookup questions the workflow tied the direct-RAG baseline on quality but used 1.6× the LLM calls
and 1.4× the tokens. Most of the gap was the planner call, plus extra evidence it gathered.

**Options for (a).**
1. Exempt answers that report insufficient evidence from the citation check. Too broad: it would also
   excuse invented, uncited facts inside such answers.
2. **A claim kind `absence`**: "what was asked about is not in the retrieved evidence". It is the only
   kind allowed to cite nothing. The judge rules on it: unsupported if any evidence shows the thing, or if
   the claim reaches beyond the retrieved code ("the repository never does X").

**Options for (b).**
1. Keep the LLM planner for every question.
2. **Fast path for `ask`**: the planner skips its LLM call and plans one direct top-8 search, the same
   evidence the baseline gets. Drafting, verification and follow-up research are unchanged. A draft that
   fails a check still escalates to more rounds, driven by the judge's follow-up calls.
3. Classify each question first (keywords or an extra LLM call) and plan only "hard" ones. Keyword rules
   are brittle, and an extra call spends what the fast path saves.
4. Drop the workflow for questions and answer like the baseline. That loses the verifier, the bounded
   re-research and the computed confidence, which are what FORGE adds.

**Choice.** (a) option 2; (b) option 2, on by default (`FORGE_ASK_FAST_PATH`, `FORGE_FAST_PATH_TOP_K` = 8).
Debug, review and test generation still plan with the LLM: their intake seeds frame reads and targets,
and the planner adds tracing calls.

**Why.** Both follow the measured cause. In v2 (same 13 questions), all six unanswerable answers used
`absence` and were judged supported; the workflow's cost fell to the baseline's 2 calls and 1.04× its
tokens, with quality unchanged (10/10 grounded, 1.000 of claims supported).

**Trade-offs.** A model could label a wrong statement `absence` to avoid citing; the judge still checks it
against the evidence, but the judge is the same model. Questions about flow or impact ("what calls X")
lose the planner's first-round `find_callers` / dependency calls and rely on the verifier to ask for
them. That is unmeasured: the 13 questions are lookups.

**Revisit if.** Multi-step questions answer worse with the fast path on (measure with `--tag` runs on and
off); or `absence` claims are judged unsupported often, which would mean the kind is being misused.

---

## ADR-026 — One-command launch with Docker Compose; the sandbox stays opt-in

*Dated 2026-12-11.*

**Problem.** Running FORGE meant two terminals (uvicorn and Vite), a Python virtual environment and Node.
A reviewer should be able to start it with one command. FORGE's own test execution starts Docker
containers, which is awkward when FORGE itself runs in a container.

**Options for the app.**
1. Two containers (an nginx container for the UI, plus the API). That is more moving parts for a
   single-user tool.
2. **One image**: Node builds the UI in a first stage, and the FastAPI process serves `frontend/dist`
   (`FORGE_FRONTEND_DIR`) next to `/api`. It is one port and one process. Development is unchanged: the
   setting is unset there.

**Options for the sandbox under Compose.**
1. **Off by default, opt-in with an override file** (`compose.sandbox.yaml`). It mounts the host's Docker
   socket, adds the Docker CLI (a separate `sandbox` build stage), and points sandbox mounts at the named
   data volume.
2. Always on. Simpler to run, but every launch hands the container the host's Docker socket, which is
   effectively administrator access to the machine.
3. Docker-in-Docker. It needs a privileged container, which is worse than the socket.
4. No sandbox under Compose at all, with execution only when running natively. That loses a headline
   feature for no gain over option 1.

**Choice.** One image (app option 2); the sandbox is opt-in (option 1).

**Why.** Least privilege by default: the plain launch has no Docker CLI and no socket, and FORGE reports
the sandbox as unavailable rather than running code anywhere else. Turning execution on is one extra
file, with the risk explained next to it. Mount paths are the other half of the problem. Inside a
container, FORGE's paths do not exist on the host, so the runner mounts sub-folders of the `forge-data`
volume (`volume-subpath`, Docker Engine 26+) instead of host paths (`docker_runner.DataVolume`). The
sandbox's isolation flags are unchanged.

**Trade-offs.**
* The image is large (CPU PyTorch). The models download on first start into a volume rather than being
  baked in.
* The opt-in mode still trusts FORGE with the socket.
* The app container runs as uid 10001, the same as the sandbox user, so files FORGE writes in the volume
  are readable and writable by sandbox runs.
* A desktop installer (as for DocLAMAR) is the next packaging step. It would run FORGE on the host and
  avoid the socket question entirely.

**Revisit if.** FORGE gains multi-user deployment (then: a separate runner service with its own narrow
API), or the installer replaces Compose as the main way to run it.

---

## ADR-027 — Refuse requests from other websites: Host allowlist and Origin check

*Dated 2026-12-12.*

**Problem.** FORGE binds to 127.0.0.1 and has no login, because it is a single-user tool. But the user's
browser is also on this machine, and any page it opens can send requests to `http://127.0.0.1:8000`. Two
attacks follow.
* **DNS rebinding.** A page on `evil.example` switches its DNS record to 127.0.0.1. The browser then
  treats FORGE as the page's own origin, and the page can read repository code and investigation history.
* **Cross-site "simple" requests.** A hidden form can POST a ZIP upload with no CORS preflight; CORS only
  stops the page from reading the reply. FORGE can index uploads and run sandboxed tests, so being driven
  by any website is not acceptable, even for a local tool.

**Options.**
1. Rely on the 127.0.0.1 binding and CORS. That stops neither attack.
2. **Host allowlist plus Origin check** (`core/request_guard.py`). Only `Host` values naming this machine
   are answered (localhost, 127.0.0.1, [::1]; ports ignored), which defeats rebinding because those
   requests carry the attacker's name. POST/PUT/PATCH/DELETE carrying a foreign or `null` `Origin` are
   refused, which defeats cross-site form posts; browsers always send `Origin` on those.
3. A per-launch token, as DocLAMAR's Electron app uses. There the shell hands the token to its window
   privately. FORGE's UI is a web page served by FORGE itself, so a token in that page is exactly as
   reachable as the page; it would add nothing to option 2.
4. A login. That is out of scope for a single-user local tool, and it is the answer if FORGE ever becomes
   multi-user.

**Choice.** Option 2: one pure-ASGI middleware, outermost, on by default
(`FORGE_API_ALLOWED_HOSTS`).

**Why.** It closes both attacks with one small module (85 lines) and no change to the UI or to non-browser clients.
Requests without an `Origin` (curl, scripts, the evaluation harness) are allowed, because no web page sent
them. Verified live: a rebound `Host` got 400, a foreign-origin upload got 403 and created nothing, and
FORGE's own UI still searched normally (POST 200).

**Trade-offs.** Accessing FORGE by another host name (a LAN address, a custom hostname) needs
`FORGE_API_ALLOWED_HOSTS` changed, which is deliberate. Any page served from localhost on another port
counts as local. A malicious local program is outside this threat model, since it could read FORGE's data
files directly.

**Revisit if.** FORGE is ever exposed beyond the local machine. That needs real authentication; this
guard is not a substitute.

---

## ADR-028 — Run the models on ONNX Runtime; PyTorch becomes optional

*Dated 2026-12-12.*

**Problem.** A desktop installer (like DocLAMAR's) and a small Docker image both need FORGE without
PyTorch. PyTorch was most of the 2.51 GB image, and freezing it with PyInstaller is the classic painful
part of packaging Python ML apps. Every published retrieval number, though, was measured with PyTorch
and these exact models.

**Options.**
1. Keep PyTorch, and ship a large installer and image.
2. Switch to smaller ONNX models (for example a MiniLM reranker, as DocLAMAR uses). That is small, but it
   changes retrieval, so every published number would have to be replaced.
3. **The same models on ONNX Runtime**, from each repository's official `onnx/model.onnx` at the same
   pinned revisions. The steps sentence-transformers performs are reproduced in code: the model's own
   `tokenizer.json`, 512-token longest-first truncation, CLS pooling with L2 normalisation, and
   sigmoid(logit).

**Choice.** Option 3, as the default (`FORGE_MODEL_RUNTIME=onnx`). PyTorch stays available as
`FORGE_MODEL_RUNTIME=torch` with `backend/requirements-torch.txt`, for GPUs and for the parity check.

**Why.** It removes PyTorch without touching retrieval, and that is measured rather than assumed. The
parity check gives cosine 1.000000 for every embedding and reranker scores within 3.4e-6. Both retrieval
evaluations, re-run from scratch, are identical in every metric and mode (EVALUATION §3c). Indexing got
about 15% faster, and the image shrank to 880 MB. The model revisions are now pinned for both runtimes, so
an upstream re-upload cannot change results.

**Trade-offs.**
* The ONNX path runs on CPU only; a GPU needs the torch runtime.
* The official ONNX files are separate downloads (about 1.2 GB) from the PyTorch weights.
* The pooling and activation steps now live in FORGE's code, and are pinned by unit tests and the parity
  script, instead of being inherited from sentence-transformers.
* The reranker is still 1.06 GB, because the model is the same.

**Revisit if.** A future model has no official ONNX export (then export it once with the torch runtime and
check parity), or GPU inference matters (onnxruntime-gpu, or the torch runtime).

---

## ADR-029 — A Windows desktop app: Electron shell, frozen backend, per-launch token

*Dated 2026-12-12.*

**Problem.** Running FORGE needed Python, Node and two terminals, or Docker. A non-technical user should be
able to install it like any program. DocLAMAR already ships that way. FORGE adds a constraint: its API can
start sandboxed code, so on a desktop no other program should be able to drive it.

**Options.**
1. Docker Compose only (ADR-026). It is one command, but it needs Docker and a terminal.
2. **Electron + a PyInstaller-frozen backend**, as in DocLAMAR. The shell starts the backend on a random port
   and shows FORGE's own UI in a window.
3. A native webview shell (Tauri and similar). It is smaller, but it means a Rust toolchain and a second
   UI host to maintain, and the pattern is unproven in this portfolio.

**Choice.** Option 2. Its parts:
* `backend/desktop_main.py`, frozen by `backend/forge-backend.spec` from a clean environment, with PyTorch
  excluded (ONNX runtime, ADR-028).
* `desktop/main.cjs`, which manages the backend's lifecycle and the Settings window.
* The installer, built with `electron-builder` (NSIS).
* The models are not bundled; they download on first use, like the Compose image.

**Why.** FORGE's UI ships unchanged: the same React build is served by the frozen backend, so there is one
UI and no forked desktop version. Security, layered on ADR-027:
* each launch gets a random port and a random 256-bit token;
* `/api` refuses requests without the token;
* the shell gives the token only to its own window, as an HttpOnly, SameSite=Strict cookie, so every
  `fetch` and the event stream carry it with no change to the frontend;
* the Gemini key is encrypted with Electron `safeStorage` and passed only in the backend's environment;
* windows use context isolation and the sandbox, Settings exposes exactly three IPC functions, and
  navigation away from FORGE is blocked.

Verified on the packaged app by a script driving it over the DevTools protocol, 11 of 11 checks:
* the UI loads, and the API works from the window but refuses an outside caller (401);
* indexing and search work;
* first run opens Settings, which has no Node access;
* saving a key restarts the backend on a new port with a new token, the key is stored encrypted, and
  removing it works;
* no backend process outlives the app.

**Trade-offs.**
* The installer is 180 MB, and the unpacked app 586 MB, mostly Chromium.
* The models are a further 1.2 GB on first use.
* The installer is not code-signed, so SmartScreen warns.
* Windows only for now (mac builds an unpacked `dir`; untested).
* The first start takes about 15 s.
* Test execution still needs Docker Desktop. Without it, FORGE says so and never runs code on the host.

**Revisit if.** FORGE gets real users (sign the installer; auto-update), or the installer size matters more
than one shared UI (then consider a native webview shell).

---

## ADR-030: The code map is drawn from the index and the event log, with no graph library

**Date.** 2026-12-22

**Context.** The UI was clear but static: Overview led with indexing figures, and a running investigation
showed placeholder lines for up to several minutes. FORGE already stores the two things that would make it
worth watching: the resolved import/call graph, and every file location each tool returned, with times.

**Options.**
1. Add motion and effects to the existing screens. Cheap, but it decorates without explaining anything.
2. A graph library (`react-force-graph`, `d3-force`, Cytoscape). Quick to start, but it adds a dependency,
   layouts differ on every load, and folders, state colours and label placement would still be ours to write.
3. A small canvas map of our own, fed by one new endpoint.

**Choice.** Option 3. `GET /api/repositories/{id}/graph` aggregates resolved imports and calls to
file-to-file edges. `graphLayout.ts` places files (deterministic, no randomness) and `CodeMap.tsx` draws them.
Overview, live runs and replays use the same component; `trace.ts` turns stored events into file states.

**Why.** Every mark on the map is a stored fact, which keeps the product's rule that nothing shown is
invented. The same picture every time lets people remember where things are.

**Trade-offs.**
* Layout, hit testing and labels are our code to maintain (about 800 lines).
* Capped at 400 files, keeping the most connected; the UI says when files are left out.
* Edges are only as complete as resolution: dynamic imports and unresolved calls do not appear.
* A replay runs at a fixed pace per step, not in real time; it shows the real elapsed time beside each step.

**Revisit if.** Repositories over 400 files become the normal case (then show folders first and expand), or
the map needs to be edited rather than read.

---

## ADR-031: Colour names the kind of file and the state of work, and nothing else

**Date.** 2026-12-22

**Context.** The interface used one blue for "indexed", "completed", "cited", links and buttons, and the code
map was grey at rest. Things that differ looked the same.

**Options.**
1. Give every category a hue: folders, the four tasks, languages, evidence sources.
2. Two small vocabularies: kind of file (code, test, doc, config) and state of work.
3. A lighter or brighter theme on the same structure.

**Choice.** Option 2. Kinds of file have one colour each on the map, in lists, on evidence and on citations.
State keeps the tempering scale, which now ends in sea green so "done" no longer looks like "clickable". Code
gets syntax colour from a small tokenizer of our own (`highlight.ts`), so there is no new dependency.

**Why.** Kind of file already drives ranking (ADR on code-first retrieval), so showing it tells the reader what
an answer rests on. The hues were tested, not picked by eye: code, test and doc pass the contrast and
colour-blindness checks in every pair. Four task hues did not (blue and cyan, and violet and rose, come out too
close), so tasks stay as icon and label.

**Trade-offs.**
* The file rules exist twice, in Python and TypeScript. They were compared on all 193 indexed files of three
  repositories with no mismatch, but nothing enforces it in CI.
* The tokenizer is not a parser: it covers Python and C-like languages, and may miscolour unusual syntax. It
  never changes the text.
* On the map, kind colours disappear while a run is shown, so the reader loses them for that time.

**Revisit if.** A fifth kind of file matters, or a language people use reads badly (then take a grammar-based
highlighter as a dependency).

---

## ADR-032: Stopping a run ends it at once and discards the late answer

**Date.** 2026-12-23

**Context.** A run could not be cancelled. A model call can take two minutes, and a call that has been sent
cannot be recalled.

**Options.**
1. Set a flag and let the run end when it next looks. Simple, but Stop could seem dead for two minutes.
2. Run each investigation in its own process and kill it. Immediate, but it needs process management and could
   be killed in the middle of a database write.
3. End the run in the database at once; the worker notices at its next step and throws its result away.

**Choice.** Option 3. `POST /api/investigations/{id}/stop` ends the run with one conditional update
(`WHERE status = 'running'`), and finishing uses the same condition, so whichever comes first wins and the other
changes nothing. The worker checks at every event, before every model call, and during the wait before a retry.

**Why.** The user sees the run end in under half a second, and a late answer can never appear in a run they
stopped. Tokens already used are still recorded.

**Trade-offs.**
* A Gemini call in flight still finishes and is billed, and its worker (one of three) stays busy until then.
  The OpenAI and Anthropic calls are streamed, so those connections close instead.
* "Stopped" is stored as `failed` plus a `stopped_at` time and translated on reading. The status column's CHECK
  constraint could only be widened by rebuilding the table; adding a nullable column cannot lose history, and
  FORGE 0.2.0 can still open the database (it shows such runs as failed).

**Revisit if.** More than a few investigations run at once, so that busy workers matter.

---

## ADR-033: OpenAI and Anthropic beside Gemini, one provider at a time

**Date.** 2026-12-23

**Context.** People who want to use FORGE have OpenAI or Anthropic keys rather than a Gemini key.

**Options.**
1. A multi-provider library (LiteLLM, LangChain). One interface, but a large dependency between FORGE and the
   errors, timeouts and token counts it has to understand.
2. One OpenAI-style client with a changeable address. Covers many services, but not Anthropic's own API fully.
3. Each provider's official SDK behind the existing `LLMClient` protocol, with the shared behaviour in one place.

**Choice.** Option 3, with `openai` and `anthropic` as new dependencies. `StructuredClient` holds retries,
stopping, usage records, validation and the one repair; a provider implements only "send one request" and "what
does this error mean". Defaults: `gpt-6.2-sol` and `claude-sonnet-5-6` (the balanced tier of each);
the model can be changed in Settings, because providers retire models.

**Why.** The rest of FORGE did not change, and a retry, a timeout or a stop behaves the same everywhere.

**Privacy and safety.**
* The provider is chosen explicitly and never guessed from whichever key exists: many machines have keys for
  other tools, and FORGE must not send code to, or bill, an account nobody picked for it.
* Each key goes only to its provider's official address; environment variables cannot redirect it, and the
  desktop app removes other tools' provider variables before it starts the backend.
* OpenAI is asked not to store requests (`store: false`).
* Errors about the key, credit or model are explained in plain words, because the raw text can quote the key.

**Trade-offs.**
* **Quality is measured for Gemini only.** The benchmarks (EVALUATION §7, §7b) say nothing about the other two.
* **No real answer from OpenAI or Anthropic has been seen yet.** The clients are tested with the real SDKs
  against a fake server, the answer formats against the documented rules, and a made-up key is refused by both
  real services as expected.
* Anthropic's optional server-side fallback to another model after a refusal is not used: the result would name
  a model that did not write it. A refusal is reported instead.
* Three SDKs to keep up to date.

**Revisit if.** Someone needs a local or other OpenAI-compatible service (then make the address a setting), or
one provider's results are clearly worse on the benchmark.

