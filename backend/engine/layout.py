"""2D Control Panel Mounting Plate (중판) Automatic & Interactive Layout Engine.

Capabilities:
- IEC 61439 EMC zone placement + user drag-and-drop coordinate overrides (layout_overrides)
- Real-time physical overlap (collision), boundary overflow, and 100mm thermal clearance validation
- Wire-duct Manhattan routing wire length estimator (mm -> m) grouped by wire SQ / AWG -> feeds BOM!
- Standard EMC SVG, Thermal Heatmap SVG (with drag coordinate metadata), and 1:1 mm AutoCAD DXF
"""

from __future__ import annotations

import html
import math
import re
from collections import defaultdict

from backend.catalog import sq_to_awg
from backend.engine.dxf import DxfDrawing
from backend.engine.placement import JOINT, RELAY_TAGS, bay_joints, build_device_rows, pack, plate_size, terminal_lengths
from backend.models import (
    LayoutComponent,
    LayoutIssue,
    LoadCalculationResult,
    PanelLayout,
    PlcModule,
    PowerSummary,
    Project,
    WireLengthEstimate,
)


WIRE_PRICE_PER_M_KRW: dict[float, int] = {
    0.75: 380,
    1.5: 620,
    2.5: 950,
    4.0: 1450,
    6.0: 2150,
    10.0: 3600,
    16.0: 5500,
    25.0: 8400,
    35.0: 11800,
    50.0: 16500,
}


def _parse_enclosure_dims(size_str: str) -> tuple[int, int, int]:
    nums = [int(x) for x in re.findall(r"\d{3,4}", size_str)]
    if len(nums) >= 3:
        return nums[0], nums[1], nums[2]
    return 1000, 1800, 500


def _heat_color(heat_w: float) -> tuple[str, str]:
    if heat_w >= 45:
        return "#fee2e2", "#dc2626"
    if heat_w >= 20:
        return "#ffedd5", "#ea580c"
    if heat_w >= 8:
        return "#fef9c3", "#ca8a04"
    return "#dcfce7", "#16a34a"


def _zone_color(zone: str) -> tuple[str, str]:
    return {
        "POWER": ("#eff6ff", "#1d4ed8"),
        "DRIVE": ("#ecfdf5", "#047857"),
        "CONTROL": ("#fefce8", "#a16207"),
        "TERMINAL": ("#f1f5f9", "#475569"),
    }.get(zone, ("#f8fafc", "#334155"))


def _detect_layout_issues(
    components: list[LayoutComponent],
    plate_w: int,
    plate_h: int,
) -> tuple[list[LayoutIssue], set[str]]:
    """Detect physical collisions, plate boundary overflows, and thermal airflow clearance violations."""
    issues: list[LayoutIssue] = []
    colliding_tags: set[str] = set()

    for c in components:
        if c.x_mm < 5 or c.y_mm < 5 or (c.x_mm + c.w_mm) > (plate_w - 5) or (c.y_mm + c.h_mm) > (plate_h - 5):
            colliding_tags.add(c.tag)
            issues.append(
                LayoutIssue(
                    severity="ERROR",
                    code="LAY-002",
                    targets=[c.tag],
                    message=f"Component {c.tag} exceeds mounting plate bounds ({plate_w}×{plate_h} mm).",
                )
            )
        # Terminal strips are made of one rail per bay, everything else needs a single plate
        if c.zone != "TERMINAL" and any(c.x_mm < j + JOINT - 10 and c.x_mm + c.w_mm > j - JOINT + 10 for j in bay_joints(plate_w)):
            colliding_tags.add(c.tag)
            issues.append(
                LayoutIssue(
                    severity="ERROR",
                    code="LAY-005",
                    targets=[c.tag],
                    message=f"{c.tag}이(가) 연립 외함의 접합부에 걸쳐 있습니다. 한쪽 면의 중판 안으로 옮기세요.",
                )
            )

    n = len(components)
    for i in range(n):
        a = components[i]
        for j in range(i + 1, n):
            b = components[j]
            # Strict physical overlap (tolerance 1mm)
            overlap_x = (a.x_mm < b.x_mm + b.w_mm - 1.0) and (a.x_mm + a.w_mm - 1.0 > b.x_mm)
            overlap_y = (a.y_mm < b.y_mm + b.h_mm - 1.0) and (a.y_mm + a.h_mm - 1.0 > b.y_mm)
            if overlap_x and overlap_y:
                colliding_tags.add(a.tag)
                colliding_tags.add(b.tag)
                issues.append(
                    LayoutIssue(
                        severity="ERROR",
                        code="LAY-001",
                        targets=[a.tag, b.tag],
                        message=f"Physical collision detected between {a.tag} and {b.tag}. Drag apart to resolve.",
                    )
                )
                continue

            # Thermal vertical airflow clearance check for drives (clearance_mm > 0)
            req_cl = max(a.clearance_mm, b.clearance_mm)
            if req_cl > 0 and overlap_x:
                # Vertical gap between bottom of upper component and top of lower component
                gap_y = max(b.y_mm - (a.y_mm + a.h_mm), a.y_mm - (b.y_mm + b.h_mm))
                if 0 <= gap_y < req_cl * 0.45:
                    issues.append(
                        LayoutIssue(
                            severity="WARNING",
                            code="LAY-003",
                            targets=[a.tag, b.tag],
                            message=f"Thermal airflow clearance ({int(gap_y)} mm) between {a.tag} and {b.tag} is tighter than recommended ({int(req_cl * 0.45)} mm).",
                        )
                    )

    return issues, colliding_tags


