"""Organizations, company libraries (parts, EPLAN macros), LLM settings and the audit log."""

from __future__ import annotations

import uuid
from typing import Annotated, Optional

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile

from backend import maker_photos
from backend.api.deps import CurrentPrincipal, file_response, read_upload
from backend.config import MIB
from backend.engine.llm_gateway import LlmError, check_llm_address, test_llm_connection
from backend.engine.macros import STANDARD_MACROS
from backend.importers import (
    ImportFileError,
    export_catalog_template_csv,
    export_load_template_csv,
    parse_catalog_file,
)
from backend.models import (
    AuditLogEntry,
    CircuitMacroTemplate,
    CustomCatalogItem,
    CustomEplanMacro,
    CustomEplanMacroRequest,
    ImportCatalogResponse,
    LlmConfig,
    MakerPhotosRequest,
    MakerPhotosResponse,
    PartPhoto,
    RequiredLabel,
    TenantOrg,
)
from backend.seeds import starter_project
from backend.storage import (
    clear_custom_catalog,
    delete_custom_catalog_item,
    delete_custom_macro,
    delete_part_photo,
    get_llm_config,
    get_tenant,
    list_audit_logs,
    list_custom_catalog,
    list_custom_macros,
    list_part_photos,
    list_projects,
    list_tenants,
    new_project_id,
    part_key,
    read_part_photo,
    record_audit_log,
    save_llm_config,
    save_part_photo,
    save_project,
    save_tenant,
    upsert_custom_catalog_items,
    upsert_custom_macro,
)

router = APIRouter(prefix="/api", tags=["workspace"])


# --- Organizations ---

@router.get("/tenants", response_model=list[TenantOrg])
def tenants(principal: CurrentPrincipal) -> list[TenantOrg]:
    return [t for t in list_tenants() if principal.can_access(t.id)]


@router.post("/tenants", response_model=TenantOrg)
def save_organization(tenant: TenantOrg, principal: CurrentPrincipal) -> TenantOrg:
    """Update the caller's organization. Only a platform administrator can add another one."""
    actor = principal.require("manage_org")
    principal.resolve_tenant(tenant.id)
    is_new = get_tenant(tenant.id) is None
    saved = save_tenant(tenant)
    if is_new and not list_projects(tenant_id=saved.id):
        save_project(starter_project(saved, new_project_id()))
    action, verb = ("TENANT_CREATED", "Created") if is_new else ("TENANT_UPDATED", "Updated")
    record_audit_log(saved.id, "ORG", action, f"{verb} organization '{saved.name}'", actor=actor)
    return saved


@router.get("/audit", response_model=list[AuditLogEntry])
def audit_log(
    principal: CurrentPrincipal,
    tenant_id: Optional[str] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 30,
) -> list[AuditLogEntry]:
    rows = list_audit_logs(tenant_id=principal.resolve_tenant(tenant_id), limit=limit)
    return [AuditLogEntry(**row) for row in rows]


# --- EPLAN macros ---

@router.get("/macros", response_model=list[CircuitMacroTemplate])
def standard_macros(principal: CurrentPrincipal) -> list[CircuitMacroTemplate]:
    return STANDARD_MACROS


