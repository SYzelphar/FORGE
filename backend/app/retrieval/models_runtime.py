"""Local neural models: the embedding model and the cross-encoder reranker.

Both are loaded lazily (first use, not at server start) and once per process, behind a lock, because
loading takes seconds and hundreds of MB. Everything else depends on the small `Embedder` / `Reranker`
protocols, so tests can inject lightweight fakes without touching these classes.
"""

from __future__ import annotations

import logging
import os
import threading
from typing import Protocol

import numpy as np

from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Windows without Developer Mode cannot create symlinks in the HF cache; it falls back to copies,
# which works fine, so silence the warning.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

# BGE v1.5 models are trained with this instruction prefixed to *queries* (not documents) for
# short-query -> long-passage retrieval. See the BAAI/bge-small-en-v1.5 model card.
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    model_name: str
    dimension: int

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray: ...

    def embed_query(self, text: str) -> np.ndarray: ...


class Reranker(Protocol):
    model_name: str

    def score(self, query: str, documents: list[str]) -> list[float]: ...


def resolve_device(requested: str) -> str:
    if requested in ("cpu", "cuda"):
        return requested
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class BGEEmbedder:
    def __init__(self, model_name: str, device: str) -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.device = device
        self._model = SentenceTransformer(model_name, device=device)
        self.dimension = int(self._model.get_embedding_dimension())

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        vectors = self._model.encode(
            texts,
            batch_size=batch_size,
            normalize_embeddings=True,  # unit length -> inner product == cosine similarity
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return np.asarray(vectors, dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([BGE_QUERY_INSTRUCTION + text])[0]


class BGEReranker:
    def __init__(self, model_name: str, device: str) -> None:
        import torch
        from sentence_transformers import CrossEncoder

        self.model_name = model_name
        self._model = CrossEncoder(model_name, device=device, max_length=512)
        self._activation = torch.nn.Sigmoid()  # logits -> (0, 1) relevance

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        pairs = [[query, doc] for doc in documents]
        scores = self._model.predict(pairs, batch_size=16, activation_fn=self._activation, show_progress_bar=False)
        return [float(s) for s in np.asarray(scores).reshape(-1)]


_lock = threading.Lock()
_embedder: Embedder | None = None
_reranker: Reranker | None = None


def get_embedder() -> Embedder:
    global _embedder
    with _lock:
        if _embedder is None:
            settings = get_settings()
            device = resolve_device(settings.device)
            logger.info("Loading embedding model %s on %s", settings.embedding_model, device)
            _embedder = BGEEmbedder(settings.embedding_model, device)
        return _embedder


def get_reranker() -> Reranker:
    global _reranker
    with _lock:
        if _reranker is None:
            settings = get_settings()
            device = resolve_device(settings.device)
            logger.info("Loading reranker model %s on %s", settings.reranker_model, device)
            _reranker = BGEReranker(settings.reranker_model, device)
        return _reranker


def loaded_models() -> dict[str, bool]:
    return {"embedder": _embedder is not None, "reranker": _reranker is not None}


def set_models_for_testing(embedder: Embedder | None, reranker: Reranker | None) -> None:
    """Test hook: install fake models (or reset to lazy loading with None)."""
    global _embedder, _reranker
    with _lock:
        _embedder = embedder
        _reranker = reranker
