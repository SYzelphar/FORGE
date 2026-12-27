"""Start, run, persist and stream investigations (ask / debug / review / testgen)."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from collections.abc import AsyncIterator
from typing import Any

from app.agents.graph import run_graph
from app.agents.state import AgentContext, EventSink, InvestigationState
from app.agents.tasks import TASKS
from app.agents.tasks.review import load_review_target
from app.agents.tasks.testgen import load_target_symbol
from app.core.config import get_settings
from app.core.errors import NotFoundError, RunStopped
from app.core.utils import new_id
from app.ingestion.pipeline import repo_source_dir
from app.llm.client import UsageTracker, get_llm_client
from app.models import investigation_store as inv_store
from app.models.database import transaction
from app.retrieval.hybrid import RetrievalMode
from app.services import jobs
from app.services.repository_service import require_ready
from app.tools.repo_tools import ToolContext

logger = logging.getLogger(__name__)

TERMINAL = ("completed", "failed", "stopped")

_stop_signals: dict[str, threading.Event] = {}  # one per queued or running investigation


class DatabaseEventSink(EventSink):
    """Writes events to the log. Every step emits, so this is also where a stopped run notices and ends."""

    def __init__(self, investigation_id: str, stop: threading.Event) -> None:
        self.investigation_id = investigation_id
        self.stop = stop

    def emit(self, node: str, event_type: str, message: str, data: dict[str, Any] | None = None) -> None:
        if self.stop.is_set():
            raise RunStopped
        with transaction() as conn:
            inv_store.add_event(conn, self.investigation_id, node, event_type, message, data)


def _validate_request(repo_id: str, request: dict[str, Any]) -> dict[str, Any]:
    """Task-specific checks that should fail fast (HTTP 4xx) instead of inside the background job."""
    task_type = request["task_type"]
    if task_type == "testgen":
        symbol = load_target_symbol(repo_id, request["symbol_id"])
        request = {**request, "target_name": symbol["qualified_name"]}
    elif task_type == "review" and request.get("path"):
        load_review_target(repo_id, repo_source_dir(repo_id), request)
    return request


def start_investigation(repo_id: str, request: dict[str, Any]) -> dict[str, Any]:
    repo = require_ready(repo_id)
    get_llm_client()  # raises ServiceUnavailableError (503) if no API key is configured
    request = _validate_request(repo_id, request)
    task = TASKS[request["task_type"]]
    inv_id = new_id("inv")
    with transaction() as conn:
        inv_store.create_investigation(conn, inv_id, repo_id, request["task_type"], task.title(request), request)
    _stop_signals[inv_id] = threading.Event()  # before the job is queued, so a waiting run can be stopped too
    jobs.submit("agent", run_investigation, inv_id, repo_id, repo["name"], request)
    return get_investigation(inv_id)


def stop_investigation(inv_id: str) -> dict[str, Any]:
    """End a run now. The answer to a model call already in flight is discarded when it arrives.

    A run that has already ended is returned unchanged, so a late click is harmless.
    """
    with transaction() as conn:
        if inv_store.stop_investigation(conn, inv_id):
            inv_store.add_event(conn, inv_id, "system", "stopped", "Stopped before it finished", None)
            stopped = True
        else:
            stopped = False
    signal = _stop_signals.get(inv_id)
    if stopped and signal is not None:
        signal.set()
    return get_investigation(inv_id)


def run_investigation(inv_id: str, repo_id: str, repo_name: str, request: dict[str, Any]) -> None:
    settings = get_settings()
    stop = _stop_signals.setdefault(inv_id, threading.Event())
    events = DatabaseEventSink(inv_id, stop)
    # A step is named after its node ("drafter.round1"), so the retry shows under the step that is waiting.
    usage = UsageTracker(on_retry=lambda step, message: events.emit(step.split(".")[0], "warning", message), stop=stop)
    started = time.perf_counter()
    status, result, error = "failed", None, None
    try:
        context = AgentContext(
            llm=get_llm_client(),
            tools=ToolContext(repo_id=repo_id, source_root=repo_source_dir(repo_id),
                              search_mode=RetrievalMode(settings.agent_search_mode)),
            events=events,
            usage=usage,
            settings=settings,
        )
        initial: InvestigationState = {
            "investigation_id": inv_id,
            "repo_id": repo_id,
            "repo_name": repo_name,
            "task_type": request["task_type"],
            "request": request,
        }
        final_state = run_graph(initial, context)
        result = final_state.get("final") or {}
        status = "completed" if result.get("status") == "completed" else "failed"
        error = result.get("error")
        usage.raise_if_stopped()
        if status == "completed" and request["task_type"] == "testgen":
            result["generated_test_id"] = _store_generated_test(repo_id, inv_id, result)
    except RunStopped:
        logger.info("Investigation %s ended after it was stopped", inv_id)
        result = None
    except Exception as exc:  # the graph converts node errors itself; this is for setup failures
        logger.exception("Investigation %s crashed", inv_id)
        error = f"{type(exc).__name__}: {exc}"
    metrics = {
        **usage.summary(settings),
        "wall_time_ms": round((time.perf_counter() - started) * 1000, 1),
        "research_rounds": (result or {}).get("rounds"),
        "tool_calls": len((result or {}).get("tool_calls", [])),
        "rejected_tool_calls": sum(1 for c in (result or {}).get("tool_calls", []) if not c.get("ok")),
        "evidence_items": len((result or {}).get("evidence", [])),
        "confidence": ((result or {}).get("confidence") or {}).get("level"),
        "search_mode": settings.agent_search_mode,
        "model": getattr(get_llm_client(), "model_name", None) if settings.llm_configured else None,
    }
    with transaction() as conn:
        if inv_store.finish_investigation(conn, inv_id, status=status, result=result, error=error, metrics=metrics):
            if error and result is None:
                inv_store.add_event(conn, inv_id, "system", "error", f"Investigation failed: {error}", None)
            inv_store.add_event(conn, inv_id, "system", "done", f"Investigation {status}", {"status": status})
        else:  # stopped: keep what it had used, never its result (so nothing is known about its tool calls)
            unknown = {"tool_calls", "rejected_tool_calls", "evidence_items"}
            inv_store.record_metrics(conn, inv_id, {k: v for k, v in metrics.items() if k not in unknown})
    _stop_signals.pop(inv_id, None)


def _store_generated_test(repo_id: str, inv_id: str, result: dict[str, Any]) -> str:
    test_id = new_id("gtest")
    with transaction() as conn:
        inv_store.create_generated_test(
            conn, test_id, repo_id, inv_id, result["target"]["qualified_name"], result["file_name"],
            result["test_code"], {**result.get("validation", {}), "target": result["target"]},
        )
    return test_id


def get_investigation(inv_id: str) -> dict[str, Any]:
    with transaction() as conn:
        investigation = inv_store.get_investigation(conn, inv_id)
        if investigation is None:
            raise NotFoundError(f"Investigation {inv_id} not found.")
        investigation["events"] = inv_store.get_events(conn, inv_id)
    return investigation


def list_investigations(repo_id: str) -> list[dict[str, Any]]:
    with transaction() as conn:
        return inv_store.list_investigations(conn, repo_id)


async def stream_events(inv_id: str, after_id: int = 0) -> AsyncIterator[str]:
    """Server-Sent Events: tail the investigation_events table until the run finishes.

    Each event: `id: <event id>` + `data: <json>`. The browser's EventSource resumes from the last id
    automatically after a reconnect (Last-Event-ID), so no event is lost or duplicated.
    """
    last_id = after_id
    idle_ticks = 0
    while True:
        with transaction() as conn:
            if inv_store.get_status(conn, inv_id) is None:
                yield f"event: error\ndata: {json.dumps({'message': 'not found'})}\n\n"
                return
            events = inv_store.get_events(conn, inv_id, last_id)
            status = inv_store.get_status(conn, inv_id)
        for event in events:
            last_id = event["id"]
            yield f"id: {event['id']}\ndata: {json.dumps(event, default=str)}\n\n"
        if status in TERMINAL and not events:
            yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
            return
        idle_ticks = 0 if events else idle_ticks + 1
        if idle_ticks and idle_ticks % 60 == 0:
            yield ": keep-alive\n\n"
        await asyncio.sleep(0.25)
