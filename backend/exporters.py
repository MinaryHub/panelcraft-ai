"""Synchronized artifact exporters (EPLAN AML/XML, BOM CSV, I/O CSV, Terminal CSV, ST, DXF, Layout DXF, FAT)."""

from __future__ import annotations

import csv
import io
import uuid
import xml.etree.ElementTree as ET
from xml.dom import minidom

from backend.engine.io_plc import build_st_program
from backend.engine.layout import export_layout_dxf
from backend.engine.schematic import export_dxf
from backend.models import BomItem, ComputedDesign
from backend.version import get_app_version


class _CsvBuffer:
    """CSV writer whose text cells are never evaluated by Excel (``=A1+P1``, ``-Q0``, ``+24V``, ``@...``).

    IEC tags legitimately start with ``=``, ``+`` or ``-``; a leading apostrophe marks the cell as text. Files that other
    software imports (EPLAN parts, label printers) use ``spreadsheet=False`` so that tags stay byte-exact.
    """

    def __init__(self, spreadsheet: bool = True) -> None:
        self._buf = io.StringIO()
        self._writer = csv.writer(self._buf)
        self._spreadsheet = spreadsheet

    def writerow(self, row: list) -> None:
        self._writer.writerow([self._cell(v) for v in row])

    def _cell(self, value: object) -> object:
        if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
            if self._spreadsheet and value != "-":
                return "'" + value
        return value

    def text(self) -> str:
        return "\ufeff" + self._buf.getvalue()


BOM_SOURCE_LABEL = {
    "company": "사내 카탈로그",
    "reference": "내장 참고품목 (형번·단가 확인 필요)",
    "unselected": "미선정",
    "calculated": "계산값",
}


def review_notes(design: ComputedDesign) -> list[str]:
    """What a reader must know before treating the document as final."""
    s = design.power_summary
    errors = [r for r in design.rule_checks if r.severity == "ERROR"]
    warnings = [r for r in design.rule_checks if r.severity == "WARNING"]
    notes = []
    if errors:
        notes.append(f"미해결 ERROR {len(errors)}건: 제작·발주에 사용할 수 없습니다. ({', '.join(sorted({r.rule_id for r in errors}))})")
    if warnings:
        notes.append(f"확인이 필요한 WARNING {len(warnings)}건 ({', '.join(sorted({r.rule_id for r in warnings}))})")
    if s.selection_issues:
        notes.append(f"용량에 맞는 기기를 찾지 못한 항목 {len(s.selection_issues)}건은 '미선정'으로 표시했습니다.")
    if s.reference_part_count:
        notes.append(f"BOM {s.reference_part_count}개 품목은 내장 참고 카탈로그에서 골랐습니다. 형번·정격·단가를 제조사 자료로 확인하세요.")
    notes.append("자동 계산 결과이며, 자격 있는 엔지니어의 검토와 서명을 대신하지 않습니다.")
    return notes


def export_bom_csv(design: ComputedDesign) -> str:
    writer = _CsvBuffer()
    writer.writerow(["No", "Category", "IEC Tags", "Manufacturer", "Part Number", "Specification", "Status", "Source", "Qty", "Unit", "Unit Price (KRW)", "Total Price (KRW)", "Lead Time (Days)"])
    for b in design.bom:
        writer.writerow([
            b.line_no,
            b.category,
            ", ".join(b.iec_tags),
            b.manufacturer,
            b.part_number,
            b.spec,
            b.lifecycle_status,
            BOM_SOURCE_LABEL.get(b.source, b.source),
            b.quantity,
            b.unit,
            b.unit_price_krw,
            b.total_price_krw,
            b.lead_time_days or "",  # 0 = not known
        ])
    unpriced = sum(1 for b in design.bom if b.unit_price_krw == 0)
    total_label = f"TOTAL (단가 미확정 {unpriced}건 제외)" if unpriced else "TOTAL"
    writer.writerow(["", "", "", "", "", total_label, "", "", "", "", "", design.bom_total_krw, ""])
    writer.writerow(["", "NOTE", "", "", "", f"문서 상태: {design.document_status}"])
    for note in review_notes(design):
        writer.writerow(["", "NOTE", "", "", "", note])
    return writer.text()


