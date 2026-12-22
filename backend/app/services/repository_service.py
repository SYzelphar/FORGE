"""Repository lifecycle: add (upload / git), list, inspect, browse, re-index, delete."""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath
from typing import Any

from fastapi import UploadFile

from app.core.config import get_settings
from app.core.errors import ConflictError, LimitExceededError, NotFoundError, ValidationFailedError
from app.core.paths import normalize_relative_path, resolve_within
from app.core.utils import new_id
from app.ingestion.archive import remove_tree
from app.ingestion.git_clone import validate_branch, validate_git_url
from app.ingestion.pipeline import AcquireSpec, repo_source_dir, run_indexing
from app.models import repository_store as store
from app.models.database import transaction
from app.retrieval.index_store import delete_repo_index
from app.services import jobs

_NAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")
_UPLOAD_CHUNK = 1024 * 1024


def _clean_name(name: str | None, fallback: str) -> str:
    cleaned = _NAME_RE.sub("", (name or "").strip())[:80].strip()
    return cleaned or fallback


def get_repository_or_404(repo_id: str) -> dict[str, Any]:
    with transaction() as conn:
        repo = store.get_repository(conn, repo_id)
    if repo is None:
        raise NotFoundError(f"Repository {repo_id} not found.")
    return repo


def list_repositories() -> list[dict[str, Any]]:
    with transaction() as conn:
        return store.list_repositories(conn)


async def create_from_upload(upload: UploadFile, name: str | None) -> dict[str, Any]:
    settings = get_settings()
    filename = PurePosixPath((upload.filename or "repository.zip").replace("\\", "/")).name
    if not filename.lower().endswith(".zip"):
        raise ValidationFailedError("Upload a .zip archive of the repository.")
    repo_id = new_id("repo")
    destination = settings.uploads_dir / f"{repo_id}.zip"
    max_bytes = settings.max_upload_mb * 1024 * 1024
    written = 0
    # Stream to disk with a running size check: never trust Content-Length, never buffer it all in memory.
    with open(destination, "wb") as sink:
        while chunk := await upload.read(_UPLOAD_CHUNK):
            written += len(chunk)
            if written > max_bytes:
                sink.close()
                destination.unlink(missing_ok=True)
                raise LimitExceededError(f"Upload exceeds the {settings.max_upload_mb} MB limit.")
            sink.write(chunk)
    repo_name = _clean_name(name, filename[:-4] or "repository")
    with transaction() as conn:
        store.create_repository(conn, repo_id, repo_name, "zip", filename)
    jobs.submit("indexing", run_indexing, repo_id, AcquireSpec(kind="zip", archive_path=destination))
    return get_repository_or_404(repo_id)


def create_from_git(url: str, branch: str | None, name: str | None) -> dict[str, Any]:
    settings = get_settings()
    safe_url = validate_git_url(url, settings.git_allowed_host_list)
    safe_branch = validate_branch(branch)
    repo_id = new_id("repo")
    fallback = safe_url.rstrip("/").split("/")[-1].removesuffix(".git") or "repository"
    with transaction() as conn:
        store.create_repository(conn, repo_id, _clean_name(name, fallback), "git", safe_url)
    jobs.submit("indexing", run_indexing, repo_id, AcquireSpec(kind="git", url=safe_url, branch=safe_branch))
    return get_repository_or_404(repo_id)


def reindex(repo_id: str) -> dict[str, Any]:
    repo = get_repository_or_404(repo_id)
    if repo["status"] in ("pending", "indexing"):
        raise ConflictError("Repository is already being indexed.")
    if not repo_source_dir(repo_id).is_dir():
        raise ConflictError("Source files are missing; add the repository again.")
    with transaction() as conn:
        store.update_repository(conn, repo_id, status="pending", stage="queued", progress=0.0, message="Queued for re-indexing", error=None)
    jobs.submit("indexing", run_indexing, repo_id, AcquireSpec(kind="existing"))
    return get_repository_or_404(repo_id)


def delete_repository(repo_id: str) -> None:
    repo = get_repository_or_404(repo_id)
    if repo["status"] in ("pending", "indexing"):
        raise ConflictError("Wait for indexing to finish before deleting this repository.")
    with transaction() as conn:
        store.delete_repository(conn, repo_id)
    delete_repo_index(repo_id)
    remove_tree(get_settings().repositories_dir / repo_id)
    remove_tree(get_settings().sandbox_dir / repo_id)


