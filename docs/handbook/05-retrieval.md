# 5. Embeddings and Retrieval

## 5.1 What embeddings are

An embedding model maps text to a fixed-length vector so that texts with similar meaning land close
together. FORGE uses **BAAI/bge-small-en-v1.5**: a 33M-parameter BERT-style encoder producing 384-dimensional
vectors. It reads at most 512 tokens. Tokens go through 12 transformer layers, and the output at the
`[CLS]` position is taken as the sentence vector. FORGE then normalises it to unit length. The model was
trained contrastively: pairs of (query, relevant passage) are pulled together and other passages in the
batch are pushed apart. Its model card asks for an instruction prefix on short **queries only**, so
`embed_query` prepends *"Represent this sentence for searching relevant passages: "* and documents are
embedded as they are (`retrieval/models_runtime.py`).

**Code → vector.** Each chunk's search text (`path`, `kind qualified.name`, code) is embedded in batches of
32 at indexing time. Questions are embedded at query time, which takes about 10 ms on CPU once loaded.

## 5.2 Cosine similarity and FAISS

For a query vector *q* and document vector *d*:

    cos(q, d) = (q · d) / (‖q‖ ‖d‖)

Because FORGE stores unit vectors (‖q‖ = ‖d‖ = 1), cosine similarity is just the dot product. That is why
the index is `faiss.IndexFlatIP` (inner product). FAISS ("Facebook AI Similarity Search") is a C++ library
for vector search. *Flat* means exact search: the query is compared with every stored vector using SIMD
instructions. With a few thousand 384-dim vectors that costs well under a millisecond (measured semantic
search: 0.1–0.3 ms; the whole semantic query is about 14 ms including embedding). Approximate structures
(IVF clustering, HNSW graphs) trade recall for speed and only pay off at hundreds of thousands of vectors
(ADR-006). Row *i* of the index maps to `chunk_ids[i]`, stored next to it.

## 5.3 BM25

Embeddings blur exact tokens: `HTTPAdapter.send` and `BaseAdapter.send` look alike to a sentence model.
BM25 is a probabilistic keyword ranking function. For a query *Q* with terms *q₁…qₙ* and a document *D*:

    score(D, Q) = Σᵢ wᵢ · IDF(qᵢ) · f(qᵢ, D) · (k₁ + 1) / ( f(qᵢ, D) + k₁ · (1 − b + b · |D| / avgdl) )

    IDF(q) = ln( (N − n(q) + 0.5) / (n(q) + 0.5) + 1 )

* **f(q, D)**, term frequency, saturates through *k₁* = 1.5: the tenth occurrence adds little.
* **|D| / avgdl**: longer documents are normalised down by *b* = 0.75, so a 300-line chunk does not win just
  by containing more words.
* **IDF**: a term in 2 of 694 chunks (`resolve_redirects`) weighs far more than one in 600 (`self`). The +1
  inside the logarithm (Lucene's form) keeps IDF positive.
* **wᵢ**: FORGE's per-term query weight. Tokens that come from identifiers in the question get 2.0.

FORGE implements this in about 100 lines (`retrieval/bm25.py`, ADR-007), and a unit test checks it against a
hand-computed score. The **code-aware tokenizer** (`retrieval/tokenizer.py`) emits each identifier whole and
split: `HTTPAdapter.send` → `httpadapter, http, adapter, send`; `resolve_redirects` →
`resolve_redirect, resolve, redirect`. A light plural stemmer applies to both documents and queries, and
only English function words are stopwords (`get`, `find` and `set` stay searchable; an early version that
dropped them was caught by a unit test).

## 5.4 Hybrid retrieval and Reciprocal Rank Fusion

Cosine scores (about 0.6–0.9) and BM25 scores (0–30+) are not on comparable scales. RRF fuses **ranks**
instead:

    RRF(d) = Σ over retrievers r of  1 / (k + rank_r(d)),   k = 60

Being first in one list is worth 1/61 ≈ 0.0164; being third in both is worth 2/63 ≈ 0.0317, so agreement
beats a single strong vote. After fusion, chunks are hydrated from SQLite, and **near-duplicates** are dropped:
a candidate goes if more than half of its lines are already covered by a better-ranked candidate from the
same file (an overlapping window, or a method inside an already-retrieved class).

## 5.5 Reranking with a cross-encoder

A *bi-encoder* (the embedding model) encodes query and document separately. A **cross-encoder** reads them
together, `[CLS] query [SEP] document [SEP]`, so attention runs across both and it can judge whether *this*
code answers *this* question. FORGE reranks the top 30 fused candidates with **bge-reranker-base** (an
XLM-RoBERTa-base classifier) and applies a sigmoid to the logit to get a 0–1 relevance score. It is far more
precise per pair, but runs one forward pass per candidate: about 4.7 s for 30 pairs on this CPU.

## 5.6 What the measurements changed: the `auto` router

The evaluation (Chapter 10) showed that dense retrieval wins on prose questions, while BM25 plus the
cross-encoder win on pasted error messages. The prose-trained reranker pushes documentation and tests
above implementation code for prose questions. So `resolve_mode` routes **exact-term queries**
(identifiers, quoted strings, `…Error` / `Exception` / tracebacks) to hybrid + rerank and everything else
to dense retrieval (ADR-019). Measured result on `requests`: MRR@10 0.755 against 0.630 for hybrid +
rerank everywhere. On the held-out httpx set the overall edge did not hold. The router still wins
clearly on error messages, the case it was built for.

**Code first (ADR-024).** The same evaluation showed tests and docs taking 48% of the top-5 on both
repositories, because they restate behaviour in plainer words than the code. `source_roles.code_first`
ranks implementation code before tests and docs over the whole candidate list, before the top-k cut,
unless the query asks for tests, docs or examples. It has no weight to tune. Auto's MRR@10 rose from 0.755
to 0.883 on `requests` and from 0.721 to 0.865 on the held-out set. Because the labels mark code only,
this metric cannot show the rule's cost: tests reach the agent later or not at all. The answer
evaluation has to measure that.

## 5.7 Context construction for the LLM

`retrieval/context.py` turns hits and tool results into **Evidence** items with stable ids. Each is
rendered with a header and a line number on every code line:

    [E3] src/requests/auth.py:25-66 (function _basic_auth_str) — via search_code
       25 | def _basic_auth_str(username, password):
       26 |     """Returns a Basic Auth string."""

Items are merged without near-duplicates (capped at 16), rendered within a 28,000-character budget (long
items fall back to their first 30 lines; omissions are announced), and wrapped in
`<repository_evidence>` delimiters. Any occurrence of the delimiter inside repository text is neutralised,
so a file cannot close the block early. The ids are the **only** things the LLM may cite; source attribution
is the id → path:lines mapping, which the verifier checks.
