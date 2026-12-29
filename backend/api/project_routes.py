"""Projects, 2D layout, imports, copilot, revisions and exports."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Response, UploadFile

from backend.api.deps import (
    AccessibleProject,
    CurrentPrincipal,
    check_expected_version,
    file_response,
    read_upload,
)
from backend.engine.copilot import SpecNotUnderstoodError, generate_interlock_code, parse_nl_spec
from backend.engine.macros import instantiate_macro_units
from backend.exporters import UnknownFormatError, render_artifact
from backend.importers import ImportFileError, extract_pdf_text, parse_loads_file
from backend.models import (
    ComputedDesign,
    CopilotParseRequest,
    CopilotParseResponse,
    CreateRevisionRequest,
    ImportLoadsResponse,
    InterlockRequest,
    InterlockResponse,
    LayoutPositionsUpdateRequest,
    LoadUnit,
    Project,
    ProjectSettings,
    RevisionRecord,
    RevisionStatusRequest,
)
from backend.pipeline import compute_full_design, photo_ids, report_photos
from backend.revisions import MIN_REASON_LENGTH, diff_revisions, document_status, snapshot_of
from backend.storage import (
    create_revision,
    delete_project,
    get_llm_config,
    get_project,
    get_revision,
    get_tenant,
    list_custom_macros,
    list_projects,
    list_revisions,
    read_revision_documents,
    record_audit_log,
    save_project,
    update_revision_status,
)

router = APIRouter(prefix="/api", tags=["projects"])

IfMatch = Annotated[Optional[str], Header()]


def _answer(x_sheet_svg: Annotated[Optional[str], Header()] = None) -> Callable[[ComputedDesign], ComputedDesign]:
    """``X-Sheet-Svg: omit`` leaves out the schematics, which are most of a large design. The interface loads them one by one."""

    def answer(design: ComputedDesign) -> ComputedDesign:
        if x_sheet_svg != "omit":
            return design
        return design.model_copy(update={"schematic_sheets": [sheet.model_copy(update={"svg": ""}) for sheet in design.schematic_sheets]})

    return answer


Answer = Annotated[Callable[[ComputedDesign], ComputedDesign], Depends(_answer)]


@router.get("/projects", response_model=list[Project])
def projects(principal: CurrentPrincipal, tenant_id: Optional[str] = None) -> list[Project]:
    if tenant_id:
        return list_projects(tenant_id=principal.resolve_tenant(tenant_id))
    return list_projects(tenant_id=principal.tenant_filter)


@router.get("/projects/{project_id}/design", response_model=ComputedDesign)
def computed_design(project: AccessibleProject, answer: Answer) -> ComputedDesign:
    return answer(compute_full_design(project))


@router.post("/projects", response_model=ComputedDesign)
def save_and_compute(project: Project, principal: CurrentPrincipal, answer: Answer, if_match: IfMatch = None) -> ComputedDesign:
    """Create or update. Send ``If-Match: <updated_at>`` to be told about a concurrent change (409)."""
    actor = principal.require("edit_project")
    existing = get_project(project.id)
    if existing and not principal.can_access(existing.tenant_id):
        raise HTTPException(409, f"Project id '{project.id}' is already in use.")
    if existing:
        project.tenant_id = existing.tenant_id
    else:
        project.tenant_id = principal.resolve_tenant(project.tenant_id)
        if get_tenant(project.tenant_id) is None:
            raise HTTPException(404, "Organization not found.")
    # Computed first: a project that cannot be calculated must not replace one that can.
    design = compute_full_design(project)
    saved = save_project(project, expected_updated_at=check_expected_version(if_match))
    record_audit_log(
        saved.tenant_id, saved.id, "PROJECT_SAVED",
        f"Updated '{saved.name}' ({len(saved.loads)} loads, {saved.settings.preferred_vendor}/{saved.settings.plc_vendor})",
        actor=actor,
    )
    return answer(design)


@router.delete("/projects/{project_id}")
def remove_project(project: AccessibleProject, principal: CurrentPrincipal) -> dict[str, bool]:
    actor = principal.require("edit_project")
    if any(r.status == "Released" for r in list_revisions(project.id, include_snapshot=False)):
        principal.require("release_revision")
    delete_project(project.id)
    record_audit_log(project.tenant_id, project.id, "PROJECT_DELETED", f"Deleted '{project.name}' and its revisions", actor=actor)
    return {"deleted": True}


@router.post("/projects/{project_id}/macros/{macro_id}", response_model=ComputedDesign)
def apply_macro(macro_id: str, project: AccessibleProject, principal: CurrentPrincipal, answer: Answer) -> ComputedDesign:
    actor = principal.require("edit_project")
    units = instantiate_macro_units(macro_id, project)
    if not units:
        raise HTTPException(404, "Macro not found.")
    project.add_loads(units)
    design = compute_full_design(project)
    save_project(project, expected_updated_at=project.updated_at)
    record_audit_log(project.tenant_id, project.id, "MACRO_APPLIED", f"Inserted macro {macro_id} (+{len(units)} units)", actor=actor)
    return answer(design)


# --- 2D layout ---

@router.post("/projects/{project_id}/layout/positions", response_model=ComputedDesign)
def move_components(
    body: LayoutPositionsUpdateRequest, project: AccessibleProject, principal: CurrentPrincipal, answer: Answer
) -> ComputedDesign:
    actor = principal.require("edit_project")
    known = {c.tag for c in compute_full_design(project).panel_layout.components}
    unknown = sorted(set(body.positions) - known)
    if unknown:
        raise HTTPException(400, f"Not on the mounting plate: {', '.join(unknown[:5])}")
    for tag, pos in body.positions.items():
        project.layout_overrides[tag] = {"x_mm": round(pos.x_mm, 1), "y_mm": round(pos.y_mm, 1)}
    save_project(project, expected_updated_at=project.updated_at)
    record_audit_log(project.tenant_id, project.id, "LAYOUT_MOVED", f"Moved {', '.join(body.positions)}", actor=actor)
    return answer(compute_full_design(project))


@router.post("/projects/{project_id}/layout/reset", response_model=ComputedDesign)
def reset_layout(project: AccessibleProject, principal: CurrentPrincipal, answer: Answer) -> ComputedDesign:
    actor = principal.require("edit_project")
    project.layout_overrides = {}
    save_project(project, expected_updated_at=project.updated_at)
    record_audit_log(project.tenant_id, project.id, "LAYOUT_RESET", "Reset the mounting plate to automatic placement", actor=actor)
    return answer(compute_full_design(project))


# --- Imports and copilot ---

@router.post("/projects/{project_id}/import/loads", response_model=ImportLoadsResponse)
def import_loads(
    project: AccessibleProject,
    principal: CurrentPrincipal, answer: Answer,
    file: Annotated[UploadFile, File()],
    mode: Annotated[Literal["replace", "append"], Form()] = "replace",
) -> ImportLoadsResponse:
    actor = principal.require("edit_project")
    try:
        units, skipped, warnings = parse_loads_file(file.filename or "loads.csv", read_upload(file), project.settings)
    except ImportFileError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not units:
        raise HTTPException(400, "No valid load rows found. " + "; ".join(warnings[:10]))
    if mode == "replace":
        project.loads = []
    project.add_loads(units)
    design = compute_full_design(project)
    save_project(project, expected_updated_at=project.updated_at)
    record_audit_log(project.tenant_id, project.id, "LOADS_IMPORTED", f"Imported {len(units)} loads from '{file.filename}' ({mode})", actor=actor)
    return ImportLoadsResponse(imported_count=len(units), skipped_rows=skipped, warnings=warnings, design=answer(design))


def _parse_spec(req: CopilotParseRequest) -> CopilotParseResponse:
    try:
        return parse_nl_spec(req, llm_cfg=get_llm_config(req.tenant_id))
    except SpecNotUnderstoodError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/copilot/parse", response_model=CopilotParseResponse)
def copilot_parse(req: CopilotParseRequest, principal: CurrentPrincipal) -> CopilotParseResponse:
    req.tenant_id = principal.resolve_tenant(req.tenant_id)
    return _parse_spec(req)


@router.post("/copilot/parse-pdf", response_model=CopilotParseResponse)
def copilot_parse_pdf(
    principal: CurrentPrincipal,
    file: Annotated[UploadFile, File()],
    project_name: Annotated[Optional[str], Form()] = None,
    tenant_id: Annotated[Optional[str], Form()] = None,
) -> CopilotParseResponse:
    try:
        text = extract_pdf_text(read_upload(file)).strip()
    except ImportFileError as exc:
        raise HTTPException(400, str(exc)) from exc
    if len(text) < 4:
        raise HTTPException(400, "No text found in this document. A scanned PDF has to be converted with OCR first.")
    target = principal.resolve_tenant(tenant_id)
    req = CopilotParseRequest(
        prompt=text[:100_000],
        tenant_id=target,
        project_name=(project_name or f"{Path(file.filename or 'RFP_ControlPanel').stem} Panel")[:200],
    )
    result = _parse_spec(req)
    result.extracted_notes.insert(0, f"Extracted {len(text)} characters from '{file.filename}'")
    return result


@router.post("/projects/{project_id}/copilot/interlock", response_model=InterlockResponse)
def generate_interlock(body: InterlockRequest, project: AccessibleProject, principal: CurrentPrincipal) -> InterlockResponse:
    design = compute_full_design(project)
    return generate_interlock_code(design, body.requirement_text, llm_cfg=get_llm_config(project.tenant_id))


# --- Revisions ---

def _revision_of(project: Project, rev_id: str) -> RevisionRecord:
    revision = get_revision(rev_id)
    if not revision or revision.project_id != project.id:
        raise HTTPException(404, "Revision not found.")
    return revision


def _release_reason(error_count: int, reason: str) -> str:
    """A design with open errors can only be released with a written reason, which every document then shows."""
    if not error_count:
        return ""
    reason = " ".join(reason.split())
    if len(reason) < MIN_REASON_LENGTH:
        raise HTTPException(
            409, f"This revision has {error_count} verification errors. Enter a reason of at least {MIN_REASON_LENGTH} characters to release it anyway."
        )
    return reason


def _with_reason(error_count: int, reason: str) -> str:
    return f", {error_count} open errors: {reason}" if reason else ""


@router.get("/projects/{project_id}/revisions", response_model=list[RevisionRecord])
def revisions(project: AccessibleProject) -> list[RevisionRecord]:
    """Newest first, without the snapshot contents."""
    return list_revisions(project.id, include_snapshot=False)


@router.post("/projects/{project_id}/revisions", response_model=RevisionRecord, status_code=201)
def add_revision(
    body: CreateRevisionRequest, project: AccessibleProject, principal: CurrentPrincipal, if_match: IfMatch = None
) -> RevisionRecord:
    """With ``If-Match: <updated_at>`` only the design the author has seen becomes a revision."""
    actor = principal.require("create_revision")
    expected = check_expected_version(if_match)
    if expected is not None and expected != project.updated_at:
        raise HTTPException(409, "This project was changed or deleted by someone else in the meantime. Reload it and apply your change again.")
    design = compute_full_design(project)
    errors = sum(1 for r in design.rule_checks if r.severity == "ERROR")
    reason = ""
    if body.status == "Released":
        principal.require("release_revision")
        reason = _release_reason(errors, body.release_reason)
    # A signed-in author cannot be overridden. The local workspace has no accounts to go by.
    author = principal.name if principal.user_id else (body.author or principal.name)
    revision = create_revision(
        project_id=project.id,
        version_tag=body.version_tag,
        status=body.status,
        author=author,
        summary=body.summary,
        bom_total_krw=design.bom_total_krw,
        total_io_points=len(design.plc_channels),
        error_count=errors,
        snapshot_json=snapshot_of(design),
        released_by=author,
        release_reason=reason,
        design=design,
        photos=photo_ids(design),
    )
    record_audit_log(
        project.tenant_id, project.id, "REVISION_CREATED",
        f"Created {revision.version_tag} ({revision.status}){_with_reason(errors, reason)}", actor=actor,
    )
    return revision.model_copy(update={"snapshot_json": {}})


@router.patch("/projects/{project_id}/revisions/{rev_id}/status", response_model=RevisionRecord)
def change_revision_status(
    rev_id: str, body: RevisionStatusRequest, project: AccessibleProject, principal: CurrentPrincipal
) -> RevisionRecord:
    """Releasing a revision, and withdrawing a released one, both need the release permission."""
    revision = _revision_of(project, rev_id)
    involves_release = "Released" in (body.status, revision.status)
    actor = principal.require("release_revision" if involves_release else "create_revision")
    reason = _release_reason(revision.error_count, body.release_reason) if body.status == "Released" else ""
    updated = update_revision_status(rev_id, body.status, released_by=principal.name, release_reason=reason)
    assert updated is not None
    record_audit_log(
        project.tenant_id, project.id, "REVISION_STATUS",
        f"Changed {updated.version_tag} from {revision.status} to {body.status}{_with_reason(revision.error_count, reason)}", actor=actor,
    )
    return updated.model_copy(update={"snapshot_json": {}})


@router.post("/projects/{project_id}/revisions/{rev_id}/restore", response_model=ComputedDesign)
def restore_revision(rev_id: str, project: AccessibleProject, principal: CurrentPrincipal, answer: Answer) -> ComputedDesign:
    actor = principal.require("rollback_revision")
    revision = _revision_of(project, rev_id)
    snapshot = revision.snapshot_json
    if "settings" in snapshot:
        project.settings = ProjectSettings.model_validate(snapshot["settings"])
    if "loads" in snapshot:
        project.loads = [LoadUnit.model_validate(unit) for unit in snapshot["loads"]]
    project.layout_overrides = snapshot.get("layout_overrides", {})
    design = compute_full_design(project)
    save_project(project, expected_updated_at=project.updated_at)
    record_audit_log(project.tenant_id, project.id, "REVISION_RESTORED", f"Rolled back project to {revision.version_tag}", actor=actor)
    return answer(design)


@router.get("/projects/{project_id}/revisions/diff")
def compare_revisions(base_id: str, target_id: str, project: AccessibleProject) -> dict:
    return diff_revisions(_revision_of(project, base_id), _revision_of(project, target_id))


# --- Exports ---

@router.get("/projects/{project_id}/export/{fmt}")
def export_artifact(
    fmt: str,
    project: AccessibleProject,
    principal: CurrentPrincipal,
    sheet: int = 1,
    thermal: bool = False,
    macro_file: Optional[str] = None,
    revision_id: Optional[str] = None,
) -> Response:
    """The current design, or with ``revision_id`` the documents as they were when that revision was created."""
    custom_macros = list_custom_macros(tenant_id=project.tenant_id)
    if revision_id:
        revision = _revision_of(project, revision_id)
        stored = read_revision_documents(revision.id)
        if not stored:
            raise HTTPException(409, "The documents of this revision were not stored. Restore it and create a new revision.")
        design, photo_of_line = stored
        design.revision_tag = revision.version_tag
        design.document_status = document_status(design.project.settings.document_language, revision)
    else:
        design = compute_full_design(project, custom_macros=custom_macros)
        photo_of_line = photo_ids(design) if fmt in ("dossier_html", "package_zip") else {}
    photos = report_photos(design, photo_of_line) if fmt in ("dossier_html", "package_zip") else None
    try:
        artifact = render_artifact(design, fmt, custom_macros, sheet=sheet, thermal=thermal, macro_file=macro_file, photos=photos)
    except UnknownFormatError as exc:
        raise HTTPException(400, str(exc)) from exc
    if fmt == "package_zip":
        record_audit_log(
            project.tenant_id, project.id, "PACKAGE_EXPORTED",
            f"Downloaded the engineering package{f' of {design.revision_tag}' if design.revision_tag else ''} ({len(design.schematic_sheets)} sheets, {len(design.bom)} BOM items)",
            actor=principal.label,
        )
    return file_response(artifact.content, artifact.media_type, artifact.filename, inline=artifact.inline)
