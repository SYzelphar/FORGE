# FORGE — Architecture

FORGE is a modular monolith (ADR-001): a React single-page app talks to one FastAPI process. Inside that
process, packages with one job each handle ingestion, parsing, retrieval, the agent workflow, tools, the
LLM client, sandboxed execution and storage. Runtime data lives in `data/` (SQLite database, repository
snapshots, search indexes, sandbox workspaces).

## 1. Components

```
Browser ── React SPA (frontend/src) ──HTTP JSON + Server-Sent Events──┐
                                                                      ▼
backend/app/api/routes.py      validate input (schemas/requests.py) → call one service → shape output
backend/app/services/          repository_service · investigation_service · execution_service · jobs
     │
     ├── ingestion/   archive.py (safe ZIP) · git_clone.py (hardened clone) · file_filter.py · pipeline.py
     ├── parsing/     languages.py · treesitter_parser.py · chunker.py · import_resolver.py · python_analysis.py
     ├── retrieval/   tokenizer · bm25 · models_runtime (bge embed/rerank on ONNX Runtime) · vector_index (FAISS) · fusion
     │                query · hybrid (5 modes) · index_store · context (Evidence, LLM context)
     ├── agents/      state · graph (StateGraph) · nodes · tasks/{ask,debug,review,testgen} · verification
     │                stacktrace · edits (snippet → diff) · impact (call/import graph)
     ├── tools/       schemas (allowlisted args) · registry (validate + execute) · repo_tools (read-only)
     ├── llm/         client (protocol, shared retries/stop/validation, Gemini) · openai_client · anthropic_client · prompts
     ├── execution/   docker_runner (fixed docker run flags) · sandbox (pytest / deps) · junit
     └── models/      database (schema) · repository_store · investigation_store       → data/forge.db
```

| Package | Responsibility | Key entry points |
|---|---|---|
| `api` | HTTP surface, error envelope | `routes.py`, `main.py` |
| `services` | Business logic, background jobs | `start_investigation`, `create_from_upload`, `run_generated_test` |
| `ingestion` | Acquire and filter a repository, run the indexing pipeline | `pipeline.run_indexing` |
| `parsing` | Symbols, imports, calls, chunks; Python AST rules | `parse_source`, `build_chunks` |
| `retrieval` | Embeddings, FAISS, BM25, fusion, rerank, evidence context | `hybrid.search_repository` |
| `agents` | LangGraph investigation and deterministic verification | `graph.run_graph`, `nodes.*` |
| `tools` | The only actions the LLM can request | `registry.execute_tool` |
| `llm` | Gemini, OpenAI or Anthropic behind the `LLMClient` protocol (ADR-033) | `StructuredClient.generate_structured` |
| `execution` | Docker-isolated pytest runs | `sandbox.run_pytest` |
| `models` | SQLite schema and data access (stdlib `sqlite3`) | `database.transaction` |

## 2. Repository ingestion flow

```
POST /api/repositories/upload (multipart) or /git (JSON)
  → repository_service: stream upload to data/uploads with a size cap, or validate the Git URL
    (https + host allowlist) → row status=pending → jobs.submit("indexing", run_indexing)
run_indexing (background thread, progress written to the repositories row):
  acquire   safe_extract_zip (zip-slip, symlinks, bombs, excluded dirs) | git clone --depth 1 (hardened)
  scan      file_filter.scan_repository: excluded dirs → .gitignore → excluded files → language
            → size → binary/UTF-8 → minified → file limit, every skip counted by reason
  parse     tree-sitter per file → symbols (line ranges), imports, call sites
  chunk     syntax-aware chunks (function / method / class / header / module / text windows)
  store     one SQLite transaction: files, symbols, chunks, imports (resolved to files),
            calls (resolved to symbols by name, see pipeline.resolve_call)
  embed     bge-small over "path + symbol + code" for each chunk (batches, progress)
  index     FAISS IndexFlatIP + BM25 inverted index → data/indexes/<id>/ (atomic swap)
  ready     stats_json: counts, languages, chunk types, skip reasons, timings
```

## 3. Query and retrieval flow

