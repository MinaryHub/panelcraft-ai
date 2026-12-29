"""Dependencies and helpers shared by the API routers."""

from __future__ import annotations

from typing import Annotated, Optional
from urllib.parse import quote

from fastapi import Depends, HTTPException, UploadFile
from fastapi.responses import Response

from backend.auth import Principal, get_principal
from backend.config import MIB, max_upload_bytes
from backend.models import Project
from backend.storage import get_project

CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def load_accessible_project(project_id: str, principal: Principal) -> Project:
    """A project of another organization is reported as missing, so its existence is not revealed."""
    project = get_project(project_id)
    if not project or not principal.can_access(project.tenant_id):
        raise HTTPException(404, "Project not found.")
    return project


def _accessible_project(project_id: str, principal: CurrentPrincipal) -> Project:
    return load_accessible_project(project_id, principal)


AccessibleProject = Annotated[Project, Depends(_accessible_project)]


def read_upload(file: UploadFile) -> bytes:
    limit = max_upload_bytes()
    data = file.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The file is larger than {limit // MIB} MB.")
    if not data:
        raise HTTPException(400, "The file is empty.")
    return data


def content_disposition(filename: str, inline: bool = False) -> str:
    """RFC 6266 header that is safe for any project id, including Korean ones."""
    clean = "".join(ch if ch.isprintable() and ch not in '\\/:*?"<>|' else "_" for ch in filename)
    fallback = clean.encode("ascii", "replace").decode("ascii").replace("?", "_")
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{quote(clean, safe='')}"


def file_response(content: str | bytes, media_type: str, filename: str, inline: bool = False) -> Response:
    """A generated file. The sandbox stops a file opened in the browser from acting as this site."""
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": content_disposition(filename, inline),
            "Content-Security-Policy": "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:",
        },
    )


def check_expected_version(if_match: Optional[str]) -> Optional[str]:
    """``If-Match`` carries the ``updated_at`` the client last saw."""
    return if_match.strip().strip('"') if if_match else None
