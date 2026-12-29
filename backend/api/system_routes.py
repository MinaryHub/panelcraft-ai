"""Health, version, update check and the MCP endpoint."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response

from backend.api.deps import CurrentPrincipal
from backend.db import DatabaseSession, get_db_info
from backend.mcp_server import MCP_PROTOCOL_VERSION, get_mcp_server_metadata, handle_mcp_message
from backend.models import AppVersionInfo, UpdateCheckResponse, UpdateConfig
from backend.storage import get_update_config, save_update_config
from backend.updater import build_github_links, check_github_updates
from backend.version import get_app_version, get_runtime_info, read_changelog_entries

router = APIRouter(tags=["system"])


@router.get("/api/health")
def health() -> dict[str, str]:
    """Liveness and readiness: fails when the database cannot be reached."""
    with DatabaseSession() as conn:
        conn.execute("SELECT 1")
    return {
        "status": "ok",
        "service": "panelcraft-ai",
        "version": get_app_version(),
        "db_backend": get_db_info()["backend"],
        "mcp_endpoint": "/mcp",
    }


@router.get("/api/version", response_model=AppVersionInfo)
def version_info(principal: CurrentPrincipal) -> AppVersionInfo:
    cfg = get_update_config()
    runtime = get_runtime_info()
    return AppVersionInfo(
        **runtime,
        update_config=cfg,
        github_links=build_github_links(cfg.github_repo, runtime["app_version"]),
        changelog=read_changelog_entries(),
    )


@router.get("/api/update/config", response_model=UpdateConfig)
def update_config(principal: CurrentPrincipal) -> UpdateConfig:
    return get_update_config()


@router.post("/api/update/config", response_model=UpdateConfig)
def set_update_config(cfg: UpdateConfig, principal: CurrentPrincipal) -> UpdateConfig:
    principal.require_platform_admin()
    return save_update_config(cfg)


@router.post("/api/update/check", response_model=UpdateCheckResponse)
def check_updates(principal: CurrentPrincipal, cfg: Optional[UpdateConfig] = None) -> UpdateCheckResponse:
    return check_github_updates(cfg or get_update_config())


# --- Model Context Protocol (Streamable HTTP) ---

@router.get("/mcp")
def mcp_info(request: Request, principal: CurrentPrincipal) -> Response:
    if "text/event-stream" in request.headers.get("accept", ""):
        # The specification asks for 405 from a server that never opens a stream itself.
        return Response(status_code=405, headers={"Allow": "POST"})
    return JSONResponse(get_mcp_server_metadata(base_url=str(request.base_url)))


@router.post("/mcp")
async def mcp_rpc(request: Request, principal: CurrentPrincipal) -> Response:
    headers = {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION}
    try:
        payload: Any = json.loads(await request.body())
    except ValueError:
        error = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: invalid JSON"}}
        return JSONResponse(error, status_code=400, headers=headers)
    result = await run_in_threadpool(handle_mcp_message, payload, principal)
    if result is None:
        return Response(status_code=202)
    return JSONResponse(result, headers=headers)
