"""The single design pipeline used by the REST API, the MCP server and every export.

PLC and I/O -> electrical sizing and BOM -> 2D layout and wire routing -> rule checks -> schematics.
"""

from __future__ import annotations

import base64

from backend.engine import texts
from backend.engine.calculator import compute_electrical_and_bom
from backend.engine.io_plc import build_plc_and_io
from backend.engine.layout import build_panel_layout
from backend.engine.rules import run_design_verification
from backend.engine.schematic import build_terminals, synthesize_schematics
from backend.exporters import ReportPhoto
from backend.models import (
    BomItem,
    ComputedDesign,
    CustomCatalogItem,
    CustomEplanMacro,
    DocumentLanguage,
    LoadCalculationResult,
    PanelLayout,
    PowerSummary,
    Project,
)
from backend.storage import get_tenant, list_custom_catalog, list_custom_macros, list_part_photos, part_key, read_part_photo


def _wire_bom(project: Project, layout: PanelLayout, first_line: int) -> list[BomItem]:
    """Panel wiring in metres, from the routed layout."""
    ul = project.settings.standard_profile == "UL 508A"
    items = []
    for number, wire in enumerate(layout.wire_length_summary, start=first_line):
        kind = f"UL 1015 {wire.wire_awg} ({wire.wire_sq:g} SQ)" if ul else f"KIV {wire.wire_sq:g} SQ ({wire.wire_awg})"
        items.append(
            BomItem(
                line_no=number,
                category="판넬 내부 배선 (Panel Wire)",
                iec_tags=["-W_INT"],
                manufacturer="LS Cable / KIV",
                part_number=f"KIV-{wire.wire_sq}SQ",
                spec=f"{kind}: {wire.purpose} ({wire.route_count} wires)",
                quantity=int(wire.total_length_m),
                unit="M",
                unit_price_krw=wire.unit_price_per_m_krw,
                total_price_krw=wire.total_price_krw,
                lead_time_days=2,
                lifecycle_status="Estimated length",
            )
        )
    return items


def _translate(
    language: DocumentLanguage, bom: list[BomItem], summary: PowerSummary, calcs: list[LoadCalculationResult], layout: PanelLayout
) -> None:
    for item in bom:
        item.category = texts.bom_category(item.category, language)
        item.spec = texts.bom_spec(texts.remark(item.spec, language), language)
        item.lifecycle_status = texts.bom_status(item.lifecycle_status, language)
    summary.cooling_solution = texts.remark(summary.cooling_solution, language)
    summary.enclosure_size_mm = texts.remark(summary.enclosure_size_mm, language)
    for check in summary.selectivity_checks:
        check.note = texts.remark(check.note, language)
    for calc in calcs:
        calc.formula_trace = texts.remark(calc.formula_trace, language)
    for wire in layout.wire_length_summary:
        wire.purpose = texts.remark(wire.purpose, language)


def compute_full_design(
    project: Project,
    custom_catalog: list[CustomCatalogItem] | None = None,
    custom_macros: list[CustomEplanMacro] | None = None,
) -> ComputedDesign:
    """Compute the design. Without explicit lists, the organization's own catalog and macros are loaded."""
    tenant = get_tenant(project.tenant_id)
    tenant_name = tenant.titleblock_company if tenant else "PanelCraft Organization"
    catalog = custom_catalog if custom_catalog is not None else list_custom_catalog(tenant_id=project.tenant_id)
    macros = custom_macros if custom_macros is not None else list_custom_macros(tenant_id=project.tenant_id)

    plc_modules, plc_channels, st_code = build_plc_and_io(project)
    electrical = compute_electrical_and_bom(project, plc_modules, catalog, macros)
    summary, calcs = electrical.summary, electrical.calcs
    layout = build_panel_layout(project, summary, calcs, plc_modules, electrical.placement)
    bom = electrical.bom + _wire_bom(project, layout, len(electrical.bom) + 1)
    _translate(project.settings.document_language, bom, summary, calcs, layout)
    rule_checks = run_design_verification(project, summary, calcs, plc_modules, plc_channels, layout.layout_issues)

    return ComputedDesign(
        project=project,
        tenant_name=tenant_name,
        power_summary=summary,
        load_calculations=calcs,
        bom=bom,
        bom_total_krw=sum(item.total_price_krw for item in bom),
        plc_modules=plc_modules,
        plc_channels=plc_channels,
        plc_st_code=st_code,
        terminals=build_terminals(calcs, plc_channels),
        rule_checks=rule_checks,
        schematic_sheets=synthesize_schematics(project, summary, calcs, plc_modules, plc_channels, tenant_name=tenant_name),
        panel_layout=layout,
    )


def report_photos(design: ComputedDesign) -> dict[int, ReportPhoto]:
    """BOM line number -> photo, for the printed report."""
    tenant_id = design.project.tenant_id
    registered = list_part_photos(tenant_id)
    photos: dict[int, ReportPhoto] = {}
    for item in design.bom:
        photo = registered.get(part_key(item.manufacturer, item.part_number))
        found = photo and read_part_photo(photo.id, tenant_id)
        if photo and found:
            data = base64.b64encode(found[1]).decode("ascii")
            photos[item.line_no] = ReportPhoto(f"data:{found[0]};base64,{data}", photo.shows, item.manufacturer if photo.source_page else "")
    return photos
