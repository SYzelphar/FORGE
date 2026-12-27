"""HTTP API integration tests (FastAPI TestClient against the real app, with fake local models)."""

from __future__ import annotations

import io
import threading
import time
import zipfile
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agents.tasks.base import JudgeOutput, PlanOutput
from app.llm.client import set_llm_client_for_testing
from app.main import app
from app.models import investigation_store as inv_store
from app.models.database import init_db, transaction
from app.services import investigation_service, repository_service
from tests.fakes import ScriptedLLM, evidence_ids_for

SAMPLE = Path(__file__).parent / "fixtures" / "sample_repo"


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def _sample_zip() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in SAMPLE.rglob("*"):
            if path.is_file():
                archive.write(path, f"shop-main/{path.relative_to(SAMPLE).as_posix()}")
    return buffer.getvalue()


def _wait(client: TestClient, url: str, done: tuple[str, ...], timeout: float = 60) -> dict[str, Any]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(url).json()
        if body["status"] in done:
            return body
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {url}")


@pytest.fixture(scope="module")
def uploaded_repo(client: TestClient) -> dict[str, Any]:
    response = client.post("/api/repositories/upload", files={"file": ("shop.zip", _sample_zip(), "application/zip")}, data={"name": "shop"})
    assert response.status_code == 202, response.text
    assert response.json()["status"] in ("pending", "indexing", "ready")
    return _wait(client, f"/api/repositories/{response.json()['id']}", ("ready", "failed"))


def test_health_and_status(client: TestClient) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    status = client.get("/api/system/status").json()
    assert status["llm"]["configured"] is False
    assert set(status["sandbox"]) >= {"available", "runner_image", "build_command"}


