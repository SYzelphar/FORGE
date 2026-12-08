# 12. Interview Preparation

## 12.1 The two-minute version

> *"FORGE is an engineering assistant for unfamiliar codebases. You give it a repository; it parses it with
> Tree-sitter into functions, classes, imports and call sites, chunks code along those syntactic
> boundaries, and builds two indexes: FAISS over bge-small embeddings for meaning and a BM25 index with a
> code-aware tokenizer for exact identifiers. On top sits a LangGraph state machine with three roles: an
> LLM planner that requests tools as structured data, a deterministic researcher that validates and runs
> those read-only tools, and a verifier. The interesting part is verification: the model may only cite
> evidence ids; code then checks every citation exists, every path and line range is real, quoted code is
> really at those lines, and a proposed fix applies exactly once to the file. Only then does an LLM judge
> rate each claim, and unsupported claims trigger bounded re-research or are flagged. For debugging it
> maps stack frames to files before any LLM call and returns fixes as diffs it computed itself; tests are
> generated, validated against the real symbols, and run only in a locked-down Docker container when the
> user approves. I also measured retrieval on 40 labelled questions: dense retrieval won on prose,
> BM25 plus a cross-encoder won on error messages, so the default is a router that uses each where it
> wins — MRR went from 0.63 to 0.76. Then I found tests and docs were taking half the top-5, ranked
> code first, and checked it on a held-out repository I labelled before indexing: 0.72 to 0.87 there,
> while the router's own edge turned out not to generalise."*

Three things to have ready: the verification idea (deterministic before LLM), the measured retrieval
trade-off, and the honest limits (no answer-quality numbers yet; retrieval router tuned on its own eval set).

## 12.2 Architecture

**Q1. Why a monolith and not microservices?**
Single user, one machine, one SQLite file. Every module shares the same indexes and DB, so services
would add serialization and deployment for no scaling gain. Boundaries are enforced in code instead:
routes call services, services call domain packages (ADR-001).
*Follow-up: what would you split first?* Indexing — it is CPU-bound and bursty; I'd put a queue at
`jobs.submit("indexing", …)` and move the pipeline to a worker, since it already takes only an id and an
`AcquireSpec`.

**Q2. Why SQLite through raw `sqlite3`?**
Ten tables, simple joins, one writer. WAL lets the UI read while indexing writes. An ORM would add a
dependency without removing much code (ADR-002). *Follow-up: concurrency limits?* One writer at a time;
indexing writes in one transaction, events are tiny inserts, so contention is low at single-user scale.

**Q3. How does the UI see agent progress?**
Each graph node writes events to `investigation_events`; an SSE endpoint tails that table every 250 ms
and resumes after `Last-Event-ID`. Events survive page reloads and double as an audit trail. Polling a
table is less efficient than pub/sub, which is fine for one user (ADR-015).

**Q4. What happens if the server restarts mid-investigation?**
Jobs live in in-process thread pools, so they die; on startup the lifespan hook marks running
investigations, indexing jobs and test runs as failed with an explanatory message. Nothing hangs.

## 12.3 Retrieval and RAG

**Q5. Why hybrid retrieval?**
Dense retrieval understands paraphrase ("follow redirects" → `resolve_redirects`); BM25 is exact on
identifiers and error strings that an embedding blurs. Measured: dense MRR 0.662 on prose vs 0.332 for BM25,
but 0.237 vs 0.554 on pasted errors.

**Q6. Explain RRF and why not average the scores.**
`Σ 1/(k + rank)` with k = 60. Cosine and BM25 live on different scales, and BM25's range depends on the
query, so averaging needs calibration you don't have. RRF uses ranks only, needs no training, and
rewards agreement. *Follow-up: downside?* It ignores score gaps — a dominant BM25 hit counts like a
marginal one at the same rank.

**Q7. Your evaluation showed hybrid worse than semantic. Why keep BM25?**
Because the average hides the categories: BM25 + reranking is the best stage for exact strings, which
debugging depends on. The fix was routing, not deleting: the `auto` mode uses dense retrieval for prose
and hybrid + rerank when the query has identifiers, quotes or error text.

**Q8. Isn't the router overfitted?**
Yes, partly, and the held-out set showed it. On httpx, which I labelled before indexing, its overall edge
over plain semantic search vanished (0.721 vs 0.730 without code-first). It still won clearly on error
messages, the case it was built for, which is why it stays the default. Its "best everywhere" result
only holds on the set it was designed on. *Follow-up: and code-first?* Its gain held up (+0.144 on unseen
code). But I say plainly that it can't lose on these labels: code-only labels mean demoting tests never
hurts the metric. Its real cost has to come from the answer eval.