def export_io_csv(design: ComputedDesign) -> str:
    writer = _CsvBuffer()
    writer.writerow(["IO Type", "PLC Address", "Rack Slot", "Point", "Terminal", "Wire No", "Unit Tag", "Signal Name", "Voltage", "Symbol", "Relay"])
    for ch in design.plc_channels:
        writer.writerow([
            ch.io_type,
            ch.plc_address,
            ch.slot,
            ch.point_index,
            ch.terminal_tag,
            ch.wire_number,
            ch.unit_tag,
            ch.signal_name,
            ch.voltage,
            ch.symbol,
            ch.relay_tag,
        ])
    return writer.text()


def export_terminals_csv(design: ComputedDesign) -> str:
    writer = _CsvBuffer()
    writer.writerow(["Strip", "Terminal No", "Wire No", "SQ (mm2)", "Color", "From Device", "To Device", "Signal"])
    for t in design.terminals:
        writer.writerow([t.strip, t.terminal_no, t.wire_number, t.wire_sq, t.wire_color, t.from_device, t.to_device, t.signal])
    return writer.text()


def export_eplan_aml(design: ComputedDesign) -> str:
    """Export AutomationML (CAEX 2.15) XML compatible with EPLAN Electric P8 Data Exchange."""
    p = design.project
    s = design.power_summary

    def _uid() -> str:
        return str(uuid.uuid4())

    def _add_attr(parent: ET.Element, name: str, value: str, unit: str | None = None) -> None:
        attrib = {"Name": name, "AttributeDataType": "xs:string"}
        if unit:
            attrib["Unit"] = unit
        a = ET.SubElement(parent, "Attribute", attrib)
        v = ET.SubElement(a, "Value")
        v.text = str(value)

    caex = ET.Element(
        "CAEXFile",
        {
            "FileName": f"{p.id}_EPLAN.aml",
            "SchemaVersion": "2.15",
            "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
        },
    )
    add_info = ET.SubElement(caex, "AdditionalInformation", {"AutomationMLVersion": "2.0"})
    writer_hdr = ET.SubElement(add_info, "WriterHeader")
    ET.SubElement(writer_hdr, "WriterName").text = "PanelCraft AI SSOT Engine"
    ET.SubElement(writer_hdr, "WriterID").text = "PanelCraft-AI"
    ET.SubElement(writer_hdr, "WriterVendor").text = "PanelCraft"
    ET.SubElement(writer_hdr, "WriterVersion").text = get_app_version()

    ih = ET.SubElement(caex, "InstanceHierarchy", {"Name": f"PanelCraft_{p.id}"})
    panel_el = ET.SubElement(ih, "InternalElement", {"Name": "=A1+P1", "ID": _uid()})
    _add_attr(panel_el, "ProjectName", p.name)
    _add_attr(panel_el, "Client", p.client)
    _add_attr(panel_el, "StandardProfile", p.settings.standard_profile)
    _add_attr(panel_el, "PowerSystem", p.settings.power_system)
    _add_attr(panel_el, "EnclosurePartNumber", s.enclosure_part)
    _add_attr(panel_el, "EnclosureDimensions", s.enclosure_size_mm)
    _add_attr(panel_el, "TotalHeatDissipation", str(s.total_heat_loss_w), "W")
    _add_attr(panel_el, "IEC60909_Ik3Main", str(s.ik3_main_ka), "kA")
    _add_attr(panel_el, "IEC60909_PeakIp", str(s.ip_peak_ka), "kA")
    if s.thermal_analysis:
        _add_attr(panel_el, "IEC60890_EffectiveSurface", str(s.thermal_analysis.effective_surface_m2), "m2")
        _add_attr(panel_el, "IEC60890_CoolingMode", s.thermal_analysis.cooling_mode)

    # 1. Electrical Devices & BOM Parts
    dev_group = ET.SubElement(panel_el, "InternalElement", {"Name": "ElectricalDevices", "ID": _uid()})
    for b in design.bom:
        ie = ET.SubElement(dev_group, "InternalElement", {"Name": ", ".join(b.iec_tags) or f"ITEM_{b.line_no}", "ID": _uid()})
        _add_attr(ie, "Category", b.category)
        _add_attr(ie, "Manufacturer", b.manufacturer)
        _add_attr(ie, "OrderNumber", b.part_number)
        _add_attr(ie, "Specification", b.spec)
        _add_attr(ie, "Quantity", str(b.quantity), b.unit)
        _add_attr(ie, "LifecycleStatus", b.lifecycle_status)

    # 2. Functional Power Loads & Wiring Specs (with EPLAN Macro & Variant mapping)
    loads_group = ET.SubElement(panel_el, "InternalElement", {"Name": "PowerCircuits", "ID": _uid()})
    for c in design.load_calculations:
        ie = ET.SubElement(loads_group, "InternalElement", {"Name": c.tag, "ID": _uid()})
        _add_attr(ie, "IECDeviceTag", c.iec_device_tag)
        _add_attr(ie, "EPLANMacro", c.eplan_macro)
        _add_attr(ie, "EPLANMacroVariant", c.eplan_macro_variant)
        _add_attr(ie, "Description", c.name)
        _add_attr(ie, "RatedCurrent", str(c.rated_current_a), "A")
        _add_attr(ie, "WireCrossSection", str(c.wire_sq), "mm2")
        _add_attr(ie, "VoltageDrop", str(c.voltage_drop_pct), "%")
        _add_attr(ie, "BreakerPartNumber", c.breaker_part)
        if c.drive_part:
            _add_attr(ie, "DrivePartNumber", c.drive_part)

    # 3. PLC Hardware Rack & I/O Channels (EPLAN PLC Exchange)
    plc_el = ET.SubElement(panel_el, "InternalElement", {"Name": f"PLC_Rack_{p.settings.plc_vendor}", "ID": _uid()})
    _add_attr(plc_el, "PLCVendor", p.settings.plc_vendor)
    for mod in design.plc_modules:
        m_el = ET.SubElement(plc_el, "InternalElement", {"Name": f"Slot_{mod.slot}_{mod.module_type}", "ID": _uid()})
        _add_attr(m_el, "Slot", str(mod.slot))
        _add_attr(m_el, "OrderNumber", mod.part_number)
        _add_attr(m_el, "Manufacturer", mod.manufacturer)
        _add_attr(m_el, "StartAddress", mod.start_address)
        _add_attr(m_el, "EndAddress", mod.end_address)
        for ch in [x for x in design.plc_channels if x.slot == mod.slot]:
            ch_el = ET.SubElement(m_el, "InternalElement", {"Name": ch.channel_id, "ID": _uid()})
            _add_attr(ch_el, "IOType", ch.io_type)
            _add_attr(ch_el, "LogicalAddress", ch.plc_address)
            _add_attr(ch_el, "TerminalDesignation", ch.terminal_tag)
            _add_attr(ch_el, "WireNumber", ch.wire_number)
            _add_attr(ch_el, "SymbolicName", ch.symbol)
            _add_attr(ch_el, "FunctionalUnit", ch.unit_tag)
            _add_attr(ch_el, "Comment", ch.signal_name)

    # 4. Mounting Plate 2D Layout Coordinates (EPLAN Pro Panel Exchange)
    layout_el = ET.SubElement(panel_el, "InternalElement", {"Name": "MountingPlate2DLayout", "ID": _uid()})
    _add_attr(layout_el, "PlateWidth", str(design.panel_layout.plate_w_mm), "mm")
    _add_attr(layout_el, "PlateHeight", str(design.panel_layout.plate_h_mm), "mm")
    for comp in design.panel_layout.components:
        ce = ET.SubElement(layout_el, "InternalElement", {"Name": comp.tag, "ID": _uid()})
        _add_attr(ce, "OrderNumber", comp.part_number)
        _add_attr(ce, "Zone", comp.zone)
        _add_attr(ce, "PosX", str(comp.x_mm), "mm")
        _add_attr(ce, "PosY", str(comp.y_mm), "mm")
        _add_attr(ce, "Width", str(comp.w_mm), "mm")
        _add_attr(ce, "Height", str(comp.h_mm), "mm")
        _add_attr(ce, "Depth", str(comp.d_mm), "mm")

    rough = ET.tostring(caex, encoding="utf-8")
    pretty = minidom.parseString(rough).toprettyxml(indent="  ", encoding="utf-8")
    return pretty.decode("utf-8")


