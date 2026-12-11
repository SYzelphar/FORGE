"""Shared fixtures: an isolated data directory, fake local models, and an indexed sample repository."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# Isolate every test session: its own data dir, no API key (even if the developer has a .env).
_SESSION_DATA = Path(tempfile.mkdtemp(prefix="forge-tests-"))
os.environ["FORGE_DATA_DIR"] = str(_SESSION_DATA)
os.environ["FORGE_IGNORE_DOTENV"] = "1"  # never read the developer's .env (it may hold a real API key)
# FastAPI's TestClient sends "Host: testserver"; the real API only answers to this machine's names (ADR-027).
os.environ["FORGE_API_ALLOWED_HOSTS"] = "localhost,127.0.0.1,[::1],testserver"
os.environ.pop("GEMINI_API_KEY", None)

from app.core.config import get_settings  # noqa: E402

get_settings.cache_clear()

from app.ingestion.pipeline import AcquireSpec, repo_source_dir, run_indexing  # noqa: E402
from app.llm.client import set_llm_client_for_testing  # noqa: E402
from app.models import repository_store as store  # noqa: E402
from app.models.database import init_db, transaction  # noqa: E402
from app.retrieval.models_runtime import set_models_for_testing  # noqa: E402
from tests.fakes import HashingEmbedder, OverlapReranker  # noqa: E402

SAMPLE_REPO = Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture(scope="session", autouse=True)
def _session_setup() -> Iterator[None]:
    settings = get_settings()
    settings.ensure_directories()
    init_db()
    set_models_for_testing(HashingEmbedder(), OverlapReranker())
    yield
    set_models_for_testing(None, None)
    set_llm_client_for_testing(None)
    shutil.rmtree(_SESSION_DATA, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_llm() -> Iterator[None]:
    set_llm_client_for_testing(None)
    yield
    set_llm_client_for_testing(None)


def index_directory(source: Path, name: str) -> str:
    """Copy a directory into FORGE's data dir and run the real indexing pipeline on it."""
    from app.core.utils import new_id

    repo_id = new_id("repo")
    with transaction() as conn:
        store.create_repository(conn, repo_id, name, "local", str(source))
    shutil.copytree(source, repo_source_dir(repo_id))
    run_indexing(repo_id, AcquireSpec(kind="existing"))
    return repo_id


@pytest.fixture(scope="session")
def sample_repo_id(_session_setup: None) -> str:
    repo_id = index_directory(SAMPLE_REPO, "sample-shop")
    with transaction() as conn:
        repo = store.get_repository(conn, repo_id)
    assert repo is not None and repo["status"] == "ready", repo
    return repo_id