```
query → preprocess_query: normalise; extract identifiers / quoted / error text; BM25 term weights
      → resolve_mode(auto): exact terms → hybrid_rerank, otherwise → semantic
      → FAISS top-50 (cosine)  and/or  BM25 top-50
      → RRF fusion (k=60) → hydrate chunks from SQLite → drop >50%-overlapping duplicates
      → [rerank top-30 with bge-reranker-base]
      → code-first: stable partition, implementation before tests/docs, skipped when the query asks
        for tests, docs or examples (ADR-024; FORGE_RETRIEVAL_CODE_FIRST, on by default)
      → top-k SearchHits with every stage's score
```

## 4. Agent workflow (LangGraph)

```
START → intake → planner → researcher → drafter → verifier ─┬─→ finalizer → END
                               ▲                            │
                               └──── follow-up research ────┘ (needs_more_research and rounds left)
any node that sets state["error"] → finalizer
```

| Node | Kind | Reads | Writes |
|---|---|---|---|
| intake | deterministic | request | signals (stack frames, AST findings, test target), seed evidence, seed calls |
| planner | LLM → `PlanOutput` (ask: deterministic fast path, one direct search, no LLM call; ADR-025) | request, signals | plan, pending tool calls (seed + planned, deduplicated, capped) |
| researcher | deterministic | pending calls | evidence (E1…En, merged, capped), executed calls (ok/rejected), round + 1 |
| drafter | LLM → task schema | evidence context, earlier verifier issues | draft |
| verifier | deterministic + LLM judge | draft, evidence, repository facts | issues, verdicts, follow-up calls, `needs_more_research` |
| finalizer | deterministic | everything | final result: task sections, claims with verdicts, unverified claims, confidence, evidence |

Shared state is a JSON-serialisable `TypedDict` (`agents/state.py`). Live objects (LLM client, tool
context, event sink, usage tracker) travel in LangGraph's runtime context, not in state. Termination is
bounded by `FORGE_MAX_RESEARCH_ROUNDS` (default 3) and `recursion_limit=30`.

Task profiles (`agents/tasks/*`) supply the task-specific parts: intake, output schema, instructions,
claims to judge, deterministic checks and result sections.

| Task | Intake signals | Task-specific verification | Result |
|---|---|---|---|
| ask | none | citations, paths, identifiers | answer markdown, claims |
| debug | stack frames mapped to repo files, exception, identifiers; seed reads at each frame | edits apply exactly once, then difflib produces the diff | root causes, verified diffs, rejected edits, affected files (call/import graph) |
| review | target code as evidence; Python AST rule findings | quoted code must be at the cited lines | confirmed findings (AST rules, or quote + judge) vs potential risks |
| testgen | target symbol, import path computed from layout | generated code parses, has tests, imports only real names | test file (stored, editable), validation, suspected bugs (code vs contract), "not run" status |

## 5. Frontend–backend communication

* JSON over HTTP; every error has the shape `{"error": {"code", "message", "details"}}`.
* Indexing progress: the client polls `GET /api/repositories` (every 1.5 s while anything is indexing).
* Agent activity: `GET /api/investigations/{id}/events` is a Server-Sent Events stream that tails the
  `investigation_events` table and resumes after `Last-Event-ID`. Events are written by the graph nodes
  themselves, so the UI shows real steps, not an animation.
* Test runs: the client polls `GET /api/test-runs/{id}` until the run reaches a terminal state.

## 6. API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health`, `/api/system/status`, `/api/sandbox/status` | Liveness, configuration, LLM/Docker availability |
| POST | `/api/repositories/upload`, `/api/repositories/git` | Add a repository (202, indexed in the background) |
| GET / DELETE | `/api/repositories`, `/api/repositories/{id}` | List, details (status, progress, stats), delete |
| POST | `/api/repositories/{id}/reindex` | Re-run the pipeline on the stored snapshot |
| GET | `/api/repositories/{id}/tree`, `/file?path=`, `/symbols?q=` | Structure, file content with symbols and imports, symbol search |
| GET | `/api/repositories/{id}/graph` | Files with the resolved imports and calls between them, for the code map (at most 400 files, the most connected first) |
| POST | `/api/repositories/{id}/search` | Retrieval in any mode, with per-stage scores and timings |
| POST / GET | `/api/repositories/{id}/investigations` | Start ask / debug / review / testgen; history |
| GET | `/api/investigations/{id}`, `/events` | Result + events; SSE stream |
| POST | `/api/investigations/{id}/stop` | End a running investigation now; a finished one is returned unchanged (ADR-032) |
| GET / PUT / POST | `/api/generated-tests/{id}`, `/run` | View, edit (re-validated), run in the sandbox |
| POST / GET | `/api/repositories/{id}/test-runs`, `/sandbox/prepare`, `/api/test-runs/{id}` | Existing tests, opt-in dependency install, run status |