def export_plcopen_xml(design: ComputedDesign) -> str:
    """Export the I/O map and control scaffold as PLCopen TC6 v2.01 XML.

    Variable names match the ``.st`` file. Importing into each vendor tool has not been verified here.
    """
    p = design.project
    prog = build_st_program(p, design.plc_channels)
    proj = ET.Element("project", {"xmlns": "http://www.plcopen.org/xml/tc6_0201"})
    ET.SubElement(
        proj,
        "fileHeader",
        {
            "companyName": design.tenant_name,
            "productName": "PanelCraft AI",
            "productVersion": get_app_version(),
            "creationDateTime": p.updated_at,
        },
    )
    header = ET.SubElement(proj, "contentHeader", {"name": f"{p.id}_{p.settings.plc_vendor}"})
    coords = ET.SubElement(header, "coordinateInfo")
    for lang in ("fbd", "ld", "sfc"):
        ET.SubElement(ET.SubElement(coords, lang), "scaling", {"x": "1", "y": "1"})

    def add_doc(parent: ET.Element, text: str) -> None:
        if text:
            doc = ET.SubElement(parent, "documentation")
            ET.SubElement(doc, "xhtml", {"xmlns": "http://www.w3.org/1999/xhtml"}).text = text

    def add_vars(parent: ET.Element, variables: list) -> None:
        for v in variables:
            var = ET.SubElement(parent, "variable", {"name": v.name, **({"address": v.address} if v.address else {})})
            t_el = ET.SubElement(var, "type")
            if v.type in ("BOOL", "INT", "REAL"):
                ET.SubElement(t_el, v.type)
            else:
                ET.SubElement(t_el, "derived", {"name": v.type})
            if v.initial:
                ET.SubElement(ET.SubElement(var, "initialValue"), "simpleValue", {"value": v.initial})
            add_doc(var, v.comment)

    types_el = ET.SubElement(proj, "types")
    ET.SubElement(types_el, "dataTypes")
    pous_el = ET.SubElement(types_el, "pous")
    pou = ET.SubElement(pous_el, "pou", {"name": "PRG_MainControl", "pouType": "program"})
    interface = ET.SubElement(pou, "interface")
    add_vars(ET.SubElement(interface, "localVars"), prog.local)
    st_el = ET.SubElement(ET.SubElement(pou, "body"), "ST")
    ET.SubElement(st_el, "xhtml", {"xmlns": "http://www.w3.org/1999/xhtml"}).text = "\n".join(prog.body)

    configs = ET.SubElement(ET.SubElement(proj, "instances"), "configurations")
    cfg = ET.SubElement(configs, "configuration", {"name": "Config"})
    res = ET.SubElement(cfg, "resource", {"name": "MainRack"})
    task = ET.SubElement(res, "task", {"name": "MainTask", "interval": "T#20ms", "priority": "1"})
    ET.SubElement(task, "pouInstance", {"name": "MainControl", "typeName": "PRG_MainControl"})
    add_vars(ET.SubElement(res, "globalVars", {"name": "GVL_IO_Map"}), prog.io_vars)
    add_vars(ET.SubElement(res, "globalVars", {"name": "GVL_Control"}), prog.shared)

    rough = ET.tostring(proj, encoding="utf-8")
    return minidom.parseString(rough).toprettyxml(indent="  ", encoding="utf-8").decode("utf-8")