def _estimate_duct_wire_lengths(
    components: list[LayoutComponent],
    calcs: list[LoadCalculationResult],
    summary: PowerSummary,
    duct_ys: list[float],
    plate_w: int,
) -> tuple[list[WireLengthEstimate], float]:
    """Compute realistic Manhattan wire-duct routing distances (m) from 2D component positions."""
    comp_map = {c.tag: c for c in components}

    def center(c: LayoutComponent) -> tuple[float, float]:
        return c.x_mm + c.w_mm / 2.0, c.y_mm + c.h_mm / 2.0

    def duct_route_m(c1: LayoutComponent, c2: LayoutComponent) -> float:
        x1, y1 = center(c1)
        x2, y2 = center(c2)
        # Route vertically to nearest horizontal duct, travel horizontally, plus side-duct hop if different rows
        nearest_d1 = min(duct_ys, key=lambda dy: abs(dy - y1)) if duct_ys else y1
        nearest_d2 = min(duct_ys, key=lambda dy: abs(dy - y2)) if duct_ys else y2
        if abs(nearest_d1 - nearest_d2) < 10.0:
            dist_mm = abs(y1 - nearest_d1) + abs(x1 - x2) + abs(y2 - nearest_d1)
        else:
            # Route via nearest vertical side duct (left 35mm or right plate_w - 35mm)
            side_x = 35.0 if (x1 + x2) < plate_w else (plate_w - 35.0)
            dist_mm = (
                abs(y1 - nearest_d1)
                + abs(x1 - side_x)
                + abs(nearest_d1 - nearest_d2)
                + abs(x2 - side_x)
                + abs(y2 - nearest_d2)
            )
        return (dist_mm / 1000.0) * 1.18  # +18% terminal strip & bend slack

    sq_acc: dict[float, dict] = defaultdict(lambda: {"length_m": 0.0, "routes": 0, "purpose": set()})

    q0 = comp_map.get("-Q0")
    x1 = comp_map.get("-X1")
    x2 = comp_map.get("-X2")
    g1 = comp_map.get("-G1")

    # 1. Power feeders: Main MCCB -> Branch MCCBs -> Drives/MCs -> Power Terminal Strip -X1
    power_circuits = [
        (calc, calc.breaker_tags[i], (calc.drive_tags or calc.contactor_tags)[i])
        for calc in calcs
        if calc.load_type in ("motor_dol", "motor_inv", "servo", "heater")
        for i in range(calc.quantity)
    ]
    for calc, q_tag, d_tag in power_circuits:
        q_comp = comp_map.get(q_tag)
        d_comp = comp_map.get(d_tag)
        sq = calc.wire_sq
        supply_cores = 3 if calc.phases == 3 else 2
        output_cores = 4 if calc.phases == 3 or calc.drive_tags else 3  # incl. PE
        if q0 and q_comp:
            sq_acc[summary.main_wire_sq]["length_m"] += duct_route_m(q0, q_comp) * supply_cores
            sq_acc[summary.main_wire_sq]["routes"] += supply_cores
            sq_acc[summary.main_wire_sq]["purpose"].add("Main Bus Distribution")
        if q_comp and d_comp:
            sq_acc[sq]["length_m"] += duct_route_m(q_comp, d_comp) * supply_cores
            sq_acc[sq]["routes"] += supply_cores
            sq_acc[sq]["purpose"].add("Power Feeder (MCCB→Drive)")
        if d_comp and x1:
            sq_acc[sq]["length_m"] += duct_route_m(d_comp, x1) * output_cores
            sq_acc[sq]["routes"] += output_cores
            sq_acc[sq]["purpose"].add("Drive Output (Drive→-X1)")

    # Supply of the transformer, the 24 V supply and the coolers or fans (the last ones leave through -X1)
    for circuit in summary.supply_circuits:
        source = comp_map.get(circuit.source_tag)
        breaker = comp_map.get(circuit.breaker_tag)
        # The power supply of the first rack is the PLC module in slot 0
        load_side = x1 if circuit.field else comp_map.get("S0" if circuit.device_tag == "-A1.0" else circuit.device_tag)
        cores = 3 if circuit.phases == 3 else 2
        for start, end, count in ((source, breaker, cores), (breaker, load_side, cores + circuit.field)):
            if start and end:
                sq_acc[circuit.wire_sq]["length_m"] += duct_route_m(start, end) * count
                sq_acc[circuit.wire_sq]["routes"] += count
                sq_acc[circuit.wire_sq]["purpose"].add("Control Supply (-T1 / -G1 / Cooling)")

    # 2. Control & PLC I/O wires: SMPS / Safety / PLC Slots -> Control Terminal Strip -X2
    ctrl_sq = 0.75
    for c in components:
        if c.zone == "CONTROL" and x2:
            # PLC module, relay (switched output and common) or other control device
            conductors = 16 if c.tag.startswith("S") else 2 if c.tag.startswith(RELAY_TAGS) else 6
            sq_acc[ctrl_sq]["length_m"] += duct_route_m(c, x2) * conductors
            sq_acc[ctrl_sq]["routes"] += conductors
            sq_acc[ctrl_sq]["purpose"].add("Control / PLC I/O (DC24V)")
        if g1 and c.zone == "CONTROL" and c.tag != "-G1":
            sq_acc[ctrl_sq]["length_m"] += duct_route_m(g1, c) * 2.0
            sq_acc[ctrl_sq]["routes"] += 2
            sq_acc[ctrl_sq]["purpose"].add("DC24V Bus Distribution")

    estimates: list[WireLengthEstimate] = []
    total_m = 0.0
    for sq in sorted(sq_acc.keys()):
        raw_m = math.ceil(sq_acc[sq]["length_m"])
        if raw_m <= 0:
            continue
        unit_price = WIRE_PRICE_PER_M_KRW.get(sq, int(450 * sq))
        total_m += raw_m
        estimates.append(
            WireLengthEstimate(
                wire_sq=sq,
                wire_awg=sq_to_awg(sq),
                purpose=", ".join(sorted(sq_acc[sq]["purpose"])),
                route_count=sq_acc[sq]["routes"],
                total_length_m=float(raw_m),
                unit_price_per_m_krw=unit_price,
                total_price_krw=int(raw_m * unit_price),
            )
        )
    return estimates, round(total_m, 1)


