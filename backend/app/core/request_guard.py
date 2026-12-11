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

Desktop app only (ADR-029): the Electron shell starts the backend with a random per-launch token
(FORGE_API_TOKEN) and gives it to its own window as an HttpOnly, SameSite=Strict cookie. Then every /api
request must carry it (cookie or `X-FORGE-Token` header), so even a request that passes the checks above,
from any other program or browser on the machine, is refused. A token adds nothing when FORGE is served to
an ordinary browser tab (development, Compose): there the page itself would have to carry the token.
"""

from __future__ import annotations

import hmac
from collections.abc import Awaitable, Callable, Iterable
from http.cookies import CookieError, SimpleCookie
from typing import Any
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
TOKEN_COOKIE = "forge_token"
TOKEN_HEADER = "x-forge-token"
TOKEN_EXEMPT = frozenset({"/api/health"})  # liveness only, no data: the desktop shell polls it while starting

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

    def __init__(self, app: ASGIApp, allowed_hosts: Iterable[str], token: str | None = None) -> None:
        self.app = app
        self.allowed = {host_name(h) for h in allowed_hosts if h.strip()}
        self.token = token or None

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
        path = scope.get("path", "")
        if self.token and path.startswith("/api/") and path not in TOKEN_EXEMPT and not self._has_token(headers):
            await _reject(scope, receive, send, 401, "token_required",
                          "This FORGE instance only answers its own desktop window.", {})
            return
        await self.app(scope, receive, send)

    def _has_token(self, headers: dict[str, str]) -> bool:
        provided = headers.get(TOKEN_HEADER)
        if provided is None and "cookie" in headers:
            try:
                morsel = SimpleCookie(headers["cookie"]).get(TOKEN_COOKIE)
            except CookieError:
                morsel = None
            provided = morsel.value if morsel else None
        # compare_digest: no timing side channel on how much of the token matched
        return provided is not None and hmac.compare_digest(provided.encode(), self.token.encode())


async def _reject(scope: Scope, receive: Any, send: Any, status: int, code: str, message: str, details: dict) -> None:
    if scope["type"] == "websocket":
        await send({"type": "websocket.close", "code": 1008})
        return
    response = JSONResponse(status_code=status, content={"error": {"code": code, "message": message, "details": details}})
    await response(scope, receive, send)
