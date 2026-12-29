"""Mounting plate layout: device placement, collision checks, wire routing, SVG and DXF.

Devices are placed row by row between horizontal wire ducts. Users can move single components; the
moves are kept in ``Project.layout_overrides`` and checked for collisions and cooling clearance.
"""

from __future__ import annotations

import html
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import groupby

from backend.catalog import EnclosureSpec, sq_to_awg
from backend.engine.devices import PanelDevice
from backend.engine.dxf import DxfDrawing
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

PLATE_MARGIN_W = 100  # enclosure width minus plate width
PLATE_MARGIN_H = 140
DUCT_H = 50
SIDE_ZONE = 75  # vertical duct and edge on both sides of a plate
ROW_GAP = 30  # device to duct
CABLE_ENTRY = 80  # free height below the terminals
MAX_EXTRA_GAP = 60
WIRE_SLACK = 1.18
CONTROL_WIRE_SQ = 0.75

ZONES = ("POWER", "DRIVE", "CONTROL", "TERMINAL")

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


@dataclass
class Placement:
    enclosure: EnclosureSpec
    components: list[LayoutComponent] = field(default_factory=list)
    duct_ys: list[float] = field(default_factory=list)
    """Top edge of every horizontal duct."""
    overflow: list[PanelDevice] = field(default_factory=list)

    @property
    def plate_w(self) -> int:
        return self.enclosure.width - PLATE_MARGIN_W

    @property
    def plate_h(self) -> int:
        return self.enclosure.height - PLATE_MARGIN_H


@dataclass
class _Row:
    zone: str
    devices: list[tuple[PanelDevice, float]]

    @property
    def gap(self) -> float:
        return max(ROW_GAP, *(d.clearance_mm for d, _ in self.devices))

    @property
    def height(self) -> float:
        return max(d.size[1] for d, _ in self.devices)

    @property
    def space(self) -> float:
        """Height including the free space around the devices and the duct below."""
        return 2 * self.gap + self.height + DUCT_H


def _segments(enclosure: EnclosureSpec) -> list[tuple[float, float]]:
    """Usable x ranges, one per bay, in plate coordinates."""
    bay_w = enclosure.width / enclosure.bays
    return [(bay_w * i + SIDE_ZONE, bay_w * (i + 1) - PLATE_MARGIN_W - SIDE_ZONE) for i in range(enclosure.bays)]


def _spacing(device: PanelDevice) -> float:
    if device.block:
        return 0.0  # PLC modules plug into each other
    if device.tag.startswith("-Q"):
        return 8.0
    return 20.0 if device.clearance_mm >= 100 else 10.0


# Order inside a zone: incoming supply, breakers, contactors, transformer; then 24 V, PLC, safety, relays. The first match counts.
_TAG_ORDER = (
    ("-Q0", 0), ("-F0", 1), ("-QT", 3), ("-QG", 3), ("-QA", 3), ("-QC", 3), ("-Q", 2), ("-K_SAF", 12), ("-K_S", 5),
    ("-KY", 14), ("-KA", 14), ("-K", 4), ("-T", 6), ("-G", 10), ("-A", 11), ("-F", 13),
)
RELAY_STRIPS = ("-KY", "-KA")


def _group(device: PanelDevice) -> int:
    return next((rank for prefix, rank in _TAG_ORDER if device.tag.startswith(prefix)), 99)


def _fill_rows(devices: list[PanelDevice], enclosure: EnclosureSpec) -> tuple[list[_Row], list[PanelDevice]]:
    """Rows from top to bottom, and the devices or PLC racks that are wider than a bay.

    The transformer is often much higher than the contactors. It moves to the row of the drives when that saves height.
    """
    rows, too_wide = _rows_of(devices, enclosure, lambda device: device.zone)
    if any(device.zone == "DRIVE" for device in devices):
        other, _ = _rows_of(devices, enclosure, lambda device: "DRIVE" if device.tag == "-T1" else device.zone)
        if sum(row.space for row in other) < sum(row.space for row in rows):
            return other, too_wide
    return rows, too_wide


