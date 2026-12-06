"""Deterministic impact analysis: which files could be affected by changing some lines of a file.

Two relationship types from the index are followed:
* call edges: symbols whose definition overlaps the changed lines -> the files of their callers;
* import edges: files that import the changed file (reverse dependencies).
Both are syntactic (see ADR-003): dynamic dispatch, reflection or string-based imports are invisible.
"""

from __future__ import annotations

from typing import Any

from app.models import repository_store as store
from app.models.database import transaction


def affected_by_change(repo_id: str, path: str, start_line: int, end_line: int) -> dict[str, Any]:
    with transaction() as conn:
        file_row = store.get_file_by_path(conn, repo_id, path)
        if file_row is None:
            return {"path": path, "changed_symbols": [], "callers": [], "importers": []}
        symbols = [
            s for s in store.get_symbols_in_file(conn, file_row["id"])
            if s["start_line"] <= end_line and start_line <= s["end_line"]
        ]
        # Innermost symbols are the ones actually changed (a method, not its whole class).
        innermost = [s for s in symbols if not any(o is not s and s["start_line"] <= o["start_line"] and o["end_line"] <= s["end_line"] for o in symbols)]
        callers: list[dict[str, Any]] = []
        for symbol in innermost:
            for call in store.get_callers(conn, repo_id, symbol["qualified_name"], limit=25):
                if call["match"] == "resolved" or call["path"] == path:
                    callers.append({"path": call["path"], "line": call["line"], "caller": call["caller"], "calls": symbol["qualified_name"]})
        importers = store.get_importers_of_file(conn, file_row["id"])
    return {
        "path": path,
        "changed_symbols": [s["qualified_name"] for s in innermost],
        "callers": callers,
        "importers": sorted({i["path"] for i in importers}),
    }


def summarise_impact(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse per-edit impact into one list of affected files with reasons."""
    files: dict[str, set[str]] = {}
    for entry in entries:
        files.setdefault(entry["path"], set()).add("modified")
        for caller in entry["callers"]:
            if caller["path"] != entry["path"]:
                files.setdefault(caller["path"], set()).add(f"calls {caller['calls']}")
        for importer in entry["importers"]:
            files.setdefault(importer, set()).add(f"imports {entry['path']}")
    return [{"path": path, "reasons": sorted(reasons)} for path, reasons in sorted(files.items())]
