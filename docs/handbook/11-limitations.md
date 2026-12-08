# 11. Limitations and Future Improvements

## 11.1 Known limitations (as built)

| Area | Limitation | Consequence |
|---|---|---|
| Languages | Tree-sitter extraction for Python, JS, TS/TSX only | Other languages are text windows: no symbols, calls or imports |
| Relationships | Name-based call resolution, no types | `obj.save()` may link to the wrong `save`; ambiguity stays unresolved, so recall is partial (1,072 of 2,590 calls on requests) |
| Retrieval | General-purpose English embedder and reranker | Weaker on code semantics; the reranker penalises implementation code on prose questions (hence `auto`) |
| Retrieval | No relevance floor; `search_code` always returns its top k | Small repositories pad evidence with weakly related chunks (seen in Chapter 7) |
| Chunking | Embedding reads 512 tokens | Long functions are represented by their first window in the vector index |
| Indexing | Full rebuild only | Re-indexing a large repository repeats all embedding work |
| Jobs | Thread pools inside the API process | Restarting the backend fails in-flight jobs (they are marked failed) |
| Evaluation | Two Python repositories, 74 questions, one author; labels mark implementation code only | The router's overall edge did not hold on the held-out set; code-first's cost (fewer tests in evidence) is invisible to these metrics |
| Answer quality | Not measured yet (free tier: 20 requests/day and 5/minute per model vs ~100 needed; Google capacity errors on 2026-12-08) | The harness resumes across days and keeps API failures out of the scores; one live smoke test passed |
| Execution | Docker required; containers share the host kernel; verified live on Docker Desktop (WSL2) only | No gVisor/microVM layer; memory and fork bombs were not run deliberately (limits read from the cgroup) |
| Test oracles | Expected values are the model's reading of the docstring and callers | A vague or wrong contract yields wrong expectations; the `suspected_bugs` explanation can be wrong (seen live, ADR-023) |
| Tests | Generation and execution for Python targets only | JS/TS tests are not generated |

## 11.2 Realistic next steps, in priority order

1. **Run the answer evaluation** with a Gemini key and publish baseline-vs-workflow numbers (grounding,
   citation precision, unanswerable acknowledgement, cost). This is the biggest open claim.
2. **A TypeScript held-out set.** The Python held-out set (httpx) is done. A TypeScript repository would
   also exercise the JS/TS extractor, which no retrieval evaluation covers yet.
3. **Relevance floor and explicit scope**: stop padding with low-similarity hits; let the planner ask
   for `scope=code|tests|docs` instead of relying on code-first plus keyword exemptions.
4. **Code-specialised models** behind the existing `Embedder` / `Reranker` protocols (e.g. a code
   embedding model and a code-trained reranker), measured with the same script.
5. **Incremental indexing**: hash files (`files.sha256` is already stored) and re-embed only changed
   chunks, using a FAISS `IndexIDMap` for deletions.
6. **Better cross-file analysis**: SCIP / LSP indexes for typed references, so call graphs and impact
   analysis become precise rather than name-based.
7. **Pull-request integration**: review a diff (changed hunks as the review target, impact analysis over
   the call graph) and post findings as review comments; GitHub App authentication.
8. **More sophisticated debugging**: run the failing test in the sandbox to reproduce, then re-run after
   applying the proposed diff in a throwaway copy, so "the fix works" becomes a measured fact.
9. **Stronger isolation**: gVisor (`--runtime=runsc`) or Firecracker microVMs for execution.
10. **Durable jobs**: a persistent queue only when multi-user or long jobs require it (ADR-015).