class _ZonePacker:
    """Fills the rows of one zone. Every row has one space per bay, and a device goes to the first space that takes it."""

    def __init__(self, zone: str, segments: list[tuple[float, float]]) -> None:
        self.zone = zone
        self.segments = segments
        self.rows: list[_Row] = []
        self.free_x: list[float] = []

    def place(self, unit: list[PanelDevice]) -> None:
        """Put the devices side by side into the first space, counted over rows and bays, that takes them."""
        width = sum(d.size[0] for d in unit)
        ends = [end for _, end in self.segments] * len(self.rows)
        space = next((i for i, end in enumerate(ends) if self.free_x[i] + width <= end), len(ends))
        if space == len(ends):
            self.rows.append(_Row(self.zone, []))
            self.free_x += [start for start, _ in self.segments]
        for d in unit:
            self.rows[space // len(self.segments)].devices.append((d, self.free_x[space]))
            self.free_x[space] += d.size[0] + _spacing(d)


def _rows_of(devices: list[PanelDevice], enclosure: EnclosureSpec, zone_of: Callable[[PanelDevice], str]) -> tuple[list[_Row], list[PanelDevice]]:
    segments = _segments(enclosure)
    widest = max(end - start for start, end in segments)
    rows: list[_Row] = []
    too_wide: list[PanelDevice] = []
    for zone in ZONES:
        packer = _ZonePacker(zone, segments)
        ordered = sorted((d for d in devices if zone_of(d) == zone), key=_group)
        for _, group in groupby(ordered, key=lambda d: d.block or d.tag):
            unit = list(group)  # one device, or a PLC rack, which cannot be cut at the joint between two bays
            if sum(d.size[0] for d in unit) <= widest:
                packer.place(unit)
            else:
                too_wide += unit
        rows += packer.rows
    return rows, too_wide


def place_devices(devices: list[PanelDevice], enclosure: EnclosureSpec) -> Placement:
    """Place every device, or list those that do not fit in ``overflow``."""
    placement = Placement(enclosure)
    rows, placement.overflow = _fill_rows(devices, enclosure)
    depth_limit = enclosure.depth - 50
    if any(device.size[2] > depth_limit for device in devices):
        placement.overflow += [device for device in devices if device.size[2] > depth_limit]
        rows = [_Row(r.zone, [p for p in r.devices if p[0].size[2] <= depth_limit]) for r in rows]
        rows = [r for r in rows if r.devices]

    usable_h = placement.plate_h - CABLE_ENTRY
    needed = 20.0 + DUCT_H
    fitting: list[_Row] = []
    # Terminals are where the field cables arrive, so reserve their rows first.
    for row in sorted(rows, key=lambda r: r.zone != "TERMINAL"):
        if needed + row.space <= usable_h + DUCT_H:
            needed += row.space
            fitting.append(row)
        else:
            placement.overflow += [device for device, _ in row.devices]
    fitting.sort(key=rows.index)
    extra = min(MAX_EXTRA_GAP, max(0.0, usable_h + DUCT_H - needed) / max(len(fitting), 1) / 2)
    y = 20.0
    for row in fitting:
        placement.duct_ys.append(round(y, 1))
        y += DUCT_H + row.gap + extra
        for device, x in row.devices:
            width, height, depth = device.size
            placement.components.append(
                LayoutComponent(
                    tag=device.tag, label=device.label, part_number=device.part_number, zone=device.zone,
                    x_mm=round(x, 1), y_mm=round(y, 1), w_mm=width, h_mm=height, d_mm=depth,
                    heat_w=device.heat_w, clearance_mm=device.clearance_mm, unit_tag=device.unit_tag,
                )
            )
        y += row.height + row.gap + extra
    return placement


def _detect_layout_issues(components: list[LayoutComponent], placement: Placement) -> tuple[list[LayoutIssue], set[str]]:
    """Collisions, components beyond the plate edge or across two plates, and missing cooling clearance."""
    plate_w, plate_h = placement.plate_w, placement.plate_h
    bay_w = placement.enclosure.width / placement.enclosure.bays
    plates = [(bay_w * i, bay_w * (i + 1) - PLATE_MARGIN_W) for i in range(placement.enclosure.bays)]
    issues: list[LayoutIssue] = []
    in_error: set[str] = set()

    for c in components:
        if c.x_mm < 5 or c.y_mm < 5 or c.x_mm + c.w_mm > plate_w - 5 or c.y_mm + c.h_mm > plate_h - 5:
            in_error.add(c.tag)
            issues.append(
                LayoutIssue(
                    severity="ERROR", code="LAY-002", targets=[c.tag],
                    message=f"{c.tag} extends beyond the mounting plate ({plate_w} × {plate_h} mm).",
                    message_ko=f"{c.tag}이(가) 중판({plate_w} × {plate_h} mm) 밖으로 나갑니다.",
                )
            )
        elif not any(start <= c.x_mm and c.x_mm + c.w_mm <= end for start, end in plates):
            in_error.add(c.tag)
            issues.append(
                LayoutIssue(
                    severity="ERROR", code="LAY-005", targets=[c.tag],
                    message=f"{c.tag} lies across the joint between two bays. Every bay has its own mounting plate.",
                    message_ko=f"{c.tag}이(가) 외함 이음부에 걸쳐 있습니다. 면마다 중판이 따로 있습니다.",
                )
            )

    ordered = sorted(components, key=lambda c: c.x_mm)
    for i, a in enumerate(ordered):
        for b in ordered[i + 1:]:
            if b.x_mm >= a.x_mm + a.w_mm - 1.0:
                break  # everything further right is clear of a
            gap = max(b.y_mm - (a.y_mm + a.h_mm), a.y_mm - (b.y_mm + b.h_mm))
            if gap < -1.0:
                in_error |= {a.tag, b.tag}
                issues.append(
                    LayoutIssue(
                        severity="ERROR", code="LAY-001", targets=[a.tag, b.tag],
                        message=f"{a.tag} and {b.tag} overlap. Move them apart.",
                        message_ko=f"{a.tag}와(과) {b.tag}이(가) 겹칩니다. 서로 떨어뜨리세요.",
                    )
                )
                continue
            required = max(a.clearance_mm, b.clearance_mm)
            if gap < required:
                issues.append(
                    LayoutIssue(
                        severity="WARNING", code="LAY-003", targets=[a.tag, b.tag],
                        message=f"Only {max(gap, 0):.0f} mm of cooling clearance between {a.tag} and {b.tag}; {required:.0f} mm required.",
                        message_ko=f"{a.tag}와(과) {b.tag} 사이 방열 간격이 {max(gap, 0):.0f} mm입니다. {required:.0f} mm가 필요합니다.",
                    )
                )
    return issues, in_error


@dataclass
class _WireSum:
    length_m: float = 0.0
    routes: int = 0
    purposes: set[str] = field(default_factory=set)


def _route_length_m(a: LayoutComponent, b: LayoutComponent, duct_ys: list[float], plate_w: int) -> float:
    """Manhattan distance through the nearest horizontal duct and, between rows, a side duct."""
    ax, ay = a.x_mm + a.w_mm / 2, a.y_mm + a.h_mm / 2
    bx, by = b.x_mm + b.w_mm / 2, b.y_mm + b.h_mm / 2
    duct_a = min((d + DUCT_H / 2 for d in duct_ys), key=lambda y: abs(y - ay))
    duct_b = min((d + DUCT_H / 2 for d in duct_ys), key=lambda y: abs(y - by))
    if duct_a == duct_b:
        distance = abs(ay - duct_a) + abs(ax - bx) + abs(by - duct_a)
    else:
        side = 35.0 if ax + bx < plate_w else plate_w - 35.0
        distance = abs(ay - duct_a) + abs(ax - side) + abs(duct_a - duct_b) + abs(bx - side) + abs(by - duct_b)
    return distance / 1000.0 * WIRE_SLACK


def _estimate_wires(
    components: list[LayoutComponent], calcs: list[LoadCalculationResult], summary: PowerSummary,
    plc_modules: list[PlcModule], duct_ys: list[float], plate_w: int,
) -> tuple[list[WireLengthEstimate], float]:
    """Wire lengths inside the panel, for every unit of every load."""
    by_tag = {c.tag: c for c in components}
    by_unit: dict[str, list[LayoutComponent]] = defaultdict(list)
    for c in components:
        by_unit[c.unit_tag].append(c)
    sums: dict[float, _WireSum] = defaultdict(_WireSum)

    def run(a: LayoutComponent | None, b: LayoutComponent | None, conductors: int, sq: float, purpose: str) -> None:
        if a is None or b is None or conductors == 0:
            return
        entry = sums[sq]
        entry.length_m += _route_length_m(a, b, duct_ys, plate_w) * conductors
        entry.routes += conductors
        entry.purposes.add(purpose)

    # Where the circuits of a supply begin: at the main breaker, or at the breaker behind the transformer.
    busbars = {"-Q0": by_tag.get("-Q0"), "-T1": by_tag.get("-QT2")}
    power_strip, control_strip, supply = by_tag.get("-X1"), by_tag.get("-X2"), by_tag.get("-G1")
    for calc in calcs:
        if calc.phases == 0:
            continue
        units = by_unit[calc.tag]
        breakers = [c for c in units if c.tag.startswith("-Q")]
        switches = [c for c in units if c.tag.startswith(("-U", "-K"))]
        lines = (3 if calc.phases == 3 else 2) * calc.wire_parallel
        source = by_tag.get(calc.safety_tags[-1]) if calc.safety_tags else busbars.get(calc.source_tag)
        for breaker, switch in zip(breakers, switches):
            run(source, breaker, lines, calc.wire_sq, "Busbar to branch breaker")
            run(breaker, switch, lines, calc.wire_sq, "Breaker to drive or contactor")
            run(switch, power_strip, lines + 1, calc.wire_sq, "Drive or contactor to -X1")
    for safety in summary.safety_groups:
        path = [busbars.get(safety.source_tag), *(by_tag.get(tag) for tag in safety.switch_tags)]
        for a, b in zip(path, path[1:]):
            run(a, b, (3 if safety.phases == 3 else 2) * safety.wire_parallel, safety.wire_sq, "Main contacts of the safety contactors")
    for circuit in summary.supply_circuits:
        lines = (3 if circuit.phases == 3 else 2) * circuit.wire_parallel
        protection = by_tag.get(circuit.breaker_tag)
        source = by_tag.get("-T1") if circuit.breaker_tag == "-QT2" else busbars.get(circuit.source_tag)
        run(source, protection, lines, circuit.wire_sq, "Supply of panel equipment")
        if circuit.field:  # with the protective conductor
            run(protection, power_strip, lines + 1, circuit.wire_sq, "Supply of panel equipment")
        else:
            run(protection, by_tag.get(circuit.device_tag), lines, circuit.wire_sq, "Supply of panel equipment")
    for c in components:
        if c.zone == "POWER" and c.tag.startswith("-K"):
            run(control_strip, c, 2, CONTROL_WIRE_SQ, "Contactor coils")

    used = {f"-A1.{m.slot}": m.used_channels for m in plc_modules}
    for c in components:
        if c.zone != "CONTROL":
            continue
        if c.tag in used:
            run(c, control_strip, used[c.tag], CONTROL_WIRE_SQ, "PLC I/O to -X2")
        elif c is not supply:
            pieces = int(c.label.rsplit("×", 1)[1]) if c.tag.startswith(RELAY_STRIPS) else 1
            run(c, control_strip, 2 * pieces, CONTROL_WIRE_SQ, "Control devices to -X2")
        if c is not supply:
            run(supply, c, 2, CONTROL_WIRE_SQ, "DC 24 V distribution")

    estimates = []
    for sq in sorted(sums):
        entry = sums[sq]
        length = math.ceil(entry.length_m)
        price = WIRE_PRICE_PER_M_KRW.get(sq, int(330 * sq))
        estimates.append(
            WireLengthEstimate(
                wire_sq=sq, wire_awg=sq_to_awg(sq), purpose=", ".join(sorted(entry.purposes)), route_count=entry.routes,
                total_length_m=float(length), unit_price_per_m_krw=price, total_price_krw=length * price,
            )
        )
    return estimates, sum(e.total_length_m for e in estimates)


# -- SVG ---------------------------------------------------------------------

_ZONE_COLORS = {
    "POWER": ("#eff6ff", "#1d4ed8"),
    "DRIVE": ("#ecfdf5", "#047857"),
    "CONTROL": ("#fefce8", "#a16207"),
    "TERMINAL": ("#f1f5f9", "#475569"),
}
_ZONE_LEGEND = [
    ("POWER", "Power: breakers, contactors"),
    ("DRIVE", "Drives: VFD, servo, EMI filters"),
    ("CONTROL", "Control: 24 V, PLC, relays"),
    ("TERMINAL", "Terminals -X1, -X2"),
]
_HEAT_COLORS = [
    (45.0, "#fee2e2", "#dc2626", "45 W and more"),
    (20.0, "#ffedd5", "#ea580c", "20 to 45 W"),
    (8.0, "#fef9c3", "#ca8a04", "8 to 20 W"),
    (0.0, "#dcfce7", "#16a34a", "Below 8 W"),
]


def _component_label(tag: str, detail: str, width: float, height: float) -> str:
    """Tag and detail text that stays inside the component; rotated when it is narrow."""
    def text(content: str, x: float, y: float, size: float, weight: int, color: str, rotated: bool) -> str:
        turn = f' transform="rotate(-90 {x:.1f} {y:.1f})"' if rotated else ""
        return (
            f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" dominant-baseline="central" font-size="{size:.1f}" '
            f'font-weight="{weight}" fill="{color}" font-family="monospace" pointer-events="none"{turn}>{html.escape(content)}</text>'
        )

    rotated = width < height and width < len(tag) * 5.4
    along, across = (height, width) if rotated else (width, height)
    size = min(9.0, (along - 4) / (len(tag) * 0.62), across - 2)
    if size < 4.0:
        return ""
    show_detail = across >= size * 2 + 8 and along >= len(detail) * 7 * 0.62 + 4
    shift = 5.0 if show_detail else 0.0
    cx, cy = width / 2, height / 2
    first = (cx - shift, cy) if rotated else (cx, cy - shift)
    second = (cx + shift, cy) if rotated else (cx, cy + shift)
    label = text(tag, *first, size, 700, "#0f172a", rotated)
    if show_detail:
        label += text(detail, *second, 7.0, 400, "#334155", rotated)
    return label


def _render_layout_svg(
    placement: Placement, summary: PowerSummary, components: list[LayoutComponent],
    in_error: set[str], total_wire_m: float, thermal_mode: bool,
) -> str:
    esc = html.escape
    enclosure = placement.enclosure
    plate_w, plate_h = placement.plate_w, placement.plate_h
    left, top = 60, 58
    scale = min(790 / enclosure.width, 740 / enclosure.height)
    off_x, off_y = PLATE_MARGIN_W / 2, PLATE_MARGIN_H / 2

    def sx(mm: float) -> float:
        return left + mm * scale

    def sy(mm: float) -> float:
        return top + mm * scale

    def rect(x: float, y: float, w: float, h: float, style: str) -> str:
        return f'<rect x="{sx(x):.1f}" y="{sy(y):.1f}" width="{w * scale:.1f}" height="{h * scale:.1f}" {style}/>'

    dimension = 'font-size="11" font-weight="700" fill="#0f172a" font-family="monospace" text-anchor="middle"'
    parts = [
        rect(0, 0, enclosure.width, enclosure.height, 'rx="4" fill="#e2e8f0" stroke="#1e293b" stroke-width="2"'),
        f'<text x="{sx(enclosure.width / 2):.1f}" y="{top - 16}" {dimension}>{enclosure.width} mm</text>',
        f'<text x="{left - 22}" y="{sy(enclosure.height / 2):.1f}" {dimension} '
        f'transform="rotate(-90 {left - 22} {sy(enclosure.height / 2):.1f})">{enclosure.height} mm</text>',
    ]
    bay_w = enclosure.width / enclosure.bays
    for bay in range(enclosure.bays):
        x0 = bay * bay_w + off_x
        width = bay_w - PLATE_MARGIN_W
        parts.append(rect(x0, off_y, width, plate_h, 'fill="#f8fafc" stroke="#475569" stroke-width="1.4"'))
        for duct_y in placement.duct_ys:
            parts.append(rect(x0 + 15, off_y + duct_y, width - 30, DUCT_H, 'fill="#cbd5e1" stroke="#64748b" stroke-width="0.8" stroke-dasharray="4,2"'))
        for duct_x in (x0 + 15, x0 + width - 55):
            parts.append(rect(duct_x, off_y + 20, 40, plate_h - 40, 'fill="#dbeafe" fill-opacity="0.5" stroke="#94a3b8" stroke-width="0.8"'))

    for comp in components:
        width, height = comp.w_mm * scale, comp.h_mm * scale
        if comp.tag in in_error:
            fill, stroke = "#fef2f2", "#dc2626"
        elif thermal_mode:
            fill, stroke = next((f, s) for limit, f, s, _ in _HEAT_COLORS if comp.heat_w >= limit)
        else:
            fill, stroke = _ZONE_COLORS[comp.zone]
        size = f"{comp.w_mm:g}×{comp.h_mm:g}"
        description = (
            f"{comp.label} | {comp.part_number} | ({comp.x_mm:g}, {comp.y_mm:g}) mm | "
            f"{size}×{comp.d_mm:g} mm | {comp.heat_w:g} W"
        )
        clearance = ""
        if comp.clearance_mm:
            cl = comp.clearance_mm * scale
            clearance = (
                f'<rect x="0" y="{-cl:.1f}" width="{width:.1f}" height="{height + 2 * cl:.1f}" fill="none" '
                f'stroke="#f97316" stroke-width="0.6" stroke-dasharray="3,2" pointer-events="none"/>'
            )
        shown = f"{comp.tag} ×{comp.label.rsplit('×', 1)[1]}" if comp.tag.startswith(RELAY_STRIPS) else comp.tag
        parts.append(
            f'<g class="sch-device layout-comp" transform="translate({sx(off_x + comp.x_mm):.1f},{sy(off_y + comp.y_mm):.1f})" '
            f'data-device="{esc(comp.tag)}" data-desc="{esc(description)}" data-x-mm="{comp.x_mm:.1f}" data-y-mm="{comp.y_mm:.1f}" '
            f'data-w-mm="{comp.w_mm:.1f}" data-h-mm="{comp.h_mm:.1f}">{clearance}'
            f'<rect x="0" y="0" width="{width:.1f}" height="{height:.1f}" rx="2" fill="{fill}" stroke="{stroke}" '
            f'stroke-width="{2.2 if comp.tag in in_error else 1.1}"/>'
            f"{_component_label(shown, f'{comp.heat_w:g} W' if thermal_mode else size, width, height)}</g>"
        )

    legend_x = int(left + enclosure.width * scale) + 28
    view_w = legend_x + 252
    if thermal_mode:
        title, legend = "Thermal Heatmap", [(f, s, text) for _, f, s, text in _HEAT_COLORS]
    else:
        title, legend = "Mounting Plate Layout", [(*_ZONE_COLORS[zone], text) for zone, text in _ZONE_LEGEND]
    parts.append(
        f'<rect x="{legend_x}" y="{top}" width="236" height="300" rx="6" fill="#ffffff" stroke="#cbd5e1"/>'
        f'<text x="{legend_x + 14}" y="{top + 26}" font-size="13" font-weight="700" fill="#0f172a" font-family="sans-serif">{title}</text>'
    )
    for i, (fill, stroke, text) in enumerate(legend):
        y = top + 46 + i * 24
        parts.append(
            f'<rect x="{legend_x + 14}" y="{y}" width="13" height="13" rx="2" fill="{fill}" stroke="{stroke}"/>'
            f'<text x="{legend_x + 35}" y="{y + 11}" font-size="10.5" fill="#1e293b" font-family="sans-serif">{esc(text)}</text>'
        )
    facts = [
        summary.enclosure_part,
        f"Plate {plate_w} × {plate_h} mm",
        f"{len(components)} components",
        f"Heat loss {summary.total_heat_loss_w:g} W",
        f"Panel wire {total_wire_m:g} m",
        f"Components in conflict: {len(in_error)}",
    ]
    for i, fact in enumerate(facts):
        color = "#dc2626" if i == 5 and in_error else "#334155"
        parts.append(f'<text x="{legend_x + 14}" y="{top + 166 + i * 21}" font-size="10.5" fill="{color}" font-family="monospace">{esc(fact)}</text>')

    view_h = int(top + enclosure.height * scale + 24)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {view_w} {view_h}" class="schematic-svg interactive-layout-svg" '
        f'role="img" aria-label="{title}" data-scale="{scale:.6f}" data-margin-left="{left}" data-margin-top="{top}" '
        f'data-plate-off-x="{off_x:.2f}" data-plate-off-y="{off_y:.2f}" data-plate-w="{plate_w}" data-plate-h="{plate_h}">'
        f'<rect x="0" y="0" width="{view_w}" height="{view_h}" fill="#ffffff"/>' + "\n".join(parts) + f"<!--status {left} {view_h - 6}--></svg>"
    )