def _safety_fat_lines(design: ComputedDesign) -> list[str]:
    circuits = [c for c in design.load_calculations if c.load_type == "safety_circuit"]
    if not circuits:
        return ["- [ ] **안전 회로 미등록**: 비상정지 회로 필요 여부를 위험성 평가로 확인"]
    lines = []
    for c in circuits:
        contactors = ", ".join(f"`{t}`" for t in c.contactor_tags) or "안전 접촉기"
        lines.append(f"- [ ] {c.name}: 비상정지 동작 시 안전 릴레이 `{c.device_tags[0] if c.device_tags else c.tag}`와 {contactors} 차단 확인 (개소별·채널별)")
        lines.append(f"- [ ] {c.name}: 접촉기 용착 모의(EDM 개방) 시 리셋 거부, 비상정지 해제만으로 재기동하지 않음 확인")
    lines.append("- [ ] 달성 PL(ISO 13849-1)을 검증 도구로 계산하고 결과를 첨부")
    return lines


def export_fat_checklist_md(design: ComputedDesign) -> str:
    p = design.project
    s = design.power_summary
    lines = [
        f"# FAT / SAT 제어반 시운전 체크시트 — {p.name}",
        "",
        f"- **문서 상태**: {design.document_status}",
        f"- **프로젝트 ID**: `{p.id}` | **고객사**: {p.client or '-'}",
        f"- **적용 규격**: `{p.settings.standard_profile}` | **주전원**: `{p.settings.power_system}`",
        f"- **선정 주 차단기**: `{s.main_breaker_part}` ({s.main_breaker_rating_a}AT) | **SMPS**: `{s.smps_selected_part}` ({s.smps_capacity_a}A)",
        f"- **외함 / 냉각**: `{s.enclosure_part}` ({s.enclosure_size_mm}) / {s.cooling_solution}",
        *(f"- **주의**: {n}" for n in review_notes(design)),
        "",
        "## 1. 전원 및 안전 사전 점검 (Power-On & Safety Check)",
        "- [ ] 주전원 L1-L2-L3 상간 절연저항 측정 (500V DC 메거, 1MΩ 이상)",
        "- [ ] PE 보호접지 연속성 확인 (외함 도어, 중판, 모터 프레임 0.1Ω 이하)",
        f"- [ ] 주 차단기 `-Q0 ({s.main_breaker_part})` 투입" + (" 및 상회전 방향 확인" if s.phases == 3 else " 및 L/N 극성 확인"),
        "- [ ] 절연저항 측정 전 SPD·인버터·서보·SMPS 분리 여부 확인",
        f"- [ ] SMPS `-G1 ({s.smps_selected_part})` 무부하/부하 출력 DC 24.0V ± 2% 확인",
        *(
            f"- [ ] {c.name} `{c.device_tag}` 전원 {c.voltage_v}V (`{c.breaker_tag}`) 인가 후 동작 확인" + ("·설정온도 확인" if s.thermal_analysis and s.thermal_analysis.cooling_mode == "PANEL_AC" else "·바람 방향 확인")
            for c in s.supply_circuits if c.field
        ),
        *_safety_fat_lines(design),
        "",
        "## 2. PLC I/O 포인트별 루프 테스트 (I/O Loop Check)",
        "| 체크 | 구분 | PLC 주소 | 단자번호 | 와이어 | 기기 태그 | 신호명 |",
        "| :---: | :---: | :--- | :--- | :--- | :--- | :--- |",
    ]
    for ch in design.plc_channels:
        cells = [ch.io_type, f"`{ch.plc_address}`", f"`{ch.terminal_tag}`", f"`{ch.wire_number}`", ch.unit_tag, ch.signal_name]
        lines.append("| [ ] | " + " | ".join(c.replace("|", "\\|") for c in cells) + " |")

    lines.extend(["", "## 3. 자동 검도(ERC/DRC) 요약"])
    for r in design.rule_checks:
        lines.append(f"- **[{r.severity}] {r.rule_id} ({r.standard_ref})** — {r.title}: {r.detail}")
    return "\n".join(lines) + "\n"


