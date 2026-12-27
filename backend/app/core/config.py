"""Application configuration loaded from environment variables (and an optional `.env` file).

Every tunable value lives here so behaviour can be changed without editing code. Values are read once
and cached by `get_settings()`; tests call `get_settings.cache_clear()` after changing the environment.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/core/config.py -> parents[3] is the FORGE project root.
PROJECT_ROOT = Path(__file__).resolve().parents[3]


class LLMProvider(NamedTuple):
    name: str  # as shown to the user
    key_variable: str
    key_field: str
    model_field: str


LLM_PROVIDERS = {
    "gemini": LLMProvider("Gemini", "GEMINI_API_KEY", "gemini_api_key", "gemini_model"),
    "openai": LLMProvider("OpenAI", "OPENAI_API_KEY", "openai_api_key", "openai_model"),
    "anthropic": LLMProvider("Anthropic", "ANTHROPIC_API_KEY", "anthropic_api_key", "anthropic_model"),
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FORGE_",
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        # `FORGE_PRICE_INPUT_PER_MTOK=` (blank, as in .env.example) means "not set", not "parse ''".
        env_ignore_empty=True,
    )

    # --- LLM ---------------------------------------------------------------------------------
    # WHY chosen explicitly, never guessed from whichever key is set: many machines already have an
    # OPENAI_API_KEY or ANTHROPIC_API_KEY for other tools, and FORGE must not send code there, or bill
    # that account, unasked (ADR-033).
    llm_provider: Literal["gemini", "openai", "anthropic"] = "gemini"
    # SecretStr keeps the keys out of reprs and logs. The un-prefixed names are the providers' conventions.
    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    anthropic_api_key: SecretStr | None = Field(default=None, validation_alias="ANTHROPIC_API_KEY")
    # gemini-2.5-flash is no longer offered to new API keys (HTTP 404), and gemini-3.5-flash returned
    # sustained 503 "high demand" on 2026-12-06; gemini-3.7-flash answered 3/3 availability probes.
    gemini_model: str = "gemini-3.7-flash"
    openai_model: str = "gpt-6.2-sol"
    anthropic_model: str = "claude-sonnet-5-6"
    llm_temperature: float = 0.1  # Gemini only: the other two providers' current models reject it
    llm_timeout_seconds: int = 120
    # 503 "high demand" responses were observed on first attempts; 5 attempts with exponential backoff.
    llm_max_retries: int = 5
    # Optional prices (USD per 1M tokens). Unset -> cost is not estimated (we never invent prices).
    price_input_per_mtok: float | None = None
    price_output_per_mtok: float | None = None

    # --- Local models ---------------------------------------------------------------------------
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"
    # Pinned Hugging Face revisions: the exact weights every published evaluation used, so a new upload
    # to either repository cannot silently change FORGE's retrieval. Empty = latest (not recommended).
    embedding_model_revision: str = "5c38ec7c405ec4b44b94cc5a9bb96e735b38267a"
    reranker_model_revision: str = "2cfc18c9415c912f9d8155881c133215df768a70"
    # "torch" (sentence-transformers) or "onnx" (ONNX Runtime with the repositories' official ONNX exports
    # of the same weights; no PyTorch needed, so the desktop build and image are far smaller). ADR-028.
    model_runtime: str = "onnx"
    device: str = "auto"  # cpu | cuda | auto (torch runtime only; the onnx runtime runs on CPU)
    embedding_batch_size: int = 32

    # --- Storage --------------------------------------------------------------------------------
    data_dir: Path = PROJECT_ROOT / "data"

    # --- Ingestion limits -------------------------------------------------------------------------
    max_upload_mb: int = 50
    max_repo_mb: int = 200
    max_file_kb: int = 512
    max_files: int = 5000
    max_archive_entries: int = 50_000
    max_compression_ratio: int = 200
    git_allowed_hosts: str = "github.com,gitlab.com,bitbucket.org"
    git_clone_timeout_seconds: int = 180

    # --- Chunking ---------------------------------------------------------------------------------
    chunk_max_lines: int = 120
    chunk_window_lines: int = 80
    chunk_window_overlap: int = 20

    # --- Retrieval --------------------------------------------------------------------------------
    retrieval_candidates: int = 50  # per first-stage retriever
    rerank_candidates: int = 30
    default_top_k: int = 8
    rrf_k: int = 60
    # Query-aware fusion: for prose queries (no identifiers / quoted strings / error text), BM25's vote
    # in RRF is scaled by keyword_weight_prose. See docs/EVALUATION.md for the measured effect.
    fusion_query_aware: bool = False
    keyword_weight_prose: float = 0.5
    # Rerank fusion: final order = RRF(first-stage order, reranker order) instead of reranker order alone.
    rerank_fusion: bool = False
    # Code first: rank implementation code above tests and docs unless the query asks for them
    # (retrieval/source_roles.py, ADR-024). MRR@10 of auto: 0.755 -> 0.883 on requests, 0.721 -> 0.865 on
    # the held-out httpx set. Caveat: labels mark code only, so these metrics cannot show its cost.
    retrieval_code_first: bool = True
    # Retrieval mode used by the agent's search_code tool (and the default of the search API).
    # "auto" routes exact-term queries to hybrid_rerank and prose questions to semantic (ADR-019).
    agent_search_mode: str = "auto"

    # --- Agent workflow -------------------------------------------------------------------------
    max_research_rounds: int = 3
    # Fast path for questions (ADR-025): the planner skips its LLM call and plans one direct search
    # (top 8, like the direct-RAG baseline). Verification and re-research are unchanged, so the loop
    # still runs when the first draft fails checks. Added after the 2026-12-10 answer evaluation showed
    # the planned workflow tied the baseline on lookup questions at 1.4x the tokens.
    ask_fast_path: bool = True
    fast_path_top_k: int = 8
    max_tool_calls_per_round: int = 8
    max_evidence_items: int = 16
    context_char_budget: int = 28_000

    # --- Sandboxed execution ----------------------------------------------------------------------
    runner_image: str = "forge-runner:py312"
    # Name of the Docker volume holding data_dir, when FORGE itself runs in a container with the host's
    # Docker socket (compose.sandbox.yaml). Sandbox mounts then use sub-folders of that volume instead of
    # host paths (ADR-026). Unset when FORGE runs directly on the machine.
    sandbox_data_volume: str | None = None
    # Set by the Docker image, so FORGE can explain how to enable test execution there (compose.sandbox.yaml)
    # instead of telling the user to install Docker, which is already running.
    in_container: bool = False
    exec_timeout_seconds: int = 120
    exec_memory: str = "1g"
    exec_cpus: float = 1.0
    exec_pids_limit: int = 256
    deps_install_timeout_seconds: int = 600

    # --- API ------------------------------------------------------------------------------------
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    # Host names this API answers to, and the only sites allowed to send it state-changing requests
    # (core/request_guard.py, ADR-027: DNS rebinding and cross-site form posts). Ports are not compared.
    api_allowed_hosts: str = "localhost,127.0.0.1,[::1]"
    # Set only by the desktop app (a random value per launch): every /api request must then carry it as the
    # forge_token cookie or X-FORGE-Token header (core/request_guard.py, ADR-029). Unset elsewhere.
    api_token: SecretStr | None = None
    # Set by the desktop app, so messages point to its Settings window instead of a .env file.
    desktop: bool = False

    @property
    def llm_settings_place(self) -> str:
        return "Settings (menu FORGE > Settings...)" if self.desktop else ".env"

    @property
    def llm_setup_hint(self) -> str:
        if self.desktop:
            return (f"Add a Gemini, OpenAI or Anthropic API key in {self.llm_settings_place}. "
                    "Search and repository browsing work without it.")
        return (f"Set {LLM_PROVIDERS[self.llm_provider].key_variable} in .env, or choose another provider with FORGE_LLM_PROVIDER "
                "(see .env.example), and restart the backend. Search and repository browsing work without it.")
    # Built UI (frontend/dist) to serve from this process, so one port runs the whole app (the Docker
    # image sets it). Unset in development, where Vite serves the UI on :5173 and proxies /api here.
    frontend_dir: Path | None = None

    @field_validator("data_dir", mode="after")
    @classmethod
    def _resolve_data_dir(cls, value: Path) -> Path:
        # Relative paths are relative to the project root, not to whatever directory uvicorn started in.
        return value if value.is_absolute() else (PROJECT_ROOT / value).resolve()

    # --- Derived values ---------------------------------------------------------------------------
    @property
    def llm_configured(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def llm_provider_name(self) -> str:
        return LLM_PROVIDERS[self.llm_provider].name

    @property
    def llm_api_key(self) -> str:
        """The chosen provider's key, or "" if it is not set."""
        key: SecretStr | None = getattr(self, LLM_PROVIDERS[self.llm_provider].key_field)
        return key.get_secret_value().strip() if key else ""

    @property
    def llm_model(self) -> str:
        return getattr(self, LLM_PROVIDERS[self.llm_provider].model_field)

    @property
    def git_allowed_host_list(self) -> list[str]:
        return [h.strip().lower() for h in self.git_allowed_hosts.split(",") if h.strip()]

    @property
    def api_allowed_host_list(self) -> list[str]:
        return [h.strip().lower() for h in self.api_allowed_hosts.split(",") if h.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def db_path(self) -> Path:
        return self.data_dir / "forge.db"

    @property
    def repositories_dir(self) -> Path:
        return self.data_dir / "repositories"

    @property
    def indexes_dir(self) -> Path:
        return self.data_dir / "indexes"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def sandbox_dir(self) -> Path:
        return self.data_dir / "sandbox"

    def ensure_directories(self) -> None:
        for path in (self.data_dir, self.repositories_dir, self.indexes_dir, self.uploads_dir, self.sandbox_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    # WHY: the test suite sets FORGE_IGNORE_DOTENV=1 so a developer's real .env (API key!) is never
    # picked up by tests, which must run offline and deterministically.
    if os.environ.get("FORGE_IGNORE_DOTENV") == "1":
        return Settings(_env_file=None)
    return Settings()
