"""Indexing pipeline (real tree-sitter, FAISS, BM25; fake embedder) and the agent's repository tools."""

from __future__ import annotations

from app.ingestion.pipeline import repo_source_dir
from app.models import repository_store as store
from app.models.database import transaction
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.tools.registry import execute_tool
from app.tools.repo_tools import ToolContext
from app.tools.schemas import PlannedToolCall, ToolName


def test_pipeline_stats_and_relationships(sample_repo_id: str) -> None:
    with transaction() as conn:
        repo = store.get_repository(conn, sample_repo_id)
        paths = store.get_file_paths(conn, sample_repo_id)
        cart_file = store.get_file_by_path(conn, sample_repo_id, "shopapp/cart.py")
        importers = {i["path"] for i in store.get_importers_of_file(conn, cart_file["id"])}
        callers = store.get_callers(conn, sample_repo_id, "verify_password")
    stats = repo["stats"]
    assert stats["files_indexed"] == len(paths) == 9
    assert "shopapp/secret_config.py" not in paths and "debug.log" not in paths
    assert stats["languages"]["python"] == 6 and stats["languages"]["typescript"] == 1
    assert stats["skipped"]["gitignored"] >= 2 and stats["skipped"]["excluded_directory"] >= 1
    assert stats["chunks"] > 10 and stats["resolved_calls"] > 0 and stats["resolved_imports"] >= 4
    assert importers == {"shopapp/api.py", "tests/test_cart.py"}
    assert [(c["path"], c["caller"], c["match"]) for c in callers] == [("shopapp/auth.py", "login", "resolved")]


def test_search_modes_return_attributed_hits(sample_repo_id: str) -> None:
    for mode in RetrievalMode:
        outcome = search_repository(sample_repo_id, "apply_discount percent subtotal", mode, 5)
        assert outcome.hits, mode
        top = outcome.hits[0]
        assert top.path == "shopapp/cart.py" and top.start_line >= 1 and top.end_line >= top.start_line, mode
        assert outcome.timings_ms["total"] >= 0
    rerank = search_repository(sample_repo_id, "apply_discount", RetrievalMode.HYBRID_RERANK, 3)
    assert rerank.hits[0].rerank_score is not None and rerank.hits[0].rrf_score is not None


def _ctx(repo_id: str) -> ToolContext:
    return ToolContext(repo_id=repo_id, source_root=repo_source_dir(repo_id))


def test_tools_return_real_locations(sample_repo_id: str) -> None:
    ctx = _ctx(sample_repo_id)
    found = execute_tool(ctx, PlannedToolCall(tool=ToolName.FIND_SYMBOL, name="Cart.apply_discount"))
    assert found.ok and found.evidence[0].file_path == "shopapp/cart.py"
    assert "percent / 10" in found.evidence[0].content
    read = execute_tool(ctx, PlannedToolCall(tool=ToolName.READ_FILE_RANGE, path="shopapp/api.py", start_line=15, end_line=100))
    assert read.ok and read.evidence[0].end_line == 23, "range is clamped to the file length"
    outline = execute_tool(ctx, PlannedToolCall(tool=ToolName.GET_FILE_OUTLINE, path="shopapp/auth.py"))
    assert "function login" in outline.evidence[0].content and "shopapp/db.py" in outline.evidence[0].content
    deps = execute_tool(ctx, PlannedToolCall(tool=ToolName.GET_FILE_DEPENDENCIES, path="shopapp/db.py"))
    assert set(deps.data["importers"]) == {"shopapp/api.py", "shopapp/auth.py"}
    callers = execute_tool(ctx, PlannedToolCall(tool=ToolName.FIND_CALLERS, name="apply_discount"))
    assert callers.ok and callers.evidence[0].file_path == "shopapp/api.py"


def test_tools_reject_unsafe_or_invalid_arguments(sample_repo_id: str) -> None:
    ctx = _ctx(sample_repo_id)
    traversal = execute_tool(ctx, PlannedToolCall(tool=ToolName.READ_FILE_RANGE, path="../../../windows/win.ini", start_line=1, end_line=5))
    assert not traversal.ok and "traversal" in traversal.error.lower()
    gitignored = execute_tool(ctx, PlannedToolCall(tool=ToolName.READ_FILE_RANGE, path="shopapp/secret_config.py", start_line=1, end_line=5))
    assert not gitignored.ok and "not part of the indexed repository" in gitignored.error
    too_long = execute_tool(ctx, PlannedToolCall(tool=ToolName.READ_FILE_RANGE, path="shopapp/api.py", start_line=1, end_line=900))
    assert not too_long.ok and "200 lines" in too_long.error
    bad_symbol = execute_tool(ctx, PlannedToolCall(tool=ToolName.FIND_SYMBOL, name="os.system('rm -rf /')"))
    assert not bad_symbol.ok
    missing_arg = execute_tool(ctx, PlannedToolCall(tool=ToolName.SEARCH_CODE))
    assert not missing_arg.ok and "query" in missing_arg.error


def test_code_first_setting_ranks_implementation_above_tests_and_docs(sample_repo_id: str, monkeypatch) -> None:
    from app.core.config import get_settings
    from app.retrieval.source_roles import source_role

    query = "how is the cart subtotal and discount computed"
    assert get_settings().retrieval_code_first is True, "on by default (ADR-024)"
    try:
        monkeypatch.setenv("FORGE_RETRIEVAL_CODE_FIRST", "false")
        get_settings.cache_clear()
        off = search_repository(sample_repo_id, query, RetrievalMode.SEMANTIC, 10)
        monkeypatch.setenv("FORGE_RETRIEVAL_CODE_FIRST", "true")
        get_settings.cache_clear()
        on = search_repository(sample_repo_id, query, RetrievalMode.SEMANTIC, 10)
    finally:
        monkeypatch.delenv("FORGE_RETRIEVAL_CODE_FIRST")
        get_settings.cache_clear()
    roles = [source_role(h.path) for h in on.hits]
    assert "code_first" in on.timings_ms and "code_first" not in off.timings_ms
    assert roles == sorted(roles, key=lambda r: r != "code"), "every code hit precedes every test/doc hit"
    assert {h.chunk_id for h in on.hits} <= {h.chunk_id for h in search_repository(sample_repo_id, query, RetrievalMode.SEMANTIC, 50).hits}
