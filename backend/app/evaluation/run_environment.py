"""The settings and code version an evaluation unit ran under, stored with every saved unit.

A results table must describe the run that produced it, not whatever the settings are when the table is
rebuilt later; so each unit records these values when it runs (see answer_progress.ProgressStore).
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from app.core.config import get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[3]

ANSWER_KEYS = ("llm_provider", "llm_model", "agent_search_mode", "retrieval_code_first", "ask_fast_path", "fast_path_top_k",
               "max_research_rounds", "max_tool_calls_per_round", "max_evidence_items", "context_char_budget")
DEBUG_KEYS = ("llm_provider", "llm_model", "agent_search_mode", "retrieval_code_first", "max_research_rounds",
              "max_tool_calls_per_round", "max_evidence_items", "context_char_budget", "runner_image")


def git_commit() -> str | None:
    try:
        result = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=PROJECT_ROOT, capture_output=True,
                                text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def run_environment(keys: tuple[str, ...] = ANSWER_KEYS) -> dict[str, Any]:
    settings = get_settings()
    return {"commit": git_commit(), **{key: getattr(settings, key) for key in keys}}
