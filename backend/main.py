"""FastAPI entry point for PanelCraft AI v0.6 Multi-Tenant SaaS Platform.

Features:
- Multi-Tenant Organizations + PBKDF2/JWT Authentication & 4-Role RBAC (admin/reviewer/designer/viewer)
- Unified SQLite (embedded) & PostgreSQL (Cloud SaaS) database adapter
- Interactive 2D Mounting Plate Drag-and-Drop persistence + live collision check + duct-routed wire BOM
- Deterministic electrical sizing, 7 electrical vendors, 6 PLC vendors, EPLAN AML, PLCopen XML, Full ZIP
"""

from __future__ import annotations

import logging
import math
import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Optional
from urllib.parse import quote

from fastapi.concurrency import run_in_threadpool
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import maker_photos, security
from backend.auth import (
    ROLE_PERMISSIONS,
    auth_required,
    can_access_tenant,
    check_password_policy,
    create_access_token,
    enforce_permission,
    enforce_platform_admin,
    enforce_tenant,
    get_current_user,
    get_optional_user,
    hash_password,
    is_platform_admin,
    jwt_secret,
    login_throttle,
    protect_platform_admin,
    tenant_filter,
    verify_password,
)
from backend.db import get_db_info
from backend.mcp_server import get_mcp_server_metadata, handle_mcp_jsonrpc
from backend.engine.calculator import compute_electrical_and_bom
from backend.engine.copilot import generate_interlock_code, parse_nl_spec
from backend.engine.io_plc import build_plc_and_io
from backend.engine.layout import build_panel_layout
from backend.engine.llm_gateway import test_llm_connection
from backend.engine.macros import STANDARD_MACROS, generate_eplan_ema_xml, instantiate_macro_units
from backend.engine.rules import run_design_verification
from backend.engine.schematic import assign_relays, build_terminals, synthesize_schematics
from backend.exporters import (
    export_bom_csv,
    export_engineering_dossier_html,
    export_eplan_aml,
    export_eplan_parts_csv,
    export_fat_checklist_md,
    export_full_package_zip,
    export_io_csv,
    export_plc_st,
    export_plcopen_xml,
    export_project_dxf,
    export_project_layout_dxf,
    export_terminals_csv,
    export_wire_labels_csv,
)
from backend.importers import (
    ImportFileError,
    export_catalog_template_csv,
    export_load_template_csv,
    extract_pdf_text,
    parse_catalog_file,
    parse_loads_file,
)
from backend.models import (
    AppVersionInfo,
    AuditLogEntry,
    AuthLoginRequest,
    AuthRegisterRequest,
    AuthTokenResponse,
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
    OpenProjectFileResponse,
    InterlockRequest,
    InterlockResponse,
    LayoutPositionsUpdateRequest,
    LlmConfig,
    LoadUnit,
    MakerPhotosRequest,
    MakerPhotosResponse,
    PartPhoto,
    PasswordChangeRequest,
    Project,
    ProjectSettings,
    RevisionRecord,
    RevisionStatus,
    RuleCheckItem,
    TenantOrg,
    UpdateCheckResponse,
    UpdateConfig,
    UserPublic,
    UserUpdateRequest,
)
from backend.project_file import SUFFIX, ProjectFileError, missing_company_parts, read_project_file, write_project_file
from backend.storage import (
    ConflictError,
    clear_custom_catalog,
    create_revision,
    create_user,
    current_photos,
    delete_custom_catalog_item,
    delete_custom_macro,
    delete_project,
    delete_user,
    diff_revisions,
    get_llm_config,
    get_project,
    get_revision,
    get_revision_design_json,
    get_tenant,
    get_update_config,
    get_user_by_email,
    get_user_by_id,
    init_db,
    list_audit_logs,
    list_custom_catalog,
    list_custom_macros,
    list_projects,
    list_revisions,
    list_tenants,
    list_users,
    part_key,
    read_part_photo,
    record_audit_log,
    remove_part_photo,
    save_llm_config,
    save_part_photo,
    save_project,
    save_tenant,
    save_update_config,
    update_revision_status,
    update_user,
    upsert_custom_catalog_items,
    upsert_custom_macro,
)
from backend.updater import build_github_links, check_github_updates
from backend.version import get_app_version, get_runtime_info, read_changelog_entries

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

log = logging.getLogger("panelcraft.api")

# Totals above this are a typing mistake or an attack, not one control panel.
MAX_LOAD_ROWS = 500
MAX_TOTAL_QUANTITY = 5000


@asynccontextmanager
async def _lifespan(_: FastAPI):
    jwt_secret()  # refuses to start a shared server that has no private signing secret
    init_db()
    yield


app = FastAPI(
    title="PanelCraft AI — Multi-Tenant Industrial Control Panel SaaS API",
    version=get_app_version(),
    lifespan=_lifespan,
)
security.install(app)

CurrentUser = Annotated[Optional[dict], Depends(get_current_user)]