def build_panel_layout(
    project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule], placement: Placement,
) -> PanelLayout:
    """Apply the user's moves, check the result, route the wires and draw the plate."""
    components = [c.model_copy() for c in placement.components]
    for comp in components:
        moved = project.layout_overrides.get(comp.tag)
        if moved:
            comp.x_mm, comp.y_mm = round(moved.get("x_mm", comp.x_mm), 1), round(moved.get("y_mm", comp.y_mm), 1)

    plate_w, plate_h = placement.plate_w, placement.plate_h
    issues, in_error = _detect_layout_issues(components, placement)
    if placement.overflow:
        tags = [device.tag for device in placement.overflow]
        listed = ", ".join(tags[:8]) + (" …" if len(tags) > 8 else "")
        issues.insert(
            0,
            LayoutIssue(
                severity="ERROR", code="LAY-004", targets=tags,
                message=f"{len(tags)} device(s) do not fit on the largest mounting plate: {listed}",
                message_ko=f"가장 큰 중판에도 들어가지 않는 기기가 {len(tags)}개 있습니다: {listed}",
            ),
        )
    wires, total_wire_m = _estimate_wires(components, calcs, summary, plc_modules, placement.duct_ys, plate_w)

    device_area = sum(c.w_mm * c.h_mm for c in components)
    bays = placement.enclosure.bays
    duct_area = len(placement.duct_ys) * (plate_w - 30) * DUCT_H + 2 * bays * (plate_h - 40) * 40
    return PanelLayout(
        enclosure_w_mm=placement.enclosure.width,
        enclosure_h_mm=placement.enclosure.height,
        enclosure_d_mm=placement.enclosure.depth,
        plate_w_mm=plate_w,
        plate_h_mm=plate_h,
        utilization_pct=round(min(100.0, (device_area + duct_area) / (plate_w * plate_h) * 100.0), 1),
        components=components,
        layout_issues=issues,
        wire_length_summary=wires,
        total_panel_wire_m=total_wire_m,
        svg=_render_layout_svg(placement, summary, components, in_error, total_wire_m, thermal_mode=False),
        svg_thermal=_render_layout_svg(placement, summary, components, in_error, total_wire_m, thermal_mode=True),
    )