@router.get("/macros/custom", response_model=list[CustomEplanMacro])
def custom_macros(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> list[CustomEplanMacro]:
    return list_custom_macros(tenant_id=principal.resolve_tenant(tenant_id))


@router.post("/macros/custom", response_model=CustomEplanMacro)
def save_custom_macro(body: CustomEplanMacroRequest, principal: CurrentPrincipal) -> CustomEplanMacro:
    actor = principal.require("manage_catalog")
    saved = upsert_custom_macro(
        CustomEplanMacro(
            **body.model_dump(exclude={"id", "tenant_id", "variant"}),
            id=body.id or f"EMA-{uuid.uuid4().hex[:12].upper()}",
            tenant_id=principal.resolve_tenant(body.tenant_id),
            variant=body.variant.strip().upper()[0],
        )
    )
    record_audit_log(
        saved.tenant_id, "MACRO_LIB", "EPLAN_MACRO_SAVED",
        f"Saved .ema macro {saved.macro_code} -> {saved.eplan_file} (Var {saved.variant})", actor=actor,
    )
    return saved


@router.delete("/macros/custom/{macro_id}")
def remove_custom_macro(macro_id: str, principal: CurrentPrincipal) -> dict[str, bool]:
    actor = principal.require("manage_catalog")
    if not delete_custom_macro(macro_id, tenant_id=principal.tenant_filter):
        raise HTTPException(404, "Custom EPLAN macro not found.")
    record_audit_log(principal.home_tenant_id, "MACRO_LIB", "EPLAN_MACRO_DELETED", f"Deleted macro {macro_id}", actor=actor)
    return {"deleted": True}


# --- Company parts ---

@router.get("/catalog/custom", response_model=list[CustomCatalogItem])
def company_catalog(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> list[CustomCatalogItem]:
    return list_custom_catalog(tenant_id=principal.resolve_tenant(tenant_id))


@router.post("/import/catalog", response_model=ImportCatalogResponse)
def import_company_catalog(
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    tenant_id: Annotated[Optional[str], Form()] = None,
) -> ImportCatalogResponse:
    actor = principal.require("manage_catalog")
    target = principal.resolve_tenant(tenant_id)
    try:
        items, warnings = parse_catalog_file(file.filename or "catalog.csv", read_upload(file))
    except ImportFileError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not items:
        raise HTTPException(400, "No valid catalog rows found. " + "; ".join(warnings[:10]))
    all_items = upsert_custom_catalog_items(items, tenant_id=target)
    record_audit_log(target, "CATALOG", "CATALOG_IMPORTED", f"Uploaded {len(items)} company parts from '{file.filename}'", actor=actor)
    return ImportCatalogResponse(imported_count=len(items), total_custom_items=len(all_items), warnings=warnings, items=all_items)


@router.delete("/catalog/custom/{item_id}")
def remove_catalog_item(item_id: str, principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> dict[str, bool]:
    """Delete one part, or with ``__ALL__`` every part of one organization."""
    actor = principal.require("manage_catalog")
    target = principal.resolve_tenant(tenant_id)
    if item_id == "__ALL__":
        count = clear_custom_catalog(target)
        record_audit_log(target, "CATALOG", "CATALOG_CLEARED", f"Deleted {count} company parts", actor=actor)
        return {"deleted": True}
    if not delete_custom_catalog_item(item_id, tenant_id=principal.tenant_filter):
        raise HTTPException(404, "Catalog item not found.")
    return {"deleted": True}


@router.get("/templates/{kind}")
def import_template(kind: str, principal: CurrentPrincipal):
    templates = {
        "loads_csv": (export_load_template_csv, "PanelCraft_LoadSchedule_Template.csv"),
        "catalog_csv": (export_catalog_template_csv, "PanelCraft_CompanyCatalog_Template.csv"),
    }
    if kind not in templates:
        raise HTTPException(404, "Unknown template.")
    render, filename = templates[kind]
    return file_response(render(), "text/csv; charset=utf-8", filename)


# --- Product photos ---

def _image_type(data: bytes) -> Optional[str]:
    """By content, never by name. SVG is left out because it can contain scripts."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.get("/parts/photos", response_model=list[PartPhoto])
def part_photos(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> list[PartPhoto]:
    return list(list_part_photos(principal.resolve_tenant(tenant_id)).values())


@router.post("/parts/photos", response_model=PartPhoto, status_code=201)
def add_part_photo(
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    manufacturer: Annotated[RequiredLabel, Form()],
    part_number: Annotated[RequiredLabel, Form()],
    tenant_id: Annotated[Optional[str], Form()] = None,
) -> PartPhoto:
    actor = principal.require("manage_catalog")
    target = principal.resolve_tenant(tenant_id)
    picture = read_upload(file)
    if len(picture) > maker_photos.MAX_BYTES:
        raise HTTPException(413, f"The file is larger than {maker_photos.MAX_BYTES // MIB} MB.")
    media_type = _image_type(picture)
    if not media_type:
        raise HTTPException(415, "Only JPG, PNG and WebP photos can be used.")
    photo = save_part_photo(target, manufacturer, part_number, media_type, picture, added_by=actor)
    assert photo is not None
    record_audit_log(target, "CATALOG", "PART_PHOTO_SAVED", f"Added a photo of {manufacturer} {part_number}", actor=actor)
    return photo


@router.post("/parts/photos/makers", response_model=MakerPhotosResponse)
def fetch_maker_photos(body: MakerPhotosRequest, principal: CurrentPrincipal) -> MakerPhotosResponse:
    """Photos from the sites of the manufacturers for the parts that have none."""
    actor = principal.require("manage_catalog")
    target = principal.resolve_tenant(body.tenant_id)
    present = list_part_photos(target)
    parts = {key: p for p in body.parts if (key := part_key(p.manufacturer, p.part_number)) not in present}
    known = {key: found for key, p in parts.items() if (found := maker_photos.find(p.manufacturer, p.part_number))}
    received = maker_photos.fetch_all(known.values())
    # A site that moved a picture often answers with a web page instead.
    pictures = {url: (kind, data) for url, data in received.items() if (kind := _image_type(data))}
    saved = [
        save_part_photo(
            target, parts[key].manufacturer, parts[key].part_number, *pictures[found.image],
            added_by=actor, shows=found.shows, source_page=found.page, replace=False,
        )
        for key, found in known.items()
        if found.image in pictures
    ]
    photos = [photo for photo in saved if photo]
    if photos:
        record_audit_log(target, "CATALOG", "MAKER_PHOTOS_SAVED", f"Added {len(photos)} photos from the manufacturers", actor=actor)
    return MakerPhotosResponse(
        saved=photos,
        unknown=[p for key, p in parts.items() if key not in known],
        failed=[parts[key] for key, found in known.items() if found.image not in pictures],
    )


@router.get("/parts/photos/{photo_id}")
def part_photo(photo_id: str, principal: CurrentPrincipal) -> Response:
    found = read_part_photo(photo_id, tenant_id=principal.tenant_filter)
    if not found:
        raise HTTPException(404, "Photo not found.")
    _, media_type, content = found
    return Response(content=content, media_type=media_type)


@router.delete("/parts/photos/{photo_id}")
def remove_part_photo(photo_id: str, principal: CurrentPrincipal) -> dict[str, bool]:
    actor = principal.require("manage_catalog")
    if not delete_part_photo(photo_id, tenant_id=principal.tenant_filter):
        raise HTTPException(404, "Photo not found.")
    record_audit_log(principal.home_tenant_id, "CATALOG", "PART_PHOTO_DELETED", f"Deleted photo {photo_id}", actor=actor)
    return {"deleted": True}


# --- LLM settings (one per organization) ---

def _with_stored_key(cfg: LlmConfig, stored: LlmConfig) -> LlmConfig:
    """Fill in the saved key when the client sends the masked settings back.

    The key only ever goes to the address it was entered for. Otherwise, anyone allowed to edit the
    settings could point them at their own server and receive the key.
    """
    if cfg.api_key or not cfg.has_api_key or cfg.provider == "builtin":
        return cfg
    if stored.server_default:
        raise HTTPException(400, "The shared key of this server cannot be reused. Enter your own API key.")
    if (cfg.provider, cfg.base_url.rstrip("/")) != (stored.provider, stored.base_url.rstrip("/")):
        raise HTTPException(400, "The server address changed. Enter the API key again.")
    return cfg.model_copy(update={"api_key": stored.api_key})


@router.get("/llm/config", response_model=LlmConfig)
def llm_config(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> LlmConfig:
    cfg = get_llm_config(principal.resolve_tenant(tenant_id))
    return cfg.masked(show_address=principal.can("manage_settings"))


@router.post("/llm/config", response_model=LlmConfig)
def save_llm_settings(cfg: LlmConfig, principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> LlmConfig:
    actor = principal.require("manage_settings")
    target = principal.resolve_tenant(tenant_id)
    full = _with_stored_key(cfg, get_llm_config(target))
    if full.provider != "builtin":
        try:
            check_llm_address(full.base_url)
        except LlmError as exc:
            raise HTTPException(400, str(exc)) from exc
    saved = save_llm_config(full, target)
    record_audit_log(target, "ORG", "LLM_SETTINGS", f"Set LLM provider to {saved.provider} ({saved.model})", actor=actor)
    return saved.masked()


@router.post("/llm/test")
def test_llm_settings(cfg: LlmConfig, principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> dict:
    principal.require("manage_settings")
    return test_llm_connection(_with_stored_key(cfg, get_llm_config(principal.resolve_tenant(tenant_id))))
