"""The single design pipeline used by the REST API, the MCP server and every export.

PLC and I/O -> electrical sizing and BOM -> 2D layout and wire routing -> rule checks -> schematics.
"""

from __future__ import annotations

from backend.engine.calculator import compute_electrical_and_bom
from backend.engine.io_plc import build_plc_and_io
from backend.engine.layout import build_panel_layout
from backend.engine.rules import run_design_verification
from backend.engine.schematic import build_terminals, synthesize_schematics
from backend.models import BomItem, ComputedDesign, CustomCatalogItem, CustomEplanMacro, PanelLayout, Project
from backend.storage import get_tenant, list_custom_catalog, list_custom_macros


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
