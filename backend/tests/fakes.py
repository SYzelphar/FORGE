"""Test doubles. These exist only in the test suite and are never used by the running application.

* HashingEmbedder: deterministic bag-of-words vectors (lexical, not semantic) so indexing and FAISS
  search can be tested without downloading models.
* OverlapReranker: scores by token overlap, to exercise the rerank code path.
* ScriptedLLM: returns pre-programmed structured outputs per schema, recording every prompt, so the
  LangGraph workflow can be tested deterministically without an API key.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from typing import Any

import numpy as np

from app.llm.client import CallRecord, UsageTracker
from app.retrieval.tokenizer import tokenize

DIM = 128


class HashingEmbedder:
    model_name = "test-hashing-embedder"
    dimension = DIM

    def _vector(self, text: str) -> np.ndarray:
        vector = np.zeros(DIM, dtype=np.float32)
        for token in tokenize(text):
            bucket = int(hashlib.md5(token.encode()).hexdigest(), 16) % DIM
            vector[bucket] += 1.0
        norm = np.linalg.norm(vector)
        return vector / norm if norm else vector

    def embed_documents(self, texts: list[str], batch_size: int = 32) -> np.ndarray:
        return np.vstack([self._vector(t) for t in texts]) if texts else np.zeros((0, DIM), dtype=np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        return self._vector(text)


class OverlapReranker:
    model_name = "test-overlap-reranker"

    def score(self, query: str, documents: list[str]) -> list[float]:
        query_tokens = set(tokenize(query))
        return [len(query_tokens & set(tokenize(doc))) / (len(query_tokens) or 1) for doc in documents]


Handler = Callable[[str], Any]


class ScriptedLLM:
    """Maps schema class names to handlers `prompt -> instance` (or a list of instances used in order)."""

    model_name = "scripted-test-llm"

    def __init__(self, handlers: dict[str, Handler | list[Any]]) -> None:
        self.handlers = handlers
        self.calls: list[dict[str, Any]] = []

    def generate_structured(self, *, system: str, prompt: str, schema: type, step: str, usage: UsageTracker) -> Any:
        self.calls.append({"schema": schema.__name__, "step": step, "prompt": prompt, "system": system})
        usage.record(CallRecord(step, self.model_name, len(prompt) // 4, 100, 0, len(prompt) // 4 + 100, 1.0, 1))
        handler = self.handlers[schema.__name__]
        if isinstance(handler, list):
            item = handler.pop(0) if len(handler) > 1 else handler[0]
            result = item(prompt) if callable(item) else item
        else:
            result = handler(prompt)
        if isinstance(result, Exception):
            raise result
        return result if isinstance(result, schema) else schema.model_validate(result)


_EVIDENCE_HEADER_RE = re.compile(r"^\[(E\d+)\] (\S+):(\d+)-(\d+)", re.MULTILINE)


def evidence_ids_for(prompt: str, path_fragment: str) -> list[str]:
    """Ids of evidence items in a rendered prompt whose path contains `path_fragment`."""
    return [m.group(1) for m in _EVIDENCE_HEADER_RE.finditer(prompt) if path_fragment in m.group(2)]


def all_evidence_ids(prompt: str) -> list[str]:
    return [m.group(1) for m in _EVIDENCE_HEADER_RE.finditer(prompt)]
