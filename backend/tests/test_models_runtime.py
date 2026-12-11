"""ONNX runtime wrappers (ADR-028) with fake tokenizer/session: batching order, pooling, normalisation, sigmoid.

Whether the ONNX models match the PyTorch ones on real inputs is measured by scripts/check_onnx_parity.py
(docs/eval/onnx_parity.md); these tests pin the wrapper logic around the models.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from app.core.config import get_settings
from app.retrieval.models_runtime import OnnxBGEEmbedder, OnnxBGEReranker, resolve_device


class FakeTokenizer:
    def encode_batch(self, items):
        encodings = []
        for item in items:
            text = " ".join(item) if isinstance(item, tuple) else item
            n = len(text)
            encodings.append(SimpleNamespace(ids=[n, 1, 2], attention_mask=[1, 1, 1], type_ids=[0, 0, 0]))
        return encodings


class FakeEmbedSession:
    """last_hidden_state whose CLS vector encodes the text length, so order mix-ups are visible."""

    def __init__(self) -> None:
        self.batches: list[list[int]] = []

    def get_inputs(self):
        return [SimpleNamespace(name=n) for n in ("input_ids", "attention_mask", "token_type_ids")]

    def run(self, _outputs, feeds):
        lengths = feeds["input_ids"][:, 0]
        self.batches.append([int(x) for x in lengths])
        hidden = np.zeros((len(lengths), 3, 2), dtype=np.float32)
        hidden[:, 0, 0] = lengths  # CLS vector (length, 1): a different direction for every text length
        hidden[:, 0, 1] = 1.0
        hidden[:, 1:, :] = 99.0  # non-CLS tokens must be ignored by the pooling
        return [hidden]


def _embedder(session) -> OnnxBGEEmbedder:
    embedder = object.__new__(OnnxBGEEmbedder)
    embedder.model_name, embedder.dimension = "fake", 2
    embedder._tokenizer, embedder._session = FakeTokenizer(), session
    embedder._inputs = {"input_ids", "attention_mask", "token_type_ids"}
    return embedder


def test_embeddings_are_cls_pooled_normalised_and_returned_in_input_order() -> None:
    session = FakeEmbedSession()
    texts = ["a", "ccc", "bb", "dddd"]
    vectors = _embedder(session).embed_documents(texts, batch_size=2)
    assert vectors.shape == (4, 2) and vectors.dtype == np.float32
    expected = np.array([[len(t), 1.0] for t in texts])
    expected /= np.linalg.norm(expected, axis=1, keepdims=True)
    assert np.allclose(vectors, expected), "each vector is its own text's CLS vector, normalised, in input order"
    assert session.batches == [[4, 3], [2, 1]], "batched longest first (less padding)"
    assert _embedder(FakeEmbedSession()).embed_documents([]).shape == (0, 2)


class FakeRerankSession:
    def get_inputs(self):
        return [SimpleNamespace(name=n) for n in ("input_ids", "attention_mask")]

    def run(self, _outputs, feeds):
        assert set(feeds) == {"input_ids", "attention_mask"}, "only the model's own inputs are fed"
        return [np.array([[0.0], [2.0]], dtype=np.float32)[: len(feeds["input_ids"])]]


def test_reranker_scores_are_sigmoid_of_logits() -> None:
    reranker = object.__new__(OnnxBGEReranker)
    reranker.model_name, reranker._tokenizer, reranker._session = "fake", FakeTokenizer(), FakeRerankSession()
    reranker._inputs = {"input_ids", "attention_mask"}
    scores = reranker.score("q", ["doc one", "doc two"])
    assert scores == pytest.approx([0.5, 1 / (1 + np.exp(-2.0))])
    assert reranker.score("q", []) == []


def test_onnx_runtime_never_needs_torch_for_the_device(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FORGE_MODEL_RUNTIME", "onnx")
    get_settings.cache_clear()
    try:
        assert resolve_device("cuda") == "cpu"
    finally:
        monkeypatch.delenv("FORGE_MODEL_RUNTIME")
        get_settings.cache_clear()
