"""FastAPI application factory.

Start with:  backend\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --app-dir backend --port 8000
"""

from __future__ import annotations

import logging
import mimetypes
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from app.api.routes import router
from app.core.config import get_settings
from app.core.errors import ForgeError
from app.core.logging import configure_logging
from app.core.request_guard import LocalRequestGuard
from app.models import investigation_store, repository_store
from app.models.database import init_db, transaction
from app.services import jobs

logger = logging.getLogger("forge")

# Every kind of file the built UI contains.
UI_FILE_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}


def _error(status_code: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"error": {"code": code, "message": message, "details": details or {}}})


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    settings.ensure_directories()
    init_db()
    with transaction() as conn:
        repos = repository_store.mark_interrupted_jobs_failed(conn)
        investigations = investigation_store.mark_interrupted_failed(conn)
        runs = investigation_store.mark_interrupted_runs_failed(conn)
    if repos or investigations or runs:
        logger.warning("Marked interrupted work as failed: %s indexing, %s investigations, %s test runs", repos, investigations, runs)
    logger.info("FORGE API ready (data dir: %s, LLM configured: %s)", settings.data_dir, settings.llm_configured)
    yield
    jobs.shutdown()


class UiFiles(StaticFiles):
    """The built UI. The page is re-checked on every load; its assets have hashed names and can be cached."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        # WHY: without this a browser may reuse its old copy of the page, and so show the old UI after an update.
        if response.headers.get("content-type", "").startswith("text/html"):
            response.headers["Cache-Control"] = "no-cache"
        return response


def create_app() -> FastAPI:
    app = FastAPI(
        title="FORGE API",
        description="Agentic software engineering assistant: repository indexing, hybrid retrieval, "
        "evidence-grounded investigations and sandboxed test execution.",
        version="0.2.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=get_settings().cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )
    # WHY added after CORS: the last middleware added runs first, so a request from another website or a
    # rebound host name is refused before anything else sees it (ADR-027).
    token = get_settings().api_token
    app.add_middleware(LocalRequestGuard, allowed_hosts=get_settings().api_allowed_host_list,
                       token=token.get_secret_value() if token else None)

    @app.exception_handler(ForgeError)
    async def forge_error(_request: Request, exc: ForgeError) -> JSONResponse:
        return _error(exc.status_code, exc.code, exc.message, jsonable_encoder(exc.details))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"location": ".".join(str(p) for p in err.get("loc", [])), "message": err.get("msg")} for err in exc.errors()
        ]
        return _error(422, "validation_error", "The request is invalid.", {"errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, "http_error", str(exc.detail))

    @app.exception_handler(Exception)
    async def unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Unhandled error")
        return _error(500, "internal_error", "An unexpected error occurred. Check the backend logs.")

    app.include_router(router)
    frontend = get_settings().frontend_dir
    if frontend is not None:
        if not (frontend / "index.html").is_file():
            raise RuntimeError(f"FORGE_FRONTEND_DIR={frontend} has no index.html; build the UI (npm run build) first")
        # WHY: Python takes file types from the Windows registry, where other programs sometimes set .js to
        # text/plain. A browser refuses to run such a script, and FORGE opens as an empty window.
        for suffix, media_type in UI_FILE_TYPES.items():
            mimetypes.add_type(media_type, suffix)
        # WHY mounted last: Starlette matches in order, so every /api route above wins; anything else is
        # the UI. An unknown /api path still gets the JSON 404 from the handler above.
        app.mount("/", UiFiles(directory=frontend, html=True), name="ui")
    return app


app = create_app()
