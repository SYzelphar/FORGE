"""FAISS exact inner-product index over L2-normalised vectors (ADR-006).

With unit vectors, inner product equals cosine similarity:
    cos(q, d) = (q · d) / (‖q‖ ‖d‖) = q · d   when ‖q‖ = ‖d‖ = 1
`IndexFlatIP` compares the query with every stored vector (exact search). At FORGE's scale (tens of
thousands of 384-dim vectors) that takes milliseconds, so approximate indexes would only lose recall.
Row i of the index corresponds to `chunk_ids[i]` (stored next to the index as JSON).
"""

from __future__ import annotations

from pathlib import Path

import faiss
import numpy as np


def build_index(vectors: np.ndarray) -> faiss.Index:
    if vectors.ndim != 2:
        raise ValueError("vectors must be a 2-D array")
    index = faiss.IndexFlatIP(vectors.shape[1])
    if len(vectors):
        index.add(np.ascontiguousarray(vectors, dtype=np.float32))
    return index


def save_index(index: faiss.Index, path: Path) -> None:
    faiss.write_index(index, str(path))


def load_index(path: Path) -> faiss.Index:
    return faiss.read_index(str(path))


def search(index: faiss.Index, query_vector: np.ndarray, k: int) -> list[tuple[int, float]]:
    """Return (row, cosine similarity) pairs, best first."""
    if index.ntotal == 0 or k <= 0:
        return []
    query = np.ascontiguousarray(query_vector.reshape(1, -1), dtype=np.float32)
    scores, rows = index.search(query, min(k, index.ntotal))
    return [(int(r), float(s)) for r, s in zip(rows[0], scores[0], strict=True) if r != -1]