def get_tree(repo_id: str) -> dict[str, Any]:
    """Nested directory tree of indexed files (only files FORGE indexed are shown)."""
    get_repository_or_404(repo_id)
    with transaction() as conn:
        files = store.list_files(conn, repo_id)
    root: dict[str, Any] = {"name": "", "path": "", "type": "dir", "children": {}}
    for f in files:
        node = root
        parts = f["path"].split("/")
        for depth, part in enumerate(parts[:-1]):
            node = node["children"].setdefault(
                part, {"name": part, "path": "/".join(parts[: depth + 1]), "type": "dir", "children": {}}
            )
        node["children"][parts[-1]] = {
            "name": parts[-1], "path": f["path"], "type": "file", "language": f["language"],
            "lines": f["line_count"], "symbols": f["symbol_count"], "chunks": f["chunk_count"],
            "parsed": bool(f["parsed"]), "parse_error": f["parse_error"],
        }

    def finalize(node: dict[str, Any]) -> dict[str, Any]:
        if node["type"] == "dir":
            children = [finalize(c) for c in node["children"].values()]
            children.sort(key=lambda c: (c["type"] != "dir", c["name"].lower()))
            node = {**node, "children": children}
        return node

    return finalize(root)


MAX_GRAPH_FILES = 400  # the map stays readable and light to draw; larger repositories keep their hubs


def get_graph(repo_id: str, max_files: int = MAX_GRAPH_FILES) -> dict[str, Any]:
    """The repository as a graph of files and the resolved imports and calls between them.

    Over `max_files`, the most connected files are kept (then those with most symbols, then lines), and
    `total_files` tells the UI how many were left out.
    """
    get_repository_or_404(repo_id)
    with transaction() as conn:
        files = store.list_files(conn, repo_id)
        edges = store.file_edges(conn, repo_id)
    used_by: dict[str, int] = {}
    uses: dict[str, int] = {}
    for edge in edges:
        uses[edge["source"]] = uses.get(edge["source"], 0) + 1
        used_by[edge["target"]] = used_by.get(edge["target"], 0) + 1
    nodes = [
        {"path": f["path"], "language": f["language"], "lines": f["line_count"], "symbols": f["symbol_count"],
         "used_by": used_by.get(f["path"], 0), "uses": uses.get(f["path"], 0)}
        for f in files
    ]
    if len(nodes) > max_files:
        nodes.sort(key=lambda n: (-(n["used_by"] + n["uses"]), -n["symbols"], -n["lines"], n["path"]))
        nodes = sorted(nodes[:max_files], key=lambda n: n["path"])
        kept = {n["path"] for n in nodes}
        edges = [e for e in edges if e["source"] in kept and e["target"] in kept]
    return {"nodes": nodes, "edges": edges, "total_files": len(files)}


def get_file(repo_id: str, path: str) -> dict[str, Any]:
    get_repository_or_404(repo_id)
    path = normalize_relative_path(path)
    with transaction() as conn:
        file_row = store.get_file_by_path(conn, repo_id, path)
        if file_row is None:
            raise NotFoundError(f"{path} is not an indexed file of this repository.")
        symbols = store.get_symbols_in_file(conn, file_row["id"])
        imports = store.get_imports_of_file(conn, file_row["id"])
        importers = store.get_importers_of_file(conn, file_row["id"])
    absolute: Path = resolve_within(repo_source_dir(repo_id), path)
    content = absolute.read_text(encoding="utf-8", errors="replace").lstrip("﻿")
    return {
        "path": path,
        "language": file_row["language"],
        "line_count": file_row["line_count"],
        "parsed": bool(file_row["parsed"]),
        "parse_error": file_row["parse_error"],
        "content": content,
        "symbols": [
            {k: s[k] for k in ("id", "name", "qualified_name", "kind", "start_line", "end_line", "signature")}
            for s in symbols
        ],
        "imports": imports,
        "imported_by": importers,
    }


def search_symbols(repo_id: str, query: str, kind: str | None, limit: int) -> list[dict[str, Any]]:
    get_repository_or_404(repo_id)
    with transaction() as conn:
        rows = store.search_symbols(conn, repo_id, query, kind, limit)
    return [
        {k: r[k] for k in ("id", "name", "qualified_name", "kind", "start_line", "end_line", "signature", "path", "language")}
        for r in rows
    ]


def require_ready(repo_id: str) -> dict[str, Any]:
    repo = get_repository_or_404(repo_id)
    if repo["status"] != "ready":
        raise ConflictError(f"Repository is {repo['status']}; it must be indexed (ready) first.")
    return repo
