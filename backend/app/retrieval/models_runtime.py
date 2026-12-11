"""Local neural models: the embedding model and the cross-encoder reranker.

Both are loaded lazily (first use, not at server start) and once per process, behind a lock, because
loading takes seconds and hundreds of MB. Everything else depends on the small `Embedder` / `Reranker`
protocols, so tests can inject lightweight fakes without touching these classes.

Two runtimes compute the same thing from the same pinned weights (ADR-028):
* "torch": sentence-transformers (SentenceTransformer / CrossEncoder).
* "onnx":  ONNX Runtime on each repository's official `onnx/model.onnx`, with the model's own
           tokenizer.json. It reproduces sentence-transformers' steps exactly: CLS pooling + L2
           normalisation for bge-small, sigmoid(logit) for the reranker, 512-token truncation.
           No PyTorch is needed, which is what makes the desktop build and the image small.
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
    if get_settings().model_runtime == "onnx":
        return "cpu"  # ONNX Runtime's CPU provider; never import torch on this path (it may not be installed)
    if requested in ("cpu", "cuda"):
        return requested
    import torch

    return "cuda" if torch.cuda.is_available() else "cpu"


class BGEEmbedder:
    def __init__(self, model_name: str, device: str) -> None:
        from sentence_transformers import SentenceTransformer

        self.model_name = model_name
        self.device = device
        self._model = SentenceTransformer(model_name, device=device, revision=get_settings().embedding_model_revision or None)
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
        self._model = CrossEncoder(model_name, device=device, max_length=512, revision=get_settings().reranker_model_revision or None)
        self._activation = torch.nn.Sigmoid()  # logits -> (0, 1) relevance

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        pairs = [[query, doc] for doc in documents]
        scores = self._model.predict(pairs, batch_size=16, activation_fn=self._activation, show_progress_bar=False)
        return [float(s) for s in np.asarray(scores).reshape(-1)]


MAX_TOKENS = 512  # both models' maximum sequence length (sentence_bert_config.json / CrossEncoder max_length)


def _hf_file(repo: str, filename: str, revision: str) -> str:
    from huggingface_hub import hf_hub_download

    return hf_hub_download(repo, filename, revision=revision or None)


def _tokenizer(repo: str, revision: str) -> object:
    from tokenizers import Tokenizer

    tokenizer = Tokenizer.from_file(_hf_file(repo, "tokenizer.json", revision))
    # Same as the Hugging Face tokenizer call sentence-transformers makes: truncation="longest_first"
    # (for pairs, the longer text is cut first), max 512 tokens including special tokens, pad to batch.
    tokenizer.enable_truncation(max_length=MAX_TOKENS, strategy="longest_first")
    pad = next((tok for tok in ("[PAD]", "<pad>") if tokenizer.token_to_id(tok) is not None), None)
    if pad is None:
        raise RuntimeError(f"{repo}: tokenizer has no padding token")
    tokenizer.enable_padding(pad_id=tokenizer.token_to_id(pad), pad_token=pad)
    return tokenizer


def _session(repo: str, revision: str) -> object:
    import onnxruntime as ort

    return ort.InferenceSession(_hf_file(repo, "onnx/model.onnx", revision), providers=["CPUExecutionProvider"])


class OnnxBGEEmbedder:
    """bge-small via ONNX Runtime: last_hidden_state[:, 0] (CLS pooling, as in its 1_Pooling config) -> L2 norm."""

    def __init__(self, model_name: str, revision: str) -> None:
        self.model_name = model_name
        self._tokenizer = _tokenizer(model_name, revision)
        self._session = _session(model_name, revision)
        self._inputs = {i.name for i in self._session.get_inputs()}
        self.dimension = int(self._session.get_outputs()[0].shape[-1])

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        # WHY sorted: like sentence-transformers, batch texts of similar length together so short chunks are
        # not padded to the longest one in their batch. Measured on requests' 694 chunks: 39.5 s unsorted,
        # 21.7 s sorted (PyTorch: 22.9 s). Padding is masked, so order changes speed, not the vectors, which
        # are returned in input order.
        order = np.argsort([-len(t) for t in texts], kind="stable")
        result = np.empty((len(texts), self.dimension), dtype=np.float32)
        for start in range(0, len(texts), batch_size):
            idx = order[start:start + batch_size]
            batch = self._tokenizer.encode_batch([texts[i] for i in idx])
            feeds = {
                "input_ids": np.array([e.ids for e in batch], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in batch], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in batch], dtype=np.int64),
            }
            hidden = self._session.run(None, {k: v for k, v in feeds.items() if k in self._inputs})[0]
            cls = hidden[:, 0, :]
            result[idx] = cls / np.clip(np.linalg.norm(cls, axis=1, keepdims=True), 1e-12, None)
        return result

    def embed_query(self, text: str) -> np.ndarray:
        return self.embed_documents([BGE_QUERY_INSTRUCTION + text])[0]


class OnnxBGEReranker:
    """bge-reranker-base via ONNX Runtime: sigmoid(logit) for each (query, document) pair."""

    def __init__(self, model_name: str, revision: str) -> None:
        self.model_name = model_name
        self._tokenizer = _tokenizer(model_name, revision)
        self._session = _session(model_name, revision)
        self._inputs = {i.name for i in self._session.get_inputs()}

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        scores: list[float] = []
        for start in range(0, len(documents), 16):
            batch = self._tokenizer.encode_batch([(query, doc) for doc in documents[start:start + 16]])
            feeds = {
                "input_ids": np.array([e.ids for e in batch], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in batch], dtype=np.int64),
                "token_type_ids": np.array([e.type_ids for e in batch], dtype=np.int64),
            }
            logits = self._session.run(None, {k: v for k, v in feeds.items() if k in self._inputs})[0].reshape(-1)
            scores += [float(s) for s in 1.0 / (1.0 + np.exp(-logits))]
        return scores


_lock = threading.Lock()
_embedder: Embedder | None = None
_reranker: Reranker | None = None


def get_embedder() -> Embedder:
    global _embedder
    with _lock:
        if _embedder is None:
            settings = get_settings()
            if settings.model_runtime == "onnx":
                logger.info("Loading embedding model %s with ONNX Runtime (CPU)", settings.embedding_model)
                _embedder = OnnxBGEEmbedder(settings.embedding_model, settings.embedding_model_revision)
            else:
                device = resolve_device(settings.device)
                logger.info("Loading embedding model %s on %s", settings.embedding_model, device)
                _embedder = BGEEmbedder(settings.embedding_model, device)
        return _embedder


def get_reranker() -> Reranker:
    global _reranker
    with _lock:
        if _reranker is None:
            settings = get_settings()
            if settings.model_runtime == "onnx":
                logger.info("Loading reranker model %s with ONNX Runtime (CPU)", settings.reranker_model)
                _reranker = OnnxBGEReranker(settings.reranker_model, settings.reranker_model_revision)
            else:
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