def _render_layout_svg(
    project: Project,
    summary: PowerSummary,
    enc_w: int,
    enc_h: int,
    plate_w: int,
    plate_h: int,
    components: list[LayoutComponent],
    duct_ys: list[float],
    colliding_tags: set[str],
    total_wire_m: float,
    thermal_mode: bool = False,
) -> str:
    esc = html.escape
    margin_left, margin_top = 80, 58
    draw_max_w, draw_max_h = 680, 590
    scale = min(draw_max_w / enc_w, draw_max_h / enc_h)

    def sx(mm: float) -> float:
        return margin_left + mm * scale

    def sy(mm: float) -> float:
        return margin_top + mm * scale

    ew_px, eh_px = enc_w * scale, enc_h * scale
    plate_off_x = (enc_w - plate_w) / 2.0
    plate_off_y = (enc_h - plate_h) / 2.0
    pw_px, ph_px = plate_w * scale, plate_h * scale

    parts: list[str] = []

    # Outer Enclosure & Mounting Plate
    parts.append(
        f'<rect x="{sx(0):.1f}" y="{sy(0):.1f}" width="{ew_px:.1f}" height="{eh_px:.1f}" rx="4" '
        f'fill="#e2e8f0" stroke="#1e293b" stroke-width="2"/>'
    )
    parts.append(
        f'<rect x="{sx(plate_off_x):.1f}" y="{sy(plate_off_y):.1f}" width="{pw_px:.1f}" height="{ph_px:.1f}" '
        f'fill="#f8fafc" stroke="#475569" stroke-width="1.4"/>'
    )

    parts.append(
        f'<line x1="{sx(0):.1f}" y1="{sy(0) - 22:.1f}" x2="{sx(enc_w):.1f}" y2="{sy(0) - 22:.1f}" stroke="#334155" stroke-width="1"/>'
        f'<text x="{sx(enc_w / 2):.1f}" y="{sy(0) - 27:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#0f172a" font-family="monospace">W = {enc_w} mm (Plate {plate_w} mm)</text>'
    )
    parts.append(
        f'<line x1="{sx(0) - 26:.1f}" y1="{sy(0):.1f}" x2="{sx(0) - 26:.1f}" y2="{sy(enc_h):.1f}" stroke="#334155" stroke-width="1"/>'
        f'<text x="{sx(0) - 34:.1f}" y="{sy(enc_h / 2):.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#0f172a" font-family="monospace" transform="rotate(-90 {sx(0) - 34:.1f} {sy(enc_h / 2):.1f})">H = {enc_h} mm (Plate {plate_h} mm)</text>'
    )

    for dy in duct_ys:
        parts.append(
            f'<rect x="{sx(plate_off_x + 25):.1f}" y="{sy(plate_off_y + dy):.1f}" '
            f'width="{(plate_w - 50) * scale:.1f}" height="{50 * scale:.1f}" '
            f'fill="#cbd5e1" stroke="#64748b" stroke-width="0.9" stroke-dasharray="4,2"/>'
        )
        parts.append(
            f'<text x="{sx(plate_off_x + plate_w - 32):.1f}" y="{sy(plate_off_y + dy + 32):.1f}" text-anchor="end" '
            f'font-size="8.5" fill="#475569" font-family="monospace">WIRE DUCT 50×60</text>'
        )

    for joint in bay_joints(plate_w):
        parts.append(
            f'<rect x="{sx(plate_off_x + joint - 50):.1f}" y="{sy(plate_off_y):.1f}" width="{100 * scale:.1f}" height="{ph_px:.1f}" fill="#e2e8f0"/>'
            f'<line x1="{sx(plate_off_x + joint):.1f}" y1="{sy(0):.1f}" x2="{sx(plate_off_x + joint):.1f}" y2="{sy(enc_h):.1f}" stroke="#1e293b" stroke-width="1.4"/>'
        )

    for vx in (plate_off_x + 15, plate_off_x + plate_w - 55):
        parts.append(
            f'<rect x="{sx(vx):.1f}" y="{sy(plate_off_y + 25):.1f}" width="{40 * scale:.1f}" height="{(plate_h - 50) * scale:.1f}" '
            f'fill="#dbeafe" fill-opacity="0.35" stroke="#94a3b8" stroke-width="0.8"/>'
        )

    parts.append(
        f'<rect x="{sx(plate_off_x + plate_w - 190):.1f}" y="{sy(plate_off_y + 8):.1f}" '
        f'width="{130 * scale:.1f}" height="{24 * scale:.1f}" rx="3" fill="#e0f2fe" stroke="#0284c7" stroke-width="1.2"/>'
        f'<text x="{sx(plate_off_x + plate_w - 200):.1f}" y="{sy(plate_off_y + 26):.1f}" text-anchor="end" '
        f'font-size="8.5" font-weight="700" fill="#0369a1" font-family="monospace">COOLING ({summary.total_heat_loss_w}W)</text>'
    )

    # Draggable Components
    for comp in components:
        cx = sx(plate_off_x + comp.x_mm)
        cy = sy(plate_off_y + comp.y_mm)
        cw = comp.w_mm * scale
        ch = comp.h_mm * scale

        is_col = comp.tag in colliding_tags
        fill, stroke = _heat_color(comp.heat_w) if thermal_mode else _zone_color(comp.zone)
        if is_col:
            fill, stroke = "#fef2f2", "#dc2626"

        cl_svg = ""
        if comp.clearance_mm > 0:
            cl_px = comp.clearance_mm * scale
            cl_svg = (
                f'<rect x="0" y="{-cl_px * 0.45:.1f}" width="{cw:.1f}" height="{ch + cl_px * 0.9:.1f}" '
                f'fill="none" stroke="#f97316" stroke-width="0.9" stroke-dasharray="3,2" pointer-events="none"/>'
            )

        desc = (
            f"{comp.label} | P/N: {comp.part_number} | Pos: ({int(comp.x_mm)}, {int(comp.y_mm)}) mm | "
            f"Size: {int(comp.w_mm)}×{int(comp.h_mm)}×{int(comp.d_mm)} mm | Heat: {comp.heat_w}W"
        )
        # Drawn to scale. Narrow devices: the tag runs upwards and the size is left out (it stays in the tooltip and DXF)
        tag_text = comp.tag[:12]
        tag_size = min(9.0, (cw - 2) / (len(tag_text) * 0.6))
        tag_pos = f'x="{cw / 2:.1f}" y="{ch / 2 - 2:.1f}"'
        if tag_size < 6.0 and ch > cw:
            tag_size = min(8.0, cw * 0.85, (ch - 2) / (len(tag_text) * 0.6))
            tag_pos = f'transform="translate({cw / 2 + tag_size * 0.35:.1f},{ch / 2:.1f}) rotate(-90)"'
        info = f"{comp.heat_w}W" if thermal_mode else f"{int(comp.w_mm)}×{int(comp.h_mm)}"
        info_size = (cw - 2) / (len(info) * 0.6)
        info_svg = (
            f'<text x="{cw / 2:.1f}" y="{ch / 2 + 10:.1f}" text-anchor="middle" font-size="{min(7.5, info_size):.1f}" fill="#334155" font-family="monospace" pointer-events="none">{info}</text>'
            if info_size >= 5.0 and ch >= 24 else ""
        )
        parts.append(
            f'<g class="sch-device layout-comp" transform="translate({cx:.1f},{cy:.1f})" '
            f'data-device="{esc(comp.tag)}" data-desc="{esc(desc)}" '
            f'data-x-mm="{comp.x_mm:.1f}" data-y-mm="{comp.y_mm:.1f}" data-w-mm="{comp.w_mm:.1f}" data-h-mm="{comp.h_mm:.1f}">'
            f'{cl_svg}'
            f'<rect x="0" y="0" width="{cw:.1f}" height="{ch:.1f}" rx="3" fill="{fill}" stroke="{stroke}" stroke-width="{2.6 if is_col else 1.4}"/>'
            f'<text {tag_pos} text-anchor="middle" font-size="{max(tag_size, 4.0):.1f}" font-weight="700" fill="#0f172a" font-family="monospace" pointer-events="none">{esc(tag_text)}</text>'
            f'{info_svg}'
            f'</g>'
        )

    leg_x = sx(enc_w) + 34
    mode_title = "Thermal Heatmap Overlay" if thermal_mode else "Zones by power level (EMC)"
    legend_items = (
        [
            ("#fee2e2", "#dc2626", "High Heat (>= 45W)"),
            ("#ffedd5", "#ea580c", "Medium Heat (20-44W)"),
            ("#fef9c3", "#ca8a04", "Low Heat (8-19W)"),
            ("#dcfce7", "#16a34a", "Cool (< 8W)"),
        ]
        if thermal_mode
        else [
            ("#eff6ff", "#1d4ed8", "Zone 1: Power / MCCB"),
            ("#ecfdf5", "#047857", "Zone 2: VFD / Servo Drives"),
            ("#fefce8", "#a16207", "Zone 3: Control / PLC / Safety"),
            ("#f1f5f9", "#475569", "Zone 4: -X1 / -X2 Terminals"),
        ]
    )
    leg_rows = "".join(
        f'<rect x="{leg_x + 14:.1f}" y="{146 + i * 28}" width="14" height="14" rx="2" fill="{fl}" stroke="{st}" stroke-width="1.2"/>'
        f'<text x="{leg_x + 36:.1f}" y="{157 + i * 28}" font-size="10.5" fill="#1e293b" font-family="sans-serif">{lbl}</text>'
        for i, (fl, st, lbl) in enumerate(legend_items)
    )

    parts.append(
        f'<g>'
        f'<rect x="{leg_x:.1f}" y="58" width="295" height="320" rx="6" fill="#ffffff" stroke="#cbd5e1" stroke-width="1.2"/>'
        f'<text x="{leg_x + 14:.1f}" y="84" font-size="12" font-weight="700" fill="#0f172a" font-family="sans-serif">Mounting Plate 2D CAD (IEC 61439)</text>'
        f'<text x="{leg_x + 14:.1f}" y="104" font-size="10" fill="#1d4ed8" font-weight="700" font-family="sans-serif">{mode_title}</text>'
        f'<line x1="{leg_x + 14:.1f}" y1="118" x2="{leg_x + 281:.1f}" y2="118" stroke="#e2e8f0"/>'
        f'<text x="{leg_x + 14:.1f}" y="136" font-size="10" font-weight="700" fill="#64748b" font-family="sans-serif">Legend</text>'
        f'{leg_rows}'
        f'<line x1="{leg_x + 14:.1f}" y1="264" x2="{leg_x + 281:.1f}" y2="264" stroke="#e2e8f0"/>'
        f'<text x="{leg_x + 14:.1f}" y="286" font-size="10" fill="#334155" font-family="monospace">Enclosure : {esc(summary.enclosure_part)}</text>'
        f'<text x="{leg_x + 14:.1f}" y="306" font-size="10" fill="#334155" font-family="monospace">Plate     : {plate_w}×{plate_h} mm</text>'
        f'<text x="{leg_x + 14:.1f}" y="326" font-size="10" fill="#334155" font-family="monospace">Components: {len(components)} | Heat: {summary.total_heat_loss_w}W</text>'
        f'<text x="{leg_x + 14:.1f}" y="346" font-size="10" font-weight="700" fill="#047857" font-family="monospace">Panel Wire: {total_wire_m} m (Duct Routed)</text>'
        f'<text x="{leg_x + 14:.1f}" y="366" font-size="10" font-weight="700" fill="{"#dc2626" if colliding_tags else "#059669"}" font-family="monospace">Collisions: {len(colliding_tags)} tag(s)</text>'
        f'</g>'
    )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1120 700" class="schematic-svg interactive-layout-svg" '
        f'data-scale="{scale:.6f}" data-margin-left="{margin_left}" data-margin-top="{margin_top}" '
        f'data-plate-off-x="{plate_off_x:.2f}" data-plate-off-y="{plate_off_y:.2f}" '
        f'data-plate-w="{plate_w}" data-plate-h="{plate_h}">'
        '<rect x="0" y="0" width="1120" height="700" fill="#ffffff"/>'
        + "\n".join(parts)
        + "</svg>"
    )