def export_project_dxf(design: ComputedDesign) -> str:
    return export_dxf(design.project, design.power_summary, design.load_calculations, design.plc_channels, design.document_status)


def export_project_layout_dxf(design: ComputedDesign) -> str:
    return export_layout_dxf(design.project, design.panel_layout, design.document_status)


def export_plc_st(design: ComputedDesign) -> str:
    status = design.document_status.replace("*)", "* )").replace("(*", "( *")
    return f"(* 문서 상태: {status} *)\n{design.plc_st_code}"


def export_wire_labels_csv(design: ComputedDesign) -> str:
    """Export wire ferrules & device nameplate markers for Brady/Phoenix/Brother printers."""
    writer = _CsvBuffer(spreadsheet=False)
    writer.writerow(["LabelType", "TagOrWireNo", "CrossSection", "Color", "From", "To", "Description"])
    for t in design.terminals:
        writer.writerow(["WIRE_MARKER", t.wire_number, f"{t.wire_sq} SQ", t.wire_color, t.from_device, t.to_device, t.signal])
    for c in design.load_calculations:
        writer.writerow(["DEVICE_PLATE", c.iec_device_tag, "-", "-", c.tag, c.breaker_part, c.name])
    return writer.text()


def export_eplan_parts_csv(design: ComputedDesign) -> str:
    """Export EPLAN Electric P8 Parts Management compatible CSV."""
    writer = _CsvBuffer(spreadsheet=False)
    writer.writerow(["PartNumber", "Manufacturer", "ProductGroup", "Designation", "OrderNumber", "Quantity", "UnitPriceKRW"])
    for b in design.bom:
        writer.writerow([b.part_number, b.manufacturer, b.category, b.spec, b.part_number, b.quantity, b.unit_price_krw])
    return writer.text()


