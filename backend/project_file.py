"""Project files (*.panelcraft.json): one project written to a file and opened again, here or in another installation.

A file holds the input (design conditions, loads, moved devices), never results: they are calculated again when it is
opened. Revisions, photos, prices and the company parts database stay where they are; the file only names the company
parts the design used, so that the person who opens it is told which of them are missing.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Literal

from pydantic import BaseModel, Field, ValidationError

from backend.models import BomItem, CustomCatalogItem, Project

SUFFIX = ".panelcraft.json"
FORMAT = "panelcraft-project"
VERSION = 1


class ProjectFileError(ValueError):
    """The file cannot be opened; the message is shown to the user."""


class CompanyPart(BaseModel):
    manufacturer: str
    part_number: str


class _Header(BaseModel):
    format: Literal["panelcraft-project"]
    version: int = Field(ge=1)


class ProjectFile(_Header):
    app_version: str = ""
    saved_at: str = ""
    project: Project
    company_parts: list[CompanyPart] = Field(default_factory=list)


def write_project_file(project: Project, bom: Iterable[BomItem], app_version: str) -> str:
    used = dict.fromkeys((b.manufacturer, b.part_number) for b in bom if b.source == "company")
    content = ProjectFile(
        format=FORMAT,
        version=VERSION,
        app_version=app_version,
        saved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        project=project,
        company_parts=[CompanyPart(manufacturer=m, part_number=p) for m, p in used],
    )
    # The organization and the version of the record mean nothing outside this installation
    return content.model_dump_json(indent=2, exclude={"project": {"tenant_id", "updated_at"}})


def read_project_file(data: bytes) -> ProjectFile:
    data = data.removeprefix(b"\xef\xbb\xbf")
    try:
        header = _Header.model_validate_json(data)
    except ValidationError as exc:
        raise ProjectFileError(f"PanelCraft 프로젝트 파일(*{SUFFIX})이 아닙니다.") from exc
    if header.version > VERSION:
        raise ProjectFileError("더 새로운 버전의 앱에서 저장한 파일입니다. 앱을 업데이트한 뒤 여세요.")
    try:
        return ProjectFile.model_validate_json(data)
    except ValidationError as exc:
        found = exc.errors(include_url=False, include_input=False)
        lines = [f"{'.'.join(str(x) for x in e['loc'])}: {e['msg']}" for e in found[:5]]
        more = f" 외 {len(found) - 5}건" if len(found) > 5 else ""
        raise ProjectFileError(f"파일의 값이 잘못되어 열 수 없습니다. {' / '.join(lines)}{more}") from exc


def missing_company_parts(content: ProjectFile, catalog: Iterable[CustomCatalogItem]) -> list[str]:
    here = {(c.manufacturer.casefold(), c.part_number.casefold()) for c in catalog}
    return [f"{p.manufacturer} {p.part_number}" for p in content.company_parts if (p.manufacturer.casefold(), p.part_number.casefold()) not in here]
