"""Read-only repository tools the agent may request.

Each tool takes an already-validated argument model (see `registry.py`) and returns evidence. None of
them can write files, run code or reach the network. File access goes through `_read_lines`, which
only serves files that are in this repository's index and re-checks the resolved path stays inside the
repository directory.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from app.core.errors import NotFoundError
from app.core.paths import normalize_relative_path, resolve_within
from app.models import repository_store as store
from app.models.database import transaction
from app.retrieval.context import Evidence
from app.retrieval.hybrid import RetrievalMode, search_repository
from app.tools.schemas import (
    FindCallersArgs,
    FindSymbolArgs,
    GetFileDependenciesArgs,
    GetFileOutlineArgs,
    ReadFileRangeArgs,
    SearchCodeArgs,
)

MAX_SYMBOL_LINES = 150
CALL_SITE_CONTEXT = 4


@dataclass
class ToolContext:
    repo_id: str
    source_root: Path
    search_mode: RetrievalMode = RetrievalMode.HYBRID_RERANK
    round: int = 0
    _file_cache: dict[str, list[str]] = field(default_factory=dict)


@dataclass
class ToolOutput:
    summary: str
    evidence: list[Evidence]
    data: dict = field(default_factory=dict)


def _read_lines(ctx: ToolContext, path: str) -> list[str]:
    path = normalize_relative_path(path)
    if path in ctx._file_cache:
        return ctx._file_cache[path]
    with transaction() as conn:
        if store.get_file_by_path(conn, ctx.repo_id, path) is None:
            raise NotFoundError(f"File {path!r} is not part of the indexed repository.")
    absolute = resolve_within(ctx.source_root, path)
    lines = absolute.read_text(encoding="utf-8", errors="replace").lstrip("﻿").splitlines()
    ctx._file_cache[path] = lines
    return lines


def _code_evidence(ctx: ToolContext, path: str, start: int, end: int, *, source: str, **extra) -> Evidence:
    lines = _read_lines(ctx, path)
    start = max(1, start)
    end = min(len(lines), end)
    return Evidence(
        file_path=path,
        start_line=start,
        end_line=end,
        content="\n".join(lines[start - 1 : end]),
        source=source,
        round=ctx.round,
        **extra,
    )


def search_code(ctx: ToolContext, args: SearchCodeArgs) -> ToolOutput:
    outcome = search_repository(ctx.repo_id, args.query, ctx.search_mode, args.top_k)
    evidence = [
        Evidence(
            file_path=hit.path,
            start_line=hit.start_line,
            end_line=hit.end_line,
            content=hit.content,
            symbol=hit.symbol,
            kind=hit.symbol_kind or hit.chunk_type,
            language=hit.language,
            score=round(hit.score, 4),
            score_type=hit.score_type,
            source="search_code",
            round=ctx.round,
            chunk_id=hit.chunk_id,
        )
        for hit in outcome.hits
    ]
    locations = ", ".join(f"{e.file_path}:{e.start_line}" for e in evidence[:4])
    return ToolOutput(
        summary=f"{len(evidence)} results for {args.query!r}" + (f" (top: {locations})" if evidence else ""),
        evidence=evidence,
        data={"timings_ms": outcome.timings_ms},
    )


def find_symbol(ctx: ToolContext, args: FindSymbolArgs) -> ToolOutput:
    with transaction() as conn:
        symbols = store.find_symbols(conn, ctx.repo_id, args.name, limit=5)
    evidence = []
    for sym in symbols:
        end = min(sym["end_line"], sym["start_line"] + MAX_SYMBOL_LINES - 1)
        evidence.append(
            _code_evidence(
                ctx, sym["path"], sym["start_line"], end, source="find_symbol",
                symbol=sym["qualified_name"], kind=sym["kind"], language=sym["language"],
            )
        )
    if not symbols:
        return ToolOutput(summary=f"No symbol named {args.name!r} in the repository", evidence=[])
    where = ", ".join(f"{s['qualified_name']} ({s['path']}:{s['start_line']})" for s in symbols)
    return ToolOutput(summary=f"Found {len(symbols)} definition(s): {where}", evidence=evidence)


def read_file_range(ctx: ToolContext, args: ReadFileRangeArgs) -> ToolOutput:
    lines = _read_lines(ctx, args.path)
    if args.start_line > len(lines):
        return ToolOutput(summary=f"{args.path} has only {len(lines)} lines", evidence=[])
    item = _code_evidence(ctx, args.path, args.start_line, args.end_line, source="read_file_range", kind="file_range")
    return ToolOutput(summary=f"Read {item.location()}", evidence=[item])


def get_file_outline(ctx: ToolContext, args: GetFileOutlineArgs) -> ToolOutput:
    path = normalize_relative_path(args.path)
    lines = _read_lines(ctx, path)
    with transaction() as conn:
        file_row = store.get_file_by_path(conn, ctx.repo_id, path)
        assert file_row is not None  # _read_lines already checked
        symbols = store.get_symbols_in_file(conn, file_row["id"])
        imports = store.get_imports_of_file(conn, file_row["id"])
    outline = [f"Outline of {path} ({len(lines)} lines, {file_row['language']})", "Symbols:"]
    outline += [f"  L{s['start_line']}-{s['end_line']} {s['kind']} {s['qualified_name']}: {s['signature']}" for s in symbols] or ["  (none)"]
    outline.append("Imports:")
    outline += [
        f"  L{i['line']} {i['module'] or '.' * i['level']} {('[' + i['names'] + ']') if i['names'] else ''}"
        f"{' -> ' + i['resolved_path'] if i['resolved_path'] else ''}"
        for i in imports
    ] or ["  (none)"]
    item = Evidence(
        file_path=path, start_line=1, end_line=max(1, len(lines)), content="\n".join(outline),
        kind="outline", source="get_file_outline", round=ctx.round, language=file_row["language"],
    )
    return ToolOutput(summary=f"{path}: {len(symbols)} symbols, {len(imports)} imports", evidence=[item])


def find_callers(ctx: ToolContext, args: FindCallersArgs) -> ToolOutput:
    with transaction() as conn:
        calls = store.get_callers(conn, ctx.repo_id, args.symbol, limit=8)
    evidence = []
    for call in calls:
        item = _code_evidence(
            ctx, call["path"], call["line"] - CALL_SITE_CONTEXT, call["line"] + CALL_SITE_CONTEXT,
            source="find_callers", symbol=call["caller"], kind="call_site",
        )
        evidence.append(item)
    if not calls:
        return ToolOutput(summary=f"No call sites of {args.symbol!r} found in the index", evidence=[])
    resolved = sum(1 for c in calls if c["match"] == "resolved")
    where = ", ".join(f"{c['path']}:{c['line']}" + (f" in {c['caller']}" if c["caller"] else "") for c in calls[:5])
    return ToolOutput(
        summary=f"{len(calls)} call site(s) of {args.symbol!r} ({resolved} resolved, {len(calls) - resolved} name-only): {where}",
        evidence=evidence,
        data={"calls": calls},
    )


def get_file_dependencies(ctx: ToolContext, args: GetFileDependenciesArgs) -> ToolOutput:
    path = normalize_relative_path(args.path)
    lines = _read_lines(ctx, path)
    with transaction() as conn:
        file_row = store.get_file_by_path(conn, ctx.repo_id, path)
        assert file_row is not None
        imports = store.get_imports_of_file(conn, file_row["id"])
        importers = store.get_importers_of_file(conn, file_row["id"])
    internal = [i for i in imports if i["resolved_path"]]
    external = sorted({(i["module"] or ".").split(".")[0] for i in imports if not i["resolved_path"] and i["level"] == 0})
    text = [f"Dependencies of {path}"]
    text.append("Imports files in this repository:")
    text += [f"  L{i['line']} {i['resolved_path']}" for i in internal] or ["  (none)"]
    text.append("External / unresolved modules: " + (", ".join(external) or "(none)"))
    text.append("Imported by (reverse dependencies):")
    text += [f"  {imp['path']} (line {imp['line']})" for imp in importers] or ["  (none)"]
    item = Evidence(
        file_path=path, start_line=1, end_line=max(1, len(lines)), content="\n".join(text),
        kind="dependencies", source="get_file_dependencies", round=ctx.round,
    )
    return ToolOutput(
        summary=f"{path}: imports {len(internal)} repo files, imported by {len(importers)} files",
        evidence=[item],
        data={"importers": [i["path"] for i in importers], "imports": [i["resolved_path"] for i in internal]},
    )
