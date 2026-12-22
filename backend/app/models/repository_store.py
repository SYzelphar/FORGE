"""Data access for repositories and their code-intelligence tables.

Functions take an open connection so callers control transactions (indexing writes thousands of rows
in one transaction; request handlers use short read-only connections).
"""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.utils import from_json, to_json, utc_now

# --- repositories ------------------------------------------------------------------------------


def create_repository(conn: sqlite3.Connection, repo_id: str, name: str, source_type: str, source_ref: str) -> None:
    now = utc_now()
    conn.execute(
        """INSERT INTO repositories (id, name, source_type, source_ref, status, stage, progress, message,
                                     created_at, updated_at)
           VALUES (?, ?, ?, ?, 'pending', 'queued', 0, 'Waiting to start', ?, ?)""",
        (repo_id, name, source_type, source_ref, now, now),
    )


_UPDATABLE = {"name", "status", "stage", "progress", "message", "error", "stats_json", "indexed_at"}


def update_repository(conn: sqlite3.Connection, repo_id: str, **fields: Any) -> None:
    if "stats" in fields:
        fields["stats_json"] = to_json(fields.pop("stats") or {})
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"Cannot update repository columns: {unknown}")
    fields["updated_at"] = utc_now()
    assignments = ", ".join(f"{column} = ?" for column in fields)  # column names come from _UPDATABLE
    conn.execute(f"UPDATE repositories SET {assignments} WHERE id = ?", (*fields.values(), repo_id))


def _repo_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["stats"] = from_json(data.pop("stats_json"), {}) or {}
    return data