def test_upload_indexes_repository(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    assert uploaded_repo["status"] == "ready", uploaded_repo.get("error")
    assert uploaded_repo["name"] == "shop" and uploaded_repo["stats"]["files_indexed"] == 9
    assert uploaded_repo["stats"]["acquisition"]["stripped_prefix"] == "shop-main"
    assert any(r["id"] == uploaded_repo["id"] for r in client.get("/api/repositories").json())


def test_graph_links_files_by_resolved_imports_and_calls(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    graph = client.get(f"/api/repositories/{uploaded_repo['id']}/graph").json()
    nodes = {n["path"]: n for n in graph["nodes"]}
    assert graph["total_files"] == len(nodes)
    edge = next(e for e in graph["edges"] if (e["source"], e["target"]) == ("shopapp/api.py", "shopapp/cart.py"))
    assert edge["imports"] >= 1 and edge["calls"] >= 1
    assert all(e["source"] != e["target"] and e["source"] in nodes and e["target"] in nodes for e in graph["edges"])
    assert nodes["shopapp/cart.py"]["used_by"] == sum(e["target"] == "shopapp/cart.py" for e in graph["edges"])
    assert client.get("/api/repositories/repo_missing/graph").status_code == 404


def test_graph_over_the_cap_keeps_the_most_connected_files(uploaded_repo: dict[str, Any]) -> None:
    full = repository_service.get_graph(uploaded_repo["id"])
    capped = repository_service.get_graph(uploaded_repo["id"], max_files=2)
    degree = {n["path"]: n["used_by"] + n["uses"] for n in full["nodes"]}
    kept = {n["path"] for n in capped["nodes"]}
    assert len(kept) == 2 and capped["total_files"] == full["total_files"]
    assert min(degree[p] for p in kept) >= max(d for p, d in degree.items() if p not in kept)
    assert all(e["source"] in kept and e["target"] in kept for e in capped["edges"])


def test_tree_file_and_symbols(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    repo_id = uploaded_repo["id"]
    tree = client.get(f"/api/repositories/{repo_id}/tree").json()
    assert {c["name"] for c in tree["children"]} >= {"shopapp", "web", "README.md"}
    file = client.get(f"/api/repositories/{repo_id}/file", params={"path": "shopapp/cart.py"}).json()
    assert "apply_discount" in file["content"] and file["imported_by"]
    symbols = client.get(f"/api/repositories/{repo_id}/symbols", params={"q": "discount"}).json()
    assert symbols[0]["qualified_name"] == "Cart.apply_discount"


def test_search_endpoint(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    response = client.post(f"/api/repositories/{uploaded_repo['id']}/search", json={"query": "hash_password", "mode": "keyword", "top_k": 3})
    body = response.json()
    assert response.status_code == 200 and body["mode"] == "keyword"
    assert body["results"][0]["path"] == "shopapp/auth.py" and body["results"][0]["start_line"] >= 1


@pytest.mark.parametrize("path", ["../../secret.txt", "C:\\Windows\\win.ini", "/etc/passwd", "shopapp/secret_config.py"])
def test_file_endpoint_blocks_unsafe_or_unindexed_paths(client: TestClient, uploaded_repo: dict[str, Any], path: str) -> None:
    response = client.get(f"/api/repositories/{uploaded_repo['id']}/file", params={"path": path})
    assert response.status_code in (400, 404)
    assert response.json()["error"]["code"] in ("unsafe_input", "not_found")


def test_consistent_error_format(client: TestClient) -> None:
    missing = client.get("/api/repositories/repo_nope")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"
    invalid = client.post("/api/repositories/git", json={"url": "http://github.com/a/b"})
    assert invalid.status_code == 400 and invalid.json()["error"]["code"] == "unsafe_input"
    schema = client.post("/api/repositories/repo_x/search", json={"query": ""})
    assert schema.status_code == 422 and schema.json()["error"]["code"] == "validation_error"
    not_zip = client.post("/api/repositories/upload", files={"file": ("x.txt", b"hi", "text/plain")})
    assert not_zip.status_code == 422


def test_investigation_requires_llm(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    response = client.post(f"/api/repositories/{uploaded_repo['id']}/investigations", json={"task_type": "ask", "question": "How does login work?"})
    assert response.status_code == 503 and "GEMINI_API_KEY" in response.json()["error"]["message"]


def test_review_request_needs_exactly_one_target(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    response = client.post(f"/api/repositories/{uploaded_repo['id']}/investigations", json={"task_type": "review"})
    assert response.status_code == 422


def test_investigation_runs_and_streams_events(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    def draft(prompt: str) -> dict[str, Any]:
        auth = evidence_ids_for(prompt, "shopapp/auth.py")
        return {"answer_markdown": f"`login` in shopapp/auth.py checks the hash [{auth[0]}].",
                "claims": [{"statement": "login verifies the password hash", "kind": "fact", "evidence_ids": [auth[0]]}],
                "insufficient_evidence": False, "missing_information": []}

    set_llm_client_for_testing(ScriptedLLM({
        "PlanOutput": lambda _p: PlanOutput(understanding="find login", steps=["find"], tool_calls=[{"tool": "find_symbol", "name": "login"}]),
        "AnswerDraft": draft,
        "JudgeOutput": lambda _p: JudgeOutput(verdicts=[{"claim_index": 1, "verdict": "supported", "explanation": "ok"}],
                                              missing_information=[], follow_up_tool_calls=[]),
    }))
    repo_id = uploaded_repo["id"]
    started = client.post(f"/api/repositories/{repo_id}/investigations", json={"task_type": "ask", "question": "How does login work?"})
    assert started.status_code == 202
    inv_id = started.json()["id"]
    with client.stream("GET", f"/api/investigations/{inv_id}/events") as stream:
        body = "".join(stream.iter_text())
    assert "event: end" in body and '"node": "verifier"' in body
    finished = client.get(f"/api/investigations/{inv_id}").json()
    assert finished["status"] == "completed", finished.get("error")
    assert finished["result"]["confidence"]["level"] == "high"
    # ask uses the fast path by default (ADR-025): the planner makes no LLM call, so draft + judge = 2.
    assert finished["metrics"]["llm_calls"] == 2 and finished["metrics"]["tool_calls"] >= 1
    history = client.get(f"/api/repositories/{repo_id}/investigations").json()
    assert history[0]["id"] == inv_id and history[0]["confidence"] == "high"


def test_a_running_investigation_stops_at_once_and_its_late_answer_is_discarded(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    drafting, answer = threading.Event(), threading.Event()

    def slow_draft(_prompt: str) -> dict[str, Any]:
        drafting.set()
        assert answer.wait(30)  # like a model call: once sent, it cannot be interrupted
        return {"answer_markdown": "too late", "claims": [], "insufficient_evidence": True, "missing_information": []}

    llm = ScriptedLLM({"AnswerDraft": slow_draft})
    set_llm_client_for_testing(llm)
    started = client.post(f"/api/repositories/{uploaded_repo['id']}/investigations", json={"task_type": "ask", "question": "How does login work?"})
    inv_id = started.json()["id"]
    try:
        assert drafting.wait(30)
        stopped = client.post(f"/api/investigations/{inv_id}/stop")  # returns while the call is still open
        assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"
        with client.stream("GET", f"/api/investigations/{inv_id}/events") as stream:
            assert '{"status": "stopped"}' in "".join(stream.iter_text())
    finally:
        answer.set()
    for _ in range(100):
        if inv_id not in investigation_service._stop_signals:
            break
        time.sleep(0.05)
    ended = client.get(f"/api/investigations/{inv_id}").json()
    assert ended["status"] == "stopped" and ended["result"] is None and ended["error"] is None
    assert ended["events"][-1]["event_type"] == "stopped", "nothing is logged after the stop"
    assert ended["metrics"]["llm_calls"] == 1 and len(llm.calls) == 1, "the call it had made is counted; no other is sent"
    assert client.post(f"/api/investigations/{inv_id}/stop").json()["status"] == "stopped"


def test_stopping_a_finished_or_unknown_investigation(client: TestClient, uploaded_repo: dict[str, Any]) -> None:
    with transaction() as conn:
        inv_store.create_investigation(conn, "inv_done", uploaded_repo["id"], "ask", "t", {})
        assert inv_store.finish_investigation(conn, "inv_done", status="completed", result={"a": 1}, error=None, metrics={})
    after = client.post("/api/investigations/inv_done/stop").json()
    assert after["status"] == "completed" and after["result"] == {"a": 1} and after["events"] == []
    assert client.post("/api/investigations/inv_nope/stop").status_code == 404


def test_databases_from_before_stop_are_upgraded_in_place(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    init_db(db)
    with transaction(db) as conn:
        conn.execute("ALTER TABLE investigations DROP COLUMN stopped_at")  # the 0.2.0 schema
        conn.execute("INSERT INTO repositories (id, name, source_type, source_ref, status, created_at, updated_at) VALUES ('r', 'n', 'zip', 's', 'ready', 't', 't')")
        conn.execute("INSERT INTO investigations (id, repo_id, task_type, title, request_json, status, created_at) VALUES ('old', 'r', 'ask', 't', '{}', 'failed', 't')")
    init_db(db)
    init_db(db)  # and starting again changes nothing
    with transaction(db) as conn:
        assert inv_store.get_status(conn, "old") == "failed"


def test_generated_test_edit_and_run_without_docker(client: TestClient, uploaded_repo: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.utils import new_id
    from app.models import investigation_store as inv_store
    from app.models.database import transaction

    test_id = new_id("gtest")
    with transaction() as conn:
        inv_store.create_generated_test(conn, test_id, uploaded_repo["id"], None, "Cart.apply_discount", "test_forge_x.py",
                                        "def test_x():\n    assert True\n", {"errors": [], "target": {"sys_path_root": ""}})
    edited = client.put(f"/api/generated-tests/{test_id}", json={"code": "from shopapp.cart import Nope\n\ndef test_y():\n    pass\n"})
    assert edited.status_code == 200 and edited.json()["validation"]["errors"], "user edits are re-validated"
    blocked = client.post(f"/api/generated-tests/{test_id}/run")
    assert blocked.status_code == 422, "invalid tests are never executed"
    client.put(f"/api/generated-tests/{test_id}", json={"code": "from shopapp.cart import Cart\n\ndef test_y():\n    assert Cart\n"})

    # WHY: both branches are forced. Letting the real Docker status decide made this test launch an actual
    # container on machines with Docker, from a thread that outlived the test database. Live sandbox runs
    # are checked by scripts/verify_sandbox.py, not by unit tests.
    from app.services import execution_service

    status = {"available": False, "error": "Docker CLI not found on PATH.", "runner_image": "forge-runner:py312",
              "runner_image_present": False, "build_command": "docker build ..."}
    monkeypatch.setattr(execution_service, "sandbox_status", lambda: dict(status))
    refused = client.post(f"/api/generated-tests/{test_id}/run")
    assert refused.status_code == 503 and "Docker" in refused.json()["error"]["message"], "no unsandboxed fallback"

    submitted: list[tuple] = []
    monkeypatch.setattr(execution_service, "sandbox_status", lambda: {**status, "available": True, "error": None, "runner_image_present": True})
    monkeypatch.setattr(execution_service.jobs, "submit", lambda *args: submitted.append(args))
    accepted = client.post(f"/api/generated-tests/{test_id}/run")
    assert accepted.status_code == 202 and accepted.json()["status"] == "queued"
    assert len(submitted) == 1 and submitted[0][0] == "execution", "queued for the sandbox worker, nothing run inline"


def test_built_ui_is_served_on_the_same_port_and_api_routes_still_win(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The Docker image serves frontend/dist from the API process (FORGE_FRONTEND_DIR); development does not.
    from app.core.config import get_settings
    from app.main import create_app

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>FORGE</title>", encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log('ui')", encoding="utf-8")
    monkeypatch.setenv("FORGE_FRONTEND_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as ui_client:
            page = ui_client.get("/")
            assert page.status_code == 200 and "<title>FORGE</title>" in page.text
            assert page.headers["cache-control"] == "no-cache", "a browser must not keep the old UI after an update"
            assert ui_client.get("/assets/app.js").text == "console.log('ui')"
            assert ui_client.get("/api/health").json()["status"] == "ok"
            missing = ui_client.get("/api/no-such-route")
            assert missing.status_code == 404 and missing.json()["error"]["code"] == "http_error"
        monkeypatch.setenv("FORGE_FRONTEND_DIR", str(tmp_path / "missing"))
        get_settings.cache_clear()
        with pytest.raises(RuntimeError, match="no index.html"):
            create_app()
    finally:
        monkeypatch.delenv("FORGE_FRONTEND_DIR")
        get_settings.cache_clear()


@pytest.mark.parametrize(("name", "wrong", "right"), [
    ("app.js", "text/plain", "text/javascript"),
    ("app.css", "text/plain", "text/css"),
    ("mark.svg", "application/octet-stream", "image/svg+xml"),
    ("index.html", "text/plain", "text/html"),
])
def test_ui_files_keep_their_type_when_the_pc_reports_another(
    tmp_path, monkeypatch: pytest.MonkeyPatch, name: str, wrong: str, right: str,
) -> None:
    # Python takes file types from the Windows registry. Where .js is text/plain, the window refuses to run the UI
    # and stays empty (reported for 0.2.0).
    import mimetypes

    from app.core.config import get_settings
    from app.main import create_app

    (tmp_path / "index.html").write_text("<!doctype html><title>FORGE</title>", encoding="utf-8")
    (tmp_path / name).write_text("x", encoding="utf-8")
    mimetypes.guess_type(name)  # loads the table, so the wrong entry below is not overwritten later
    monkeypatch.setitem(mimetypes.types_map, Path(name).suffix, wrong)
    monkeypatch.setenv("FORGE_FRONTEND_DIR", str(tmp_path))
    get_settings.cache_clear()
    try:
        with TestClient(create_app()) as ui_client:
            assert ui_client.get(f"/{name}").headers["content-type"].split(";")[0] == right
    finally:
        monkeypatch.delenv("FORGE_FRONTEND_DIR")
        get_settings.cache_clear()


def test_in_a_container_without_docker_the_status_says_how_to_enable_the_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings
    from app.services import execution_service

    monkeypatch.setattr(execution_service, "docker_status",
                        lambda: {"available": False, "server_version": None, "error": "Docker CLI not found on PATH."})
    try:
        get_settings.cache_clear()
        assert execution_service.sandbox_status()["hint"] is None, "running natively: the plain Docker message is right"
        monkeypatch.setenv("FORGE_IN_CONTAINER", "1")
        get_settings.cache_clear()
        assert "compose.sandbox.yaml" in execution_service.sandbox_status()["hint"]
        monkeypatch.setenv("FORGE_SANDBOX_DATA_VOLUME", "forge-data")  # sandbox mode: a real Docker problem, no hint
        get_settings.cache_clear()
        assert execution_service.sandbox_status()["hint"] is None
    finally:
        monkeypatch.delenv("FORGE_IN_CONTAINER", raising=False)
        monkeypatch.delenv("FORGE_SANDBOX_DATA_VOLUME", raising=False)
        get_settings.cache_clear()


def test_missing_key_message_points_to_desktop_settings_in_the_desktop_app(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import get_settings

    try:
        get_settings.cache_clear()
        assert ".env" in get_settings().llm_setup_hint
        monkeypatch.setenv("FORGE_DESKTOP", "1")
        get_settings.cache_clear()
        assert "Settings" in get_settings().llm_setup_hint and ".env" not in get_settings().llm_setup_hint
    finally:
        monkeypatch.delenv("FORGE_DESKTOP", raising=False)
        get_settings.cache_clear()
