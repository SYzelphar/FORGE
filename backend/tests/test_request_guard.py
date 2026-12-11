"""The local request guard (ADR-027): what a web page in the user's browser can and cannot do to FORGE."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.request_guard import host_name, origin_host
from app.main import app


@pytest.fixture(scope="module")
def client() -> TestClient:
    with TestClient(app) as test_client:
        yield test_client


def test_host_and_origin_parsing() -> None:
    assert host_name("localhost:8000") == "localhost" and host_name("127.0.0.1") == "127.0.0.1"
    assert host_name("[::1]:8000") == "[::1]" and host_name("LOCALHOST") == "localhost"
    assert host_name("localhost.evil.example") == "localhost.evil.example"  # a prefix match would be a hole
    assert origin_host("http://localhost:5173") == "localhost" and origin_host("http://[::1]:8000") == "[::1]"
    assert origin_host("null") is None and origin_host("file:///x.html") is None and origin_host("") is None


def test_dns_rebinding_is_refused(client: TestClient) -> None:
    # A page on evil.example that rebound its DNS to 127.0.0.1 still sends its own name as Host.
    response = client.get("/api/repositories", headers={"Host": "evil.example"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "host_not_allowed"
    assert client.get("/api/health", headers={"Host": "localhost.evil.example:8000"}).status_code == 400
    for local in ("127.0.0.1:8000", "localhost:5173", "[::1]:8000", "testserver"):
        assert client.get("/api/health", headers={"Host": local}).status_code == 200, local


def test_state_changing_requests_from_other_websites_are_refused(client: TestClient) -> None:
    # A cross-site form post (a "simple" request) reaches the server without a CORS preflight.
    for origin in ("https://evil.example", "null", "http://localhost.evil.example"):
        response = client.post("/api/repositories/git", json={"url": "https://github.com/psf/requests"},
                               headers={"Origin": origin})
        assert response.status_code == 403, origin
        assert response.json()["error"]["code"] == "origin_not_allowed"
    assert client.delete("/api/repositories/anything", headers={"Origin": "https://evil.example"}).status_code == 403


def test_forge_ui_and_non_browser_clients_still_work(client: TestClient) -> None:
    # FORGE's own UI (Vite dev server or the served build) and tools like curl, which send no Origin.
    for origin in ("http://localhost:5173", "http://127.0.0.1:8000", None):
        headers = {"Origin": origin} if origin else {}
        response = client.post("/api/repositories/git", json={"url": "not a url"}, headers=headers)
        assert response.status_code != 403, origin  # reaches validation (rejected for the bad URL, not the origin)
    # Reads from another site are not blocked here: CORS already stops the page from seeing the reply.
    assert client.get("/api/health", headers={"Origin": "https://evil.example"}).status_code == 200