## 7. Data model (SQLite)

`repositories` 1─* `files` 1─* `symbols` (self-referencing `parent_id`), `chunks` (→ symbol),
`imports` (→ resolved file), `calls` (caller symbol → resolved symbol); `repositories` 1─* `investigations`
1─* `investigation_events`; `generated_tests`; `test_runs`. All line numbers are 1-based and inclusive.

## 8. Security model

| Threat | Control | Where |
|---|---|---|
| Other websites in the user's browser (DNS rebinding, cross-site form posts) | only `Host` names of this machine are answered; POST/PUT/PATCH/DELETE from a foreign `Origin` (or `null`) are refused; CORS still blocks reading replies | `core/request_guard.py` (ADR-027) |
| Path traversal (API, tools) | normalise to a relative POSIX path, reject `..`, absolute paths and drives; resolve inside the root; only indexed files are readable | `core/paths.py`, `tools/repo_tools._read_lines` |
| Zip slip, symlinks, zip bombs | validate every entry before writing; skip symlinks; entry, size and ratio limits on bytes actually written | `ingestion/archive.py` |
| SSRF, local file reads via Git | https only, host allowlist, no credentials or ports, `protocol.allow=never`, no redirects, timeout | `ingestion/git_clone.py` |
| Prompt injection from repository content | evidence fenced as untrusted data with the delimiter neutralised; system prompt rules; structured output only; no shell tool; allowlisted read-only tools validated by the backend; claims verified | `retrieval/context.py`, `llm/prompts.py`, `tools/registry.py` |
| Hallucinated references | deterministic citation, path, line-range, quote and edit checks plus the LLM judge; bounded re-research; confidence computed, not self-reported | `agents/verification.py`, `agents/nodes.verifier` |
| Untrusted code execution | Docker only, run only on user action; `--network none`, memory/CPU/PID limits, read-only root and repository, cap-drop ALL, no-new-privileges, non-root, timeout with kill; no unsandboxed fallback | `execution/docker_runner.py` |
| Malicious dependencies | opt-in install step; plain PyPI requirement names only; wheels only (`--only-binary=:all:`) | `execution/sandbox.py` |
| Secret leakage | API key as `SecretStr`, `.env` git-ignored, never logged or sent to the browser; `.dockerignore` is an allowlist, so `.env` never enters an image | `core/config.py`, `.dockerignore` |
| Other programs on the machine (desktop app) | per-launch random port and 256-bit token; `/api` requires the token, which the shell gives only to its own window as an HttpOnly, SameSite=Strict cookie; the key is encrypted with Electron `safeStorage`; windows run sandboxed with context isolation and cannot navigate away | `core/request_guard.py`, `desktop/main.cjs` (ADR-029) |
| Container launch (Compose) | port published on `127.0.0.1` only; app runs as a non-root user; no Docker CLI or socket unless `compose.sandbox.yaml` is added (ADR-026) | `compose.yaml`, `Dockerfile` |

**Remaining limitations:** containers share the host kernel; the LLM judge shares the writer's blind
spots; name-based call resolution can link the wrong function of the same name; the Git host
allowlist trusts those hosts' content (which is still treated as untrusted data); there is no
authentication (FORGE is a single-user local tool and binds to 127.0.0.1). With `compose.sandbox.yaml`
the app container holds the host's Docker socket, so a bug in FORGE would reach the host's Docker.

## 9. Known limitations

* Parsed languages: Python, JavaScript, TypeScript/TSX. Other files are indexed as text windows.
* No incremental indexing: re-indexing rebuilds everything.
* Background jobs live in the process and are marked failed after a restart.
* Test generation and execution support Python targets only.
* The answer evaluation covers 13 lookup questions on one model; on them the workflow matches a
  direct-RAG baseline rather than beating it (`EVALUATION.md` §7). With the ask fast path, questions about
  flow or impact rely on the verifier, not the planner, to request caller and dependency tracing (ADR-025).
* The debugging evaluation is 10 injected one-line bugs in one library (`EVALUATION.md` §7b). The workflow
  fixed 9, a direct-RAG baseline 4. A bug two calls below the failing function, with no exception to trace,
  defeated both.
