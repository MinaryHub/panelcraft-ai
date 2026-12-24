"""Downloadable files of a computed design: CSV, XLSX, XML, DXF, SVG, HTML and the full ZIP package."""

from __future__ import annotations

import csv
import html
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from backend.catalog import wire_label
from backend.engine.io_plc import INTERNAL_VARIABLES, PROGRAM_VARIABLES, declared_address, program_body
from backend.engine.layout import export_layout_dxf
from backend.engine.macros import UnknownMacroError, generate_eplan_ema_xml
from backend.engine.schematic import export_dxf
from backend.models import ComputedDesign, CustomEplanMacro
from backend.version import get_app_version

CSV_TYPE = "text/csv; charset=utf-8"
XML_TYPE = "application/xml; charset=utf-8"
TEXT_TYPE = "text/plain; charset=utf-8"
DXF_TYPE = "image/vnd.dxf"
SVG_TYPE = "image/svg+xml"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class UnknownFormatError(ValueError):
    """The requested file does not exist. The message is safe to show to the user."""


@dataclass(frozen=True)
class Artifact:
    filename: str
    media_type: str
    content: str | bytes
    inline: bool = False


# -- tables ------------------------------------------------------------------------

Table = tuple[list[str], list[list[Any]]]

# Device tags such as "-Q1..Q4, -K1" or "-M1 (CONV_01)" start with a minus sign but are not formulas.
_DEVICE_TAG = re.compile(r"-[\w.:]+(, -[\w.:]+)*( \([^\"'|!=]*\))?")


def _csv_cell(value: Any) -> Any:
    """Text that a spreadsheet would run as a formula gets a leading apostrophe."""
    if not isinstance(value, str) or not value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return value
    return value if _DEVICE_TAG.fullmatch(value) else f"'{value}"


