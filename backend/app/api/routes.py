"""HTTP routes. Handlers only validate input (via schemas), call a service, and shape the response."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Header, Query, UploadFile, status
from fastapi.responses import StreamingResponse

from app.core.config import get_settings
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.retrieval.models_runtime import loaded_models
from app.schemas.requests import (
    GitRepositoryRequest,
    InvestigationRequest,
    RunExistingTestsRequest,
    SearchRequest,
    UpdateGeneratedTestRequest,
)
from app.services import execution_service, investigation_service, repository_service

router = APIRouter(prefix="/api")


# --- system -------------------------------------------------------------------------------------


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}


@router.get("/system/status")
def system_status() -> dict:
    settings = get_settings()
    return {
        "llm": {"provider": settings.llm_provider, "provider_name": settings.llm_provider_name,
                "configured": settings.llm_configured, "model": settings.llm_model,
                "setup_hint": settings.llm_setup_hint},
        "models": {
            "embedding": settings.embedding_model,
            "reranker": settings.reranker_model,
            "device": settings.device,
            "loaded": loaded_models(),
        },
        "retrieval": {
            "agent_search_mode": settings.agent_search_mode,
            "fusion_query_aware": settings.fusion_query_aware,
            "rerank_fusion": settings.rerank_fusion,
        },
        "sandbox": execution_service.sandbox_status(),
        "limits": {
            "max_upload_mb": settings.max_upload_mb,
            "max_repo_mb": settings.max_repo_mb,
            "max_file_kb": settings.max_file_kb,
            "max_files": settings.max_files,
            "git_allowed_hosts": settings.git_allowed_host_list,
            "max_research_rounds": settings.max_research_rounds,
        },
    }


# --- repositories -------------------------------------------------------------------------------


@router.post("/repositories/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_repository(file: UploadFile = File(...), name: str | None = Form(default=None)) -> dict:
    return await repository_service.create_from_upload(file, name)


@router.post("/repositories/git", status_code=status.HTTP_202_ACCEPTED)
def add_git_repository(body: GitRepositoryRequest) -> dict:
    return repository_service.create_from_git(body.url, body.branch, body.name)


@router.get("/repositories")
def list_repositories() -> list[dict]:
    return repository_service.list_repositories()


@router.get("/repositories/{repo_id}")
def get_repository(repo_id: str) -> dict:
    return repository_service.get_repository_or_404(repo_id)


@router.delete("/repositories/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_repository(repo_id: str) -> None:
    repository_service.delete_repository(repo_id)


@router.post("/repositories/{repo_id}/reindex", status_code=status.HTTP_202_ACCEPTED)
def reindex_repository(repo_id: str) -> dict:
    return repository_service.reindex(repo_id)


@router.get("/repositories/{repo_id}/tree")
def repository_tree(repo_id: str) -> dict:
    return repository_service.get_tree(repo_id)


@router.get("/repositories/{repo_id}/graph")
def repository_graph(repo_id: str) -> dict:
    return repository_service.get_graph(repo_id)


@router.get("/repositories/{repo_id}/file")
def repository_file(repo_id: str, path: str = Query(min_length=1, max_length=500)) -> dict:
    return repository_service.get_file(repo_id, path)


@router.get("/repositories/{repo_id}/symbols")
def repository_symbols(
    repo_id: str,
    q: str = Query(default="", max_length=200),
    kind: str | None = Query(default=None, pattern="^(function|method|class|interface|type|enum)$"),
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict]:
    return repository_service.search_symbols(repo_id, q, kind, limit)


# --- search -------------------------------------------------------------------------------------


@router.post("/repositories/{repo_id}/search")
def search(repo_id: str, body: SearchRequest) -> dict:
    repository_service.require_ready(repo_id)
    mode = body.mode or RetrievalMode(get_settings().agent_search_mode)
    outcome = search_repository(repo_id, body.query, mode, body.top_k)
    repo = repository_service.get_repository_or_404(repo_id)
    return {
        "repository": repo["name"],
        "query": outcome.query.text,
        "identifiers": outcome.query.identifiers,
        "has_exact_terms": outcome.query.has_exact_terms,
        "mode": outcome.mode.value,
        "resolved_mode": outcome.resolved_mode.value,
        "timings_ms": outcome.timings_ms,
        "candidates_considered": outcome.candidates_considered,
        "results": [hit.to_dict() for hit in outcome.hits],
    }


# --- investigations -----------------------------------------------------------------------------


@router.post("/repositories/{repo_id}/investigations", status_code=status.HTTP_202_ACCEPTED)
def start_investigation(repo_id: str, body: InvestigationRequest) -> dict:
    return investigation_service.start_investigation(repo_id, body.model_dump())


@router.get("/repositories/{repo_id}/investigations")
def list_investigations(repo_id: str) -> list[dict]:
    repository_service.get_repository_or_404(repo_id)
    return investigation_service.list_investigations(repo_id)


@router.get("/investigations/{inv_id}")
def get_investigation(inv_id: str) -> dict:
    return investigation_service.get_investigation(inv_id)


@router.post("/investigations/{inv_id}/stop")
def stop_investigation(inv_id: str) -> dict:
    return investigation_service.stop_investigation(inv_id)


@router.get("/investigations/{inv_id}/events")
def investigation_events(
    inv_id: str,
    after: int = Query(default=0, ge=0),
    last_event_id: str | None = Header(default=None),
) -> StreamingResponse:
    investigation_service.get_investigation(inv_id)  # 404 before opening the stream
    # EventSource sends Last-Event-ID when it reconnects; resume after whichever id is later.
    resume_from = max(after, int(last_event_id) if last_event_id and last_event_id.isdigit() else 0)
    return StreamingResponse(
        investigation_service.stream_events(inv_id, resume_from),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --- tests & sandbox ----------------------------------------------------------------------------


@router.get("/sandbox/status")
def sandbox_status() -> dict:
    return execution_service.sandbox_status()


@router.get("/generated-tests/{test_id}")
def get_generated_test(test_id: str) -> dict:
    return execution_service.get_generated_test(test_id)


@router.put("/generated-tests/{test_id}")
def update_generated_test(test_id: str, body: UpdateGeneratedTestRequest) -> dict:
    return execution_service.update_generated_test(test_id, body.code)


@router.post("/generated-tests/{test_id}/run", status_code=status.HTTP_202_ACCEPTED)
def run_generated_test(test_id: str) -> dict:
    return execution_service.run_generated_test(test_id)


@router.post("/repositories/{repo_id}/test-runs", status_code=status.HTTP_202_ACCEPTED)
def run_existing_tests(repo_id: str, body: RunExistingTestsRequest) -> dict:
    return execution_service.run_existing_tests(repo_id, body.path)


@router.post("/repositories/{repo_id}/sandbox/prepare", status_code=status.HTTP_202_ACCEPTED)
def prepare_sandbox(repo_id: str) -> dict:
    return execution_service.prepare_environment(repo_id)


@router.get("/repositories/{repo_id}/test-runs")
def list_test_runs(repo_id: str) -> list[dict]:
    repository_service.get_repository_or_404(repo_id)
    return execution_service.list_runs(repo_id)


@router.get("/test-runs/{run_id}")
def get_test_run(run_id: str) -> dict:
    return execution_service.get_run(run_id)
