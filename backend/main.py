"""FastAPI entry point: application assembly, HTTP hardening and the static frontend."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from backend import config
from backend.api import auth_routes, project_routes, system_routes, workspace_routes
from backend.auth import jwt_secret
from backend.db import close_pool
from backend.models import TooManyLoadsError
from backend.storage import ConflictError, init_db
from backend.version import get_app_version

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

logger = logging.getLogger("panelcraft")

CONTENT_SECURITY_POLICY = "; ".join(
    (
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "connect-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    )
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    init_db()
    jwt_secret()  # Fail at startup, not at the first login, if the configured secret is unsafe.
    yield
    close_pool()


class BodySizeLimit:
    """Stops reading a request once it exceeds the limit, also when no Content-Length was sent."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Callable[[], Awaitable[Any]], send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # The multipart envelope needs some room on top of the file itself.
        limit = config.max_upload_bytes() + config.MIB
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        too_large = not declared.isdigit() or int(declared) > limit
        received = 0

        async def limited_receive() -> Any:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > limit:
                return {"type": "http.disconnect"}
            return message

        if too_large:
            response = JSONResponse({"detail": f"The request is larger than {limit // config.MIB} MB."}, 413)
            await response(scope, receive, send)
            return
        await self.app(scope, limited_receive, send)


def create_app() -> FastAPI:
    # The interactive API docs load scripts from a CDN, so they are left out of server deployments.
    docs = None if config.auth_required() else "/docs"
    application = FastAPI(
        title="PanelCraft AI API",
        version=get_app_version(),
        lifespan=lifespan,
        docs_url=docs,
        redoc_url=None,
        openapi_url="/openapi.json" if docs else None,
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request_id = uuid.uuid4().hex[:12]
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled error [%s] %s %s", request_id, request.method, request.url.path)
            response = JSONResponse(
                {"detail": f"Unexpected server error. Reference: {request_id}"}, status_code=500
            )
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.url.path != docs:
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if request.url.path.startswith(("/api", "/mcp")):
            response.headers["Cache-Control"] = "no-store"
        else:
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    application.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)
    application.add_middleware(BodySizeLimit)
    if config.cors_origins():
        application.add_middleware(
            CORSMiddleware,
            allow_origins=config.cors_origins(),
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "If-Match", "X-Sheet-Svg"],
            expose_headers=["Content-Disposition", "X-Request-ID"],
        )

    @application.exception_handler(ConflictError)
    async def conflict(_request: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @application.exception_handler(TooManyLoadsError)
    async def too_many_loads(_request: Request, exc: TooManyLoadsError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=400)

    for module in (system_routes, auth_routes, workspace_routes, project_routes):
        application.include_router(module.router)
    _mount_frontend(application)
    return application


def _mount_frontend(application: FastAPI) -> None:
    for folder in ("styles", "js", "icons"):
        application.mount(f"/{folder}", StaticFiles(directory=FRONTEND_DIR / folder), name=folder)

    @application.get("/manifest.json", include_in_schema=False)
    def manifest() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "manifest.json", media_type="application/manifest+json")

    @application.get("/sw.js", include_in_schema=False)
    def service_worker() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "sw.js", media_type="application/javascript")

    @application.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")


app = create_app()
