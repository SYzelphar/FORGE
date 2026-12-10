"""Checkpointing for the answer evaluation, so it can run across days on a small daily quota.

A unit is one system (baseline or workflow) answering one question. Each finished unit is appended as
one JSON line and flushed to disk immediately, so a stop (daily quota, Ctrl+C, crash) loses at most the
unit in flight. Re-running skips finished units and spends requests only on the rest.

One file per model and run tag: results from different models, or from different configurations of the
same model (a tag such as "v2" or "code_first_off"), are never mixed into one table. A half-written last
line (crash during a write) is ignored and its unit is simply run again.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any

from app.core.utils import utc_now
from app.evaluation.answer_eval import SYSTEMS

logger = logging.getLogger(__name__)


def run_slug(model: str, tag: str | None = None) -> str:
    """File-name part for a run: the model, plus the tag if any (untagged = the first, 2026-12-10 run)."""
    return re.sub(r"[^A-Za-z0-9._-]", "_", model + (f"_{tag}" if tag else ""))


def progress_path(directory: Path, model: str, tag: str | None = None) -> Path:
    return directory / f"answer_progress_{run_slug(model, tag)}.jsonl"


class ProgressStore:
    def __init__(self, path: Path, *, model: str, dataset: str, tag: str | None = None,
                 environment: dict[str, Any] | None = None) -> None:
        self.path = path
        self.model = model
        self.dataset = dataset
        self.tag = tag
        # Settings and commit in force when a unit ran, stored with the unit: a report must describe the run,
        # not whatever the settings are when the report is rebuilt later.
        self.environment = environment
        self._lock = threading.Lock()

    def load(self) -> dict[tuple[str, str], dict[str, Any]]:
        """Finished units keyed by (question id, system); the last record wins if a unit was re-run."""
        done: dict[tuple[str, str], dict[str, Any]] = {}
        if not self.path.exists():
            return done
        for number, line in enumerate(self.path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                logger.warning("Ignoring unreadable line %s of %s (an interrupted write); that unit will re-run", number, self.path.name)
                continue
            if record.get("model") != self.model or record.get("dataset") != self.dataset or record.get("tag") != self.tag:
                continue  # guard: never mix models, datasets or run tags, even if files were copied around
            done[(record["question_id"], record["system"])] = record
        return done

    def append(self, question_id: str, system: str, result: dict[str, Any]) -> None:
        record = {"question_id": question_id, "system": system, "model": self.model, "dataset": self.dataset,
                  "completed_at": utc_now(), "result": result}
        if self.tag:
            record["tag"] = self.tag  # untagged records stay byte-compatible with the first run's file
        if self.environment is not None:
            record["environment"] = self.environment
        line = json.dumps(record, default=str, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
                handle.flush()
                os.fsync(handle.fileno())

    def environments(self) -> list[dict[str, Any] | None]:
        """The distinct environments the saved units ran under (None = not recorded, the 2026-12-10 run)."""
        seen: dict[str, dict[str, Any] | None] = {}
        for record in self.load().values():
            env = record.get("environment")
            seen.setdefault(json.dumps(env, sort_keys=True, default=str), env)
        return list(seen.values())

    def rows(self, questions: list[dict[str, Any]], answerable: dict[str, bool]) -> tuple[list[dict[str, Any]], list[str]]:
        """Scored rows for questions with BOTH systems finished (in question order), and the pending ids.

        A question with only one system done is pending: comparing systems on different question sets
        would bias the table.
        """
        done = self.load()
        rows, pending = [], []
        for q in questions:
            units = [done.get((q["id"], system)) for system in SYSTEMS]
            if all(units):
                row = {"id": q["id"], "query": q["query"], "category": q.get("category", "unanswerable"),
                       "answerable": answerable[q["id"]]}
                row.update({system: unit["result"] for system, unit in zip(SYSTEMS, units)})
                rows.append(row)
            else:
                pending.append(q["id"])
        return rows, pending
