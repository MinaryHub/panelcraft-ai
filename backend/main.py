"""FastAPI entry point for PanelCraft AI v0.6 — single-user local workspace (no user accounts).

Features:
- Multi-organization workspaces (tenants) with an audit log attributed to the local operator
- Unified SQLite (embedded) & PostgreSQL (Cloud SaaS) database adapter
- Interactive 2D Mounting Plate Drag-and-Drop persistence + live collision check + duct-routed wire BOM
- Deterministic electrical sizing, 7 electrical vendors, 6 PLC vendors, EPLAN AML, PLCopen XML, Full ZIP
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
from collections import OrderedDict
from contextlib import asynccontextmanager
from contextvars import ContextVar
import re
import urllib.parse
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from backend.actor import local_actor
from backend.config import env
from backend.db import get_db_info
from backend.mcp_server import get_mcp_server_metadata, handle_mcp_jsonrpc
from backend.engine.calculator import compute_electrical_and_bom
from backend.engine.copilot import generate_interlock_code, parse_nl_spec
from backend.engine.io_plc import build_plc_and_io
from backend.engine.layout import build_panel_layout
from backend.engine.llm_gateway import llm_base_url_error, test_llm_connection
from backend.engine.macros import STANDARD_MACROS, generate_eplan_ema_xml, instantiate_macro_units
from backend.engine.rules import run_design_verification
from backend.engine.schematic import build_terminals, synthesize_schematics
from backend.exporters import (
    export_bom_csv,
    export_engineering_dossier_html,
    export_eplan_aml,
    export_eplan_parts_csv,
    export_fat_checklist_md,
    export_full_package_zip,
    export_io_csv,
    export_plcopen_xml,
    export_project_dxf,
    export_project_layout_dxf,
    export_terminals_csv,
    export_wire_labels_csv,
)
from backend.i18n import get_lang, reset_lang, set_lang, tr
from backend.importers import (
    export_catalog_template_csv,
    export_load_template_csv,
    extract_pdf_text,
    parse_catalog_file,
    parse_loads_file,
    validate_document_upload,
    validate_tabular_upload,
)
from backend.models import (
    AppVersionInfo,
    AuditLogEntry,
    BomItem,
    CircuitMacroTemplate,
    ComputedDesign,
    CopilotParseRequest,
    CopilotParseResponse,
    CustomCatalogItem,
    CustomEplanMacro,
    CustomEplanMacroRequest,
    ImportCatalogResponse,
    ImportLoadsResponse,
    InterlockRequest,
    InterlockResponse,
    LayoutPositionsUpdateRequest,
    LlmConfig,
    LlmConfigUpdate,
    LlmConfigView,
    LoadUnit,
    Project,
    ProjectSettings,
    RevisionRecord,
    RuleCheckItem,
    TenantOrg,
    UpdateCheckResponse,
    UpdateConfig,
)
from backend.storage import (
    clear_custom_catalog,
    create_revision,
    delete_custom_catalog_item,
    delete_custom_macro,
    delete_project,
    diff_revisions,
    get_llm_config,
    get_project,
    get_revision,
    get_tenant,
    get_update_config,
    init_db,
    list_audit_logs,
    list_custom_catalog,
    list_custom_macros,
    list_projects,
    list_revisions,
    list_tenants,
    ping_db,
    record_audit_log,
    save_llm_config,
    save_project,
    save_tenant,
    save_update_config,
    update_revision_status,
    upsert_custom_catalog_items,
    upsert_custom_macro,
)
from backend.security import (
    EnvCORSMiddleware,
    SecurityMiddleware,
    is_masked_placeholder,
    mask_secret,
    max_upload_bytes,
)
from backend.updater import build_github_links, check_github_updates
from backend.version import get_app_version, get_runtime_info, read_changelog_entries

logger = logging.getLogger("backend.main")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

# Each load expands into calculations, I/O channels, terminals and schematic content; cap
# one project so a single request cannot hang the worker (PANELCRAFT_MAX_PROJECT_LOADS).
DEFAULT_MAX_PROJECT_LOADS = 2000

EXPORT_FORMATS = frozenset({
    "bom_csv", "io_csv", "terminals_csv", "plc_st", "dxf", "layout_dxf", "layout_svg", "eplan_aml",
    "eplan_ema", "plcopen_xml", "eplan_parts_csv", "wire_labels_csv", "dossier_html", "package_zip",
    "fat_md", "svg",
})

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    lifespan=_lifespan,
    title="PanelCraft AI — Industrial Control Panel Design API",
    description="Single-user local tool (no user accounts). Organizations/workspaces, projects, revisions and exports.",
    version=get_app_version(),
)

def resolve_request_lang(query_string: bytes, headers: list[tuple[bytes, bytes]]) -> str:
    """Pick the UI language for backend-generated text.

    Priority: ``?lang=`` query param, then ``X-Lang`` header, then ``Accept-Language``
    (Korean only when it starts with "ko"), else English.
    """
    for key, value in urllib.parse.parse_qsl(query_string.decode("latin-1"), keep_blank_values=False):
        if key == "lang" and value.strip():
            return value
    hdrs = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in headers}
    x_lang = hdrs.get("x-lang", "").strip()
    if x_lang:
        return x_lang
    if hdrs.get("accept-language", "").strip().lower().startswith("ko"):
        return "ko"
    return "en"


class LanguageMiddleware:
    """Pure-ASGI middleware binding the request language to ``backend.i18n``'s ContextVar.

    Implemented as raw ASGI (not BaseHTTPMiddleware) so the value is set in the same
    context the endpoint runs in, and is reset once the whole response has been sent.
    """

    def __init__(self, asgi_app) -> None:
        self.app = asgi_app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        headers = scope.get("headers", [])
        token = set_lang(resolve_request_lang(scope.get("query_string", b""), headers))
        lite_token = DESIGN_LITE.set(any(k.lower() == b"x-design-lite" and v.strip() == b"1" for k, v in headers))
        try:
            await self.app(scope, receive, send)
        finally:
            DESIGN_LITE.reset(lite_token)
            reset_lang(token)


class StaticCacheMiddleware:
    """Cache headers for the web UI's static files (pure ASGI).

    Icons rarely change → cache for a week. App code/CSS/HTML use ``no-cache`` so the
    browser always revalidates (cheap 304 via ETag) and never runs stale code.
    """

    LONG = b"public, max-age=604800"
    REVALIDATE = b"no-cache"

    def __init__(self, asgi_app) -> None:
        self.app = asgi_app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("method") not in ("GET", "HEAD"):
            await self.app(scope, receive, send)
            return
        path: str = scope.get("path", "")
        if path.startswith("/icons/"):
            policy = self.LONG
        elif path == "/" or path.startswith(("/js/", "/styles/")) or path in ("/manifest.json", "/sw.js"):
            policy = self.REVALIDATE
        else:
            await self.app(scope, receive, send)
            return

        async def send_with_cache(message) -> None:
            if message["type"] == "http.response.start" and message.get("status") == 200:
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                headers.append((b"cache-control", policy))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_cache)


# Middleware order (add_middleware puts the last one outermost):
#   LanguageMiddleware → SecurityMiddleware → EnvCORSMiddleware → StaticCacheMiddleware → GZip → app
# Language is outermost so security rejections and the 500 handler are localized;
# SecurityMiddleware sees every request first (Host/Origin checks, body limit, headers).
# Design payloads are large, highly repetitive JSON/SVG (8.8 MB → ~450 KB for a
# 400-load project); compress everything above 1 KB.
# Level 5: ~8x faster than the default 9 on multi-MB designs for ~15% larger output.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(StaticCacheMiddleware)
app.add_middleware(EnvCORSMiddleware)
app.add_middleware(SecurityMiddleware)
app.add_middleware(LanguageMiddleware)


def _content_disposition(filename: str, disposition: str = "attachment") -> str:
    """Build a safe Content-Disposition header value.

    Filenames embed user-controlled project IDs / macro names. Raw interpolation let a
    quote or CR/LF break out of the header (rejected by the server -> 500) and any
    non-Latin-1 character (e.g. Korean project IDs) crash header encoding. Emit an ASCII
    fallback plus an RFC 5987 `filename*` carrying the original UTF-8 name.
    """
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "download"
    value = f'{disposition}; filename="{ascii_name}"'
    if ascii_name != filename:
        value += f"; filename*=UTF-8''{urllib.parse.quote(filename, safe='')}"
    return value


# ---------------------------------------------------------------------------
# Computed-design cache (P7) and lightweight client responses (P5)
# ---------------------------------------------------------------------------

# Set per request by LanguageMiddleware from the "X-Design-Lite: 1" header the web UI sends.
DESIGN_LITE: ContextVar[bool] = ContextVar("design_lite", default=False)

_DESIGN_CACHE: "OrderedDict[str, ComputedDesign]" = OrderedDict()
_DESIGN_CACHE_LOCK = threading.Lock()
_DESIGN_CACHE_MAX = 8  # a 400-load design is tens of MB in memory; keep the cache bounded


def _design_cache_key(project: Project, tenant_name: str, catalog: list, macros: list) -> str:
    """Content hash of every input that affects the computed design (incl. UI language)."""
    h = hashlib.sha256()
    h.update(get_lang().encode())
    h.update(b"\0" + tenant_name.encode())
    h.update(b"\0" + project.model_dump_json().encode())
    for item in catalog:
        h.update(b"\0c" + item.model_dump_json().encode())
    for item in macros:
        h.update(b"\0m" + item.model_dump_json().encode())
    return h.hexdigest()


def clear_design_cache() -> None:
    with _DESIGN_CACHE_LOCK:
        _DESIGN_CACHE.clear()


def design_for_client(design: ComputedDesign) -> ComputedDesign:
    """Strip the large SVG drawings when the web UI asked for a lite payload.

    The UI fetches a single schematic sheet or the layout SVG on demand via the
    export endpoints (served from the design cache), so every save/edit response
    no longer carries hundreds of sheets it does not display.
    """
    if not DESIGN_LITE.get():
        return design
    return design.model_copy(
        update={
            "schematic_sheets": [sh.model_copy(update={"svg": ""}) for sh in design.schematic_sheets],
            "panel_layout": design.panel_layout.model_copy(update={"svg": "", "svg_thermal": ""}),
        }
    )


def compute_full_design(
    project: Project,
    custom_catalog: list[CustomCatalogItem] | None = None,
    custom_macros: list[CustomEplanMacro] | None = None,
) -> ComputedDesign:
    """Cached front door for the SSOT pipeline.

    Results are keyed by a hash of all inputs (project JSON, organization title block,
    company catalog, company macros, language), so any edit — from the UI, MCP or
    another process — naturally misses the cache. Callers treat designs as read-only.
    """
    tenant = get_tenant(project.tenant_id)
    tenant_name = tenant.titleblock_company if tenant else "PanelCraft AI Organization"
    catalog = custom_catalog if custom_catalog is not None else list_custom_catalog(tenant_id=project.tenant_id)
    macros = custom_macros if custom_macros is not None else list_custom_macros(tenant_id=project.tenant_id)
    key = _design_cache_key(project, tenant_name, catalog, macros)
    with _DESIGN_CACHE_LOCK:
        hit = _DESIGN_CACHE.get(key)
        if hit is not None:
            _DESIGN_CACHE.move_to_end(key)
            return hit
    design = _compute_full_design_uncached(project, tenant_name, catalog, macros)
    with _DESIGN_CACHE_LOCK:
        _DESIGN_CACHE[key] = design
        _DESIGN_CACHE.move_to_end(key)
        while len(_DESIGN_CACHE) > _DESIGN_CACHE_MAX:
            _DESIGN_CACHE.popitem(last=False)
    return design


def _compute_full_design_uncached(
    project: Project,
    tenant_name: str,
    catalog: list[CustomCatalogItem],
    macros: list[CustomEplanMacro],
) -> ComputedDesign:
    """Execute full SSOT pipeline: PLC/I/O -> Sizing/IEC60909/60890/BOM -> 2D Layout & Wire Routing -> Rules -> Schematics."""
    project = project.model_copy(deep=True)  # the cached result must not alias the caller's object
    plc_modules, plc_channels, st_code = build_plc_and_io(project)
    power_summary, load_calcs, bom, bom_total = compute_electrical_and_bom(project, plc_modules, catalog, macros)
    terminals = build_terminals(load_calcs, plc_channels)
    panel_layout = build_panel_layout(project, power_summary, load_calcs, plc_modules)

    # Inject duct-routed Panel Internal Wiring directly into BOM (unit = M)
    next_line = len(bom) + 1
    for w in panel_layout.wire_length_summary:
        wire_std = f"UL 1015 {w.wire_awg} ({w.wire_sq} SQ)" if project.settings.standard_profile == "UL 508A" else f"HIV {w.wire_sq} SQ ({w.wire_awg})"
        bom.append(
            BomItem(
                line_no=next_line,
                category=tr("판넬 내부 배선 (Panel Wire)", "Panel Internal Wiring"),
                iec_tags=["-W_INT"],
                manufacturer="LS Cable / KIV",
                part_number=f"KIV-{w.wire_sq}SQ",
                spec=f"{wire_std} — {w.purpose} ({w.route_count} routes, duct-routed)",
                quantity=int(w.total_length_m),
                unit="M",
                unit_price_krw=w.unit_price_per_m_krw,
                total_price_krw=w.total_price_krw,
                lead_time_days=2,
                lifecycle_status="Auto-Routed",
            )
        )
        bom_total += w.total_price_krw
        next_line += 1

    rule_checks = run_design_verification(project, power_summary, load_calcs, plc_modules, plc_channels)
    for issue in panel_layout.layout_issues:
        rule_checks.insert(
            0,
            RuleCheckItem(
                rule_id=issue.code,
                severity=issue.severity,
                category="DRC",
                standard_ref="IEC 61439-1 / Mounting Plate 2D",
                target_tag=", ".join(issue.targets),
                title="2D Mounting Plate Collision / Clearance Alert",
                detail=issue.message,
                recommendation="Adjust component coordinates in '05 2D Panel Layout' or click Auto-Reset Layout.",
            ),
        )

    schematics = synthesize_schematics(project, power_summary, load_calcs, plc_modules, plc_channels, tenant_name=tenant_name)
    return ComputedDesign(
        project=project,
        tenant_name=tenant_name,
        power_summary=power_summary,
        load_calculations=load_calcs,
        bom=bom,
        bom_total_krw=bom_total,
        plc_modules=plc_modules,
        plc_channels=plc_channels,
        plc_st_code=st_code,
        terminals=terminals,
        rule_checks=rule_checks,
        schematic_sheets=schematics,
        panel_layout=panel_layout,
    )


# --- App Version, Auto-Update & GitHub Community Endpoints ---

@app.get("/api/health")
def health() -> JSONResponse:
    """Liveness + readiness: 200 when the database answers, 503 otherwise."""
    db_ok = ping_db()
    db_info = get_db_info()
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": "ok" if db_ok else "degraded",
            "service": "panelcraft-ai",
            "version": get_app_version(),
            "db": "ok" if db_ok else "error",
            "db_backend": db_info["backend"],
            "mcp_endpoint": "/mcp",
        },
        headers={"Cache-Control": "no-store"},
    )


# --- Model Context Protocol (MCP) Streamable HTTP Endpoint ---

@app.get("/mcp")
def api_mcp_info(request: Request) -> dict:
    base_url = str(request.base_url).rstrip("/")
    return get_mcp_server_metadata(base_url=base_url)


MCP_MAX_BATCH = 50


@app.post("/mcp")
async def api_mcp_rpc(request: Request) -> Response:
    try:
        payload = await request.json()
    except ValueError as exc:  # JSONDecodeError / UnicodeDecodeError (body-limit errors propagate)
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
        )

    if isinstance(payload, list):
        if len(payload) > MCP_MAX_BATCH:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": f"Invalid Request: batch larger than {MCP_MAX_BATCH}."}},
            )
        responses = [r for item in payload if (r := handle_mcp_jsonrpc(item)) is not None]
        if not responses:
            return Response(status_code=202)
        return JSONResponse(content=responses, headers={"MCP-Protocol-Version": "2025-03-26"})

    resp = handle_mcp_jsonrpc(payload)
    if resp is None:
        return Response(status_code=202)
    return JSONResponse(content=resp, headers={"MCP-Protocol-Version": "2025-03-26"})


@app.delete("/mcp")
def api_mcp_close_session() -> Response:
    return Response(status_code=204)


@app.get("/api/version", response_model=AppVersionInfo)
def api_version_info() -> AppVersionInfo:
    rt = get_runtime_info()
    ucfg = get_update_config()
    return AppVersionInfo(
        app_version=rt["app_version"],
        os=rt["os"],
        os_release=rt["os_release"],
        arch=rt["arch"],
        python_version=rt["python_version"],
        update_config=ucfg,
        github_links=build_github_links(ucfg.github_repo, rt["app_version"]),
        changelog=read_changelog_entries(),
    )


@app.get("/api/update/config", response_model=UpdateConfig)
def api_get_update_config() -> UpdateConfig:
    return get_update_config()


@app.post("/api/update/config", response_model=UpdateConfig)
def api_save_update_config(cfg: UpdateConfig) -> UpdateConfig:
    return save_update_config(cfg)


@app.post("/api/update/check", response_model=UpdateCheckResponse)
def api_check_updates(cfg: Optional[UpdateConfig] = None) -> UpdateCheckResponse:
    active_cfg = cfg or get_update_config()
    return check_github_updates(active_cfg)


# --- Multi-Tenant Manufacturer Organizations ---

@app.get("/api/tenants", response_model=list[TenantOrg])
def api_list_tenants() -> list[TenantOrg]:
    return list_tenants()


@app.post("/api/tenants", response_model=TenantOrg)
def api_create_tenant(tenant: TenantOrg) -> TenantOrg:
    actor = local_actor()
    saved = save_tenant(tenant)
    if not list_projects(tenant_id=saved.id):
        starter_id = f"PRJ-{saved.id[-4:].upper()}01"
        if get_project(starter_id) is not None:
            # IDs derived from the last 4 chars collide across tenants (e.g. "bat" -> PRJ-BAT01);
            # upserting would silently overwrite and re-parent another tenant's project.
            starter_id = f"{starter_id}-{uuid.uuid4().hex[:4].upper()}"
        starter = Project(
            id=starter_id,
            tenant_id=saved.id,
            name=f"{saved.name} Starter Control Panel",
            client=saved.name,
            settings=ProjectSettings(
                standard_profile=saved.default_standard,
                power_system="3P_480V_60Hz" if saved.default_standard == "UL 508A" else "3P_380V_60Hz",
                preferred_vendor=saved.default_vendor,
                plc_vendor=saved.default_plc,
            ),
            loads=[
                LoadUnit(id="st1", tag="CONV_01", name="Main Transfer Conveyor VFD", load_type="motor_inv", power_kw=1.5, quantity=2, voltage=480 if saved.default_standard == "UL 508A" else 380, phases=3),
                LoadUnit(id="st2", tag="SRV_01", name="Handling Servo Axis", load_type="servo", power_kw=0.75, quantity=2, voltage=220, phases=1),
                LoadUnit(id="st3", tag="SOL_01", name="Pneumatic Actuator Valves", load_type="solenoid_group", quantity=8, voltage=24, phases=0),
                LoadUnit(id="st4", tag="SAFETY_01", name="Line E-Stop Safety Circuit", load_type="safety_circuit", quantity=2, voltage=24, phases=0, safety_level="PLd"),
            ],
        )
        save_project(starter)
    record_audit_log(saved.id, "ORG", "TENANT_CREATED", f"Created organization '{saved.name}'", actor=actor)
    return saved


# --- Standard & Company EPLAN .ema Circuit Macro Library & Audit Log ---

@app.get("/api/macros", response_model=list[CircuitMacroTemplate])
def api_list_macros() -> list[CircuitMacroTemplate]:
    return STANDARD_MACROS


@app.get("/api/macros/custom", response_model=list[CustomEplanMacro])
def api_list_custom_macros(tenant_id: Optional[str] = None) -> list[CustomEplanMacro]:
    return list_custom_macros(tenant_id=tenant_id)


@app.post("/api/macros/custom", response_model=CustomEplanMacro)
def api_upsert_custom_macro(
    body: CustomEplanMacroRequest,
) -> CustomEplanMacro:
    actor = local_actor()
    mid = (body.id or "").strip() or f"EMA-{uuid.uuid4().hex[:6].upper()}"
    item = CustomEplanMacro(
        id=mid,
        tenant_id=body.tenant_id,
        macro_code=body.macro_code.strip(),
        eplan_file=body.eplan_file.strip(),
        variant=(body.variant.strip().upper()[:1] or "A"),
        representation_type=body.representation_type,
        target_load_type=body.target_load_type,
        name=body.name.strip(),
        description=body.description.strip(),
        placeholder_vars=body.placeholder_vars,
    )
    saved = upsert_custom_macro(item)
    record_audit_log(saved.tenant_id, "MACRO_LIB", "EPLAN_MACRO_SAVED", f"Saved .ema macro {saved.macro_code} -> {saved.eplan_file} (Var {saved.variant})", actor=actor)
    return saved


@app.delete("/api/macros/custom/{macro_id}")
def api_delete_custom_macro(
    macro_id: str,
) -> dict[str, bool]:
    ok = delete_custom_macro(macro_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Custom EPLAN macro not found.")
    return {"deleted": True}


@app.post("/api/projects/{project_id}/macros/{macro_id}", response_model=ComputedDesign)
def api_apply_macro(project_id: str, macro_id: str) -> ComputedDesign:
    actor = local_actor()
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    units = instantiate_macro_units(macro_id, prj)
    if not units:
        raise HTTPException(status_code=404, detail="Macro not found.")
    prj.loads.extend(units)
    save_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "MACRO_APPLIED", f"Inserted macro {macro_id} (+{len(units)} units)", actor=actor)
    return design_for_client(compute_full_design(prj))


@app.get("/api/audit", response_model=list[AuditLogEntry])
def api_list_audit(tenant_id: Optional[str] = None, limit: int = 30) -> list[AuditLogEntry]:
    # Clamp: negative means "no limit" in SQLite and >2^63 overflowed the driver (500).
    limit = max(1, min(limit, 500))
    return [AuditLogEntry(**row) for row in list_audit_logs(tenant_id=tenant_id, limit=limit)]


# --- Project & Interactive 2D Layout Endpoints ---

@app.get("/api/projects", response_model=list[Project])
def api_list_projects(tenant_id: Optional[str] = None) -> list[Project]:
    return list_projects(tenant_id=tenant_id)


@app.get("/api/projects/{project_id}/design", response_model=ComputedDesign)
def api_get_computed_design(project_id: str) -> ComputedDesign:
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    return design_for_client(compute_full_design(prj))


@app.post("/api/projects", response_model=ComputedDesign)
def api_save_and_compute_project(project: Project) -> ComputedDesign:
    actor = local_actor()
    _check_project_id(project.id)
    _check_load_count(len(project.loads))
    saved = save_project(project)
    record_audit_log(saved.tenant_id, saved.id, "PROJECT_SAVED", f"Updated '{saved.name}' ({len(saved.loads)} loads, {saved.settings.preferred_vendor}/{saved.settings.plc_vendor})", actor=actor)
    return design_for_client(compute_full_design(saved))


@app.post("/api/projects/{project_id}/layout/positions", response_model=ComputedDesign)
def api_update_layout_positions(
    project_id: str,
    body: LayoutPositionsUpdateRequest,
) -> ComputedDesign:
    actor = local_actor()
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    merged = dict(prj.layout_overrides)
    for tag, coords in body.positions.items():
        if "x_mm" in coords and "y_mm" in coords:
            x, y = float(coords["x_mm"]), float(coords["y_mm"])
            if not (math.isfinite(x) and math.isfinite(y)):
                raise HTTPException(status_code=400, detail=f"Non-finite coordinates for {tag}.")
            merged[tag] = {"x_mm": round(x, 1), "y_mm": round(y, 1)}
    prj.layout_overrides = merged
    save_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LAYOUT_MOVED", f"Updated 2D positions for {', '.join(body.positions.keys())}", actor=actor)
    return design_for_client(compute_full_design(prj))


@app.post("/api/projects/{project_id}/layout/reset", response_model=ComputedDesign)
def api_reset_layout_positions(project_id: str) -> ComputedDesign:
    actor = local_actor()
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    prj.layout_overrides = {}
    save_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LAYOUT_RESET", "Reset 2D mounting plate layout to IEC 61439 auto-placement", actor=actor)
    return design_for_client(compute_full_design(prj))


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str) -> dict[str, bool]:
    prj = get_project(project_id)
    ok = delete_project(project_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Project not found.")
    if prj:
        record_audit_log(prj.tenant_id, prj.id, "PROJECT_DELETED", f"Deleted '{prj.name}' ({len(prj.loads)} loads)", actor=local_actor())
    return {"deleted": True}


# --- Excel / CSV Importers & Custom Company Catalog (Tenant-Scoped) ---

def _max_project_loads() -> int:
    raw = env("MAX_PROJECT_LOADS")
    try:
        return max(1, int(raw)) if raw else DEFAULT_MAX_PROJECT_LOADS
    except ValueError:
        return DEFAULT_MAX_PROJECT_LOADS


_BAD_ID_RE = re.compile(r"[\\/\x00-\x1f\x7f]")


def _check_project_id(project_id: str) -> None:
    """IDs end up in URLs, file names and ZIP entry paths: no separators/control chars."""
    if not project_id.strip() or len(project_id) > 128 or _BAD_ID_RE.search(project_id) or project_id.strip() in (".", ".."):
        raise HTTPException(status_code=400, detail=tr(
            "프로젝트 ID는 1~128자이며 '/', '\\', 제어 문자를 포함할 수 없습니다.",
            "Project ID must be 1–128 characters without '/', '\\' or control characters.",
        ))


def _check_load_count(count: int) -> None:
    limit = _max_project_loads()
    if count > limit:
        raise HTTPException(status_code=400, detail=tr(
            f"부하 항목이 너무 많습니다 ({count:,}개, 최대 {limit:,}개).",
            f"Too many loads in one project ({count:,}, max {limit:,}).",
        ))


async def _read_upload(file: UploadFile, kind: str) -> bytes:
    """Read an uploaded file with a hard size cap (413) and type validation (400)."""
    limit = max_upload_bytes()
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise HTTPException(status_code=413, detail=tr(
                f"파일이 너무 큽니다 (최대 {limit / (1024 * 1024):g} MB).",
                f"File too large (max {limit / (1024 * 1024):g} MB).",
            ))
        chunks.append(chunk)
    raw = b"".join(chunks)
    try:
        if kind == "document":
            validate_document_upload(file.filename or "", raw)
        else:
            validate_tabular_upload(file.filename or "", raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return raw


@app.post("/api/projects/{project_id}/import/loads", response_model=ImportLoadsResponse)
async def api_import_loads(
    project_id: str,
    file: UploadFile = File(...),
    mode: str = Form("replace"),
) -> ImportLoadsResponse:
    actor = local_actor()
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    if mode not in ("replace", "append"):
        raise HTTPException(status_code=400, detail=tr("mode는 'replace' 또는 'append'여야 합니다.", "mode must be 'replace' or 'append'."))
    raw = await _read_upload(file, "tabular")
    try:
        units, skipped, warnings = parse_loads_file(file.filename or "loads.csv", raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not units:
        raise HTTPException(status_code=400, detail=tr("유효한 부하 행이 없습니다. ", "No valid load rows found. ") + "; ".join(warnings[:20]))
    _check_load_count(len(units) + (len(prj.loads) if mode == "append" else 0))
    if mode == "append":
        prj.loads.extend(units)
    else:
        prj.loads = units
    save_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LOADS_IMPORTED", f"Imported {len(units)} loads from '{file.filename}' ({mode})", actor=actor)
    design = compute_full_design(prj)
    return ImportLoadsResponse(imported_count=len(units), skipped_rows=skipped, warnings=warnings, design=design_for_client(design))


@app.get("/api/catalog/custom", response_model=list[CustomCatalogItem])
def api_list_custom_catalog(tenant_id: Optional[str] = None) -> list[CustomCatalogItem]:
    return list_custom_catalog(tenant_id=tenant_id)


@app.post("/api/import/catalog", response_model=ImportCatalogResponse)
async def api_import_catalog(
    file: UploadFile = File(...),
    tenant_id: str = Form("TENANT-KBAT"),
) -> ImportCatalogResponse:
    actor = local_actor()
    raw = await _read_upload(file, "tabular")
    try:
        items, warnings = parse_catalog_file(file.filename or "catalog.csv", raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not items:
        raise HTTPException(status_code=400, detail=tr("유효한 카탈로그 행이 없습니다. ", "No valid catalog rows found. ") + "; ".join(warnings[:20]))
    all_items = upsert_custom_catalog_items(items, tenant_id=tenant_id)
    record_audit_log(tenant_id, "CATALOG", "CATALOG_IMPORTED", f"Uploaded {len(items)} company parts from '{file.filename}'", actor=actor)
    return ImportCatalogResponse(imported_count=len(items), total_custom_items=len(all_items), warnings=warnings, items=all_items)


@app.delete("/api/catalog/custom/{item_id}")
def api_delete_custom_catalog_item(
    item_id: str,
    tenant_id: Optional[str] = None,
) -> dict[str, bool]:
    if item_id == "__ALL__":
        clear_custom_catalog(tenant_id=tenant_id)
        return {"deleted": True}
    ok = delete_custom_catalog_item(item_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Catalog item not found.")
    return {"deleted": True}


@app.get("/api/templates/{kind}")
def api_download_template(kind: str) -> Response:
    if kind == "loads_csv":
        return Response(
            content=export_load_template_csv(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="PanelCraft_LoadSchedule_Template.csv"'},
        )
    if kind == "catalog_csv":
        return Response(
            content=export_catalog_template_csv(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="PanelCraft_CompanyCatalog_Template.csv"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported template kind.")


# --- External / Local LLM Gateway & AI Copilot ---

def _llm_view(cfg: LlmConfig) -> LlmConfigView:
    """Never send the stored API key back to the browser."""
    return LlmConfigView(**{**cfg.model_dump(), "api_key": mask_secret(cfg.api_key)}, has_api_key=bool(cfg.api_key))


def _same_endpoint_origin(a: str, b: str) -> bool:
    try:
        pa, pb = urllib.parse.urlsplit(a.strip()), urllib.parse.urlsplit(b.strip())
        return (pa.scheme.lower(), pa.hostname, pa.port) == (pb.scheme.lower(), pb.hostname, pb.port)
    except ValueError:
        return False


def _resolve_llm_key(incoming: LlmConfig, stored: LlmConfig, clear: bool = False) -> str:
    """Pick the API key to use for a client-posted config.

    The UI only ever sees a masked key, so a masked/empty value means "keep the stored
    key" — but only for the same endpoint origin, so a changed base URL can never be
    used to send the stored key to another server.
    """
    key = incoming.api_key.strip()
    if clear:
        return ""
    if key and not is_masked_placeholder(key):
        return key
    if stored.api_key and _same_endpoint_origin(incoming.base_url, stored.base_url):
        return stored.api_key
    return ""


def _check_llm_url(cfg: LlmConfig) -> None:
    if cfg.provider != "builtin":
        err = llm_base_url_error(cfg.base_url)
        if err:
            raise HTTPException(status_code=400, detail=err)


@app.get("/api/llm/config", response_model=LlmConfigView)
def api_get_llm_config() -> LlmConfigView:
    return _llm_view(get_llm_config())


@app.post("/api/llm/config", response_model=LlmConfigView)
def api_save_llm_config(cfg: LlmConfigUpdate) -> LlmConfigView:
    _check_llm_url(cfg)
    stored = get_llm_config()
    data = cfg.model_dump(exclude={"clear_api_key"})
    data["base_url"] = cfg.base_url.strip()
    data["api_key"] = _resolve_llm_key(cfg, stored, clear=cfg.clear_api_key)
    return _llm_view(save_llm_config(LlmConfig(**data)))


@app.post("/api/llm/test")
def api_test_llm(cfg: LlmConfigUpdate) -> dict:
    _check_llm_url(cfg)
    data = cfg.model_dump(exclude={"clear_api_key"})
    data["api_key"] = _resolve_llm_key(cfg, get_llm_config(), clear=cfg.clear_api_key)
    return test_llm_connection(LlmConfig(**data))


@app.post("/api/copilot/parse", response_model=CopilotParseResponse)
def api_copilot_parse(req: CopilotParseRequest) -> CopilotParseResponse:
    return parse_nl_spec(req, llm_cfg=get_llm_config())


@app.post("/api/copilot/parse-pdf", response_model=CopilotParseResponse)
async def api_copilot_parse_pdf(
    file: UploadFile = File(...),
    project_name: Optional[str] = Form(None),
    tenant_id: str = Form("TENANT-KBAT"),
) -> CopilotParseResponse:
    raw = await _read_upload(file, "document")
    try:
        extracted = extract_pdf_text(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not extracted or len(extracted.strip()) < 4:
        raise HTTPException(status_code=400, detail=tr(
            "업로드한 PDF/TXT 문서에서 텍스트를 추출하지 못했습니다 (스캔 이미지 PDF는 지원하지 않습니다).",
            "Could not extract text from uploaded PDF/TXT document (scanned image PDFs are not supported).",
        ))
    req = CopilotParseRequest(
        prompt=extracted,
        tenant_id=tenant_id,
        project_name=project_name or (Path(file.filename or "RFP_ControlPanel").stem + " Panel"),
    )
    res = parse_nl_spec(req, llm_cfg=get_llm_config())
    res.extracted_notes.insert(0, f"Extracted {len(extracted)} chars from '{file.filename}'")
    return res


@app.post("/api/projects/{project_id}/copilot/interlock", response_model=InterlockResponse)
def api_generate_interlock(project_id: str, body: InterlockRequest) -> InterlockResponse:
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    design = compute_full_design(prj)
    return generate_interlock_code(design, body.requirement_text, llm_cfg=get_llm_config())


# --- Revision, Status Promotion, Rollback & ECN Diff Endpoints ---

class CreateRevisionRequest(BaseModel):
    version_tag: str
    status: str = "Draft"
    author: str = ""  # blank -> local_actor()
    summary: str = ""


class RevisionStatusRequest(BaseModel):
    status: str


REVISION_STATUSES = ("Draft", "In Review", "Released")


@app.get("/api/projects/{project_id}/revisions", response_model=list[RevisionRecord])
def api_list_revisions(project_id: str, include_snapshot: bool = False) -> list[RevisionRecord]:
    # Snapshots (full loads/settings/BOM) are only needed for diff/restore, which load
    # them server-side; the history table just needs the summary columns.
    return list_revisions(project_id, include_snapshot=include_snapshot)


@app.post("/api/projects/{project_id}/revisions", response_model=RevisionRecord)
def api_create_revision(
    project_id: str,
    body: CreateRevisionRequest,
) -> RevisionRecord:
    actor = local_actor()
    if body.status not in REVISION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status.")
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    design = compute_full_design(prj)
    err_cnt = sum(1 for r in design.rule_checks if r.severity == "ERROR")
    snapshot = {
        "settings": prj.settings.model_dump(),
        "loads": [l.model_dump() for l in prj.loads],
        "layout_overrides": prj.layout_overrides,
        "bom": [b.model_dump() for b in design.bom],
    }
    rev = create_revision(
        project_id=project_id,
        version_tag=body.version_tag,
        status=body.status,
        author=body.author or actor,
        summary=body.summary,
        bom_total_krw=design.bom_total_krw,
        total_io_points=len(design.plc_channels),
        error_count=err_cnt,
        snapshot_json=snapshot,
    )
    record_audit_log(prj.tenant_id, prj.id, "REVISION_CREATED", f"Created {rev.version_tag} ({rev.status})", actor=actor)
    return rev


@app.patch("/api/projects/{project_id}/revisions/{rev_id}/status", response_model=RevisionRecord)
def api_update_revision_status(
    project_id: str,
    rev_id: str,
    body: RevisionStatusRequest,
) -> RevisionRecord:
    actor = local_actor()
    rev = get_revision(rev_id)
    if not rev or rev.project_id != project_id:
        raise HTTPException(status_code=404, detail="Revision not found.")
    if body.status not in REVISION_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid status.")
    updated = update_revision_status(rev_id, body.status)
    assert updated is not None
    prj = get_project(project_id)
    if prj:
        record_audit_log(prj.tenant_id, prj.id, "REVISION_STATUS", f"Changed {updated.version_tag} status -> {body.status}", actor=actor)
    return updated


@app.post("/api/projects/{project_id}/revisions/{rev_id}/restore", response_model=ComputedDesign)
def api_restore_revision(
    project_id: str,
    rev_id: str,
) -> ComputedDesign:
    actor = local_actor()
    prj = get_project(project_id)
    rev = get_revision(rev_id)
    if not prj or not rev or rev.project_id != project_id:
        raise HTTPException(status_code=404, detail="Project or revision not found.")
    snap = rev.snapshot_json
    if "settings" in snap:
        prj.settings = ProjectSettings.model_validate(snap["settings"])
    if "loads" in snap:
        prj.loads = [LoadUnit.model_validate(l) for l in snap["loads"]]
    prj.layout_overrides = snap.get("layout_overrides", {})
    save_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "REVISION_RESTORED", f"Rolled back project to {rev.version_tag}", actor=actor)
    return design_for_client(compute_full_design(prj))


@app.get("/api/projects/{project_id}/revisions/diff")
def api_diff_revisions(project_id: str, base_id: str, target_id: str) -> dict:
    revs = {r.id: r for r in list_revisions(project_id)}
    if base_id not in revs or target_id not in revs:
        raise HTTPException(status_code=404, detail="Revisions to compare not found.")
    return diff_revisions(revs[base_id], revs[target_id])


# --- Downloadable Engineering Artifact Exporters ---

@app.get("/api/projects/{project_id}/export/{fmt}")
def api_export(
    project_id: str,
    fmt: str,
    sheet: Optional[int] = None,
    thermal: Optional[bool] = False,
    macro_file: Optional[str] = None,
) -> Response:
    if fmt not in EXPORT_FORMATS:
        # Reject before running the full design pipeline for an unknown format.
        raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")
    prj = get_project(project_id)
    if not prj:
        raise HTTPException(status_code=404, detail="Project not found.")
    custom_macros = list_custom_macros(tenant_id=prj.tenant_id)
    design = compute_full_design(prj, custom_macros=custom_macros)

    if fmt == "bom_csv":
        return Response(content=export_bom_csv(design), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_BOM.csv")})
    if fmt == "io_csv":
        return Response(content=export_io_csv(design), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_IO_LIST.csv")})
    if fmt == "terminals_csv":
        return Response(content=export_terminals_csv(design), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_TERMINALS.csv")})
    if fmt == "plc_st":
        return PlainTextResponse(content=design.plc_st_code, headers={"Content-Disposition": _content_disposition(f"{project_id}_MainControl.st")})
    if fmt == "dxf":
        return PlainTextResponse(content=export_project_dxf(design), media_type="application/dxf", headers={"Content-Disposition": _content_disposition(f"{project_id}_Schematic.dxf")})
    if fmt == "layout_dxf":
        return PlainTextResponse(content=export_project_layout_dxf(design), media_type="application/dxf", headers={"Content-Disposition": _content_disposition(f"{project_id}_MountingPlate_2D.dxf")})
    if fmt == "layout_svg":
        svg = design.panel_layout.svg_thermal if thermal else design.panel_layout.svg
        return Response(content=svg, media_type="image/svg+xml", headers={"Content-Disposition": _content_disposition(f"{project_id}_MountingPlate_2D.svg")})
    if fmt == "eplan_aml":
        return Response(content=export_eplan_aml(design), media_type="application/xml; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_EPLAN.aml")})
    if fmt == "eplan_ema":
        ema_fname, ema_xml = generate_eplan_ema_xml(
            design.project, design.load_calculations, custom_macros=custom_macros, target_macro_file=macro_file
        )
        return Response(content=ema_xml, media_type="application/xml; charset=utf-8", headers={"Content-Disposition": _content_disposition(ema_fname)})
    if fmt == "plcopen_xml":
        return Response(content=export_plcopen_xml(design), media_type="application/xml; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_PLCopen.xml")})
    if fmt == "eplan_parts_csv":
        return Response(content=export_eplan_parts_csv(design), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_EPLAN_Parts.csv")})
    if fmt == "wire_labels_csv":
        return Response(content=export_wire_labels_csv(design), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_WireMarkers_Labels.csv")})
    if fmt == "dossier_html":
        return Response(content=export_engineering_dossier_html(design), media_type="text/html; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_Engineering_Report.html", "inline")})
    if fmt == "package_zip":
        record_audit_log(prj.tenant_id, prj.id, "PACKAGE_EXPORTED", f"Downloaded full engineering package ZIP ({len(design.schematic_sheets)} sheets, {len(design.bom)} BOM items)")
        return Response(content=export_full_package_zip(design, custom_macros=custom_macros), media_type="application/zip", headers={"Content-Disposition": _content_disposition(f"{project_id}_Engineering_Package.zip")})
    if fmt == "fat_md":
        return PlainTextResponse(content=export_fat_checklist_md(design), media_type="text/markdown; charset=utf-8", headers={"Content-Disposition": _content_disposition(f"{project_id}_FAT_Checklist.md")})
    if fmt == "svg":
        if not design.schematic_sheets:
            raise HTTPException(status_code=404, detail="No schematic sheets generated.")
        idx = max(0, min((sheet or 1) - 1, len(design.schematic_sheets) - 1))
        sh = design.schematic_sheets[idx]
        return Response(content=sh.svg, media_type="image/svg+xml", headers={"Content-Disposition": _content_disposition(f"{project_id}_{sh.code}.svg")})
    raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")


# --- Serve Frontend SPA, Icons & PWA Assets ---

if FRONTEND_DIR.exists():
    app.mount("/styles", StaticFiles(directory=str(FRONTEND_DIR / "styles")), name="styles")
    app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")
    if (FRONTEND_DIR / "icons").exists():
        app.mount("/icons", StaticFiles(directory=str(FRONTEND_DIR / "icons")), name="icons")


@app.get("/manifest.json")
def serve_manifest() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def serve_sw() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "sw.js"), media_type="application/javascript")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))
