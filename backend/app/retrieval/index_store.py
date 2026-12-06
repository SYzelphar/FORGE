"""On-disk per-repository search indexes and an in-memory cache of loaded ones.

Layout: data/indexes/<repo_id>/
    vectors.faiss   FAISS IndexFlatIP, row i = chunk_ids[i]
    chunk_ids.json  row -> chunks.id (also BM25 document id -> chunks.id)
    bm25.json       inverted index
    manifest.json   embedding model, dimension, counts, build time
A new index is written to a temporary directory and swapped in only when complete, so a failed
re-index never leaves a half-written index behind.
"""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import faiss

from app.core.config import get_settings
from app.core.errors import NotFoundError
from app.ingestion.archive import remove_tree
from app.retrieval.bm25 import BM25Index
from app.retrieval.vector_index import load_index, save_index


@dataclass
class RepoIndex:
    repo_id: str
    vectors: faiss.Index
    chunk_ids: list[int]
    bm25: BM25Index
    manifest: dict[str, Any]


_cache: dict[str, RepoIndex] = {}
_cache_lock = threading.Lock()


def index_dir(repo_id: str) -> Path:
    return get_settings().indexes_dir / repo_id


def save_repo_index(
    repo_id: str, vectors: faiss.Index, chunk_ids: list[int], bm25: BM25Index, manifest: dict[str, Any]
) -> None:
    final_dir = index_dir(repo_id)
    temp_dir = final_dir.with_name(final_dir.name + ".building")
    remove_tree(temp_dir)
    temp_dir.mkdir(parents=True)
    save_index(vectors, temp_dir / "vectors.faiss")
    (temp_dir / "chunk_ids.json").write_text(json.dumps(chunk_ids), encoding="utf-8")
    bm25.save(temp_dir / "bm25.json")
    (temp_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    invalidate(repo_id)
    remove_tree(final_dir)
    temp_dir.rename(final_dir)


def load_repo_index(repo_id: str) -> RepoIndex:
    with _cache_lock:
        cached = _cache.get(repo_id)
        if cached is not None:
            return cached
        directory = index_dir(repo_id)
        if not (directory / "manifest.json").is_file():
            raise NotFoundError(f"No search index for repository {repo_id}. Index it first.")
        loaded = RepoIndex(
            repo_id=repo_id,
            vectors=load_index(directory / "vectors.faiss"),
            chunk_ids=json.loads((directory / "chunk_ids.json").read_text(encoding="utf-8")),
            bm25=BM25Index.load(directory / "bm25.json"),
            manifest=json.loads((directory / "manifest.json").read_text(encoding="utf-8")),
        )
        _cache[repo_id] = loaded
        return loaded


def invalidate(repo_id: str) -> None:
    with _cache_lock:
        _cache.pop(repo_id, None)


def delete_repo_index(repo_id: str) -> None:
    invalidate(repo_id)
    remove_tree(index_dir(repo_id))