Photos = dict[str, tuple[str, bytes]]  # photo id -> media type, content


def export_engineering_dossier_html(design: ComputedDesign, photos: Photos | None = None) -> str:
    """Generate a clean, printable HTML Engineering Calculation & BOM Report (Print -> PDF)."""
    import base64
    import html as _h

    sources = {pid: f"data:{media};base64,{base64.b64encode(content).decode('ascii')}" for pid, (media, content) in (photos or {}).items()}

    def photo_cell(b: BomItem) -> str:
        if b.photo_id not in sources:
            return '<td class="photo">-</td>'
        series = f"<small>시리즈 대표<br>({_h.escape(b.photo_shows)})</small>" if b.photo_shows else ""
        return f'<td class="photo"><img src="{sources[b.photo_id]}" alt="">{series}</td>'

    owners = sorted({b.manufacturer for b in design.bom if b.photo_id in sources and b.photo_page})
    photo_note = (
        f"<p>제품 사진 출처: 제조사 홈페이지, © {_h.escape(', '.join(owners))}. ‘시리즈 대표’는 괄호 안 제품의 사진이며 실제 크기·단자 배치가 다를 수 있습니다.</p>"
        if owners else ""
    )

    p = design.project
    s = design.power_summary
    unpriced = sum(1 for b in design.bom if b.unit_price_krw == 0)
    unpriced_note = f", 단가 미확정 {unpriced}건 제외" if unpriced else ""
    bom_rows = "".join(
        f"<tr><td>{b.line_no}</td>{photo_cell(b) if sources else ''}<td>{_h.escape(b.category)}</td><td><code>{_h.escape(b.part_number)}</code></td>"
        f"<td>{_h.escape(b.manufacturer)}</td><td>{_h.escape(b.spec)}</td><td>{_h.escape(BOM_SOURCE_LABEL.get(b.source, b.source))}</td>"
        f"<td style='text-align:right'>{b.quantity:g} {_h.escape(b.unit)}</td>"
        f"<td style='text-align:right'>₩{b.total_price_krw:,}</td></tr>"
        for b in design.bom
    )
    calc_rows = "".join(
        f"<tr><td><code>{_h.escape(c.tag)}</code></td><td>{_h.escape(c.name)}</td><td>{c.rated_current_a}A</td>"
        f"<td>{c.wire_sq} SQ ({c.wire_awg})</td><td>{c.voltage_drop_pct}%</td><td><code>{_h.escape(c.breaker_part)}</code></td>"
        f"<td><code>{_h.escape(c.eplan_macro)}</code></td></tr>"
        for c in design.load_calculations
    )
    supply_rows = "".join(
        f"<tr><td><code>{_h.escape(c.breaker_tag)}</code></td><td><code>{_h.escape(c.device_tag)}</code> {_h.escape(c.name)}</td><td>{_h.escape(c.source_tag)} {c.voltage_v}V {c.phases}P</td>"
        f"<td>{c.current_a}A</td><td>{c.wire_sq} SQ ({c.wire_awg})</td><td><code>{_h.escape(c.breaker_part)}</code></td></tr>"
        for c in s.supply_circuits
    )
    notes = "".join(f"<li>{_h.escape(n)}</li>" for n in review_notes(design))
    rule_rows = "".join(
        f"<tr><td>{_h.escape(r.severity)}</td><td><code>{_h.escape(r.rule_id)}</code></td><td>{_h.escape(r.target_tag)}</td>"
        f"<td>{_h.escape(r.title)}</td><td>{_h.escape(r.detail)}</td><td>{_h.escape(r.recommendation)}</td></tr>"
        for r in design.rule_checks
    )
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8"><title>{_h.escape(p.name)} — Engineering Dossier</title>
<style>body{{font-family:sans-serif;margin:32px;color:#0f172a;font-size:13px}}h1,h2{{margin:0 0 8px}}
table{{width:100%;border-collapse:collapse;margin:12px 0 24px}}th,td{{border:1px solid #cbd5e1;padding:6px 8px;text-align:left}}
th{{background:#f1f5f9}}code{{font-family:monospace;font-size:12px}}.meta{{background:#f8fafc;padding:12px;border:1px solid #cbd5e1;margin-bottom:18px}}
.photo{{width:84px;text-align:center}}.photo small{{font-size:10px}}.photo img{{max-width:72px;max-height:72px;display:block;margin:auto}}tr{{break-inside:avoid}}
.notes{{border:1px solid #d97706;background:#fffbeb;padding:10px 12px 10px 28px;margin:0 0 18px}}</style>
</head><body>
<h1>Control Panel Engineering Dossier — {_h.escape(p.name)}</h1>
<div class="meta">
  <strong>Document status:</strong> {_h.escape(design.document_status)}<br/>
  <strong>Organization:</strong> {_h.escape(design.tenant_name)} | <strong>Project ID:</strong> <code>{_h.escape(p.id)}</code> |
  <strong>Standard:</strong> {_h.escape(p.settings.standard_profile)} | <strong>Power:</strong> {_h.escape(p.settings.power_system)}<br/>
  <strong>Main MCCB:</strong> {_h.escape(s.main_breaker_part)} ({s.main_breaker_rating_a}AT / SCCR {s.panel_sccr_ka}kA) |
  <strong>Main Cable:</strong> {s.main_wire_sq} SQ ({s.main_wire_awg}) |
  <strong>SMPS:</strong> {_h.escape(s.smps_selected_part)} ({s.smps_capacity_a}A) |
  <strong>Transformer:</strong> {_h.escape(s.transformer_part or "None")} |
  <strong>Enclosure:</strong> {_h.escape(s.enclosure_part)} ({_h.escape(s.enclosure_size_mm)}) |
  <strong>Heat Loss:</strong> {s.total_heat_loss_w}W
</div>
<ul class="notes">{notes}</ul>
<h2>1. Branch Circuit Calculations &amp; EPLAN Macros</h2>
<table><thead><tr><th>Tag</th><th>Load</th><th>Rated A</th><th>Wire</th><th>ΔV</th><th>Breaker</th><th>EPLAN Macro</th></tr></thead><tbody>{calc_rows}</tbody></table>
<h3>Control Supply &amp; Cooling Circuits</h3>
<table><thead><tr><th>Breaker</th><th>Load</th><th>From</th><th>Current</th><th>Wire</th><th>Part Number</th></tr></thead><tbody>{supply_rows}</tbody></table>
<h2>2. Unified Vendor BOM (Total: ₩{design.bom_total_krw:,}{unpriced_note})</h2>
<table><thead><tr><th>#</th>{"<th>Photo</th>" if sources else ""}<th>Category</th><th>Part Number</th><th>Manufacturer</th><th>Spec</th><th>Source</th><th>Qty</th><th>Total</th></tr></thead><tbody>{bom_rows}</tbody></table>
{photo_note}
<h2>3. Design Rule Check</h2>
<table><thead><tr><th>Severity</th><th>Rule</th><th>Target</th><th>Title</th><th>Detail</th><th>Recommendation</th></tr></thead><tbody>{rule_rows}</tbody></table>
</body></html>"""


def export_full_package_zip(design: ComputedDesign, custom_macros: list | None = None, photos: Photos | None = None) -> bytes:
    """Bundle all synchronized engineering deliverables into a single downloadable ZIP archive."""
    import zipfile
    from backend.engine.macros import generate_eplan_ema_xml

    pid = design.project.id
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"EPLAN/{pid}_EPLAN.aml", export_eplan_aml(design).encode("utf-8"))
        zf.writestr(f"EPLAN/{pid}_EPLAN_Parts.csv", export_eplan_parts_csv(design).encode("utf-8"))
        # Export one EPLAN .ema Window Macro XML per distinct macro used in the project
        seen_macros: set[str] = set()
        for c in design.load_calculations:
            if c.eplan_macro not in seen_macros:
                seen_macros.add(c.eplan_macro)
                ema_fname, ema_xml = generate_eplan_ema_xml(
                    design.project, design.load_calculations, custom_macros=custom_macros, target_macro_file=c.eplan_macro
                )
                zf.writestr(f"EPLAN/macros/{ema_fname}", ema_xml.encode("utf-8"))
        zf.writestr(f"PLC/{pid}_PLCopen.xml", export_plcopen_xml(design).encode("utf-8"))
        zf.writestr(f"PLC/{pid}_MainControl.st", export_plc_st(design).encode("utf-8"))
        zf.writestr(f"PLC/{pid}_IO_Map.csv", export_io_csv(design).encode("utf-8"))
        zf.writestr(f"CAD/{pid}_Schematic_MultiSheet.dxf", export_project_dxf(design).encode("utf-8"))
        zf.writestr(f"CAD/{pid}_MountingPlate_2D.dxf", export_project_layout_dxf(design).encode("utf-8"))
        zf.writestr(f"CAD/SVG/{pid}_MountingPlate_2D.svg", design.panel_layout.svg.encode("utf-8"))
        zf.writestr(f"CAD/SVG/{pid}_MountingPlate_Thermal.svg", design.panel_layout.svg_thermal.encode("utf-8"))
        for sh in design.schematic_sheets:
            zf.writestr(f"CAD/SVG/{pid}_{sh.code}.svg", sh.svg.encode("utf-8"))
        zf.writestr(f"BOM/{pid}_BOM.csv", export_bom_csv(design).encode("utf-8"))
        zf.writestr(f"BOM/{pid}_Terminals_Wires.csv", export_terminals_csv(design).encode("utf-8"))
        zf.writestr(f"BOM/{pid}_WireMarkers_Labels.csv", export_wire_labels_csv(design).encode("utf-8"))
        zf.writestr(f"DOCS/{pid}_Engineering_Report.html", export_engineering_dossier_html(design, photos).encode("utf-8"))
        zf.writestr(f"DOCS/{pid}_FAT_Checklist.md", export_fat_checklist_md(design).encode("utf-8"))
    return buf.getvalue()