def build_panel_layout(
    project: Project,
    summary: PowerSummary,
    calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule],
) -> PanelLayout:
    """Compute physical 2D layout, apply user drag overrides, validate collisions/clearance & route wires."""
    enc_w, enc_h, enc_d = _parse_enclosure_dims(summary.enclosure_size_mm)
    plate_w, plate_h = plate_size(enc_w, enc_h)

    rows = build_device_rows(
        calcs,
        plc_modules,
        summary.main_breaker_rating_a,
        summary.plate_devices,
        main_breaker_part=summary.main_breaker_part,
        smps_part=summary.smps_selected_part,
        smps_heat_w=round(summary.total_dc24v_current_a * 24.0 * 0.14, 1),
        smps_a=summary.smps_capacity_a,
        phases=summary.phases,
    )
    x1_len, x2_len = terminal_lengths(calcs, sum(m.used_channels for m in plc_modules), summary.supply_circuits)
    placed, duct_ys, unplaced = pack(rows, plate_w, plate_h, x1_len, x2_len)
    components = [
        LayoutComponent(
            tag=d.tag, label=d.label, part_number=d.part_number, zone=d.zone,  # type: ignore[arg-type]
            x_mm=round(d.x, 1), y_mm=round(d.y, 1), w_mm=d.w, h_mm=d.h, d_mm=d.d,
            heat_w=d.heat_w, clearance_mm=d.clearance,
        )
        for d in placed
    ]

    # Apply persisted user drag-and-drop overrides (10mm grid snapped)
    overrides = project.layout_overrides or {}
    legacy = {d.tag: d.legacy_tag for d in placed if d.legacy_tag}
    for comp in components:
        ov = overrides.get(comp.tag) or overrides.get(legacy.get(comp.tag, ""))
        if ov and "x_mm" in ov and "y_mm" in ov:
            comp.x_mm = round(float(ov["x_mm"]), 1)
            comp.y_mm = round(float(ov["y_mm"]), 1)

    layout_issues, colliding_tags = _detect_layout_issues(components, plate_w, plate_h)
    if unplaced:
        layout_issues.append(
            LayoutIssue(
                severity="ERROR",
                code="LAY-004",
                targets=[d.tag for d in unplaced],
                message=(
                    f"중판({plate_w}×{plate_h} mm)에 배치하지 못한 기기 {len(unplaced)}개: "
                    f"{', '.join(d.tag for d in unplaced[:12])}{' …' if len(unplaced) > 12 else ''}. "
                    "제어반을 분할하거나 더 큰 외함을 지정하세요."
                ),
            )
        )
    wire_summary, total_wire_m = _estimate_duct_wire_lengths(components, calcs, summary, duct_ys, plate_w)

    comp_area = sum(c.w_mm * c.h_mm for c in components)
    duct_area = len(duct_ys) * (plate_w - 50) * 50 + 2 * (plate_h - 50) * 40
    utilization = min(98.0, round(((comp_area + duct_area) / max(plate_w * plate_h, 1)) * 100.0, 1))

    svg_std = _render_layout_svg(project, summary, enc_w, enc_h, plate_w, plate_h, components, duct_ys, colliding_tags, total_wire_m, thermal_mode=False)
    svg_thm = _render_layout_svg(project, summary, enc_w, enc_h, plate_w, plate_h, components, duct_ys, colliding_tags, total_wire_m, thermal_mode=True)

    return PanelLayout(
        enclosure_w_mm=enc_w,
        enclosure_h_mm=enc_h,
        enclosure_d_mm=enc_d,
        plate_w_mm=plate_w,
        plate_h_mm=plate_h,
        utilization_pct=utilization,
        components=components,
        layout_issues=layout_issues,
        wire_length_summary=wire_summary,
        total_panel_wire_m=total_wire_m,
        duct_ys_mm=[round(y, 1) for y in duct_ys],
        svg=svg_std,
        svg_thermal=svg_thm,
    )


