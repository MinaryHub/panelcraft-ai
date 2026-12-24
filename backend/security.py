"""HTTP-level protection: local-only access without login, request size limit, CORS and response headers."""

from __future__ import annotations

import ipaddress
import os
from typing import Optional
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.auth import auth_required, env_flag

MAX_UPLOAD_BYTES = int(float(os.getenv("PANELCRAFT_MAX_UPLOAD_MB", "20")) * 1024 * 1024)
MAX_BODY_BYTES = MAX_UPLOAD_BYTES + 1024 * 1024
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def allowed_origins() -> list[str]:
    configured = [o.strip().rstrip("/") for o in os.getenv("PANELCRAFT_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    if configured:
        return [o for o in configured if o != "*"]
    # The Android app is served from https://localhost inside its WebView and signs in with a bearer token.
    return ["https://localhost"] if auth_required() else []


def _is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _reject(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


def _local_mode_violation(request: Request) -> Optional[str]:
    """Without login, anyone who can reach the port is an administrator: accept this computer only.

    The Host check stops DNS rebinding, the Origin check stops other web pages opened in the same browser.
    """
    if auth_required() or env_flag("PANELCRAFT_ALLOW_OPEN_ACCESS"):
        return None
    host = urlsplit(f"//{request.headers.get('host', '')}").hostname
    if (
        not _is_loopback(request.client.host if request.client else None)
        or not _is_loopback(host)
        or "x-forwarded-for" in request.headers
    ):
        return "로그인 없이 실행 중인 서버는 같은 컴퓨터에서만 접속할 수 있습니다. 여러 사람이 쓰려면 PANELCRAFT_AUTH_REQUIRED=true 로 실행하세요."
    origin = request.headers.get("origin")
    if origin and request.method not in SAFE_METHODS:
        if urlsplit(origin).netloc != request.headers.get("host") and origin not in allowed_origins():
            return "다른 웹사이트에서 보낸 요청은 허용되지 않습니다."
    return None


def install(app: FastAPI) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        if violation := _local_mode_violation(request):
            return _reject(403, violation)
        length = request.headers.get("content-length", "")
        if length and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
            return _reject(413, f"요청이 너무 큽니다 (최대 {MAX_UPLOAD_BYTES // (1024 * 1024)}MB).")
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if request.url.path.startswith(("/api/", "/mcp")):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    origins = allowed_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["Content-Disposition"],
        )


def read_upload(file: UploadFile, limit: int = MAX_UPLOAD_BYTES) -> bytes:
    """Read an uploaded file without ever holding more than the limit."""
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"파일이 너무 큽니다 (최대 {limit // (1024 * 1024)}MB).")
    return data


def image_type(data: bytes) -> str:
    """Media type of a photo by its content, never by its name. SVG is not accepted because it can contain scripts."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise HTTPException(status_code=415, detail="JPG, PNG, WebP 사진만 등록할 수 있습니다.")
