"""HTTP hardening for the local, login-free PanelCraft AI server.

The app has no accounts, so the browser is the main attack surface: any web page the
user visits can send requests to ``http://127.0.0.1:<port>``. This module provides:

* ``SecurityMiddleware`` (pure ASGI):
  - request IDs (``X-Request-ID``; a sane incoming value is honoured),
  - DNS-rebinding guard (``Host`` allowlist),
  - CSRF guard for state-changing methods (``Origin`` / ``Referer`` / ``Sec-Fetch-Site``),
  - cross-site sub-resource isolation for ``/api`` and ``/mcp`` (``Sec-Fetch-*``),
  - request-body size limit (413),
  - security response headers (CSP, nosniff, frame denial, ...),
  - a last-resort error handler returning ``{"detail", "request_id"}`` with 500.
* ``EnvCORSMiddleware``: CORS that is same-origin only unless origins are allowlisted.

Configuration (``PANELCRAFT_*``; legacy ``CIRCUITECT_*`` also honoured, see config.py):

``ALLOWED_HOSTS``    extra Host names (comma list, ``*`` disables the check, ``.example.com``
                     matches subdomains). localhost / 127.0.0.1 / [::1] are always allowed.
``ALLOWED_ORIGINS``  extra browser origins allowed for CORS and mutations
                     (comma list of ``scheme://host[:port]``; ``*`` allows any — not recommended).
``MAX_UPLOAD_MB``    max size of one uploaded file (default 15).
``MAX_REQUEST_MB``   max size of a non-multipart request body (default 16).

Settings are read per request (parsing is cached), so they can be changed in tests.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from contextvars import ContextVar
from functools import lru_cache
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.middleware.cors import CORSMiddleware

from backend.config import env
from backend.i18n import tr

logger = logging.getLogger("backend.security")

MIB = 1024 * 1024
DEFAULT_MAX_UPLOAD_MB = 15.0
DEFAULT_MAX_REQUEST_MB = 16.0
MULTIPART_OVERHEAD_BYTES = 1 * MIB  # form fields + part headers on top of the file

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:\-]{1,128}$")

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    """Request ID of the current request ("-" outside a request)."""
    return request_id_var.get()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _split_csv(raw: str) -> list[str]:
    return [p.strip() for p in raw.split(",") if p.strip()]


def _strip_host_port(host: str) -> str:
    """'Example.com:8080' -> 'example.com', '[::1]:80' -> '::1'."""
    host = host.strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end != -1 else host[1:]
    if host.count(":") == 1:  # host:port (a bare IPv6 literal has several colons)
        host = host.split(":", 1)[0]
    return host.rstrip(".")


@lru_cache(maxsize=16)
def _parse_allowed_hosts(raw: str) -> tuple[bool, frozenset[str], tuple[str, ...]]:
    """-> (allow_any, exact_names, suffixes)."""
    entries = _split_csv(raw)
    if "*" in entries:
        return True, frozenset(), ()
    exact = set(LOOPBACK_HOSTS)
    suffixes: list[str] = []
    for e in entries:
        if e.startswith("*."):
            e = e[1:]
        if e.startswith("."):
            suffix = _strip_host_port(e[1:])
            if suffix:
                suffixes.append("." + suffix)
        else:
            exact.add(_strip_host_port(e))
    return False, frozenset(exact), tuple(suffixes)


def _default_port(scheme: str) -> Optional[int]:
    return {"http": 80, "https": 443, "ws": 80, "wss": 443}.get(scheme)


def normalize_origin(value: str) -> Optional[str]:
    """'HTTP://Example.com' -> 'http://example.com:80'; None if not a usable origin."""
    try:
        parts = urlsplit(value.strip())
        scheme = parts.scheme.lower()
        host = (parts.hostname or "").lower()
        port = parts.port or _default_port(scheme)
    except ValueError:
        return None
    if not scheme or not host or port is None:
        return None
    if ":" in host:
        host = f"[{host}]"
    return f"{scheme}://{host}:{port}"


@lru_cache(maxsize=16)
def _parse_allowed_origins(raw: str) -> tuple[bool, frozenset[str], tuple[str, ...]]:
    """-> (allow_any, normalized origins, origins as configured for CORS)."""
    entries = _split_csv(raw)
    if "*" in entries:
        return True, frozenset(), ("*",)
    normalized = {n for e in entries if (n := normalize_origin(e))}
    cors = tuple(e.rstrip("/") for e in entries if normalize_origin(e))
    return False, frozenset(normalized), cors


def allowed_hosts_config() -> tuple[bool, frozenset[str], tuple[str, ...]]:
    return _parse_allowed_hosts(env("ALLOWED_HOSTS", "") or "")


def allowed_origins_config() -> tuple[bool, frozenset[str], tuple[str, ...]]:
    return _parse_allowed_origins(env("ALLOWED_ORIGINS", "") or "")


def _mb_setting(name: str, default: float) -> int:
    raw = env(name)
    try:
        value = float(raw) if raw not in (None, "") else default
    except ValueError:
        logger.warning("Ignoring invalid PANELCRAFT_%s=%r", name, raw)
        value = default
    if not value > 0:
        value = default
    return int(value * MIB)


def max_upload_bytes() -> int:
    return _mb_setting("MAX_UPLOAD_MB", DEFAULT_MAX_UPLOAD_MB)


def max_request_bytes() -> int:
    return _mb_setting("MAX_REQUEST_MB", DEFAULT_MAX_REQUEST_MB)


def is_host_allowed(host_header: Optional[str], client_host: Optional[str] = None) -> bool:
    """Host allowlist check (DNS-rebinding guard)."""
    if host_header is None:  # HTTP/1.0 without Host: not a browser
        return True
    allow_any, exact, suffixes = allowed_hosts_config()
    if allow_any:
        return True
    name = _strip_host_port(host_header)
    if name in exact or any(name.endswith(s) for s in suffixes):
        return True
    # Starlette's TestClient: its in-process transport reports the peer as "testclient",
    # which no real socket peer can produce, so this does not widen production access.
    return name == "testserver" and client_host == "testclient"


def _origin_matches_host(origin: str, host_header: Optional[str], allowed: frozenset[str], allow_any: bool) -> bool:
    if allow_any:
        return True
    norm = normalize_origin(origin)
    if norm is None:  # "null" (sandboxed iframe, file://) or garbage
        return False
    if norm in allowed:
        return True
    if not host_header:
        return False
    o = urlsplit(norm)
    try:
        h = urlsplit("//" + host_header.strip())
        h_host, h_port = (h.hostname or "").lower(), h.port
    except ValueError:
        return False
    if (o.hostname or "").lower() != h_host:
        return False
    # Browsers include non-default ports in Host; no port means the scheme's default.
    return (h_port or _default_port(o.scheme)) == o.port


# ---------------------------------------------------------------------------
# Response headers
# ---------------------------------------------------------------------------

# Web UI: ES modules + one classic boot script, all same-origin, no inline scripts.
# Inline style attributes are used throughout the UI and in the printable dossier.
APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
    "worker-src 'self'; manifest-src 'self'; media-src 'self' blob:; object-src 'none'; "
    "base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
# SVG drawings opened directly: render (inline styles, embedded images) but never run code.
SVG_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; frame-ancestors 'none'"
# JSON, CSV, XML, ZIP, ...: nothing to load or run.
DATA_CSP = "default-src 'none'; frame-ancestors 'none'"
# FastAPI's Swagger/ReDoc pages load their assets from a CDN with inline bootstrap code.
DOCS_PATHS = ("/docs", "/redoc")

STATIC_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"same-origin"),
    (b"x-frame-options", b"DENY"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=(), usb=(), interest-cohort=()"),
)


def _csp_for(path: str, content_type: str) -> Optional[str]:
    ctype = content_type.split(";", 1)[0].strip().lower()
    if path.startswith(DOCS_PATHS):
        return "frame-ancestors 'none'"
    if ctype in ("text/html", "application/javascript", "text/javascript"):
        # JS too: a service worker's own response CSP governs what it may fetch.
        return APP_CSP
    if ctype == "image/svg+xml":
        return SVG_CSP
    return DATA_CSP


def _with_security_headers(headers: Iterable[tuple[bytes, bytes]], path: str, request_id: str, corp: bool) -> list[tuple[bytes, bytes]]:
    out = list(headers)
    present = {k.lower() for k, _ in out}
    content_type = next((v.decode("latin-1") for k, v in out if k.lower() == b"content-type"), "")
    for k, v in STATIC_SECURITY_HEADERS:
        if k not in present:
            out.append((k, v))
    if b"content-security-policy" not in present:
        csp = _csp_for(path, content_type)
        if csp:
            out.append((b"content-security-policy", csp.encode("latin-1")))
    if corp and b"cross-origin-resource-policy" not in present:
        out.append((b"cross-origin-resource-policy", b"same-origin"))
    if b"x-request-id" not in present:
        out.append((b"x-request-id", request_id.encode("latin-1")))
    return out


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

class _BodyTooLarge(HTTPException):
    pass


def _too_large_detail(limit: int) -> str:
    mb = limit / MIB
    return tr(f"요청 본문이 너무 큽니다 (최대 {mb:g} MB).", f"Request body too large (max {mb:g} MB).")


class SecurityMiddleware:
    """Pure-ASGI request guard + response hardening. Install as the outermost app middleware
    (inside LanguageMiddleware so error messages are localized)."""

    def __init__(self, asgi_app) -> None:
        self.app = asgi_app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        hdrs: dict[str, str] = {}
        for k, v in scope.get("headers", []):
            hdrs.setdefault(k.decode("latin-1").lower(), v.decode("latin-1"))
        incoming_id = hdrs.get("x-request-id", "")
        rid = incoming_id if _REQUEST_ID_RE.match(incoming_id) else uuid.uuid4().hex
        rid_token = request_id_var.set(rid)
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET").upper()
        is_api = path.startswith("/api/") or path == "/mcp" or path.startswith("/mcp/")
        started = False

        async def send_wrapper(message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                message = {**message, "headers": _with_security_headers(message.get("headers", []), path, rid, corp=is_api)}
            await send(message)

        async def reject(status: int, detail: str) -> None:
            body = json.dumps({"detail": detail, "request_id": rid}, ensure_ascii=False).encode("utf-8")
            await send_wrapper({
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
            })
            await send_wrapper({"type": "http.response.body", "body": body})

        try:
            client = scope.get("client")
            client_host = client[0] if client else None
            host = hdrs.get("host")
            if not is_host_allowed(host, client_host):
                logger.warning("Rejected request with disallowed Host %r [request_id=%s]", host, rid)
                await reject(400, tr(
                    "허용되지 않은 Host 헤더입니다. 서버 주소로 접속하려면 PANELCRAFT_ALLOWED_HOSTS에 추가하세요.",
                    "Disallowed Host header. Add the server name to PANELCRAFT_ALLOWED_HOSTS to access it this way.",
                ))
                return

            reason = self._cross_site_reason(method, is_api, hdrs, host)
            if reason:
                logger.warning("Blocked cross-site %s %s (%s) [request_id=%s]", method, path, reason, rid)
                await reject(403, tr(
                    "교차 사이트 요청이 차단되었습니다. 다른 출처에서 호출하려면 PANELCRAFT_ALLOWED_ORIGINS에 추가하세요.",
                    "Cross-site request blocked. Add the calling origin to PANELCRAFT_ALLOWED_ORIGINS to allow it.",
                ))
                return

            is_multipart = hdrs.get("content-type", "").lower().startswith("multipart/")
            shown_limit = max_upload_bytes() if is_multipart else max_request_bytes()
            limit = shown_limit + MULTIPART_OVERHEAD_BYTES if is_multipart else shown_limit
            declared = hdrs.get("content-length", "")
            if declared.isdigit() and int(declared) > limit:
                await reject(413, _too_large_detail(shown_limit))
                return

            received = 0

            async def limited_receive():
                nonlocal received
                message = await receive()
                if message["type"] == "http.request":
                    received += len(message.get("body", b""))
                    if received > limit:
                        raise _BodyTooLarge(status_code=413, detail=_too_large_detail(shown_limit))
                return message

            await self.app(scope, limited_receive, send_wrapper)
        except _BodyTooLarge as exc:
            if not started:
                await reject(413, str(exc.detail))
        except Exception:
            logger.exception("Unhandled error in %s %s [request_id=%s]", method, path, rid)
            if not started:
                await reject(500, tr(
                    "내부 서버 오류가 발생했습니다. 요청 ID와 함께 문제를 보고해 주세요.",
                    "Internal server error. Please report the issue with the request ID.",
                ))
        finally:
            request_id_var.reset(rid_token)

    @staticmethod
    def _cross_site_reason(method: str, is_api: bool, hdrs: dict[str, str], host: Optional[str]) -> Optional[str]:
        """Why a request must be blocked as cross-site, or None.

        Requests without Origin/Referer/Sec-Fetch-* (curl, Electron main process, MCP
        clients, server-to-server) are allowed: they are not driven by a web page.
        """
        site = hdrs.get("sec-fetch-site", "").lower()
        allow_any, allowed, _ = allowed_origins_config()
        if method in UNSAFE_METHODS:
            origin = hdrs.get("origin")
            if origin is not None:
                if not _origin_matches_host(origin, host, allowed, allow_any):
                    return f"origin {origin!r}"
                return None  # explicitly same-origin / allowlisted, trust it over Sec-Fetch-Site
            referer = hdrs.get("referer")
            if referer:
                if not _origin_matches_host(referer, host, allowed, allow_any):
                    return "referer"
                return None
            if site == "cross-site" and not allow_any:
                return "sec-fetch-site"
            return None
        # Reads: let users follow links to the app, but stop other sites from embedding
        # API responses (<img>/<script>/<iframe> loads trigger exports and burn CPU).
        if is_api and site == "cross-site" and not allow_any:
            origin = hdrs.get("origin")
            if origin is not None and _origin_matches_host(origin, host, allowed, allow_any):
                return None  # CORS fetch from an allowlisted origin
            mode = hdrs.get("sec-fetch-mode", "").lower()
            dest = hdrs.get("sec-fetch-dest", "").lower()
            if not (mode == "navigate" and dest in ("document", "")):
                return "cross-site sub-resource"
        return None


class EnvCORSMiddleware:
    """CORS limited to ``PANELCRAFT_ALLOWED_ORIGINS`` (same-origin only when unset)."""

    def __init__(self, asgi_app) -> None:
        self.app = asgi_app
        self._cache: dict[tuple[str, ...], Any] = {}

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        _, _, origins = allowed_origins_config()
        if not origins:
            await self.app(scope, receive, send)
            return
        mw = self._cache.get(origins)
        if mw is None:
            mw = CORSMiddleware(
                self.app,
                allow_origins=list(origins),
                allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                allow_headers=["*"],
                expose_headers=["X-Request-ID", "Content-Disposition", "MCP-Protocol-Version"],
                max_age=600,
            )
            self._cache = {origins: mw}
        await mw(scope, receive, send)


# ---------------------------------------------------------------------------
# Secrets
# ---------------------------------------------------------------------------

MASK_CHAR = "\u2026"  # "…" never occurs in a real API key


def mask_secret(value: str) -> str:
    """'sk-proj-abcdef123456' -> 'sk-…3456'; '' -> ''. Short secrets reveal nothing."""
    if not value:
        return ""
    if len(value) >= 12:
        return f"{value[:3]}{MASK_CHAR}{value[-4:]}"
    return MASK_CHAR


def is_masked_placeholder(value: str) -> bool:
    """True for a value produced by ``mask_secret`` (or a bullet/asterisk-only placeholder)."""
    if MASK_CHAR in value:
        return True
    return bool(value) and set(value) <= {"*", "\u2022", "\u25cf"}
