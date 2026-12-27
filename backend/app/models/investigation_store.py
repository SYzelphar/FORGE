"""Data access for investigations, their event log, generated tests and sandboxed test runs."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.core.utils import from_json, to_json, utc_now

# --- investigations ---------------------------------------------------------------------------


def create_investigation(
    conn: sqlite3.Connection, inv_id: str, repo_id: str, task_type: str, title: str, request: dict[str, Any]
) -> None:
    conn.execute(
        """INSERT INTO investigations (id, repo_id, task_type, title, request_json, status, created_at)
           VALUES (?, ?, ?, ?, ?, 'running', ?)""",
        (inv_id, repo_id, task_type, title, to_json(request), utc_now()),
    )


# WHY a stopped run is stored as status 'failed' plus stopped_at: the status column's CHECK constraint
# cannot be widened without rebuilding the table, and an older FORGE can still open this database.
# Callers only ever see "stopped" (get_status and _investigation_row translate it).


def stop_investigation(conn: sqlite3.Connection, inv_id: str) -> bool:
    """Mark a running investigation as stopped. False if it had already ended: whoever ends a run first wins."""
    now = utc_now()
    cursor = conn.execute(
        """UPDATE investigations SET status = 'failed', stopped_at = ?, finished_at = ?
           WHERE id = ? AND status = 'running'""",
        (now, now, inv_id),
    )
    return cursor.rowcount == 1


def record_metrics(conn: sqlite3.Connection, inv_id: str, metrics: dict[str, Any]) -> None:
    conn.execute("UPDATE investigations SET metrics_json = ? WHERE id = ?", (to_json(metrics), inv_id))


def finish_investigation(
    conn: sqlite3.Connection,
    inv_id: str,
    *,
    status: str,
    result: dict[str, Any] | None,
    error: str | None,
    metrics: dict[str, Any] | None,
) -> bool:
    """Store the outcome of a running investigation. False if it was stopped in the meantime."""
    cursor = conn.execute(
        """UPDATE investigations SET status = ?, result_json = ?, error = ?, metrics_json = ?, finished_at = ?
           WHERE id = ? AND status = 'running'""",
        (status, to_json(result) if result is not None else None, error, to_json(metrics or {}), utc_now(), inv_id),
    )
    return cursor.rowcount == 1


def _investigation_row(row: sqlite3.Row, include_result: bool) -> dict[str, Any]:
    data = dict(row)
    if data.pop("stopped_at"):
        data["status"] = "stopped"
    data["request"] = from_json(data.pop("request_json"), {})
    data["metrics"] = from_json(data.pop("metrics_json"), {}) or {}
    result = from_json(data.pop("result_json"), None)
    if include_result:
        data["result"] = result
    else:
        data["confidence"] = (result or {}).get("confidence", {}).get("level") if result else None
    return data


def get_investigation(conn: sqlite3.Connection, inv_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM investigations WHERE id = ?", (inv_id,)).fetchone()
    return _investigation_row(row, include_result=True) if row else None


def list_investigations(conn: sqlite3.Connection, repo_id: str, limit: int = 100) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM investigations WHERE repo_id = ? ORDER BY created_at DESC LIMIT ?", (repo_id, limit)
    ).fetchall()
    return [_investigation_row(r, include_result=False) for r in rows]


def get_status(conn: sqlite3.Connection, inv_id: str) -> str | None:
    row = conn.execute(
        "SELECT CASE WHEN stopped_at IS NULL THEN status ELSE 'stopped' END FROM investigations WHERE id = ?", (inv_id,)
    ).fetchone()
    return row[0] if row else None


def mark_interrupted_failed(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        """UPDATE investigations SET status = 'failed', error = 'Interrupted by a server restart.', finished_at = ?
           WHERE status = 'running'""",
        (utc_now(),),
    )
    return cursor.rowcount


# --- events -----------------------------------------------------------------------------------


def add_event(
    conn: sqlite3.Connection, inv_id: str, node: str, event_type: str, message: str, data: dict[str, Any] | None
) -> int:
    cursor = conn.execute(
        """INSERT INTO investigation_events (investigation_id, ts, node, event_type, message, data_json)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (inv_id, utc_now(), node, event_type, message, to_json(data) if data else None),
    )
    return int(cursor.lastrowid)