def get_repository(conn: sqlite3.Connection, repo_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM repositories WHERE id = ?", (repo_id,)).fetchone()
    return _repo_row(row) if row else None


def list_repositories(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute("SELECT * FROM repositories ORDER BY created_at DESC").fetchall()
    return [_repo_row(r) for r in rows]


def delete_repository(conn: sqlite3.Connection, repo_id: str) -> None:
    conn.execute("DELETE FROM repositories WHERE id = ?", (repo_id,))


def mark_interrupted_jobs_failed(conn: sqlite3.Connection) -> int:
    """Background jobs die with the process (ADR-015); on startup, mark leftovers as failed."""
    cursor = conn.execute(
        """UPDATE repositories SET status = 'failed', stage = 'failed',
                  error = 'Indexing was interrupted by a server restart. Re-index to retry.', updated_at = ?
           WHERE status IN ('pending', 'indexing')""",
        (utc_now(),),
    )
    return cursor.rowcount


def clear_index_data(conn: sqlite3.Connection, repo_id: str) -> None:
    # Child tables cascade from files; delete explicitly in dependency order for clarity and speed.
    for table in ("calls", "imports", "chunks", "symbols", "files"):
        conn.execute(f"DELETE FROM {table} WHERE repo_id = ?", (repo_id,))


# --- writes used by the indexing pipeline -------------------------------------------------------


def insert_file(
    conn: sqlite3.Connection,
    repo_id: str,
    path: str,
    language: str,
    size_bytes: int,
    line_count: int,
    sha256: str,
    parsed: bool,
    parse_error: str | None,
) -> int:
    cursor = conn.execute(
        """INSERT INTO files (repo_id, path, language, size_bytes, line_count, sha256, parsed, parse_error)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (repo_id, path, language, size_bytes, line_count, sha256, int(parsed), parse_error),
    )
    return int(cursor.lastrowid)


def insert_symbol(
    conn: sqlite3.Connection,
    repo_id: str,
    file_id: int,
    name: str,
    qualified_name: str,
    kind: str,
    start_line: int,
    end_line: int,
    signature: str,
    docstring: str | None,
    parent_id: int | None,
) -> int:
    cursor = conn.execute(
        """INSERT INTO symbols (repo_id, file_id, name, qualified_name, kind, start_line, end_line,
                                signature, docstring, parent_id)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (repo_id, file_id, name, qualified_name, kind, start_line, end_line, signature, docstring, parent_id),
    )
    return int(cursor.lastrowid)


def insert_chunk(
    conn: sqlite3.Connection,
    repo_id: str,
    file_id: int,
    symbol_id: int | None,
    chunk_type: str,
    start_line: int,
    end_line: int,
    content: str,
) -> int:
    cursor = conn.execute(
        """INSERT INTO chunks (repo_id, file_id, symbol_id, chunk_type, start_line, end_line, content)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (repo_id, file_id, symbol_id, chunk_type, start_line, end_line, content),
    )
    return int(cursor.lastrowid)


def insert_import(
    conn: sqlite3.Connection,
    repo_id: str,
    file_id: int,
    module: str,
    names: list[str],
    level: int,
    line: int,
    resolved_file_id: int | None,
) -> None:
    conn.execute(
        """INSERT INTO imports (repo_id, file_id, module, names, level, line, resolved_file_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (repo_id, file_id, module, ",".join(names), level, line, resolved_file_id),
    )


def insert_calls(conn: sqlite3.Connection, rows: list[tuple[Any, ...]]) -> None:
    conn.executemany(
        """INSERT INTO calls (repo_id, file_id, caller_symbol_id, callee_name, receiver, line, resolved_symbol_id)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )


# --- reads ------------------------------------------------------------------------------------


def list_files(conn: sqlite3.Connection, repo_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT f.id, f.path, f.language, f.size_bytes, f.line_count, f.parsed, f.parse_error,
                  (SELECT COUNT(*) FROM symbols s WHERE s.file_id = f.id) AS symbol_count,
                  (SELECT COUNT(*) FROM chunks c WHERE c.file_id = f.id) AS chunk_count
           FROM files f WHERE f.repo_id = ? ORDER BY f.path""",
        (repo_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_file_by_path(conn: sqlite3.Connection, repo_id: str, path: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM files WHERE repo_id = ? AND path = ?", (repo_id, path)).fetchone()
    return dict(row) if row else None


def get_file_paths(conn: sqlite3.Connection, repo_id: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT path FROM files WHERE repo_id = ?", (repo_id,))}


_CHUNK_SELECT = """
    SELECT c.id, c.chunk_type, c.start_line, c.end_line, c.content, c.symbol_id,
           f.path, f.language, s.qualified_name AS symbol, s.kind AS symbol_kind
    FROM chunks c
    JOIN files f ON f.id = c.file_id
    LEFT JOIN symbols s ON s.id = c.symbol_id
"""


def get_chunks_by_ids(conn: sqlite3.Connection, chunk_ids: list[int]) -> dict[int, dict[str, Any]]:
    if not chunk_ids:
        return {}
    placeholders = ",".join("?" for _ in chunk_ids)
    rows = conn.execute(f"{_CHUNK_SELECT} WHERE c.id IN ({placeholders})", chunk_ids).fetchall()
    return {r["id"]: dict(r) for r in rows}


def iter_chunks_for_indexing(conn: sqlite3.Connection, repo_id: str) -> list[dict[str, Any]]:
    rows = conn.execute(f"{_CHUNK_SELECT} WHERE c.repo_id = ? ORDER BY c.id", (repo_id,)).fetchall()
    return [dict(r) for r in rows]


def get_chunk_for_symbol(conn: sqlite3.Connection, symbol_id: int) -> dict[str, Any] | None:
    row = conn.execute(f"{_CHUNK_SELECT} WHERE c.symbol_id = ? ORDER BY c.start_line LIMIT 1", (symbol_id,)).fetchone()
    return dict(row) if row else None


_SYMBOL_SELECT = """
    SELECT s.id, s.name, s.qualified_name, s.kind, s.start_line, s.end_line, s.signature, s.docstring,
           s.parent_id, f.path, f.language, f.id AS file_id
    FROM symbols s JOIN files f ON f.id = s.file_id
"""


def find_symbols(conn: sqlite3.Connection, repo_id: str, name: str, limit: int = 10) -> list[dict[str, Any]]:
    """Exact match on name or qualified name first, then case-insensitive, then prefix matches."""
    for clause, args in (
        ("(s.name = ? OR s.qualified_name = ?)", (name, name)),
        ("(LOWER(s.name) = LOWER(?) OR LOWER(s.qualified_name) = LOWER(?))", (name, name)),
        ("(s.name LIKE ? ESCAPE '\\')", (name.replace("%", "\\%").replace("_", "\\_") + "%",)),
    ):
        rows = conn.execute(
            f"{_SYMBOL_SELECT} WHERE s.repo_id = ? AND {clause} ORDER BY LENGTH(f.path), s.start_line LIMIT ?",
            (repo_id, *args, limit),
        ).fetchall()
        if rows:
            return [dict(r) for r in rows]
    return []


def search_symbols(
    conn: sqlite3.Connection, repo_id: str, query: str, kind: str | None, limit: int
) -> list[dict[str, Any]]:
    pattern = "%" + query.replace("%", "\\%").replace("_", "\\_") + "%"
    sql = f"{_SYMBOL_SELECT} WHERE s.repo_id = ? AND s.qualified_name LIKE ? ESCAPE '\\'"
    args: list[Any] = [repo_id, pattern]
    if kind:
        sql += " AND s.kind = ?"
        args.append(kind)
    sql += " ORDER BY LENGTH(s.qualified_name), f.path LIMIT ?"
    args.append(limit)
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def get_symbol(conn: sqlite3.Connection, repo_id: str, symbol_id: int) -> dict[str, Any] | None:
    row = conn.execute(f"{_SYMBOL_SELECT} WHERE s.repo_id = ? AND s.id = ?", (repo_id, symbol_id)).fetchone()
    return dict(row) if row else None


def get_symbols_in_file(conn: sqlite3.Connection, file_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(f"{_SYMBOL_SELECT} WHERE s.file_id = ? ORDER BY s.start_line", (file_id,)).fetchall()
    return [dict(r) for r in rows]


def get_callers(conn: sqlite3.Connection, repo_id: str, name: str, limit: int = 20) -> list[dict[str, Any]]:
    """Call sites of a symbol name: resolved edges first, then unresolved name matches.

    `match` is 'resolved' when the call was linked to a symbol with this name during indexing, and
    'name_only' when only the callee name matched (could be a different object with the same method name).
    """
    rows = conn.execute(
        """SELECT c.line, c.receiver, c.callee_name, f.path,
                  cs.qualified_name AS caller, cs.kind AS caller_kind, cs.id AS caller_symbol_id,
                  CASE WHEN rs.id IS NOT NULL THEN 'resolved' ELSE 'name_only' END AS match,
                  rs.qualified_name AS target
           FROM calls c
           JOIN files f ON f.id = c.file_id
           LEFT JOIN symbols cs ON cs.id = c.caller_symbol_id
           LEFT JOIN symbols rs ON rs.id = c.resolved_symbol_id
           WHERE c.repo_id = ? AND (c.callee_name = ? OR rs.qualified_name = ?)
           ORDER BY (rs.id IS NULL), f.path, c.line
           LIMIT ?""",
        (repo_id, name.split(".")[-1], name, limit),
    ).fetchall()
    return [dict(r) for r in rows]


def get_imports_of_file(conn: sqlite3.Connection, file_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT i.module, i.names, i.level, i.line, rf.path AS resolved_path
           FROM imports i LEFT JOIN files rf ON rf.id = i.resolved_file_id
           WHERE i.file_id = ? ORDER BY i.line""",
        (file_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_importers_of_file(conn: sqlite3.Connection, file_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT DISTINCT f.path, i.line, i.module, i.names
           FROM imports i JOIN files f ON f.id = i.file_id
           WHERE i.resolved_file_id = ? ORDER BY f.path""",
        (file_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def file_edges(conn: sqlite3.Connection, repo_id: str) -> list[dict[str, Any]]:
    """File-to-file dependencies: how often `source` imports or calls into `target`.

    Only links the indexer resolved to a file of this repository count; self-references are left out.
    """
    rows = conn.execute(
        """SELECT source, target, SUM(imports) AS imports, SUM(calls) AS calls FROM (
               SELECT f.path AS source, t.path AS target, 1 AS imports, 0 AS calls
               FROM imports i JOIN files f ON f.id = i.file_id JOIN files t ON t.id = i.resolved_file_id
               WHERE i.repo_id = ? AND f.id != t.id
               UNION ALL
               SELECT f.path, t.path, 0, 1
               FROM calls c JOIN files f ON f.id = c.file_id
               JOIN symbols s ON s.id = c.resolved_symbol_id JOIN files t ON t.id = s.file_id
               WHERE c.repo_id = ? AND f.id != t.id)
           GROUP BY source, target ORDER BY source, target""",
        (repo_id, repo_id),
    ).fetchall()
    return [dict(r) for r in rows]


def count_rows(conn: sqlite3.Connection, repo_id: str) -> dict[str, int]:
    counts = {}
    for table in ("files", "symbols", "chunks", "imports", "calls"):
        counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE repo_id = ?", (repo_id,)).fetchone()[0]
    counts["resolved_imports"] = conn.execute(
        "SELECT COUNT(*) FROM imports WHERE repo_id = ? AND resolved_file_id IS NOT NULL", (repo_id,)
    ).fetchone()[0]
    counts["resolved_calls"] = conn.execute(
        "SELECT COUNT(*) FROM calls WHERE repo_id = ? AND resolved_symbol_id IS NOT NULL", (repo_id,)
    ).fetchone()[0]
    return counts