@app.exception_handler(ImportFileError)
async def _on_bad_file(_: Request, exc: ImportFileError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ProjectFileError)
async def _on_bad_project_file(_: Request, exc: ProjectFileError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def _on_conflict(_: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


def _load_project(project_id: str, user: Optional[dict]) -> Project:
    """Fetch a project the user may see. Foreign projects look exactly like missing ones."""
    prj = get_project(project_id)
    if not prj or not can_access_tenant(user, prj.tenant_id):
        raise HTTPException(status_code=404, detail="Project not found.")
    return prj


def _load_revision(project_id: str, rev_id: str, user: Optional[dict]) -> tuple[Project, RevisionRecord]:
    prj = _load_project(project_id, user)
    rev = get_revision(rev_id)
    if not rev or rev.project_id != project_id:
        raise HTTPException(status_code=404, detail="Revision not found.")
    return prj, rev


def _check_id(value: str, label: str) -> str:
    """IDs become file names, URLs and headers."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise HTTPException(status_code=422, detail=f"{label}에는 영문, 숫자, -, _ 만 64자까지 쓸 수 있습니다.")
    return value


def _check_project_size(project: Project) -> None:
    if len(project.loads) > MAX_LOAD_ROWS or sum(l.quantity for l in project.loads) > MAX_TOTAL_QUANTITY:
        raise HTTPException(status_code=422, detail=f"부하는 {MAX_LOAD_ROWS}행, 총 수량 {MAX_TOTAL_QUANTITY}개까지 등록할 수 있습니다.")


def _update_project(prj: Project) -> Project:
    """Save a project this request has just read; fails if somebody else saved it meanwhile."""
    _check_project_size(prj)
    return save_project(prj, expected_updated_at=prj.updated_at)


def _to_user_public(row: dict) -> UserPublic:
    role = row["role"]
    return UserPublic(
        id=row["id"],
        email=row["email"],
        full_name=row["full_name"],
        role=role,
        tenant_id=row["tenant_id"],
        permissions=sorted(ROLE_PERMISSIONS.get(role, set())),
        created_at=row["created_at"],
    )


def _attach_photo(part: BomItem | CustomCatalogItem, photos: dict[str, PartPhoto]) -> None:
    if photo := photos.get(part_key(part.manufacturer, part.part_number)):
        part.photo_id, part.photo_shows, part.photo_page = photo.id, photo.shows, photo.source_page


def compute_full_design(
    project: Project,
    custom_catalog: list[CustomCatalogItem] | None = None,
    custom_macros: list[CustomEplanMacro] | None = None,
) -> ComputedDesign:
    """Execute full SSOT pipeline: PLC/I/O -> Sizing/IEC60909/60890/BOM -> 2D Layout & Wire Routing -> Rules -> Schematics."""
    tenant = get_tenant(project.tenant_id)
    tenant_name = tenant.titleblock_company if tenant else "PanelCraft Organization"
    catalog = custom_catalog if custom_catalog is not None else list_custom_catalog(tenant_id=project.tenant_id)
    macros = custom_macros if custom_macros is not None else list_custom_macros(tenant_id=project.tenant_id)
    plc_modules, plc_channels, st_code = build_plc_and_io(project)
    power_summary, load_calcs, bom, bom_total = compute_electrical_and_bom(project, plc_modules, catalog, macros)
    assign_relays(plc_channels, load_calcs)
    terminals = build_terminals(load_calcs, plc_channels, power_summary.supply_circuits)
    panel_layout = build_panel_layout(project, power_summary, load_calcs, plc_modules)

    # Terminal blocks follow the generated terminal strips (+10% spare)
    next_line = len(bom) + 1
    for strip, spec in (("-X1", "동력 배선 단자대"), ("-X2", "제어/PLC I/O 배선 단자대")):
        points = sum(1 for t in terminals if t.strip == strip)
        if not points:
            continue
        max_sq = max(t.wire_sq for t in terminals if t.strip == strip)
        qty = math.ceil(points * 1.1)
        price = 1800 if max_sq <= 4 else int(1800 + max_sq * 260)
        bom.append(
            BomItem(
                line_no=next_line,
                category="단자대 (Terminal Block)",
                iec_tags=[strip],
                manufacturer="Phoenix Contact",
                part_number="UT / PT 시리즈 (굵기별 형번 지정)" if strip == "-X1" else "PT 2.5",
                spec=f"{spec} 최대 {max_sq:g}SQ, {points}점 + 예비 10%",
                quantity=qty,
                unit_price_krw=price,
                total_price_krw=qty * price,
                lead_time_days=2,
            )
        )
        bom_total += qty * price
        next_line += 1

    # Inject duct-routed Panel Internal Wiring directly into BOM (unit = M)
    for w in panel_layout.wire_length_summary:
        if project.settings.standard_profile == "UL 508A":
            wire_part, wire_std = f"UL1015 {w.wire_awg}", f"UL 1015 기기 배선용 전선 {w.wire_awg} ({w.wire_sq} SQ)"
        else:
            wire_part, wire_std = f"KIV-{w.wire_sq}SQ", f"기기 배선용 유연 전선 KIV {w.wire_sq} SQ ({w.wire_awg})"
        bom.append(
            BomItem(
                line_no=next_line,
                category="판넬 내부 배선 (Panel Wire)",
                iec_tags=["-W_INT"],
                manufacturer="-",
                part_number=wire_part,
                spec=f"{wire_std} — {w.purpose} ({w.route_count} routes, duct-routed)",
                quantity=int(w.total_length_m),
                unit="M",
                unit_price_krw=w.unit_price_per_m_krw,
                total_price_krw=w.total_price_krw,
                lead_time_days=2,
                lifecycle_status="배치도 기준 산출 길이",
                source="calculated",
            )
        )
        bom_total += w.total_price_krw
        next_line += 1

    photos = current_photos(project.tenant_id)
    for b in bom:
        if b.source != "unselected":
            _attach_photo(b, photos)

    power_summary.reference_part_count = sum(1 for b in bom if b.source == "reference")
    rule_checks = run_design_verification(project, power_summary, load_calcs, plc_modules, plc_channels, bom)
    for issue in panel_layout.layout_issues:
        rule_checks.insert(
            0,
            RuleCheckItem(
                rule_id=issue.code,
                severity=issue.severity,
                category="DRC",
                standard_ref="IEC 61439-1 / Mounting Plate 2D",
                target_tag=", ".join(issue.targets),
                title="배치도에서 부품이 겹치거나 간격이 부족함",
                detail=issue.message,
                recommendation="배치도에서 부품을 옮기거나 자동 배치로 되돌리세요.",
            ),
        )

    rule_checks.sort(key=lambda r: {"ERROR": 0, "WARNING": 1}.get(r.severity, 2))  # stable: keeps the order within a severity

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


# --- Auth & RBAC Endpoints ---

_UNKNOWN_USER_HASH = hash_password(uuid.uuid4().hex)


def _token_response(row: dict) -> AuthTokenResponse:
    token = create_access_token(
        row["id"], row["email"], row["full_name"], row["role"], row["tenant_id"], password_hash=row["password_hash"]
    )
    return AuthTokenResponse(access_token=token, user=_to_user_public(row))


@app.post("/api/auth/login", response_model=AuthTokenResponse)
def api_auth_login(body: AuthLoginRequest, request: Request) -> AuthTokenResponse:
    account = body.email.strip().lower()
    address = request.client.host if request.client else "-"
    login_throttle.check(account, address)
    row = get_user_by_email(body.email)
    # Hash even for unknown addresses so that response time does not reveal which accounts exist
    if not verify_password(body.password, row["password_hash"] if row else _UNKNOWN_USER_HASH) or not row:
        login_throttle.fail(account, address)
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")
    login_throttle.reset(account, address)
    return _token_response(row)


def _create_account(body: AuthRegisterRequest) -> dict:
    email = body.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise HTTPException(status_code=422, detail="이메일 형식이 올바르지 않습니다.")
    check_password_policy(body.password)
    if not get_tenant(body.tenant_id):
        raise HTTPException(status_code=422, detail="존재하지 않는 조직입니다.")
    if get_user_by_email(email):
        raise HTTPException(status_code=409, detail="이미 등록된 이메일입니다.")
    return create_user(email, hash_password(body.password), body.full_name, body.role, body.tenant_id)


@app.post("/api/auth/register", response_model=AuthTokenResponse)
def api_auth_register(body: AuthRegisterRequest) -> AuthTokenResponse:
    """Self-registration exists only on a single-user workstation; shared servers use POST /api/auth/users."""
    if auth_required():
        raise HTTPException(status_code=403, detail="계정은 조직 관리자가 만들어야 합니다.")
    return _token_response(_create_account(body))


@app.get("/api/auth/me")
def api_auth_me(user: Annotated[Optional[dict], Depends(get_optional_user)] = None) -> dict:
    info: dict[str, Any] = {"authenticated": False, "user": None, "auth_required": auth_required(), "platform_admin": is_platform_admin(user)}
    if user:
        row = get_user_by_id(str(user["sub"]))
        info.update(authenticated=bool(row), user=_to_user_public(row).model_dump() if row else None)
    if user or not auth_required():
        info["db"] = get_db_info()
    return info


@app.post("/api/auth/password")
def api_change_password(body: PasswordChangeRequest, user: CurrentUser = None) -> AuthTokenResponse:
    row = get_user_by_id(str(user["sub"])) if user else None
    if not row:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(status_code=403, detail="현재 비밀번호가 올바르지 않습니다.")
    check_password_policy(body.new_password)
    updated = update_user(row["id"], password_hash=hash_password(body.new_password))
    assert updated is not None
    record_audit_log(row["tenant_id"], "USER", "PASSWORD_CHANGED", f"{row['email']}", actor=row["full_name"])
    return _token_response(updated)


@app.get("/api/auth/users", response_model=list[UserPublic])
def api_list_users(tenant_id: Optional[str] = None, user: CurrentUser = None) -> list[UserPublic]:
    enforce_permission(user, "manage_org")
    return [_to_user_public(r) for r in list_users(tenant_id=tenant_filter(user, tenant_id))]


@app.post("/api/auth/users", response_model=UserPublic)
def api_create_user(body: AuthRegisterRequest, user: CurrentUser = None) -> UserPublic:
    actor = enforce_permission(user, "manage_org")
    enforce_tenant(user, body.tenant_id)
    protect_platform_admin(user, body.email)
    row = _create_account(body)
    record_audit_log(body.tenant_id, "USER", "USER_CREATED", f"{row['email']} ({row['role']})", actor=actor)
    return _to_user_public(row)


def _managed_account(user_id: str, user: Optional[dict]) -> dict:
    row = get_user_by_id(user_id)
    if not row or not can_access_tenant(user, row["tenant_id"]):
        raise HTTPException(status_code=404, detail="User not found.")
    protect_platform_admin(user, row["email"])
    return row


@app.patch("/api/auth/users/{user_id}", response_model=UserPublic)
def api_update_user(user_id: str, body: UserUpdateRequest, user: CurrentUser = None) -> UserPublic:
    actor = enforce_permission(user, "manage_org")
    row = _managed_account(user_id, user)
    if user and row["id"] == user["sub"] and body.role and body.role != "admin":
        raise HTTPException(status_code=409, detail="자기 자신의 관리자 권한은 내릴 수 없습니다.")
    if body.new_password:
        check_password_policy(body.new_password)
    updated = update_user(
        user_id,
        password_hash=hash_password(body.new_password) if body.new_password else None,
        role=body.role,
        full_name=body.full_name,
    )
    assert updated is not None
    changed = [k for k, v in body.model_dump().items() if v]
    record_audit_log(row["tenant_id"], "USER", "USER_UPDATED", f"{row['email']}: {', '.join(changed)}", actor=actor)
    return _to_user_public(updated)


@app.delete("/api/auth/users/{user_id}")
def api_delete_user(user_id: str, user: CurrentUser = None) -> dict[str, bool]:
    actor = enforce_permission(user, "manage_org")
    row = _managed_account(user_id, user)
    if user and row["id"] == user["sub"]:
        raise HTTPException(status_code=409, detail="자기 자신의 계정은 삭제할 수 없습니다.")
    delete_user(user_id)
    record_audit_log(row["tenant_id"], "USER", "USER_DELETED", row["email"], actor=actor)
    return {"deleted": True}


# --- App Version, Auto-Update & GitHub Community Endpoints ---

@app.get("/api/health")
def health() -> dict[str, str]:
    db_info = get_db_info()
    return {
        "status": "ok",
        "service": "panelcraft-ai",
        "version": get_app_version(),
        "db_backend": db_info["backend"],
        "mcp_endpoint": "/mcp",
    }


# --- Model Context Protocol (MCP) Streamable HTTP Endpoint ---

@app.get("/mcp")
def api_mcp_info(request: Request, user: CurrentUser = None) -> dict:
    base_url = str(request.base_url).rstrip("/")
    return get_mcp_server_metadata(base_url=base_url)


MAX_RPC_BATCH = 50


@app.post("/mcp")
async def api_mcp_rpc(request: Request, user: CurrentUser = None) -> Response:
    try:
        payload = await request.json()
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
        )
    batch = payload if isinstance(payload, list) else [payload]
    if len(batch) > MAX_RPC_BATCH:
        raise HTTPException(status_code=413, detail=f"At most {MAX_RPC_BATCH} calls per batch.")
    # Design calculations take CPU time: keep them off the event loop
    responses = await run_in_threadpool(lambda: [r for item in batch if (r := handle_mcp_jsonrpc(item, user=user)) is not None])
    if not responses:
        return Response(status_code=202)
    return JSONResponse(content=responses if isinstance(payload, list) else responses[0], headers={"MCP-Protocol-Version": "2025-03-26"})


@app.delete("/mcp")
def api_mcp_close_session(user: CurrentUser = None) -> Response:
    return Response(status_code=204)


@app.get("/api/version", response_model=AppVersionInfo)
def api_version_info(user: CurrentUser = None) -> AppVersionInfo:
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
def api_get_update_config(user: CurrentUser = None) -> UpdateConfig:
    return get_update_config()


def _check_repo(cfg: UpdateConfig) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}/[A-Za-z0-9_.-]{1,100}", cfg.github_repo.strip().strip("/")):
        raise HTTPException(status_code=422, detail="GitHub 저장소는 owner/repo 형식이어야 합니다.")


@app.post("/api/update/config", response_model=UpdateConfig)
def api_save_update_config(cfg: UpdateConfig, user: CurrentUser = None) -> UpdateConfig:
    enforce_platform_admin(user)
    _check_repo(cfg)
    return save_update_config(cfg)


@app.post("/api/update/check", response_model=UpdateCheckResponse)
def api_check_updates(cfg: Optional[UpdateConfig] = None, user: CurrentUser = None) -> UpdateCheckResponse:
    active_cfg = cfg or get_update_config()
    _check_repo(active_cfg)
    return check_github_updates(active_cfg)


# --- Multi-Tenant Manufacturer Organizations ---

@app.get("/api/tenants", response_model=list[TenantOrg])
def api_list_tenants(user: CurrentUser = None) -> list[TenantOrg]:
    return [t for t in list_tenants() if can_access_tenant(user, t.id)]


@app.post("/api/tenants", response_model=TenantOrg)
def api_create_tenant(tenant: TenantOrg, user: CurrentUser = None) -> TenantOrg:
    actor = enforce_permission(user, "manage_org")
    _check_id(tenant.id, "조직 ID")
    # An organization admin may edit its own organization; only the platform admin adds new ones
    if get_tenant(tenant.id):
        enforce_tenant(user, tenant.id)
        action = "TENANT_UPDATED"
    else:
        enforce_platform_admin(user)
        action = "TENANT_CREATED"
    saved = save_tenant(tenant)
    if not list_projects(tenant_id=saved.id):
        save_project(
            Project(
                id=f"PRJ-{uuid.uuid4().hex[:8].upper()}",
                tenant_id=saved.id,
                name=f"{saved.name} 첫 프로젝트",
                client="",
                settings=ProjectSettings(
                    standard_profile=saved.default_standard,
                    power_system="3P_480V_60Hz" if saved.default_standard == "UL 508A" else "3P_380V_60Hz",
                    preferred_vendor=saved.default_vendor,
                    plc_vendor=saved.default_plc,
                ),
            )
        )
    record_audit_log(saved.id, "ORG", action, f"Saved organization '{saved.name}'", actor=actor)
    return saved


# --- Standard & Company EPLAN .ema Circuit Macro Library & Audit Log ---

@app.get("/api/macros", response_model=list[CircuitMacroTemplate])
def api_list_macros(user: CurrentUser = None) -> list[CircuitMacroTemplate]:
    return STANDARD_MACROS


@app.get("/api/macros/custom", response_model=list[CustomEplanMacro])
def api_list_custom_macros(tenant_id: Optional[str] = None, user: CurrentUser = None) -> list[CustomEplanMacro]:
    return list_custom_macros(tenant_id=tenant_filter(user, tenant_id))


@app.post("/api/macros/custom", response_model=CustomEplanMacro)
def api_upsert_custom_macro(
    body: CustomEplanMacroRequest,
    user: CurrentUser = None,
) -> CustomEplanMacro:
    actor = enforce_permission(user, "manage_catalog")
    enforce_tenant(user, body.tenant_id)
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
    user: CurrentUser = None,
) -> dict[str, bool]:
    enforce_permission(user, "manage_catalog")
    ok = delete_custom_macro(macro_id, tenant_id=tenant_filter(user, None))
    if not ok:
        raise HTTPException(status_code=404, detail="Custom EPLAN macro not found.")
    return {"deleted": True}


@app.post("/api/projects/{project_id}/macros/{macro_id}", response_model=ComputedDesign)
def api_apply_macro(project_id: str, macro_id: str, user: CurrentUser = None) -> ComputedDesign:
    actor = enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    units = instantiate_macro_units(macro_id, prj)
    if not units:
        raise HTTPException(status_code=404, detail="Macro not found.")
    prj.loads.extend(units)
    _update_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "MACRO_APPLIED", f"Inserted macro {macro_id} (+{len(units)} units)", actor=actor)
    return compute_full_design(prj)


@app.get("/api/audit", response_model=list[AuditLogEntry])
def api_list_audit(tenant_id: Optional[str] = None, limit: int = 30, user: CurrentUser = None) -> list[AuditLogEntry]:
    limit = max(1, min(limit, 500))
    return [AuditLogEntry(**row) for row in list_audit_logs(tenant_id=tenant_filter(user, tenant_id), limit=limit)]


# --- Project & Interactive 2D Layout Endpoints ---

@app.get("/api/projects", response_model=list[Project])
def api_list_projects(tenant_id: Optional[str] = None, user: CurrentUser = None) -> list[Project]:
    return list_projects(tenant_id=tenant_filter(user, tenant_id))


@app.get("/api/projects/{project_id}/design", response_model=ComputedDesign)
def api_get_computed_design(project_id: str, user: CurrentUser = None) -> ComputedDesign:
    prj = _load_project(project_id, user)
    return compute_full_design(prj)


@app.post("/api/projects", response_model=ComputedDesign)
def api_save_and_compute_project(project: Project, create: bool = False, user: CurrentUser = None) -> ComputedDesign:
    """Save a project. With create=true it has to be a new one: an existing project is never overwritten."""
    actor = enforce_permission(user, "edit_project")
    _check_id(project.id, "프로젝트 번호")
    _check_project_size(project)
    stored = None if create else get_project(project.id)
    if stored:
        if not can_access_tenant(user, stored.tenant_id):
            raise HTTPException(status_code=409, detail="이미 사용 중인 프로젝트 번호입니다. 다른 번호를 쓰세요.")
        project.tenant_id = stored.tenant_id
        # A client that sends back the version it loaded gets a conflict instead of overwriting newer work
        seen = project.updated_at if "updated_at" in project.model_fields_set else stored.updated_at
        saved = save_project(project, expected_updated_at=seen)
    else:
        enforce_tenant(user, project.tenant_id)
        if not create and "updated_at" in project.model_fields_set:
            # It was loaded from here before, so it has been deleted since; saving must not bring it back unnoticed
            raise HTTPException(status_code=410, detail="다른 사용자가 이 프로젝트를 삭제했습니다.")
        if not get_tenant(project.tenant_id):
            raise HTTPException(status_code=422, detail="존재하지 않는 조직입니다.")
        saved = save_project(project, create=create)
    record_audit_log(saved.tenant_id, saved.id, "PROJECT_SAVED", f"Updated '{saved.name}' ({len(saved.loads)} loads, {saved.settings.preferred_vendor}/{saved.settings.plc_vendor})", actor=actor)
    return compute_full_design(saved)


@app.post("/api/projects/open", response_model=OpenProjectFileResponse)
def api_open_project_file(
    file: UploadFile = File(...),
    tenant_id: str = Form(...),
    mode: str = Form("new"),
    user: CurrentUser = None,
) -> OpenProjectFileResponse:
    """Open a saved project file in this organization: as a project of its own, or in place of the one with its number."""
    actor = enforce_permission(user, "edit_project")
    enforce_tenant(user, tenant_id)
    if not get_tenant(tenant_id):
        raise HTTPException(status_code=422, detail="존재하지 않는 조직입니다.")
    if mode not in ("new", "replace"):
        raise HTTPException(status_code=422, detail="mode는 new 또는 replace 여야 합니다.")
    content = read_project_file(security.read_upload(file))
    prj, number = content.project, content.project.id
    prj.tenant_id = tenant_id
    _check_id(number, "프로젝트 번호")
    _check_project_size(prj)
    warnings: list[str] = []
    if mode == "replace":
        stored = _load_project(number, user)
        if stored.tenant_id != tenant_id:
            raise HTTPException(status_code=404, detail="Project not found.")
        saved = save_project(prj, expected_updated_at=stored.updated_at)
    else:
        suffix = 1
        while get_project(prj.id):
            suffix += 1
            prj.id = f"{number[:58]}-{suffix}"
        saved = save_project(prj, create=True)
        if saved.id != number:
            warnings.append(f"번호 {number}는 이미 사용 중이어서 {saved.id}로 열었습니다.")
    missing = missing_company_parts(content, list_custom_catalog(tenant_id=tenant_id))
    if missing:
        warnings.append(f"이 조직의 부품 DB에 없는 사내 부품이라 다른 부품으로 계산했습니다: {', '.join(missing[:20])}")
    record_audit_log(tenant_id, saved.id, "PROJECT_OPENED", f"Opened '{saved.name}' from a project file ({mode}, {len(saved.loads)} loads)", actor=actor)
    return OpenProjectFileResponse(warnings=warnings, design=compute_full_design(saved))


@app.post("/api/projects/{project_id}/layout/positions", response_model=ComputedDesign)
def api_update_layout_positions(
    project_id: str,
    body: LayoutPositionsUpdateRequest,
    user: CurrentUser = None,
) -> ComputedDesign:
    actor = enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    merged = dict(prj.layout_overrides)
    for tag, coords in body.positions.items():
        if "x_mm" in coords and "y_mm" in coords:
            merged[tag] = {"x_mm": round(float(coords["x_mm"]), 1), "y_mm": round(float(coords["y_mm"]), 1)}
    prj.layout_overrides = merged
    _update_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LAYOUT_MOVED", f"Updated 2D positions for {', '.join(body.positions.keys())}", actor=actor)
    return compute_full_design(prj)


@app.post("/api/projects/{project_id}/layout/reset", response_model=ComputedDesign)
def api_reset_layout_positions(project_id: str, user: CurrentUser = None) -> ComputedDesign:
    actor = enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    prj.layout_overrides = {}
    _update_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LAYOUT_RESET", "Reset 2D mounting plate layout to IEC 61439 auto-placement", actor=actor)
    return compute_full_design(prj)


@app.delete("/api/projects/{project_id}")
def api_delete_project(project_id: str, user: CurrentUser = None) -> dict[str, bool]:
    actor = enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    delete_project(project_id)
    record_audit_log(prj.tenant_id, prj.id, "PROJECT_DELETED", f"Deleted '{prj.name}'", actor=actor)
    return {"deleted": True}


# --- Excel / CSV Importers & Custom Company Catalog (Tenant-Scoped) ---

@app.post("/api/projects/{project_id}/import/loads", response_model=ImportLoadsResponse)
def api_import_loads(
    project_id: str,
    file: UploadFile = File(...),
    mode: str = Form("replace"),
    user: CurrentUser = None,
) -> ImportLoadsResponse:
    actor = enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    raw = security.read_upload(file)
    if mode not in ("replace", "append"):
        raise HTTPException(status_code=422, detail="mode는 replace 또는 append 여야 합니다.")
    system = prj.settings.power_system
    units, skipped, warnings = parse_loads_file(
        file.filename or "loads.csv", raw, system_voltage=int(system.split("_")[1][:-1]), system_phases=int(system[0])
    )
    if not units:
        raise HTTPException(status_code=400, detail="No valid load rows found. " + "; ".join(warnings))
    if mode == "append":
        prj.loads.extend(units)
    else:
        prj.loads = units
    _update_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "LOADS_IMPORTED", f"Imported {len(units)} loads from '{file.filename}' ({mode})", actor=actor)
    design = compute_full_design(prj)
    return ImportLoadsResponse(imported_count=len(units), skipped_rows=skipped, warnings=warnings, design=design)


@app.get("/api/catalog/custom", response_model=list[CustomCatalogItem])
def api_list_custom_catalog(tenant_id: Optional[str] = None, user: CurrentUser = None) -> list[CustomCatalogItem]:
    items = list_custom_catalog(tenant_id=tenant_filter(user, tenant_id))
    photos = {tid: current_photos(tid) for tid in {i.tenant_id for i in items}}
    for i in items:
        _attach_photo(i, photos[i.tenant_id])
    return items


# --- Product Photos ---

MAX_PHOTO_BYTES = maker_photos.MAX_BYTES  # the app scales photos down before it sends them


def _load_photo(photo_id: str, user: Optional[dict]) -> tuple[PartPhoto, bytes]:
    found = read_part_photo(photo_id, tenant_id=tenant_filter(user, None))
    if not found:
        raise HTTPException(status_code=404, detail="사진을 찾을 수 없습니다.")
    return found


@app.post("/api/parts/photos", response_model=PartPhoto)
def api_save_part_photo(
    file: UploadFile = File(...),
    tenant_id: str = Form(...),
    manufacturer: str = Form(..., max_length=200),
    part_number: str = Form(..., max_length=200),
    user: CurrentUser = None,
) -> PartPhoto:
    actor = enforce_permission(user, "manage_catalog")
    enforce_tenant(user, tenant_id)
    if not part_number.strip() or part_number.strip().startswith("미선정"):
        raise HTTPException(status_code=422, detail="형번이 정해진 품목에만 사진을 등록할 수 있습니다.")
    raw = security.read_upload(file, MAX_PHOTO_BYTES)
    photo = save_part_photo(tenant_id, manufacturer, part_number, security.image_type(raw), raw, uploaded_by=actor)
    record_audit_log(tenant_id, "CATALOG", "PART_PHOTO_SAVED", f"{photo.manufacturer} {photo.part_number}", actor=actor)
    return photo


@app.post("/api/parts/photos/makers", response_model=MakerPhotosResponse)
def api_fetch_maker_photos(req: MakerPhotosRequest, user: CurrentUser = None) -> MakerPhotosResponse:
    """Photos from the manufacturers' sites for the parts that have none. A photo that is there already stays."""
    actor = enforce_permission(user, "manage_catalog")
    enforce_tenant(user, req.tenant_id)
    have = current_photos(req.tenant_id)
    parts = {key: p for p in req.parts if (key := part_key(p.manufacturer, p.part_number)) not in have}
    known = {key: found for key, p in parts.items() if (found := maker_photos.find(p.manufacturer, p.part_number))}
    pictures: dict[str, tuple[str, bytes]] = {}
    for url, raw in maker_photos.fetch_all(known.values()).items():
        try:
            pictures[url] = security.image_type(raw), raw
        except HTTPException:  # a web page instead of a picture
            continue
    have = current_photos(req.tenant_id)  # again, because someone may have added a photo during the download
    saved = [
        save_part_photo(
            req.tenant_id, parts[key].manufacturer, parts[key].part_number, *pictures[found.image],
            uploaded_by=actor, shows=found.shows, source_page=found.page,
        )
        for key, found in known.items()
        if found.image in pictures and key not in have
    ]
    if saved:
        record_audit_log(req.tenant_id, "CATALOG", "MAKER_PHOTOS_SAVED", f"{len(saved)} photos from manufacturers' sites", actor=actor)
    return MakerPhotosResponse(
        saved=saved,
        unknown=[p for key, p in parts.items() if key not in known],
        failed=[parts[key] for key, found in known.items() if found.image not in pictures],
    )


@app.get("/api/parts/photos/{photo_id}")
def api_get_part_photo(photo_id: str, user: CurrentUser = None) -> Response:
    enforce_permission(user, "read")
    photo, content = _load_photo(photo_id, user)
    return Response(content=content, media_type=photo.media_type)


@app.delete("/api/parts/photos/{photo_id}")
def api_delete_part_photo(photo_id: str, user: CurrentUser = None) -> dict[str, bool]:
    actor = enforce_permission(user, "manage_catalog")
    photo, _ = _load_photo(photo_id, user)
    remove_part_photo(photo)
    record_audit_log(photo.tenant_id, "CATALOG", "PART_PHOTO_DELETED", f"{photo.manufacturer} {photo.part_number}", actor=actor)
    return {"deleted": True}


@app.post("/api/import/catalog", response_model=ImportCatalogResponse)
def api_import_catalog(
    file: UploadFile = File(...),
    tenant_id: str = Form(...),
    user: CurrentUser = None,
) -> ImportCatalogResponse:
    actor = enforce_permission(user, "manage_catalog")
    enforce_tenant(user, tenant_id)
    raw = security.read_upload(file)
    items, warnings = parse_catalog_file(file.filename or "catalog.csv", raw)
    if not items:
        raise HTTPException(status_code=400, detail="No valid catalog rows found. " + "; ".join(warnings))
    all_items = upsert_custom_catalog_items(items, tenant_id=tenant_id)
    record_audit_log(tenant_id, "CATALOG", "CATALOG_IMPORTED", f"Uploaded {len(items)} company parts from '{file.filename}'", actor=actor)
    return ImportCatalogResponse(imported_count=len(items), total_custom_items=len(all_items), warnings=warnings, items=all_items)


@app.delete("/api/catalog/custom/{item_id}")
def api_delete_custom_catalog_item(
    item_id: str,
    tenant_id: Optional[str] = None,
    user: CurrentUser = None,
) -> dict[str, bool]:
    actor = enforce_permission(user, "manage_catalog")
    scope = tenant_filter(user, tenant_id)
    if item_id == "__ALL__":
        if not scope:
            raise HTTPException(status_code=422, detail="비울 조직(tenant_id)을 지정하세요.")
        clear_custom_catalog(tenant_id=scope)
        record_audit_log(scope, "CATALOG", "CATALOG_CLEARED", "Removed every company part", actor=actor)
        return {"deleted": True}
    if not delete_custom_catalog_item(item_id, tenant_id=scope):
        raise HTTPException(status_code=404, detail="Catalog item not found.")
    record_audit_log(scope or "ALL", "CATALOG", "CATALOG_ITEM_DELETED", item_id, actor=actor)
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

def _public_llm_config(cfg: LlmConfig) -> LlmConfig:
    return cfg.model_copy(update={"api_key": "", "api_key_set": bool(cfg.api_key)})


def _with_stored_key(cfg: LlmConfig) -> LlmConfig:
    """An empty key means "keep the saved one", but a saved key is never sent to a different server."""
    if cfg.api_key:
        return cfg
    stored = get_llm_config()
    same_server = stored.base_url.rstrip("/") == cfg.base_url.rstrip("/")
    return cfg.model_copy(update={"api_key": stored.api_key if same_server else ""})


def _check_llm_url(cfg: LlmConfig) -> None:
    if cfg.provider != "builtin" and not re.match(r"https?://[^/\s]+", cfg.base_url):
        raise HTTPException(status_code=422, detail="LLM 주소는 http:// 또는 https:// 로 시작해야 합니다.")


@app.get("/api/llm/config", response_model=LlmConfig)
def api_get_llm_config(user: CurrentUser = None) -> LlmConfig:
    return _public_llm_config(get_llm_config())


@app.post("/api/llm/config", response_model=LlmConfig)
def api_save_llm_config(cfg: LlmConfig, user: CurrentUser = None) -> LlmConfig:
    enforce_platform_admin(user)
    _check_llm_url(cfg)
    return _public_llm_config(save_llm_config(_with_stored_key(cfg)))


@app.post("/api/llm/test")
def api_test_llm(cfg: LlmConfig, user: CurrentUser = None) -> dict:
    enforce_platform_admin(user)
    _check_llm_url(cfg)
    return test_llm_connection(_with_stored_key(cfg))


def _parse_spec_or_422(req: CopilotParseRequest, into: Optional[Project] = None) -> CopilotParseResponse:
    res = parse_nl_spec(req, llm_cfg=get_llm_config(), entered=into.settings if into else None)
    if not res.suggested_project.loads:
        raise HTTPException(status_code=422, detail="부하를 찾지 못했습니다. '컨베이어 인버터 1.5kW 4대'처럼 용량과 수량을 적거나 부하표(엑셀)를 가져오세요.")
    return res


@app.post("/api/copilot/parse", response_model=CopilotParseResponse)
def api_copilot_parse(req: CopilotParseRequest, user: CurrentUser = None) -> CopilotParseResponse:
    enforce_permission(user, "edit_project")
    enforce_tenant(user, req.tenant_id)
    return _parse_spec_or_422(req, _load_project(req.project_id, user) if req.project_id else None)


@app.post("/api/copilot/parse-pdf", response_model=CopilotParseResponse)
def api_copilot_parse_pdf(
    file: UploadFile = File(...),
    project_name: Optional[str] = Form(None),
    tenant_id: str = Form(...),
    project_id: Optional[str] = Form(None),
    user: CurrentUser = None,
) -> CopilotParseResponse:
    enforce_permission(user, "edit_project")
    enforce_tenant(user, tenant_id)
    into = _load_project(project_id, user) if project_id else None
    raw = security.read_upload(file)
    extracted = extract_pdf_text(raw)
    if not extracted or len(extracted.strip()) < 4:
        raise HTTPException(status_code=400, detail="Could not extract text from uploaded PDF/TXT document.")
    req = CopilotParseRequest(
        prompt=extracted,
        tenant_id=tenant_id,
        project_name=project_name or (Path(file.filename or "RFP_ControlPanel").stem + " Panel"),
    )
    res = _parse_spec_or_422(req, into)
    res.extracted_notes.insert(0, f"Extracted {len(extracted)} chars from '{file.filename}'")
    return res


@app.post("/api/projects/{project_id}/copilot/interlock", response_model=InterlockResponse)
def api_generate_interlock(project_id: str, body: InterlockRequest, user: CurrentUser = None) -> InterlockResponse:
    enforce_permission(user, "edit_project")
    prj = _load_project(project_id, user)
    design = compute_full_design(prj)
    return generate_interlock_code(design, body.requirement_text, llm_cfg=get_llm_config())


# --- Revision, RBAC Status Promotion, Rollback & ECN Diff Endpoints ---

MIN_WAIVER_LEN = 10


class CreateRevisionRequest(BaseModel):
    version_tag: str = Field(..., min_length=1, max_length=40)
    status: RevisionStatus = "Draft"
    author: str = ""
    summary: str = ""
    waiver_reason: str = ""
    updated_at: Optional[str] = Field(default=None, description="Version of the project the user has seen; a newer one is refused")


class RevisionStatusRequest(BaseModel):
    status: RevisionStatus
    waiver_reason: str = ""


def _check_release(error_count: int, waiver_reason: str) -> str:
    """A design with open ERROR findings is only released with a written justification."""
    reason = waiver_reason.strip()
    if error_count and len(reason) < MIN_WAIVER_LEN:
        raise HTTPException(
            status_code=409,
            detail=f"미해결 ERROR {error_count}건이 있어 발행할 수 없습니다. 오류를 해결하거나 예외 승인 사유를 {MIN_WAIVER_LEN}자 이상 입력하세요.",
        )
    return reason if error_count else ""


@app.get("/api/projects/{project_id}/revisions", response_model=list[RevisionRecord])
def api_list_revisions(project_id: str, user: CurrentUser = None) -> list[RevisionRecord]:
    _load_project(project_id, user)
    return list_revisions(project_id)


@app.post("/api/projects/{project_id}/revisions", response_model=RevisionRecord)
def api_create_revision(project_id: str, body: CreateRevisionRequest, user: CurrentUser = None) -> RevisionRecord:
    actor = enforce_permission(user, "create_revision")
    if body.status == "Released":
        enforce_permission(user, "release_revision")
    prj = _load_project(project_id, user)
    if body.updated_at is not None and body.updated_at != prj.updated_at:
        raise HTTPException(status_code=409, detail="다른 사용자가 먼저 저장해 화면의 설계와 다릅니다. 최신 내용을 확인한 뒤 다시 저장하세요.")
    design = compute_full_design(prj)
    err_cnt = sum(1 for r in design.rule_checks if r.severity == "ERROR")
    waiver = _check_release(err_cnt, body.waiver_reason) if body.status == "Released" else ""
    snapshot = {
        "app_version": get_app_version(),
        "settings": prj.settings.model_dump(),
        "loads": [l.model_dump() for l in prj.loads],
        "layout_overrides": prj.layout_overrides,
        "bom": [b.model_dump() for b in design.bom],
    }
    rev = create_revision(
        project_id=project_id,
        version_tag=body.version_tag,
        status=body.status,
        author=actor if user else (body.author.strip() or actor),
        summary=body.summary,
        bom_total_krw=design.bom_total_krw,
        total_io_points=len(design.plc_channels),
        error_count=err_cnt,
        snapshot_json=snapshot,
        waiver_reason=waiver,
        design_json=design.model_dump_json(),
    )
    detail = f"Created {rev.version_tag} ({rev.status})" + (f" — ERROR {err_cnt}건 예외 승인: {waiver}" if waiver else "")
    record_audit_log(prj.tenant_id, prj.id, "REVISION_CREATED", detail, actor=actor)
    return rev


@app.patch("/api/projects/{project_id}/revisions/{rev_id}/status", response_model=RevisionRecord)
def api_update_revision_status(project_id: str, rev_id: str, body: RevisionStatusRequest, user: CurrentUser = None) -> RevisionRecord:
    actor = enforce_permission(user, "release_revision" if body.status == "Released" else "create_revision")
    prj, rev = _load_revision(project_id, rev_id, user)
    waiver = _check_release(rev.error_count, body.waiver_reason) if body.status == "Released" else ""
    updated = update_revision_status(rev_id, body.status, actor=actor, waiver_reason=waiver)
    assert updated is not None
    detail = f"Changed {updated.version_tag} status -> {body.status}" + (f" — ERROR {rev.error_count}건 예외 승인: {waiver}" if waiver else "")
    record_audit_log(prj.tenant_id, prj.id, "REVISION_STATUS", detail, actor=actor)
    return updated


@app.post("/api/projects/{project_id}/revisions/{rev_id}/restore", response_model=ComputedDesign)
def api_restore_revision(
    project_id: str,
    rev_id: str,
    user: CurrentUser = None,
) -> ComputedDesign:
    actor = enforce_permission(user, "rollback_revision")
    prj, rev = _load_revision(project_id, rev_id, user)
    snap = rev.snapshot_json
    if "settings" in snap:
        prj.settings = ProjectSettings.model_validate(snap["settings"])
    if "loads" in snap:
        prj.loads = [LoadUnit.model_validate(l) for l in snap["loads"]]
    prj.layout_overrides = snap.get("layout_overrides", {})
    _update_project(prj)
    record_audit_log(prj.tenant_id, prj.id, "REVISION_RESTORED", f"Rolled back project to {rev.version_tag}", actor=actor)
    return compute_full_design(prj)


@app.get("/api/projects/{project_id}/revisions/diff")
def api_diff_revisions(project_id: str, base_id: str, target_id: str, user: CurrentUser = None) -> dict:
    _load_project(project_id, user)
    revs = {r.id: r for r in list_revisions(project_id)}
    if base_id not in revs or target_id not in revs:
        raise HTTPException(status_code=404, detail="Revisions to compare not found.")
    return diff_revisions(revs[base_id], revs[target_id])


# --- Downloadable Engineering Artifact Exporters ---

def _file_response(content: str | bytes, media_type: str, filename: str) -> Response:
    """Always a download, never rendered inline: exports contain user text and share the app's origin."""
    ascii_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)
    headers = {"Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename, safe='')}"}
    return Response(content=content, media_type=media_type, headers=headers)


@app.get("/api/projects/{project_id}/export/{fmt}")
def api_export(
    project_id: str,
    fmt: str,
    sheet: Optional[int] = None,
    thermal: Optional[bool] = False,
    macro_file: Optional[str] = None,
    revision_id: Optional[str] = None,
    user: CurrentUser = None,
) -> Response:
    actor = enforce_permission(user, "read")
    prj = _load_project(project_id, user)
    custom_macros = list_custom_macros(tenant_id=prj.tenant_id)
    if revision_id:
        _, rev = _load_revision(project_id, revision_id, user)
        archived = get_revision_design_json(revision_id)
        if not archived:
            raise HTTPException(status_code=409, detail="이 리비전은 산출물이 보관되기 전 버전에서 만들어졌습니다. 복원한 뒤 새 리비전을 만드세요.")
        design = ComputedDesign.model_validate_json(archived)
        design.document_status = f"{rev.version_tag} · {rev.status}" + (f" · 승인 {rev.released_by} {rev.released_at[:10]}" if rev.released_at else "")
        if rev.waiver_reason:
            design.document_status += f" · ERROR {rev.error_count}건 예외 승인: {rev.waiver_reason}"
    else:
        design = compute_full_design(prj, custom_macros=custom_macros)

    stem = project_id if not revision_id else f"{project_id}_{re.sub(r'[^A-Za-z0-9._-]+', '_', rev.version_tag)}"
    csv, xml = "text/csv; charset=utf-8", "application/xml; charset=utf-8"
    simple = {
        "bom_csv": (export_bom_csv, csv, "BOM.csv"),
        "io_csv": (export_io_csv, csv, "IO_LIST.csv"),
        "terminals_csv": (export_terminals_csv, csv, "TERMINALS.csv"),
        "eplan_parts_csv": (export_eplan_parts_csv, csv, "EPLAN_Parts.csv"),
        "wire_labels_csv": (export_wire_labels_csv, csv, "WireMarkers_Labels.csv"),
        "plc_st": (export_plc_st, "text/plain; charset=utf-8", "MainControl.st"),
        "dxf": (export_project_dxf, "application/dxf", "Schematic.dxf"),
        "layout_dxf": (export_project_layout_dxf, "application/dxf", "MountingPlate_2D.dxf"),
        "eplan_aml": (export_eplan_aml, xml, "EPLAN.aml"),
        "plcopen_xml": (export_plcopen_xml, xml, "PLCopen.xml"),
        "fat_md": (export_fat_checklist_md, "text/markdown; charset=utf-8", "FAT_Checklist.md"),
    }
    if fmt == "project":
        return _file_response(write_project_file(design.project, design.bom, get_app_version()), "application/json", f"{stem}{SUFFIX}")
    if fmt in ("dossier_html", "package_zip"):
        wanted = {b.photo_id for b in design.bom if b.photo_id}
        photos = {pid: (found[0].media_type, found[1]) for pid in wanted if (found := read_part_photo(pid, tenant_id=prj.tenant_id))}
    if fmt == "dossier_html":
        return _file_response(export_engineering_dossier_html(design, photos), "text/html; charset=utf-8", f"{stem}_Engineering_Report.html")
    if fmt in simple:
        build, media, suffix = simple[fmt]
        return _file_response(build(design), media, f"{stem}_{suffix}")
    if fmt == "layout_svg":
        return _file_response(design.panel_layout.svg_thermal if thermal else design.panel_layout.svg, "image/svg+xml", f"{stem}_MountingPlate_2D.svg")
    if fmt == "svg":
        sh = design.schematic_sheets[max(0, min((sheet or 1) - 1, len(design.schematic_sheets) - 1))]
        return _file_response(sh.svg, "image/svg+xml", f"{stem}_{sh.code}.svg")
    if fmt == "eplan_ema":
        name, content = generate_eplan_ema_xml(design.project, design.load_calculations, custom_macros=custom_macros, target_macro_file=macro_file)
        return _file_response(content, xml, name)
    if fmt == "package_zip":
        record_audit_log(prj.tenant_id, prj.id, "PACKAGE_EXPORTED", f"Downloaded full engineering package ZIP ({design.document_status}, {len(design.schematic_sheets)} sheets, {len(design.bom)} BOM items)", actor=actor)
        return _file_response(export_full_package_zip(design, custom_macros=custom_macros, photos=photos), "application/zip", f"{stem}_Engineering_Package.zip")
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