def export_layout_dxf(project: Project, layout: PanelLayout, status: str = "") -> str:
    """Export physical 1:1 millimeter Mounting Plate 2D CAD Layout as AutoCAD R12 DXF."""
    dwg = DxfDrawing()
    eh = float(layout.enclosure_h_mm)
    dwg.rect(0, 0, layout.enclosure_w_mm, layout.enclosure_h_mm, "ENCLOSURE")
    off_x = (layout.enclosure_w_mm - layout.plate_w_mm) / 2.0
    off_y = (layout.enclosure_h_mm - layout.plate_h_mm) / 2.0
    joints = [off_x + j for j in bay_joints(layout.plate_w_mm)]
    for start, end in zip([off_x, *(j + 50 for j in joints)], [*(j - 50 for j in joints), off_x + layout.plate_w_mm]):
        dwg.rect(start, off_y, end - start, layout.plate_h_mm, "MOUNTING_PLATE")
    for j in joints:
        dwg.line(j, 0, j, layout.enclosure_h_mm, "ENCLOSURE")
    dwg.text(
        off_x + 20, eh - 35,
        f"PANELCRAFT 2D LAYOUT - {project.id} {project.name} "
        f"({layout.enclosure_w_mm}x{layout.enclosure_h_mm}x{layout.enclosure_d_mm}mm)",
        18.0,
    )
    if status:
        dwg.text(off_x + 20, eh + 15, status[:150], 14.0)
    for dy in layout.duct_ys_mm:
        dwg.rect(off_x + 25, eh - (off_y + dy + 50), layout.plate_w_mm - 50, 50, "WIRE_DUCT")
    for c in layout.components:
        cad_x = off_x + c.x_mm
        cad_y = eh - (off_y + c.y_mm + c.h_mm)
        dwg.rect(cad_x, cad_y, c.w_mm, c.h_mm, f"ZONE_{c.zone}")
        dwg.text(cad_x + 4, cad_y + c.h_mm / 2.0, c.tag, 12.0)
    return dwg.render()