def get_events(conn: sqlite3.Connection, inv_id: str, after_id: int = 0, limit: int = 500) -> list[dict[str, Any]]:
    rows = conn.execute(
        """SELECT id, ts, node, event_type, message, data_json FROM investigation_events
           WHERE investigation_id = ? AND id > ? ORDER BY id LIMIT ?""",
        (inv_id, after_id, limit),
    ).fetchall()
    events = []
    for r in rows:
        event = dict(r)
        event["data"] = from_json(event.pop("data_json"), None)
        events.append(event)
    return events


# --- generated tests --------------------------------------------------------------------------


def create_generated_test(
    conn: sqlite3.Connection,
    test_id: str,
    repo_id: str,
    investigation_id: str | None,
    target: str,
    file_name: str,
    code: str,
    validation: dict[str, Any],
) -> None:
    now = utc_now()
    conn.execute(
        """INSERT INTO generated_tests (id, repo_id, investigation_id, target, file_name, code, validation_json,
                                        created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (test_id, repo_id, investigation_id, target, file_name, code, to_json(validation), now, now),
    )


def update_generated_test(conn: sqlite3.Connection, test_id: str, code: str, validation: dict[str, Any]) -> None:
    conn.execute(
        "UPDATE generated_tests SET code = ?, validation_json = ?, updated_at = ? WHERE id = ?",
        (code, to_json(validation), utc_now(), test_id),
    )


def get_generated_test(conn: sqlite3.Connection, test_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM generated_tests WHERE id = ?", (test_id,)).fetchone()
    if row is None:
        return None
    data = dict(row)
    data["validation"] = from_json(data.pop("validation_json"), {}) or {}
    return data


# --- test runs ----------------------------------------------------------------------------------


def create_test_run(
    conn: sqlite3.Connection, run_id: str, repo_id: str, kind: str, target: str, generated_test_id: str | None
) -> None:
    conn.execute(
        """INSERT INTO test_runs (id, repo_id, generated_test_id, kind, target, status, created_at)
           VALUES (?, ?, ?, ?, ?, 'queued', ?)""",
        (run_id, repo_id, generated_test_id, kind, target, utc_now()),
    )


_RUN_FIELDS = {"status", "exit_code", "summary_json", "cases_json", "stdout", "stderr", "command_json", "finished_at"}


def update_test_run(conn: sqlite3.Connection, run_id: str, **fields: Any) -> None:
    for key in ("summary", "cases", "command"):
        if key in fields:
            fields[f"{key}_json"] = to_json(fields.pop(key))
    unknown = set(fields) - _RUN_FIELDS
    if unknown:
        raise ValueError(f"Cannot update test_runs columns: {unknown}")
    assignments = ", ".join(f"{column} = ?" for column in fields)
    conn.execute(f"UPDATE test_runs SET {assignments} WHERE id = ?", (*fields.values(), run_id))


def _run_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    for key in ("summary", "cases", "command"):
        data[key] = from_json(data.pop(f"{key}_json"), None)
    return data


def get_test_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM test_runs WHERE id = ?", (run_id,)).fetchone()
    return _run_row(row) if row else None


def list_test_runs(conn: sqlite3.Connection, repo_id: str, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM test_runs WHERE repo_id = ? ORDER BY created_at DESC LIMIT ?", (repo_id, limit)
    ).fetchall()
    return [_run_row(r) for r in rows]


def mark_interrupted_runs_failed(conn: sqlite3.Connection) -> int:
    cursor = conn.execute(
        "UPDATE test_runs SET status = 'error', stderr = 'Interrupted by a server restart.', finished_at = ? "
        "WHERE status IN ('queued', 'running')",
        (utc_now(),),
    )
    return cursor.rowcount
