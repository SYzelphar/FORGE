"""Parse pytest's JUnit XML report into per-test results.

The report is written by code running inside the sandbox, so it is untrusted: its size is capped, and
the stdlib XML parser is used with expat >= 2.4.1 (bundled with modern Python), which rejects
entity-expansion ("billion laughs") attacks.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

MAX_REPORT_BYTES = 5 * 1024 * 1024
MAX_MESSAGE_CHARS = 4000


def parse_junit(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    if not path.is_file():
        return {}, []
    if path.stat().st_size > MAX_REPORT_BYTES:
        return {"error": "JUnit report too large to parse"}, []
    root = ET.parse(path).getroot()
    cases: list[dict[str, Any]] = []
    for case in root.iter("testcase"):
        outcome, message = "passed", None
        for tag in ("failure", "error", "skipped"):
            element = case.find(tag)
            if element is not None:
                outcome = {"failure": "failed", "error": "error", "skipped": "skipped"}[tag]
                text = (element.get("message") or "") + ("\n" + element.text if element.text else "")
                message = text.strip()[:MAX_MESSAGE_CHARS] or None
                break
        cases.append({
            "name": case.get("name"),
            "classname": case.get("classname"),
            "time_s": float(case.get("time") or 0.0),
            "outcome": outcome,
            "message": message,
        })
    summary = {
        "tests": len(cases),
        "passed": sum(1 for c in cases if c["outcome"] == "passed"),
        "failed": sum(1 for c in cases if c["outcome"] == "failed"),
        "errors": sum(1 for c in cases if c["outcome"] == "error"),
        "skipped": sum(1 for c in cases if c["outcome"] == "skipped"),
        "duration_s": round(sum(c["time_s"] for c in cases), 3),
    }
    return summary, cases