**Q9. What does the cross-encoder do that the embedding model can't?**
It reads query and chunk together with full attention between them, so it can judge relevance of this
code to this question; the bi-encoder compresses each side independently into one vector. Cost: one
forward pass per candidate (≈4.7 s for 30 on CPU) — that's why only the top 30 are reranked.
*Follow-up: why did it hurt on prose questions?* It is trained on natural-language passages and promoted
documentation and test chunks, which read like prose, above implementation code.

**Q10. How do you build the LLM context?**
Evidence items with ids (E1…), each with path:lines header and line-numbered code, deduplicated,
capped at 16 items and 28k characters, wrapped in `<repository_evidence>` with the delimiter neutralised.
The ids are the only citable units, which is what makes citations checkable.

**Q11. What happens when retrieval finds nothing relevant?**
The drafter is told to set `insufficient_evidence` and list what's missing; the verifier treats that as a
problem and requests follow-up research if a new call exists; otherwise the final confidence is low and
the UI says what couldn't be verified. The answer evaluation includes 3 unanswerable questions to measure
this (pending a key).

## 12.4 Embeddings

**Q12. Why bge-small-en-v1.5?**
Brief-specified and appropriate: 33M params, 384 dims, runs on CPU, keeps code on the machine. It isn't a
code model; hybrid retrieval and path/symbol prefixes on chunk text compensate (ADR-005).

**Q13. Why prefix chunks with path and symbol name?**
So "auth.py" or "resolve_redirects" in a question matches chunks whose body never mentions those words —
both for BM25 and for the embedding.

**Q14. Why normalize vectors?**
With unit vectors, inner product equals cosine similarity, so `IndexFlatIP` gives cosine ranking with no
extra division.

**Q15. Why exact FAISS search instead of HNSW?**
A few thousand to tens of thousands of vectors: exact search is sub-millisecond, deterministic and loses
no recall. HNSW pays off around hundreds of thousands of vectors (ADR-006).

## 12.5 LangGraph and the agent

**Q16. What is a StateGraph in your code?**
`StateGraph(InvestigationState, context_schema=AgentContext)`: nodes are functions that take the shared
state (a JSON-serialisable TypedDict) and the runtime context, and return partial updates; edges and
conditional edges define control flow; `invoke` runs it with a recursion limit.

**Q17. How is the loop bounded?**
Three ways: the verifier only requests research when rounds remain (`max_research_rounds` = 3), when at
least one follow-up call is new, and LangGraph's `recursion_limit=30`. Test:
`test_unsupported_claims_trigger_bounded_reinvestigation`.

**Q18. Why is the researcher not an LLM agent?**
Tool execution doesn't need judgement once the plan exists; keeping it deterministic makes every call
traceable, repeatable, free, and testable. The LLM spends tokens where judgement matters: planning,
writing, judging.

**Q19. How do you stop the LLM calling dangerous tools?**
It can't call tools at all — it returns `PlannedToolCall` data with an enum tool name; the backend maps it
to that tool's Pydantic args model and validates paths, ranges and identifiers before running a read-only
handler. Rejections are returned as results and counted, not raised.

**Q20. Why structured output instead of native function calling?**
Every LLM step returns a Pydantic-validated object, so code can check it. Keeping execution in my code is
what makes the allowlist enforceable; it also keeps the provider swappable behind one `LLMClient`
protocol (ADR-011).

**Q21. How do you test an LLM workflow deterministically?**
A `ScriptedLLM` implements the same protocol and returns scripted structured outputs built from the real
evidence ids in each prompt. That pins control flow, validation and verification; answer quality is a
separate, real-model evaluation (ADR-021).

## 12.6 Tree-sitter and parsing

**Q22. Why Tree-sitter rather than regex or Python's `ast`?**
Regex can't find where a function ends; `ast` is Python-only and fails on syntax errors. Tree-sitter gives
one API across languages, exact positions, and still parses broken files (ADR-003). I do use `ast` for
Python-specific rules and for validating generated tests.

**Q23. How do you resolve calls without types?**
By name, in a fixed preference order — own class for `self.x()`, unique match in the same file, unique
match in an imported file, unique repo-wide match for bare calls — and leave anything ambiguous
unresolved. 1,072 of 2,590 calls resolved on requests. *Follow-up: failure mode?* Two classes with the
same method name in imported files: we refuse to guess, so recall drops rather than precision.

