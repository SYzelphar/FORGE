"""Refuse requests that a web page in the user's browser could send to FORGE's local API (ADR-027).

FORGE listens on 127.0.0.1 and has no login: it is a single-user tool. Binding locally is not enough on
its own, because the user's browser is also local, and any page it shows can send requests here:

* DNS rebinding. A page on evil.example switches its DNS to 127.0.0.1. The browser then treats FORGE as
  that page's own origin, and the page can READ the responses: repository code, history. Every such request
  still says `Host: evil.example`, so only Host values naming this machine are accepted.
* Cross-site "simple" requests. A page can POST a form (for example a ZIP upload) to http://127.0.0.1:8000
  without any CORS preflight; CORS only stops it from reading the reply. Browsers attach an `Origin` header
  to such requests, so state-changing requests from a foreign Origin are refused.

Requests with no Origin header (curl, scripts, the evaluation harness) are allowed: no web page sent them.
A per-launch token (as DocLAMAR's Electron app uses) would add nothing here: FORGE's own UI is a web page
served by this process, so a token embedded in it is exactly as reachable as the page.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

Scope = dict[str, Any]
ASGIApp = Callable[[Scope, Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]], Awaitable[None]]


def host_name(host_header: str) -> str:
    """'localhost:8000' -> 'localhost', '[::1]:8000' -> '[::1]', '127.0.0.1' -> '127.0.0.1' (lower-cased)."""
    value = host_header.strip().lower()
    if value.startswith("["):
        end = value.find("]")
        return value[: end + 1] if end != -1 else value
    return value.rsplit(":", 1)[0] if value.count(":") == 1 else value


def origin_host(origin: str) -> str | None:
    """Host name of an Origin header, in the same form as host_name(); None for 'null' or garbage."""
    try:
        parts = urlsplit(origin.strip())
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    name = parts.hostname.lower()
    return f"[{name}]" if ":" in name else name


class LocalRequestGuard:
    """Pure ASGI middleware: Host allowlist on every request, Origin check on state-changing ones."""

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str]) -> None:
        self.app = app
        self.allowed = {host_name(h) for h in allowed_hosts if h.strip()}

    async def __call__(self, scope: Scope, receive: Any, send: Any) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        host = host_name(headers.get("host", ""))
        if host not in self.allowed:
            await _reject(scope, receive, send, 400, "host_not_allowed",
                          "FORGE only answers requests addressed to this machine (localhost / 127.0.0.1).",
                          {"host": host})
            return
        origin = headers.get("origin")
        if scope["type"] == "http" and scope.get("method") in UNSAFE_METHODS and origin is not None:
            if origin_host(origin) not in self.allowed:
                await _reject(scope, receive, send, 403, "origin_not_allowed",
                              "This request came from another website, so FORGE refused it.", {"origin": origin[:200]})
                return
        await self.app(scope, receive, send)


async def _reject(scope: Scope, receive: Any, send: Any, status: int, code: str, message: str, details: dict) -> None:
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
        return
    response = JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details}})
    await response(scope, receive, send)
