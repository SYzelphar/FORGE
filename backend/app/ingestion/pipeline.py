"""Repository indexing pipeline (Module 1).

    acquire (zip/git) ─▶ scan & filter ─▶ parse (tree-sitter) ─▶ chunk ─▶ store (SQLite)
        ─▶ resolve imports & calls ─▶ embed chunks ─▶ build FAISS + BM25 ─▶ ready

Runs in a background thread (ADR-015). Progress is written to the repository row after every stage and
during the long stages (parsing, embedding) so the UI can poll it. Any failure marks the repository
`failed` with a readable message; partial index files are never left behind (see index_store).
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import get_settings
from app.core.errors import ForgeError
from app.core.utils import utc_now
from app.ingestion.archive import remove_tree, safe_extract_zip
from app.ingestion.file_filter import ScannedFile, scan_repository
from app.ingestion.git_clone import clone_repository
from app.models import repository_store as store
from app.models.database import transaction
from app.parsing.chunker import build_chunks
from app.parsing.import_resolver import ImportResolver
from app.parsing.languages import is_parsed_language
from app.parsing.models import Chunk, ParsedFile
from app.parsing.treesitter_parser import parse_source
from app.retrieval.bm25 import BM25Index
from app.retrieval.index_store import save_repo_index
from app.retrieval.models_runtime import get_embedder
from app.retrieval.tokenizer import tokenize
from app.retrieval.vector_index import build_index

logger = logging.getLogger(__name__)

SELF_RECEIVERS = frozenset({"self", "cls", "this"})


@dataclass(frozen=True)
class AcquireSpec:
    kind: str  # "zip" | "git" | "existing"
    archive_path: Path | None = None
    url: str | None = None
    branch: str | None = None


def repo_source_dir(repo_id: str) -> Path:
    return get_settings().repositories_dir / repo_id / "src"


class ProgressReporter:
    """Writes stage/progress to the repository row, throttled to avoid hammering SQLite."""

    def __init__(self, repo_id: str) -> None:
        self.repo_id = repo_id
        self._last_write = 0.0

    def update(self, stage: str, progress: float, message: str, *, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_write < 0.3:
            return
        self._last_write = now
        with transaction() as conn:
            store.update_repository(
                conn, self.repo_id, status="indexing", stage=stage, progress=round(progress, 3), message=message
            )


@dataclass
class _ParsedUnit:
    scanned: ScannedFile
    parsed: ParsedFile
    chunks: list[Chunk]


def _acquire(repo_id: str, spec: AcquireSpec, reporter: ProgressReporter) -> tuple[Path, dict[str, Any]]:
    settings = get_settings()
    src = repo_source_dir(repo_id)
    details: dict[str, Any] = {}
    max_bytes = settings.max_repo_mb * 1024 * 1024
    if spec.kind == "zip":
        reporter.update("acquiring", 0.02, "Extracting archive safely", force=True)
        remove_tree(src)
        assert spec.archive_path is not None
        try:
            report = safe_extract_zip(
                spec.archive_path,
                src,
                max_total_bytes=max_bytes,
                max_entries=settings.max_archive_entries,
                max_compression_ratio=settings.max_compression_ratio,
            )
        finally:
            spec.archive_path.unlink(missing_ok=True)  # the upload is no longer needed either way
        details = {
            "files_extracted": report.files_extracted,
            "bytes_extracted": report.bytes_extracted,
            "entries_skipped": report.entries_skipped,
            "stripped_prefix": report.stripped_prefix,
        }
    elif spec.kind == "git":
        reporter.update("acquiring", 0.02, "Cloning repository (shallow)", force=True)
        remove_tree(src)
        src.parent.mkdir(parents=True, exist_ok=True)
        assert spec.url is not None
        clone_repository(
            spec.url,
            src,
            branch=spec.branch,
            timeout_seconds=settings.git_clone_timeout_seconds,
            max_total_bytes=max_bytes,
        )
    elif spec.kind == "existing":
        if not src.is_dir():
            raise ForgeError("The repository's source files are missing; add the repository again.")
    else:
        raise ValueError(f"Unknown acquisition kind {spec.kind!r}")
    return src, details


def _parse_all(files: list[ScannedFile], reporter: ProgressReporter) -> list[_ParsedUnit]:
    settings = get_settings()
    units: list[_ParsedUnit] = []
    for position, scanned in enumerate(files, start=1):
        if is_parsed_language(scanned.language):
            parsed = parse_source(scanned.path, scanned.language, scanned.text)
        else:
            parsed = ParsedFile(path=scanned.path, language=scanned.language)
        chunks = build_chunks(
            parsed,
            scanned.text,
            max_lines=settings.chunk_max_lines,
            window_lines=settings.chunk_window_lines,
            overlap=settings.chunk_window_overlap,
        )
        units.append(_ParsedUnit(scanned, parsed, chunks))
        reporter.update("parsing", 0.15 + 0.30 * position / len(files), f"Parsed {position}/{len(files)} files")
    return units


def _store_all(repo_id: str, units: list[_ParsedUnit]) -> tuple[list[int], list[Chunk], dict[str, int]]:
    """Write files, symbols, chunks, imports and calls in one transaction; resolve relationships.

    Returns chunk database ids and chunks in the same order (that order becomes the vector row order).
    """
    resolver = ImportResolver([u.scanned.path for u in units])
    chunk_ids: list[int] = []
    ordered_chunks: list[Chunk] = []
    with transaction() as conn:
        store.clear_index_data(conn, repo_id)
        file_ids: dict[str, int] = {}
        # Per file: local symbol index -> database id
        symbol_ids: dict[str, dict[int, int]] = {}
        symbol_parent: dict[int, int | None] = {}
        by_name: dict[str, list[tuple[int, int]]] = defaultdict(list)  # name -> [(symbol_id, file_id)]

        for unit in units:
            scanned, parsed = unit.scanned, unit.parsed
            file_id = store.insert_file(
                conn,
                repo_id,
                scanned.path,
                scanned.language,
                scanned.size_bytes,
                len(scanned.text.splitlines()),
                hashlib.sha256(scanned.text.encode("utf-8")).hexdigest(),
                parsed.parsed,
                parsed.error,
            )
            file_ids[scanned.path] = file_id
            local_to_db: dict[int, int] = {}
            for symbol in parsed.symbols:  # parents always precede children in extraction order
                parent_db = local_to_db.get(symbol.parent_index) if symbol.parent_index is not None else None
                db_id = store.insert_symbol(
                    conn, repo_id, file_id, symbol.name, symbol.qualified_name, symbol.kind,
                    symbol.start_line, symbol.end_line, symbol.signature, symbol.docstring, parent_db,
                )
                local_to_db[symbol.index] = db_id
                symbol_parent[db_id] = parent_db
                by_name[symbol.name].append((db_id, file_id))
            symbol_ids[scanned.path] = local_to_db

            for chunk in unit.chunks:
                symbol_db = local_to_db.get(chunk.symbol_index) if chunk.symbol_index is not None else None
                chunk_ids.append(
                    store.insert_chunk(
                        conn, repo_id, file_id, symbol_db, chunk.chunk_type, chunk.start_line, chunk.end_line, chunk.content
                    )
                )
                ordered_chunks.append(chunk)

        # Imports (resolved against the repository's own files)
        imported_files: dict[int, set[int]] = defaultdict(set)
        for unit in units:
            file_id = file_ids[unit.scanned.path]
            for imp in unit.parsed.imports:
                targets = resolver.resolve(unit.scanned.path, unit.scanned.language, imp)
                target_ids = [file_ids[t] for t in targets if t in file_ids]
                for target_id in target_ids:
                    imported_files[file_id].add(target_id)
                store.insert_import(
                    conn, repo_id, file_id, imp.module, imp.names, imp.level, imp.line,
                    target_ids[0] if target_ids else None,
                )

        # Calls (name-based resolution, see resolve_call)
        call_rows: list[tuple[Any, ...]] = []
        for unit in units:
            file_id = file_ids[unit.scanned.path]
            local_to_db = symbol_ids[unit.scanned.path]
            for call in unit.parsed.calls:
                caller_db = local_to_db.get(call.caller_index) if call.caller_index is not None else None
                resolved = resolve_call(
                    call.callee, call.receiver, file_id, caller_db, by_name, imported_files[file_id], symbol_parent
                )
                call_rows.append((repo_id, file_id, caller_db, call.callee, call.receiver, call.line, resolved))
        store.insert_calls(conn, call_rows)
        counts = store.count_rows(conn, repo_id)
    return chunk_ids, ordered_chunks, counts


def resolve_call(
    callee: str,
    receiver: str | None,
    file_id: int,
    caller_symbol_id: int | None,
    by_name: dict[str, list[tuple[int, int]]],
    imported_file_ids: set[int],
    symbol_parent: dict[int, int | None],
) -> int | None:
    """Link a call site to a symbol by name. Heuristic (no type information — see ADR-003).

    Order of preference:
    1. `self.x()` / `this.x()`: a method `x` in the caller's own class.
    2. A unique symbol `x` in the same file.
    3. A unique symbol `x` in a file this file imports.
    4. For bare calls only (`x()`, not `obj.x()`): a symbol `x` that is unique in the whole repository.
    Anything ambiguous stays unresolved rather than guessed.
    """
    candidates = by_name.get(callee)
    if not candidates:
        return None
    if receiver in SELF_RECEIVERS and caller_symbol_id is not None:
        caller_class = symbol_parent.get(caller_symbol_id)
        own = [sid for sid, _ in candidates if caller_class is not None and symbol_parent.get(sid) == caller_class]
        if len(own) == 1:
            return own[0]
    same_file = [sid for sid, fid in candidates if fid == file_id]
    if len(same_file) == 1:
        return same_file[0]
    imported = [sid for sid, fid in candidates if fid in imported_file_ids]
    if len(imported) == 1:
        return imported[0]
    if receiver is None and len(candidates) == 1:
        return candidates[0][0]
    return None


def run_indexing(repo_id: str, spec: AcquireSpec) -> None:
    """Entry point executed by the background job runner."""
    settings = get_settings()
    reporter = ProgressReporter(repo_id)
    timings: dict[str, float] = {}
    started = time.perf_counter()

    def lap(name: str, since: float) -> float:
        now = time.perf_counter()
        timings[name] = round(now - since, 3)
        return now

    try:
        t = time.perf_counter()
        src, acquire_details = _acquire(repo_id, spec, reporter)
        t = lap("acquire_s", t)

        reporter.update("scanning", 0.10, "Scanning and filtering files", force=True)
        scan = scan_repository(src, max_file_bytes=settings.max_file_kb * 1024, max_files=settings.max_files)
        t = lap("scan_s", t)
        if not scan.files:
            raise ForgeError(
                "No indexable source files were found.", details={"skipped": dict(scan.skipped)}
            )

        reporter.update("parsing", 0.15, f"Parsing {len(scan.files)} files", force=True)
        units = _parse_all(scan.files, reporter)
        t = lap("parse_chunk_s", t)

        reporter.update("storing", 0.46, "Storing symbols and resolving relationships", force=True)
        chunk_ids, chunks, counts = _store_all(repo_id, units)
        t = lap("store_resolve_s", t)

        reporter.update("embedding", 0.52, f"Loading embedding model {settings.embedding_model}", force=True)
        embedder = get_embedder()
        texts = [chunk.search_text() for chunk in chunks]
        batch = max(8, settings.embedding_batch_size * 2)
        vectors_parts = []
        for begin in range(0, len(texts), batch):
            vectors_parts.append(embedder.embed_documents(texts[begin : begin + batch], settings.embedding_batch_size))
            done = min(begin + batch, len(texts))
            reporter.update("embedding", 0.52 + 0.40 * done / len(texts), f"Embedded {done}/{len(texts)} chunks")


        vectors = np.vstack(vectors_parts) if vectors_parts else np.zeros((0, embedder.dimension), dtype=np.float32)
        t = lap("embed_s", t)

        reporter.update("indexing", 0.94, "Building FAISS and BM25 indexes", force=True)
        faiss_index = build_index(vectors)
        bm25 = BM25Index.build([tokenize(text) for text in texts])
        manifest = {
            "repo_id": repo_id,
            "embedding_model": embedder.model_name,
            "dimension": int(vectors.shape[1]) if vectors.ndim == 2 else embedder.dimension,
            "chunks": len(chunk_ids),
            "bm25_terms": len(bm25.postings),
            "built_at": utc_now(),
        }
        save_repo_index(repo_id, faiss_index, chunk_ids, bm25, manifest)
        lap("index_s", t)
        timings["total_s"] = round(time.perf_counter() - started, 3)

        languages = Counter(u.scanned.language for u in units)
        stats = {
            "files_indexed": len(units),
            "files_parsed": sum(1 for u in units if u.parsed.parsed),
            "files_with_syntax_errors": sum(1 for u in units if u.parsed.parsed and u.parsed.error),
            "total_lines": sum(len(u.scanned.text.splitlines()) for u in units),
            "languages": dict(languages.most_common()),
            "chunk_types": dict(Counter(c.chunk_type for c in chunks).most_common()),
            "skipped": dict(scan.skipped),
            "file_limit_reached": scan.truncated,
            "acquisition": acquire_details,
            "embedding_model": embedder.model_name,
            "timings": timings,
            **counts,
        }
        with transaction() as conn:
            store.update_repository(
                conn, repo_id, status="ready", stage="ready", progress=1.0,
                message=f"Indexed {len(units)} files into {len(chunk_ids)} chunks", error=None,
                stats=stats, indexed_at=utc_now(),
            )
        logger.info("Indexed %s: %s files, %s chunks in %.1fs", repo_id, len(units), len(chunk_ids), timings["total_s"])
    except ForgeError as exc:
        _fail(repo_id, exc.message, exc.details)
    except Exception as exc:  # unexpected: keep the message, log the traceback
        logger.exception("Indexing failed for %s", repo_id)
        _fail(repo_id, f"Unexpected error during indexing: {type(exc).__name__}: {exc}", {})


def _fail(repo_id: str, message: str, details: dict[str, Any]) -> None:
    with transaction() as conn:
        if store.get_repository(conn, repo_id) is None:
            return  # deleted while indexing
        store.update_repository(
            conn, repo_id, status="failed", stage="failed", message="Indexing failed", error=message,
            stats={"failure_details": details} if details else None,
        )