def export_layout_dxf(project: Project, layout: PanelLayout, status: str = "") -> str:
    """Mounting plate in millimetres, 1:1, with the origin at the lower left corner of the enclosure."""
    dxf = DxfDrawing()
    height = float(layout.enclosure_h_mm)
    dxf.rect(0, 0, layout.enclosure_w_mm, height, "ENCLOSURE")
    off_x = PLATE_MARGIN_W / 2
    off_y = PLATE_MARGIN_H / 2
    dxf.rect(off_x, off_y, layout.plate_w_mm, layout.plate_h_mm, "MOUNTING_PLATE")
    size = f"{layout.enclosure_w_mm}x{layout.enclosure_h_mm}x{layout.enclosure_d_mm} mm"
    dxf.text(off_x + 20, height - 45, f"PANELCRAFT 2D LAYOUT - {project.id} ({size})", 18.0, "TEXT")
    dxf.text(off_x + 20, -30, status, 14.0, "TEXT")
    for c in layout.components:
        x = off_x + c.x_mm
        y = height - (off_y + c.y_mm + c.h_mm)
        dxf.rect(x, y, c.w_mm, c.h_mm, f"ZONE_{c.zone}")
        dxf.text(x + 2, y + c.h_mm / 2, c.tag, min(12.0, c.w_mm / max(len(c.tag), 1)), "TEXT")
    return dxf.render()