**Q24. Why chunk by syntax?**
A function is the unit developers ask about; whole-function chunks give precise citations and complete
logic. Large classes split into header + methods; oversized units window with overlap keeping true lines.

## 12.7 Debugging and analysis

**Q25. Walk through a debugging run.**
Stack frames → repo paths by longest suffix match, before any LLM call; seed reads around each frame;
planner adds calls; researcher traces callers of the failing function; drafter proposes ranked root causes
and snippet edits; verifier checks edits apply exactly once and judges hypotheses; finalizer computes the
diff-based impact (callers + importers). Chapter 7 shows a real trace.

**Q26. Why not let the model write the diff?**
Model-written diffs often have wrong line numbers or context. The model gives `original_code` →
`replacement_code`; I require the original to occur exactly once, then `difflib` produces the diff. Any diff
shown is guaranteed to apply to the indexed file (ADR-013).

**Q27. How do you separate evidence from hypotheses?**
Claims carry a kind (fact, inference, hypothesis) and evidence ids; root causes are judged as hypotheses
with likelihoods; computed artefacts (frames, diffs, affected files) are labelled as computed;
unverified claims are listed separately; confidence is computed from verdicts and checks.

## 12.8 Security

**Q28. How do you handle prompt injection in a README?**
Fence repository text as untrusted data and neutralise the delimiter; system rules; no capability to act
(read-only tools, no shell, execution needs a user click); backend validation of every tool call;
verification of every citation. It reduces influence on wording and eliminates influence on actions.

**Q29. What stops Zip Slip and zip bombs?**
All entry names validated before writing (no absolute, drive or `..`), resolved path must stay inside the
destination, symlinks skipped, entry count, compression ratio and actual-bytes-written limits.

**Q30. Why is Docker the only execution path?**
Because tests execute repository code. Docker with no network, read-only mounts, cap-drop ALL,
no-new-privileges, non-root and limits is the strongest isolation on a laptop. A subprocess fallback would
be convenient and unsafe; FORGE returns 503 instead. *Follow-up: how do you know the flags work?*
`verify_sandbox.py` runs escape attempts through the real execution path (10/10 blocked) and a negative
control without the hardening (7/10 then fail), so the probe is shown to be able to fail. *Is Docker
enough?* No — containers share the kernel; gVisor or microVMs are next.

**Q31. How do you stop SSRF via Git URLs?**
https only, host allowlist, no credentials or ports, `protocol.allow=never` except https, redirects off,
URL after `--`.

## 12.9 Evaluation

**Q32. What metrics, and why those?**
Hit@K (did we find it), Recall@K (did we find all of it), Precision@K (how much noise), MRR (how high) —
plus latency. Relevance is line-overlap with labelled `(path, symbol)` locations resolved through the
symbol table, so labels survive chunking changes.

**Q33. What's wrong with your evaluation?**
Two Python repos and 74 questions, all written by me; strict labels that ignore useful tests/docs (which also
means code-first can't lose on them); CPU-only latency; no answer-quality numbers yet. Each is listed in
EVALUATION §5 with what would fix it.

**Q34. How will you evaluate answer quality?**
`evaluate_answers.py`: same questions, direct-RAG baseline vs workflow; grounded citations against labels,
citation precision, judge-supported rate, deterministic check errors, unanswerable acknowledgement, tool-call
validity, rounds, tokens, latency. Bias to report: judge and writer share a model family.

## 12.10 Trade-offs and hard follow-ups

**Q35. What would you change with more time?**
Run the answer eval; a TypeScript held-out set; relevance floor; code-specific models behind the existing
protocols; incremental indexing via the stored file hashes; LSP/SCIP references; reproduce-then-verify for
fixes in the sandbox (Chapter 11).

**Q36. What's the most interesting thing you learned building it?**
That "use a reranker" isn't a free improvement: measured per query type, the cross-encoder was the best
stage for error strings and the worst for prose questions on code — and the fix was routing by query shape.
Second: a real trace showed the loop wasting a round on repeated tool calls; the fix was one condition and
a test. Third: generated tests that all passed were worthless. They had copied the planted bug into their
expected values, so the oracle now comes from the contract (ADR-023).

**Hard follow-ups to rehearse:** "Prove the verifier reduces hallucinations" (not yet measured — here's the
script and metric); "Why trust an LLM judge?" (deterministic checks first; judge only for semantic support;
same-family bias acknowledged); "What if the repository is 2 GB?" (limits refuse it; incremental indexing
and approximate FAISS are the path); "What breaks first under load?" (CPU-bound embedding and reranking in
the API process, then SQLite's single writer).