def to_csv(table: Table) -> str:
    """CSV with a byte order mark, so that Excel reads the Korean text as UTF-8."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    header, rows = table
    for row in [header, *rows]:
        writer.writerow([_csv_cell(cell) for cell in row])
    return "\ufeff" + buffer.getvalue()


def bom_table(design: ComputedDesign) -> Table:
    header = [
        "No", "Category", "IEC Tags", "Manufacturer", "Part Number", "Specification", "Status",
        "Qty", "Unit", "Unit Price (KRW)", "Total Price (KRW)", "Lead Time (Days)",
    ]
    rows: list[list[Any]] = [
        [
            b.line_no, b.category, ", ".join(b.iec_tags), b.manufacturer, b.part_number, b.spec, b.lifecycle_status,
            b.quantity, b.unit, b.unit_price_krw, b.total_price_krw, b.lead_time_days,
        ]
        for b in design.bom
    ]
    rows.append(["", "", "", "", "", "TOTAL", "", "", "", "", design.bom_total_krw, ""])
    return header, rows


def io_table(design: ComputedDesign) -> Table:
    header = ["IO Type", "PLC Address", "Symbol", "Rack Slot", "Point", "Terminal", "Wire No", "Unit Tag", "Signal Name", "Voltage"]
    return header, [
        [ch.io_type, ch.plc_address, ch.symbol, ch.slot, ch.point_index, ch.terminal_tag, ch.wire_number, ch.unit_tag, ch.signal_name, ch.voltage]
        for ch in design.plc_channels
    ]


def terminal_table(design: ComputedDesign) -> Table:
    header = ["Strip", "Terminal No", "Wire No", "SQ (mm2)", "Color", "From Device", "To Device", "Signal"]
    return header, [
        [t.strip, t.terminal_no, t.wire_number, t.wire_sq, t.wire_color, t.from_device, t.to_device, t.signal]
        for t in design.terminals
    ]


def circuit_table(design: ComputedDesign) -> Table:
    header = [
        "Tag", "Name", "Devices", "Voltage (V)", "Phases", "Rated A", "Breaker", "Breaker A", "Breaker Icu (kA)",
        "Contactor / Drive", "Wire", "Wire AWG", "Iz (A)", "Voltage Drop (%)", "Heat Loss (W)", "Calculation",
    ]
    return header, [
        [
            c.tag, c.name, c.iec_device_tag, c.voltage_v, c.phases, c.rated_current_a, c.breaker_part, c.breaker_rating_a,
            c.breaker_icu_ka or "unknown", c.drive_part or c.contactor_part or "", wire_label(c.wire_sq, c.wire_parallel),
            c.wire_awg, c.wire_ampacity_a, c.voltage_drop_pct, c.heat_loss_w, c.formula_trace,
        ]
        for c in design.load_calculations
    ]


def export_bom_csv(design: ComputedDesign) -> str:
    return to_csv(bom_table(design))


def export_io_csv(design: ComputedDesign) -> str:
    return to_csv(io_table(design))


def export_terminals_csv(design: ComputedDesign) -> str:
    return to_csv(terminal_table(design))


def export_wire_labels_csv(design: ComputedDesign) -> str:
    """Wire markers and device nameplates for label printers."""
    header = ["LabelType", "TagOrWireNo", "CrossSection", "Color", "From", "To", "Description"]
    rows = [["WIRE_MARKER", t.wire_number, f"{t.wire_sq} SQ", t.wire_color, t.from_device, t.to_device, t.signal] for t in design.terminals]
    rows += [["DEVICE_PLATE", c.tag, "", "", "", "", c.part_number] for c in design.panel_layout.components]
    return to_csv((header, rows))


def export_eplan_parts_csv(design: ComputedDesign) -> str:
    """Parts list for an import into EPLAN parts management (assign the columns in the import dialog)."""
    header = ["PartNumber", "Manufacturer", "ProductGroup", "Designation", "OrderNumber", "Quantity", "UnitPriceKRW"]
    rows = [[b.part_number, b.manufacturer, b.category, b.spec, b.part_number, b.quantity, b.unit_price_krw] for b in design.bom]
    return to_csv((header, rows))


def export_schedules_xlsx(design: ComputedDesign) -> bytes:
    """BOM, circuits, I/O and terminals in one workbook. Excel never treats these cells as formulas."""
    book = Workbook()
    book.remove(book.active)
    tables = {
        "BOM": bom_table(design), "Circuits": circuit_table(design),
        "PLC I-O": io_table(design), "Terminals": terminal_table(design),
    }
    for name, (header, rows) in tables.items():
        sheet = book.create_sheet(name)
        for r, row in enumerate([header, *rows], start=1):
            for c, value in enumerate(row, start=1):
                cell = sheet.cell(r, c, value)
                if isinstance(value, str):
                    cell.data_type = "s"  # text, also when it starts with "=" or "-"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="1E293B")
        for c, title in enumerate(header, start=1):
            longest = max([len(title), *(len(str(row[c - 1])) for row in rows)])
            sheet.column_dimensions[get_column_letter(c)].width = min(60, longest + 3)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = f"A1:{get_column_letter(len(header))}{len(rows) + 1}"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


# -- XML ---------------------------------------------------------------------------


def _xml(root: ET.Element) -> str:
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n"


def _timestamp(value: str) -> str:
    """xsd:dateTime without fractions."""
    return datetime.fromisoformat(value).isoformat(timespec="seconds")


class _Aml:
    """Builds CAEX elements whose ids stay the same from one export to the next."""

    def __init__(self, project_id: str) -> None:
        self.namespace = uuid.uuid5(uuid.NAMESPACE_URL, f"panelcraft:{project_id}")
        self.used: dict[str, int] = {}

    def element(self, parent: ET.Element, name: str, attributes: Iterable[tuple[str, Any, str]] = ()) -> ET.Element:
        path = f"{parent.get('ID', '')}/{name}"
        self.used[path] = self.used.get(path, 0) + 1
        element_id = uuid.uuid5(self.namespace, f"{path}#{self.used[path]}")
        node = ET.SubElement(parent, "InternalElement", {"Name": name, "ID": str(element_id)})
        for key, value, unit in attributes:
            attribute = {"Name": key, "AttributeDataType": "xs:string"}
            if unit:
                attribute["Unit"] = unit
            ET.SubElement(ET.SubElement(node, "Attribute", attribute), "Value").text = str(value)
        return node


def export_eplan_aml(design: ComputedDesign) -> str:
    """AutomationML file (CAEX 2.15) with devices, circuits, PLC rack and mounting plate positions."""
    p, s, layout = design.project, design.power_summary, design.panel_layout
    caex = ET.Element("CAEXFile", {"FileName": f"{p.id}_EPLAN.aml", "SchemaVersion": "2.15"})
    ET.SubElement(caex, "AdditionalInformation", {"AutomationMLVersion": "2.0"})
    writer = ET.SubElement(ET.SubElement(caex, "AdditionalInformation"), "WriterHeader")
    for key, value in (
        ("WriterName", "PanelCraft AI"), ("WriterID", "PanelCraft-AI"), ("WriterVendor", "PanelCraft"),
        ("WriterVersion", get_app_version()), ("LastWritingDateTime", _timestamp(p.updated_at)),
        ("WriterProjectTitle", p.name), ("WriterProjectID", p.id),
    ):
        ET.SubElement(writer, key).text = value

    aml = _Aml(p.id)
    hierarchy = ET.SubElement(caex, "InstanceHierarchy", {"Name": f"PanelCraft_{p.id}"})
    panel_attributes = [
        ("ProjectName", p.name, ""), ("Client", p.client, ""), ("StandardProfile", p.settings.standard_profile, ""),
        ("PowerSystem", p.settings.power_system, ""), ("EnclosurePartNumber", s.enclosure_part, ""),
        ("EnclosureDimensions", s.enclosure_size_mm, ""), ("TotalHeatDissipation", s.total_heat_loss_w, "W"),
        ("IEC60909_Ik3Main", s.ik3_main_ka, "kA"), ("IEC60909_PeakIp", s.ip_peak_ka, "kA"),
    ]
    if s.thermal_analysis:
        panel_attributes += [
            ("IEC60890_EffectiveSurface", s.thermal_analysis.effective_surface_m2, "m2"),
            ("IEC60890_CoolingMode", s.thermal_analysis.cooling_mode, ""),
        ]
    panel = aml.element(hierarchy, "=A1+P1", panel_attributes)

    devices = aml.element(panel, "ElectricalDevices")
    for b in design.bom:
        aml.element(devices, ", ".join(b.iec_tags) or f"ITEM_{b.line_no}", [
            ("Category", b.category, ""), ("Manufacturer", b.manufacturer, ""), ("OrderNumber", b.part_number, ""),
            ("Specification", b.spec, ""), ("Quantity", b.quantity, b.unit), ("LifecycleStatus", b.lifecycle_status, ""),
        ])

    circuits = aml.element(panel, "PowerCircuits")
    for c in design.load_calculations:
        attributes = [
            ("IECDeviceTag", c.iec_device_tag, ""), ("EPLANMacro", c.eplan_macro, ""), ("EPLANMacroVariant", c.eplan_macro_variant, ""),
            ("Description", c.name, ""), ("RatedCurrent", c.rated_current_a, "A"), ("WireCrossSection", c.wire_sq, "mm2"),
            ("ParallelConductors", c.wire_parallel, ""), ("VoltageDrop", c.voltage_drop_pct, "%"),
            ("BreakerTag", c.breaker_tag, ""), ("BreakerPartNumber", c.breaker_part, ""),
        ]
        attributes += [(key, part, "") for key, part in (("DrivePartNumber", c.drive_part), ("ContactorPartNumber", c.contactor_part)) if part]
        aml.element(circuits, c.tag, attributes)

    rack = aml.element(panel, f"PLC_Rack_{p.settings.plc_vendor}", [("PLCVendor", p.settings.plc_vendor, "")])
    for module in design.plc_modules:
        node = aml.element(rack, f"Slot_{module.slot}_{module.module_type}", [
            ("Slot", module.slot, ""), ("OrderNumber", module.part_number, ""), ("Manufacturer", module.manufacturer, ""),
            ("StartAddress", module.start_address, ""), ("EndAddress", module.end_address, ""),
        ])
        for ch in design.plc_channels:
            if ch.slot == module.slot:
                aml.element(node, ch.channel_id, [
                    ("IOType", ch.io_type, ""), ("LogicalAddress", ch.plc_address, ""), ("TerminalDesignation", ch.terminal_tag, ""),
                    ("WireNumber", ch.wire_number, ""), ("SymbolicName", ch.symbol, ""), ("Comment", ch.signal_name, ""),
                ])

    plate = aml.element(panel, "MountingPlate2DLayout", [("PlateWidth", layout.plate_w_mm, "mm"), ("PlateHeight", layout.plate_h_mm, "mm")])
    for comp in layout.components:
        aml.element(plate, comp.tag, [
            ("OrderNumber", comp.part_number, ""), ("Zone", comp.zone, ""), ("PosX", comp.x_mm, "mm"), ("PosY", comp.y_mm, "mm"),
            ("Width", comp.w_mm, "mm"), ("Height", comp.h_mm, "mm"), ("Depth", comp.d_mm, "mm"),
        ])
    return _xml(caex)


def export_plcopen_xml(design: ComputedDesign) -> str:
    """IEC 61131-3 project as PLCopen TC6 XML 2.01, with the same variables and statements as the .st file."""
    p, vendor = design.project, design.project.settings.plc_vendor
    xhtml = "http://www.w3.org/1999/xhtml"

    def documentation(parent: ET.Element, text: str) -> None:
        ET.SubElement(ET.SubElement(parent, "documentation"), "xhtml", {"xmlns": xhtml}).text = text

    def variable(parent: ET.Element, name: str, kind: str, comment: str = "", address: Optional[str] = None) -> None:
        node = ET.SubElement(parent, "variable", {"name": name, **({"address": address} if address else {})})
        type_node = ET.SubElement(node, "type")
        if kind in ("BOOL", "INT"):
            ET.SubElement(type_node, kind)
        else:
            ET.SubElement(type_node, "derived", {"name": kind})
        if comment:
            documentation(node, comment)

    root = ET.Element("project", {"xmlns": "http://www.plcopen.org/xml/tc6_0201"})
    written = _timestamp(p.updated_at)
    ET.SubElement(root, "fileHeader", {
        "companyName": design.tenant_name, "productName": "PanelCraft AI", "productVersion": get_app_version(), "creationDateTime": written,
    })
    content = ET.SubElement(root, "contentHeader", {"name": p.name, "modificationDateTime": written})
    coordinates = ET.SubElement(content, "coordinateInfo")
    for language in ("fbd", "ld", "sfc"):
        ET.SubElement(ET.SubElement(coordinates, language), "scaling", {"x": "1", "y": "1"})

    types = ET.SubElement(root, "types")
    ET.SubElement(types, "dataTypes")
    pou = ET.SubElement(ET.SubElement(types, "pous"), "pou", {"name": "PRG_MainControl", "pouType": "program"})
    interface = ET.SubElement(pou, "interface")
    local = ET.SubElement(interface, "localVars")
    for name, kind in PROGRAM_VARIABLES:
        variable(local, name, kind)
    statements = ET.SubElement(ET.SubElement(pou, "body"), "ST")
    ET.SubElement(statements, "xhtml", {"xmlns": xhtml}).text = "\n".join(program_body(design.plc_channels))

    configurations = ET.SubElement(ET.SubElement(root, "instances"), "configurations")
    resource = ET.SubElement(ET.SubElement(configurations, "configuration", {"name": "Config"}), "resource", {"name": "MainRack"})
    task = ET.SubElement(resource, "task", {"name": "MainTask", "interval": "T#20ms", "priority": "1"})
    ET.SubElement(task, "pouInstance", {"name": "MainControl", "typeName": "PRG_MainControl"})
    global_vars = ET.SubElement(resource, "globalVars", {"name": "GVL_IO_Map"})
    for ch in design.plc_channels:
        kind = "BOOL" if ch.io_type in ("DI", "DO") else "INT"
        comment = f"{ch.plc_address} | {ch.terminal_tag} | {ch.wire_number} | {ch.signal_name}"
        variable(global_vars, ch.symbol, kind, comment, declared_address(vendor, ch.plc_address))
    for name, kind, comment in INTERNAL_VARIABLES:
        variable(global_vars, name, kind, comment)
    return _xml(root)


# -- documents ---------------------------------------------------------------------


def _md(text: str) -> str:
    """Text inside a Markdown table cell."""
    return text.replace("\\", "\\\\").replace("|", "\\|").replace("`", "'").replace("<", "&lt;")


def export_fat_checklist_md(design: ComputedDesign) -> str:
    p, s = design.project, design.power_summary
    lines = [
        f"# FAT / SAT 제어반 시운전 체크시트 — {_md(p.name)}",
        "",
        f"- **프로젝트 ID**: `{p.id}` | **고객사**: {_md(p.client)}",
        f"- **적용 규격**: `{p.settings.standard_profile}` | **주전원**: `{p.settings.power_system}`",
        f"- **주 차단기**: `{_md(s.main_breaker_part)}` ({s.main_breaker_rating_a} A) | **SMPS**: `{_md(s.smps_selected_part)}` ({s.smps_capacity_a:g} A)",
        f"- **외함 / 냉각**: `{_md(s.enclosure_part)}` ({s.enclosure_size_mm}) / {_md(s.cooling_solution)}",
        "",
        "검사 기준값은 IEC 60204-1 18장을 따르며, 적용 전 현장 책임자가 확인해야 합니다.",
        "",
        "## 1. 전원 및 안전 사전 점검",
        "- [ ] 동력 회로와 보호 본딩 회로 사이 절연저항 측정 (DC 500 V, 1 MΩ 이상, SPD와 전자기기는 분리)",
        "- [ ] 보호 본딩 회로 연속성 확인 (외함 도어, 중판, 모터 프레임)",
        f"- [ ] 주 차단기 `-Q0` ({_md(s.main_breaker_part)}) 투입 및 상회전 방향 확인",
        f"- [ ] SMPS `-G1` ({_md(s.smps_selected_part)}) 무부하 / 부하 출력 전압 확인 (DC 24 V)",
    ]
    safety = [c for c in design.load_calculations if c.load_type == "safety_circuit"]
    lines += [
        f"- [ ] 비상정지 동작 시 안전 릴레이 `{c.iec_device_tag}`와 접촉기 `{c.switch_tag}` 차단 및 자동 재기동 방지 확인 ({_md(c.name)})"
        for c in safety
    ] or ["- [ ] **설계에 비상정지 회로가 없습니다. 전원 투입 전에 추가하세요.**"]
    if s.unresolved_parts:
        lines += ["", "### 선정되지 않은 부품 (출하 전 확정 필요)"]
        lines += [f"- [ ] `{part.target_tag}` {part.item}: {_md(part.required)}" for part in s.unresolved_parts]
    lines += [
        "",
        "## 2. PLC I/O 포인트별 루프 테스트",
        "| 체크 | 구분 | PLC 주소 | 단자번호 | 와이어 | 기기 태그 | 신호명 |",
        "| :---: | :---: | :--- | :--- | :--- | :--- | :--- |",
    ]
    lines += [
        f"| [ ] | {ch.io_type} | `{ch.plc_address}` | `{ch.terminal_tag}` | `{ch.wire_number}` | {_md(ch.unit_tag)} | {_md(ch.signal_name)} |"
        for ch in design.plc_channels
    ]
    lines += ["", "## 3. 자동 검도(ERC/DRC) 요약"]
    lines += [f"- **[{r.severity}] {r.rule_id} ({r.standard_ref})** — {_md(r.title)}: {_md(r.detail)}" for r in design.rule_checks]
    return "\n".join(lines) + "\n"


def _html_table(header: list[str], rows: Iterable[Iterable[Any]], numeric: Iterable[int] = ()) -> str:
    right = set(numeric)

    def cell(index: int, value: Any) -> str:
        style = ' class="n"' if index in right else ""
        return f"<td{style}>{html.escape(str(value))}</td>"

    head = "".join(f"<th>{html.escape(title)}</th>" for title in header)
    body = "".join("<tr>" + "".join(cell(i, value) for i, value in enumerate(row)) + "</tr>" for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


_REPORT_STYLE = """body{font-family:sans-serif;margin:32px;color:#0f172a;font-size:13px}h1{font-size:22px;margin:0 0 4px}
h2{font-size:16px;margin:28px 0 8px}table{width:100%;border-collapse:collapse}th,td{border:1px solid #cbd5e1;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#f1f5f9}td.n{text-align:right;white-space:nowrap}p.note{color:#475569}thead{display:table-header-group}tr{break-inside:avoid}
@media print{body{margin:0}@page{size:A4 landscape;margin:12mm}}"""


def export_engineering_dossier_html(design: ComputedDesign) -> str:
    """Printable engineering report."""
    p, s = design.project, design.power_summary
    thermal = s.thermal_analysis
    main_wire = f"{wire_label(s.main_wire_sq, s.main_wire_parallel)} ({s.main_wire_awg})"
    facts: list[tuple[str, Any]] = [
        ("Organization", design.tenant_name), ("Project", f"{p.id} {p.name}"), ("Client", p.client),
        ("Standard", p.settings.standard_profile), ("Supply", p.settings.power_system.replace("_", " ")),
        ("Connected / demand", f"{s.total_connected_kw:g} / {s.total_demand_kw:g} kW, {s.total_demand_current_a:g} A"),
        ("Main breaker", f"{s.main_breaker_part}, {s.main_breaker_rating_a} A, Icu {s.main_breaker_icu_ka} kA"),
        ("Main cable", main_wire),
        ("Short circuit (IEC 60909)", f"Ik3 max {s.ik3_main_ka:g} kA, peak {s.ip_peak_ka:g} kA, Ik1 min {s.ik1_min_ka:g} kA"),
        ("Transformer", f"{s.transformer_part}, {s.transformer_kva:g} kVA" if s.transformer_part else "not required"),
        ("DC 24 V supply", f"{s.smps_count} × {s.smps_selected_part}, {s.smps_capacity_a:g} A, load {s.total_dc24v_current_a:g} A"),
        ("Enclosure", f"{s.enclosure_part}, {s.enclosure_size_mm}"), ("Heat loss", f"{s.total_heat_loss_w:g} W"), ("Cooling", s.cooling_solution),
    ]
    if thermal:
        facts.append(("Internal temperature", f"{thermal.predicted_uncooled_temp_c:g} °C without, {thermal.predicted_cooled_temp_c:g} °C with cooling"))
    circuits = [
        (c.tag, c.name, c.iec_device_tag, f"{c.rated_current_a:g} A", f"{wire_label(c.wire_sq, c.wire_parallel)} ({c.wire_awg})", f"{c.wire_ampacity_a:g} A",
         f"{c.voltage_drop_pct:g} %", f"{c.breaker_tag} {c.breaker_part}", c.drive_part or c.contactor_part or "")
        for c in design.load_calculations
    ]
    bom = [(b.line_no, b.category, b.part_number, b.manufacturer, b.spec, b.lifecycle_status, b.quantity, f"{b.total_price_krw:,}") for b in design.bom]
    checks = [(r.severity, r.rule_id, r.target_tag, r.title_en, r.detail_en, r.recommendation_en) for r in design.rule_checks]
    unresolved = ""
    if s.unresolved_parts:
        unresolved = "<h2>Parts still to be selected</h2>" + _html_table(
            ["Device", "Part", "Requirement"], [(u.target_tag, u.item, u.required) for u in s.unresolved_parts]
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(p.name)} Engineering Report</title><style>{_REPORT_STYLE}</style></head><body>
<h1>Control Panel Engineering Report</h1>
<p class="note">Generated by PanelCraft AI {html.escape(get_app_version())} from the data of {html.escape(p.updated_at[:16].replace("T", " "))} UTC.
A qualified engineer has to review the calculations and part numbers before use. Prices are reference values.</p>
<h2>1. Panel data</h2>{_html_table(["Item", "Value"], facts)}
{unresolved}
<h2>2. Branch circuits</h2>{_html_table(["Tag", "Load", "Devices", "In", "Wire", "Iz", "dU", "Breaker", "Drive / contactor"], circuits, [3, 5, 6])}
<h2>3. Bill of materials ({design.bom_total_krw:,} KRW)</h2>{_html_table(["#", "Category", "Part number", "Manufacturer", "Specification", "Status", "Qty", "Total (KRW)"], bom, [0, 6, 7])}
<h2>4. Verification</h2>{_html_table(["Severity", "Rule", "Device", "Finding", "Detail", "Recommendation"], checks)}
</body></html>"""


# -- registry ----------------------------------------------------------------------

_EMA_NAME = "EPLAN/macros"


def export_full_package_zip(design: ComputedDesign, custom_macros: Optional[list[CustomEplanMacro]] = None) -> bytes:
    """Every deliverable of the project in one archive."""
    pid = design.project.id
    files: dict[str, str | bytes] = {
        f"EPLAN/{pid}_EPLAN.aml": export_eplan_aml(design),
        f"EPLAN/{pid}_EPLAN_Parts.csv": export_eplan_parts_csv(design),
        f"PLC/{pid}_PLCopen.xml": export_plcopen_xml(design),
        f"PLC/{pid}_MainControl.st": design.plc_st_code,
        f"PLC/{pid}_IO_Map.csv": export_io_csv(design),
        f"CAD/{pid}_Schematic_MultiSheet.dxf": export_dxf(design.project, design.power_summary, design.load_calculations),
        f"CAD/{pid}_MountingPlate_2D.dxf": export_layout_dxf(design.project, design.panel_layout),
        f"CAD/SVG/{pid}_MountingPlate_2D.svg": design.panel_layout.svg,
        f"CAD/SVG/{pid}_MountingPlate_Thermal.svg": design.panel_layout.svg_thermal,
        **{f"CAD/SVG/{pid}_{sheet.code}.svg": sheet.svg for sheet in design.schematic_sheets},
        f"BOM/{pid}_BOM.csv": export_bom_csv(design),
        f"BOM/{pid}_Schedules.xlsx": export_schedules_xlsx(design),
        f"BOM/{pid}_Terminals_Wires.csv": export_terminals_csv(design),
        f"BOM/{pid}_WireMarkers_Labels.csv": export_wire_labels_csv(design),
        f"DOCS/{pid}_Engineering_Report.html": export_engineering_dossier_html(design),
        f"DOCS/{pid}_FAT_Checklist.md": export_fat_checklist_md(design),
    }
    for macro_file in dict.fromkeys(c.eplan_macro for c in design.load_calculations):
        name, macro_xml = generate_eplan_ema_xml(design.project, design.load_calculations, custom_macros, macro_file)
        stem, number = name.rsplit(".", 1)[0], 2
        while f"{_EMA_NAME}/{name}" in files:  # two library folders can hold a macro of the same name
            name, number = f"{stem}_{number}.ema", number + 1
        files[f"{_EMA_NAME}/{name}"] = macro_xml

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


# format -> (file name suffix, media type, renderer)
_FORMATS: dict[str, tuple[str, str, Callable[[ComputedDesign], str | bytes]]] = {
    "bom_csv": ("_BOM.csv", CSV_TYPE, export_bom_csv),
    "schedules_xlsx": ("_Schedules.xlsx", XLSX_TYPE, export_schedules_xlsx),
    "io_csv": ("_IO_LIST.csv", CSV_TYPE, export_io_csv),
    "terminals_csv": ("_TERMINALS.csv", CSV_TYPE, export_terminals_csv),
    "wire_labels_csv": ("_WireMarkers_Labels.csv", CSV_TYPE, export_wire_labels_csv),
    "eplan_parts_csv": ("_EPLAN_Parts.csv", CSV_TYPE, export_eplan_parts_csv),
    "eplan_aml": ("_EPLAN.aml", XML_TYPE, export_eplan_aml),
    "plcopen_xml": ("_PLCopen.xml", XML_TYPE, export_plcopen_xml),
    "plc_st": ("_MainControl.st", TEXT_TYPE, lambda d: d.plc_st_code),
    "dxf": ("_Schematic.dxf", DXF_TYPE, lambda d: export_dxf(d.project, d.power_summary, d.load_calculations)),
    "layout_dxf": ("_MountingPlate_2D.dxf", DXF_TYPE, lambda d: export_layout_dxf(d.project, d.panel_layout)),
    "fat_md": ("_FAT_Checklist.md", "text/markdown; charset=utf-8", export_fat_checklist_md),
    "dossier_html": ("_Engineering_Report.html", "text/html; charset=utf-8", export_engineering_dossier_html),
}
EXPORT_FORMATS = [*_FORMATS, "layout_svg", "svg", "eplan_ema", "package_zip"]
TEXT_FORMATS = [name for name in EXPORT_FORMATS if name not in ("schedules_xlsx", "package_zip")]


def render_artifact(
    design: ComputedDesign,
    fmt: str,
    custom_macros: Optional[list[CustomEplanMacro]] = None,
    *,
    sheet: int = 1,
    thermal: bool = False,
    macro_file: Optional[str] = None,
) -> Artifact:
    """Create one downloadable file. ``sheet``, ``thermal`` and ``macro_file`` select a variant where one exists."""
    pid = design.project.id
    if fmt in _FORMATS:
        suffix, media_type, render = _FORMATS[fmt]
        return Artifact(f"{pid}{suffix}", media_type, render(design), inline=fmt == "dossier_html")
    if fmt == "layout_svg":
        layout = design.panel_layout
        name = "MountingPlate_Thermal" if thermal else "MountingPlate_2D"
        return Artifact(f"{pid}_{name}.svg", SVG_TYPE, layout.svg_thermal if thermal else layout.svg)
    if fmt == "svg":
        match = next((s for s in design.schematic_sheets if s.sheet_no == sheet), None)
        if match is None:
            raise UnknownFormatError(f"Sheet {sheet} does not exist. The project has {len(design.schematic_sheets)} sheets.")
        return Artifact(f"{pid}_{match.code}.svg", SVG_TYPE, match.svg)
    if fmt == "eplan_ema":
        try:
            name, macro_xml = generate_eplan_ema_xml(design.project, design.load_calculations, custom_macros, macro_file)
        except UnknownMacroError as exc:
            raise UnknownFormatError(str(exc)) from exc
        return Artifact(name, XML_TYPE, macro_xml)
    if fmt == "package_zip":
        return Artifact(f"{pid}_Engineering_Package.zip", "application/zip", export_full_package_zip(design, custom_macros))
    raise UnknownFormatError(f"Unknown export format '{fmt}'. Available: {', '.join(EXPORT_FORMATS)}.")
