"""The retrieval pipeline (Module 2).

    query ─▶ preprocess ─┬─▶ embed ─▶ FAISS top-50 ───┐
                         └─▶ tokens ─▶ BM25 top-50 ───┴─▶ RRF fuse ─▶ hydrate ─▶ dedup ─▶ rerank top-30 ─▶ top-k

Modes (all evaluated on the same index, see docs/EVALUATION.md):
    semantic       FAISS only
    keyword        BM25 only
    hybrid         RRF(FAISS, BM25)
    hybrid_rerank  RRF + cross-encoder reranking
    auto           query-adaptive router (the agent's default): hybrid_rerank when the query names
                   something exact (identifier, quoted string, error text), semantic otherwise.
                   WHY: measured — dense retrieval wins on prose questions, while BM25 + reranking win
                   on exact error strings and identifiers.
Every hit carries the scores from every stage that saw it, plus its source location.
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from app.core.config import get_settings
from app.models import repository_store as store
from app.models.database import transaction
from app.retrieval import vector_index
from app.retrieval.fusion import deduplicate_overlaps, reciprocal_rank_fusion
from app.retrieval.index_store import load_repo_index
from app.retrieval.source_roles import code_first
from app.retrieval.models_runtime import get_embedder, get_reranker
from app.retrieval.query import ProcessedQuery, preprocess_query


class RetrievalMode(StrEnum):
    SEMANTIC = "semantic"
    KEYWORD = "keyword"
    HYBRID = "hybrid"
    HYBRID_RERANK = "hybrid_rerank"
    AUTO = "auto"


def resolve_mode(mode: RetrievalMode, processed: ProcessedQuery) -> RetrievalMode:
    if mode != RetrievalMode.AUTO:
        return mode
    return RetrievalMode.HYBRID_RERANK if processed.has_exact_terms else RetrievalMode.SEMANTIC


@dataclass
class SearchHit:
    chunk_id: int
    path: str
    language: str
    start_line: int
    end_line: int
    chunk_type: str
    symbol: str | None
    symbol_kind: str | None
    content: str
    score: float
    score_type: str
    retrievers: list[str] = field(default_factory=list)
    semantic_score: float | None = None
    semantic_rank: int | None = None
    bm25_score: float | None = None
    bm25_rank: int | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def rerank_text(self) -> str:
        header = self.path + (f"\n{self.symbol_kind} {self.symbol}" if self.symbol else "")
        return f"{header}\n{self.content}"


@dataclass
class SearchOutcome:
    query: ProcessedQuery
    mode: RetrievalMode  # as requested
    resolved_mode: RetrievalMode  # what actually ran (differs only for AUTO)
    hits: list[SearchHit]
    timings_ms: dict[str, float]
    candidates_considered: int


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 2)


def search_repository(repo_id: str, query: str, requested_mode: RetrievalMode, top_k: int) -> SearchOutcome:
    settings = get_settings()
    started = time.perf_counter()
    timings: dict[str, float] = {}
    index = load_repo_index(repo_id)
    processed = preprocess_query(query)
    mode = resolve_mode(requested_mode, processed)
    pool = settings.retrieval_candidates

    semantic: list[tuple[int, float]] = []  # (chunk_id, cosine)
    keyword: list[tuple[int, float]] = []  # (chunk_id, bm25)

    if mode != RetrievalMode.KEYWORD:
        t = time.perf_counter()
        query_vector = get_embedder().embed_query(processed.text)
        timings["embed_query"] = _ms(t)
        t = time.perf_counter()
        semantic = [(index.chunk_ids[row], score) for row, score in vector_index.search(index.vectors, query_vector, pool)]
        timings["semantic_search"] = _ms(t)

    if mode != RetrievalMode.SEMANTIC:
        t = time.perf_counter()
        keyword = [(index.chunk_ids[doc], score) for doc, score in index.bm25.top_k(processed.bm25_weights, pool)]
        timings["keyword_search"] = _ms(t)

    semantic_info = {cid: (rank, score) for rank, (cid, score) in enumerate(semantic, start=1)}
    keyword_info = {cid: (rank, score) for rank, (cid, score) in enumerate(keyword, start=1)}

    t = time.perf_counter()
    if mode == RetrievalMode.SEMANTIC:
        ordered = [(cid, score) for cid, score in semantic]
        score_type = "cosine"
    elif mode == RetrievalMode.KEYWORD:
        ordered = [(cid, score) for cid, score in keyword]
        score_type = "bm25"
    else:
        weights = None
        if settings.fusion_query_aware and not processed.has_exact_terms:
            # WHY: on prose questions BM25 mostly matches docs/tests that share English words with the
            # question; halving its vote keeps it as a tie-breaker (measured in docs/EVALUATION.md).
            weights = {"semantic": 1.0, "keyword": settings.keyword_weight_prose}
        fused = reciprocal_rank_fusion(
            {"semantic": [cid for cid, _ in semantic], "keyword": [cid for cid, _ in keyword]},
            k=settings.rrf_k,
            weights=weights,
        )
        ordered = [(cid, score) for cid, score, _ranks in fused]
        score_type = "rrf"
    timings["fusion"] = _ms(t)

    # Hydrate the best candidates with their code and location.
    t = time.perf_counter()
    candidate_ids = [cid for cid, _ in ordered[: pool * 2]]
    with transaction() as conn:
        rows = store.get_chunks_by_ids(conn, candidate_ids)
    hits: list[SearchHit] = []
    for cid, score in ordered[: pool * 2]:
        row = rows.get(cid)
        if row is None:
            continue
        hit = SearchHit(
            chunk_id=cid,
            path=row["path"],
            language=row["language"],
            start_line=row["start_line"],
            end_line=row["end_line"],
            chunk_type=row["chunk_type"],
            symbol=row["symbol"],
            symbol_kind=row["symbol_kind"],
            content=row["content"],
            score=float(score),
            score_type=score_type,
        )
        if cid in semantic_info:
            hit.semantic_rank, hit.semantic_score = semantic_info[cid]
            hit.retrievers.append("semantic")
        if cid in keyword_info:
            hit.bm25_rank, hit.bm25_score = keyword_info[cid]
            hit.retrievers.append("keyword")
        if score_type == "rrf":
            hit.rrf_score = float(score)
        hits.append(hit)
    timings["hydrate"] = _ms(t)

    t = time.perf_counter()
    deduped_dicts = deduplicate_overlaps([{"path": h.path, "start_line": h.start_line, "end_line": h.end_line, "hit": h} for h in hits])
    hits = [d["hit"] for d in deduped_dicts]
    timings["dedup"] = _ms(t)
    considered = len(hits)

    if mode == RetrievalMode.HYBRID_RERANK and hits:
        t = time.perf_counter()
        to_rerank = hits[: settings.rerank_candidates]
        scores = get_reranker().score(processed.text, [h.rerank_text() for h in to_rerank])
        for hit, rerank_score in zip(to_rerank, scores, strict=True):
            hit.rerank_score = rerank_score
            hit.score = rerank_score
            hit.score_type = "rerank"
        reranked = sorted(to_rerank, key=lambda h: -h.score)
        if settings.rerank_fusion:
            # Combine the first-stage order (to_rerank is in RRF order) with the reranker's order.
            fused = reciprocal_rank_fusion(
                {"first_stage": [h.chunk_id for h in to_rerank], "rerank": [h.chunk_id for h in reranked]},
                k=settings.rrf_k,
            )
            by_id = {h.chunk_id: h for h in to_rerank}
            reranked = []
            for cid, score, _ranks in fused:
                by_id[cid].score = score
                by_id[cid].score_type = "rerank_rrf"
                reranked.append(by_id[cid])
        hits = reranked
        timings["rerank"] = _ms(t)

    if settings.retrieval_code_first:
        # Must run on the full candidate list, before the top-k cut, so code ranked below k can surface.
        t = time.perf_counter()
        hits = code_first(hits, processed.text)
        timings["code_first"] = _ms(t)

    timings["total"] = _ms(started)
    return SearchOutcome(processed, requested_mode, mode, hits[:top_k], timings, considered)
