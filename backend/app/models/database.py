"""SQLite schema and connection management (stdlib `sqlite3`, no ORM — see ADR-002).

Conventions:
* One short-lived connection per unit of work (`transaction()`); connections are not shared between
  threads, which keeps background jobs and request handlers independent.
* WAL journal mode so the UI can read while indexing writes.
* Line numbers stored everywhere are 1-based and inclusive.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.core.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS repositories (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    source_type   TEXT NOT NULL CHECK (source_type IN ('zip', 'git', 'local')),
    source_ref    TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('pending', 'indexing', 'ready', 'failed')),
    stage         TEXT,
    progress      REAL NOT NULL DEFAULT 0,
    message       TEXT,
    error         TEXT,
    stats_json    TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    indexed_at    TEXT
);

CREATE TABLE IF NOT EXISTS files (
    id            INTEGER PRIMARY KEY,
    repo_id       TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    path          TEXT NOT NULL,
    language      TEXT NOT NULL,
    size_bytes    INTEGER NOT NULL,
    line_count    INTEGER NOT NULL,
    sha256        TEXT NOT NULL,
    parsed        INTEGER NOT NULL DEFAULT 0,
    parse_error   TEXT,
    UNIQUE (repo_id, path)
);

CREATE TABLE IF NOT EXISTS symbols (
    id              INTEGER PRIMARY KEY,
    repo_id         TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_id         INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    qualified_name  TEXT NOT NULL,
    kind            TEXT NOT NULL,
    start_line      INTEGER NOT NULL,
    end_line        INTEGER NOT NULL,
    signature       TEXT,
    docstring       TEXT,
    parent_id       INTEGER REFERENCES symbols(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_symbols_repo_name ON symbols (repo_id, name);
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols (file_id);

CREATE TABLE IF NOT EXISTS chunks (
    id            INTEGER PRIMARY KEY,
    repo_id       TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_id       INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    symbol_id     INTEGER REFERENCES symbols(id) ON DELETE SET NULL,
    chunk_type    TEXT NOT NULL,
    start_line    INTEGER NOT NULL,
    end_line      INTEGER NOT NULL,
    content       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_repo ON chunks (repo_id);
CREATE INDEX IF NOT EXISTS idx_chunks_file ON chunks (file_id);

CREATE TABLE IF NOT EXISTS imports (
    id                INTEGER PRIMARY KEY,
    repo_id           TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_id           INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    module            TEXT NOT NULL,
    names             TEXT,
    level             INTEGER NOT NULL DEFAULT 0,
    line              INTEGER NOT NULL,
    resolved_file_id  INTEGER REFERENCES files(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_imports_file ON imports (file_id);
CREATE INDEX IF NOT EXISTS idx_imports_resolved ON imports (resolved_file_id);

CREATE TABLE IF NOT EXISTS calls (
    id                  INTEGER PRIMARY KEY,
    repo_id             TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    file_id             INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    caller_symbol_id    INTEGER REFERENCES symbols(id) ON DELETE CASCADE,
    callee_name         TEXT NOT NULL,
    receiver            TEXT,
    line                INTEGER NOT NULL,
    resolved_symbol_id  INTEGER REFERENCES symbols(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_calls_repo_callee ON calls (repo_id, callee_name);
CREATE INDEX IF NOT EXISTS idx_calls_resolved ON calls (resolved_symbol_id);

CREATE TABLE IF NOT EXISTS investigations (
    id            TEXT PRIMARY KEY,
    repo_id       TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    task_type     TEXT NOT NULL,
    title         TEXT NOT NULL,
    request_json  TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
    result_json   TEXT,
    error         TEXT,
    metrics_json  TEXT,
    created_at    TEXT NOT NULL,
    finished_at   TEXT,
    stopped_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_investigations_repo ON investigations (repo_id, created_at);

CREATE TABLE IF NOT EXISTS investigation_events (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    investigation_id  TEXT NOT NULL REFERENCES investigations(id) ON DELETE CASCADE,
    ts                TEXT NOT NULL,
    node              TEXT NOT NULL,
    event_type        TEXT NOT NULL,
    message           TEXT NOT NULL,
    data_json         TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_investigation ON investigation_events (investigation_id, id);

CREATE TABLE IF NOT EXISTS generated_tests (
    id                TEXT PRIMARY KEY,
    repo_id           TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    investigation_id  TEXT REFERENCES investigations(id) ON DELETE SET NULL,
    target            TEXT NOT NULL,
    file_name         TEXT NOT NULL,
    code              TEXT NOT NULL,
    validation_json   TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS test_runs (
    id                 TEXT PRIMARY KEY,
    repo_id            TEXT NOT NULL REFERENCES repositories(id) ON DELETE CASCADE,
    generated_test_id  TEXT REFERENCES generated_tests(id) ON DELETE SET NULL,
    kind               TEXT NOT NULL CHECK (kind IN ('generated', 'existing', 'prepare')),
    target             TEXT NOT NULL,
    status             TEXT NOT NULL CHECK (status IN ('queued', 'running', 'passed', 'failed', 'error', 'timeout')),
    exit_code          INTEGER,
    summary_json       TEXT,
    cases_json         TEXT,
    stdout             TEXT,
    stderr             TEXT,
    command_json       TEXT,
    created_at         TEXT NOT NULL,
    finished_at        TEXT
);
CREATE INDEX IF NOT EXISTS idx_test_runs_repo ON test_runs (repo_id, created_at);
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = db_path or get_settings().db_path
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


@contextmanager
def transaction(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection, commit on success, roll back on error, always close."""
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        # Databases from FORGE 0.2.0 and earlier have no stopped_at; adding a nullable column keeps every row.
        if "stopped_at" not in {row["name"] for row in conn.execute("PRAGMA table_info(investigations)")}:
            conn.execute("ALTER TABLE investigations ADD COLUMN stopped_at TEXT")
        conn.commit()
    finally:
        conn.close()
