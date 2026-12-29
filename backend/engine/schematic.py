"""Schematic sheets as SVG and DXF, and the terminal strips -X1 and -X2."""

from __future__ import annotations

import html
import math
import unicodedata

from backend.catalog import SPD_BY_PHASES, icu_label, wire_label
from backend.engine.calculator import POWER_LOADS, SECONDARY_BUSBAR, SECONDARY_V
from backend.engine.devices import expand_tag, field_conductors
from backend.engine.dxf import DxfDrawing
from backend.models import (
    LoadCalculationResult,
    PlcChannel,
    PlcModule,
    PowerSummary,
    Project,
    SafetyGroup,
    SchematicSheet,
    SupplyCircuit,
    TerminalRow,
)

esc = html.escape

LOADS_PER_SHEET = 4
CHANNELS_PER_SHEET = 12
DC_WIRE_SQ = 0.75
ANALOG_WIRE_SQ = 0.5

INK = "#0f172a"
MUTED = "#475569"
BLUE = "#1d4ed8"
GREEN = "#059669"
AMBER = "#d97706"
RED = "#dc2626"
LINE_COLORS = {"L1": "#92400e", "L2": "#1e293b", "L3": "#64748b", "L": "#92400e", "N": "#2563eb", "PE": "#15803d"}


# -- terminals -----------------------------------------------------------------


def build_terminals(calcs: list[LoadCalculationResult], channels: list[PlcChannel], supplies: list[SupplyCircuit]) -> list[TerminalRow]:
    """Power strip -X1 with every conductor to the field, and control strip -X2 with every PLC channel."""
    rows: list[TerminalRow] = []

    def power(conductors: list[tuple[str, str]], parallel: int, sq: float, source: str, target: str, name: str) -> None:
        for conductor, color in conductors:
            for strand in range(1, parallel + 1):
                label = conductor if parallel == 1 else f"{conductor}.{strand}"
                position = len(rows) + 1
                rows.append(
                    TerminalRow(
                        strip="-X1", terminal_no=position, wire_number=f"P{position:03d}-{label}", wire_sq=sq, wire_color=color,
                        from_device=f"{source}:{conductor}", to_device=target, signal=f"{name} {label}",
                    )
                )

    for calc in calcs:
        if calc.load_type not in POWER_LOADS:
            continue
        units = expand_tag(calc.iec_device_tag)
        switches = expand_tag(calc.switch_tag or "")
        for number, (unit, switch) in enumerate(zip(units, switches), start=1):
            suffix = f" #{number}" if len(units) > 1 else ""
            power(
                field_conductors(calc.load_type, calc.phases), calc.wire_parallel, calc.wire_sq,
                switch, f"{unit} ({calc.tag}{suffix})", f"{calc.name}{suffix}",
            )
    for circuit in supplies:
        if circuit.field:
            power(field_conductors("heater", circuit.phases), circuit.wire_parallel, circuit.wire_sq, circuit.breaker_tag, circuit.device_tag, circuit.name)
    for position, ch in enumerate(channels, start=1):
        digital = ch.io_type in ("DI", "DO")
        rows.append(
            TerminalRow(
                strip="-X2", terminal_no=position, wire_number=ch.wire_number,
                wire_sq=DC_WIRE_SQ if digital else ANALOG_WIRE_SQ, wire_color="BU" if digital else "WH (shielded)",
                from_device=f"{ch.relay_tag or f'-A1.{ch.slot}'} ({ch.plc_address})", to_device=ch.unit_tag, signal=ch.signal_name,
            )
        )
    return rows


# -- SVG helpers -----------------------------------------------------------------


def fit_text(text: str, width: float, size: float) -> str:
    """Shorten text to a width in user units; East Asian characters are twice as wide."""
    def char_width(ch: str) -> float:
        return size * (1.0 if unicodedata.east_asian_width(ch) in "WF" else 0.62)

    if sum(map(char_width, text)) <= width:
        return text
    used, kept = size * 0.62, []
    for ch in text:
        used += char_width(ch)
        if used > width:
            break
        kept.append(ch)
    return "".join(kept).rstrip() + "…"


def _text(x: float, y: float, content: str, size: float = 9.0, color: str = INK, *, bold: bool = False, anchor: str = "start", width: float | None = None) -> str:
    shown = fit_text(content, width, size) if width else content
    weight = ' font-weight="700"' if bold else ""
    position = f' text-anchor="{anchor}"' if anchor != "start" else ""
    return f'<text x="{x:g}" y="{y:g}" font-size="{size:g}"{weight}{position} fill="{color}" font-family="monospace">{esc(shown)}</text>'


def _line(x1: float, y1: float, x2: float, y2: float, color: str = INK, width: float = 1.5, dashed: bool = False) -> str:
    dash = ' stroke-dasharray="6,3"' if dashed else ""
    return f'<line x1="{x1:g}" y1="{y1:g}" x2="{x2:g}" y2="{y2:g}" stroke="{color}" stroke-width="{width:g}"{dash}/>'


def _box(x: float, y: float, w: float, h: float, stroke: str = INK, fill: str = "#ffffff", width: float = 1.5) -> str:
    return f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="4" fill="{fill}" stroke="{stroke}" stroke-width="{width:g}"/>'


def _dot(x: float, y: float, color: str) -> str:
    return f'<circle cx="{x:g}" cy="{y:g}" r="3" fill="{color}"/>'


def _device(tag: str, description: str, *parts: str) -> str:
    """Group the user can select; the description is shown next to the drawing."""
    return f'<g class="sch-device" data-device="{esc(tag)}" data-desc="{esc(description)}">{"".join(parts)}</g>'


class _Frame:
    """Title block and border shared by all sheets of a project."""

    def __init__(self, project: Project, tenant_name: str, total: int) -> None:
        self.project = project
        self.tenant_name = tenant_name
        self.total = total
        self.sheets: list[SchematicSheet] = []

    def add(self, code: str, title: str, parts: list[str]) -> None:
        number = len(self.sheets) + 1
        settings = self.project.settings
        columns = "".join(
            _line(40 + i * 135, 20, 40 + i * 135, 38, "#cbd5e1", 1) + _text(107 + i * 135, 33, str(i + 1), 10, "#64748b", anchor="middle")
            for i in range(8)
        )
        cells = [
            (0, 320, self.tenant_name, self.project.name),
            (320, 290, f"SHEET {code}", title),
            (610, 180, settings.standard_profile, settings.power_system.replace("_", " ")),
            (790, 190, settings.preferred_vendor, settings.plc_vendor),
            (980, 100, self.project.updated_at[:10], f"{number:02d} / {self.total:02d}"),
        ]
        block = "".join(
            _box(40 + x, 634, w, 54, INK, "#f8fafc", 1) + _text(50 + x, 652, small, 8.5, MUTED, width=w - 16) + _text(50 + x, 674, large, 11.5, INK, bold=True, width=w - 16)
            for x, w, small, large in cells
        )
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 720" class="schematic-svg" role="img" aria-label="{esc(code)} {esc(title)}">'
            '<rect x="20" y="20" width="1120" height="680" fill="#ffffff" stroke="#1e293b" stroke-width="1.5"/>'
            '<rect x="40" y="38" width="1080" height="596" fill="#fcfdff" stroke="#94a3b8" stroke-width="0.9"/>'
            f'{columns}{"".join(parts)}{block}<!--status 50 697--></svg>'
        )
        self.sheets.append(SchematicSheet(sheet_no=number, code=code, title=title, svg=svg))


def _line_names(phases: int) -> list[str]:
    return ["L1", "L2", "L3"] if phases == 3 else ["L", "N"]


def _contactors_label(tags: list[str]) -> str:
    """``-K_S1``, ``-K_S1, -K_S2`` or, with the contactors of several safety circuits in series, ``-K_S1/2/5/6``."""
    if len(tags) <= 2:
        return ", ".join(tags)
    return "/".join([tags[0], *(tag.rsplit("S", 1)[1] for tag in tags[1:])])


def _joined_tags(tags: list[str]) -> str:
    """``-G1``, or ``-G1..G3`` for several devices."""
    return tags[0] if len(tags) == 1 else f"{tags[0]}..{tags[-1][1:]}"


# -- sheets ----------------------------------------------------------------------


SPD_X = 108


def _tap_x(center: float, index: int, count: int) -> float:
    """Position of one of the parallel conductors that go down from a busbar."""
    return center + (index - (count - 1) / 2) * 16


def _power_sheet(summary: PowerSummary) -> list[str]:
    lines = _line_names(summary.phases)
    cable = f"{wire_label(summary.main_wire_sq, summary.main_wire_parallel)} ({summary.main_wire_awg})"
    parts = [
        _text(64, 66, f"INCOMING {summary.phases}P {summary.system_voltage_v} V 60 Hz", 12, bold=True),
        _text(64, 84, f"Cable {cable}, demand {summary.total_demand_current_a:g} A, Ik {summary.ik3_main_ka:g} kA", 10, MUTED),
    ]
    xs = {name: 110 + i * 26 for i, name in enumerate([*lines, "PE"])}
    bus_y = {name: 296.0 + i * 18 for i, name in enumerate([*lines, "PE"])}
    # The busbars begin at the surge protector, left of the main breaker.
    bus_x = {**xs, **{name: _tap_x(SPD_X, i, len(lines)) for i, name in enumerate(lines)}}
    for name, x in xs.items():
        color, dashed = LINE_COLORS[name], name == "PE"
        parts.append(_text(x, 108, name, 9, color, bold=True, anchor="middle"))
        if dashed:
            parts.append(_line(x, 114, x, bus_y[name], color, 1.8, True))
        else:
            parts += [_line(x, 114, x, 180, color, 1.8), _line(x, 250, x, bus_y[name], color, 1.8)]
        parts += [_dot(x, bus_y[name], color), _line(bus_x[name], bus_y[name], 1080, bus_y[name], color, 1.8, dashed), _text(1086, bus_y[name] + 4, name, 9.5, color, bold=True)]
    x_last = xs[lines[-1]]
    parts.append(
        _device(
            "-Q0", f"Main breaker {summary.main_breaker_part}, {summary.main_breaker_rating_a} A, Icu {icu_label(summary.main_breaker_icu_ka)}",
            _box(94, 180, x_last - 78, 70, BLUE, "#eff6ff"),
            *(_line(xs[n], 180, xs[n] - 8, 228, BLUE, 2) for n in lines),
            _line(98, 206, x_last - 2, 206, BLUE, 1, True),
        )
    )
    label_x = xs["PE"] + 14
    parts += [
        _text(label_x, 198, "-Q0 MAIN BREAKER", 11.5, BLUE, bold=True),
        _text(label_x, 215, summary.main_breaker_part, 10),
        _text(label_x, 231, f"{summary.main_breaker_rating_a} A, Icu {icu_label(summary.main_breaker_icu_ka)}", 10, MUTED),
    ]

    def tap(cx: float, taps: list[tuple[str, float]], y_end: float) -> list[str]:
        spread = [(_tap_x(cx, i, len(taps)), name, y) for i, (name, y) in enumerate(taps)]
        return [p for x, name, y in spread for p in (_dot(x, y, LINE_COLORS[name]), _line(x, y, x, y_end, LINE_COLORS[name]))]

    def breaker_box(cx: float, y: float, circuits: list[SupplyCircuit]) -> str:
        first = circuits[0]
        wire = f"{wire_label(first.wire_sq, first.wire_parallel)} ({first.wire_awg})"
        rating = f"{first.breaker_rating_a} A, Icu {icu_label(first.breaker_icu_ka)}"
        return _device(
            _joined_tags([c.breaker_tag for c in circuits]), f"{first.name}: breaker {first.breaker_part}, {rating}, {wire}",
            _box(cx - 84, y, 168, 48, BLUE, "#eff6ff"),
            _text(cx, y + 14, _joined_tags([c.breaker_tag for c in circuits]), 9.5, BLUE, bold=True, anchor="middle", width=160),
            _text(cx, y + 28, first.breaker_part, 8.5, anchor="middle", width=160),
            _text(cx, y + 41, f"{first.breaker_rating_a} A, {wire}", 8.5, MUTED, anchor="middle", width=160),
        )

    mains = [(name, bus_y[name]) for name in lines]
    spd_part = SPD_BY_PHASES[summary.phases][0]
    parts += tap(SPD_X, mains, 440)
    parts.append(
        _device(
            "-F0", f"Type 2 surge protector {spd_part}", _box(56, 440, 104, 60, AMBER, "#fffbeb"),
            _text(108, 465, "-F0 SPD", 11, "#b45309", bold=True, anchor="middle"), _text(108, 483, spd_part, 8.5, MUTED, anchor="middle", width=98),
            _line(108, 500, 108, 556, LINE_COLORS["PE"], 1.8, True), _line(94, 556, 122, 556, LINE_COLORS["PE"], 2), _line(100, 562, 116, 562, LINE_COLORS["PE"], 1.5),
        )
    )
    groups: list[list[SupplyCircuit]] = []
    for circuit in summary.supply_circuits:
        if circuit.device_tag in ("-T1", SECONDARY_BUSBAR):
            continue
        if groups and (groups[-1][0].name, groups[-1][0].source_tag) == (circuit.name, circuit.source_tag):
            groups[-1].append(circuit)
        else:
            groups.append([circuit])
    secondary: list[tuple[str, float]] = []
    primary = next((c for c in summary.supply_circuits if c.device_tag == "-T1"), None)
    if primary:
        parts += tap(272, mains if primary.phases == 3 else mains[:2], 392)
        parts += [breaker_box(272, 392, [primary]), _line(272, 440, 272, 454, INK)]
        parts.append(
            _device(
                "-T1", f"Step-down transformer {summary.transformer_part}, {summary.transformer_kva:g} kVA, {summary.system_voltage_v}/{SECONDARY_V} V",
                _box(182, 454, 180, 70, BLUE, "#eff6ff"),
                f'<circle cx="208" cy="480" r="13" fill="none" stroke="{BLUE}" stroke-width="1.6"/><circle cx="208" cy="498" r="13" fill="none" stroke="{BLUE}" stroke-width="1.6"/>',
                _text(234, 474, f"-T1 {summary.transformer_kva:g} kVA", 11, BLUE, bold=True, width=122),
                _text(234, 491, f"{summary.system_voltage_v}/{SECONDARY_V} V, {summary.transformer_phases}P", 9.5, width=122),
                _text(234, 508, summary.transformer_part or "", 9, MUTED, width=122),
            )
        )
        behind = next(c for c in summary.supply_circuits if c.device_tag == SECONDARY_BUSBAR)
        parts += [_line(272, 524, 272, 536, INK), breaker_box(272, 536, [behind])]
        names = _line_names(summary.transformer_phases)
        secondary = [(name, 372.0 + i * 12) for i, name in enumerate(names)]
        for i, (name, y) in enumerate(secondary):
            x = 370 + (len(names) - 1 - i) * 8  # the lines turn upwards without crossing each other
            color, y_out = LINE_COLORS[name], 548 + i * 12
            parts += [_line(356, y_out, x, y_out, color, 1.4), _line(x, y_out, x, y, color, 1.4), _line(x, y, 1080, y, color, 1.4)]
        parts.append(_text(1086, 388, f"{SECONDARY_V} V", 9, MUTED))
        parts.append(_text(188, 602, f"Other {SECONDARY_V} V loads: see SH-02", 9, MUTED))

    count = f"{summary.smps_count}× " if summary.smps_count > 1 else ""
    for index, circuits in enumerate(groups):
        cx, first = 500 + index * 220, circuits[0]
        taps = secondary if first.source_tag == "-T1" else mains
        parts += tap(cx, taps if first.phases == 3 else taps[:2], 420)
        parts += [breaker_box(cx, 420, circuits), _line(cx, 468, cx, 486, INK)]
        tag = _joined_tags([c.device_tag for c in circuits])
        load = f"{len(circuits)} × {first.current_a:g} A" if len(circuits) > 1 else f"{first.current_a:g} A"
        color, fill, title, detail, info = AMBER, "#fffbeb", first.name, f"{first.voltage_v} V, {load}", f"{first.name}, {first.voltage_v} V, {load}"
        if first.device_tag == "-G1":
            color, fill, title = GREEN, "#f0fdf4", f"{count}{summary.smps_selected_part}"
            detail = f"{summary.smps_capacity_a:g} A, load {summary.total_dc24v_current_a:g} A"
            info = f"DC 24 V supply {title}, {detail}"
        parts.append(
            _device(
                tag, info, _box(cx - 95, 486, 190, 72, color, fill),
                _text(cx, 506, tag, 11.5, color, bold=True, anchor="middle", width=180),
                _text(cx, 525, title, 10, anchor="middle", width=180),
                _text(cx, 543, detail, 10, MUTED, anchor="middle", width=180),
            )
        )
        if first.device_tag == "-G1":
            parts += [
                _line(cx - 30, 558, cx - 30, 586, RED, 2), _line(cx - 30, 586, 1040, 586, RED, 2), _text(1046, 590, "+24 V", 9.5, RED, bold=True),
                _line(cx - 50, 558, cx - 50, 606, "#2563eb", 2), _line(cx - 50, 606, 1040, 606, "#2563eb", 2), _text(1046, 610, "0 V", 9.5, "#2563eb", bold=True),
            ]
    facts = [
        ("Connected / demand", f"{summary.total_connected_kw:g} / {summary.total_demand_kw:g} kW"),
        ("Short-circuit rating", icu_label(summary.panel_sccr_ka)),
        ("Heat loss", f"{summary.total_heat_loss_w:g} W"),
        ("Enclosure", summary.enclosure_part),
        ("Size", summary.enclosure_size_mm),
        ("Transformer", summary.transformer_part or "not required"),
    ]
    parts += [_box(650, 58, 440, 164, "#cbd5e1", "#f8fafc", 1.2), _text(664, 80, "PANEL DATA", 11, bold=True)]
    for i, (name, value) in enumerate(facts):
        parts += [_text(664, 102 + i * 21, name, 9.5, MUTED), _text(800, 102 + i * 21, value, 9.5, width=280)]
    return parts


def _load_symbol(calc: LoadCalculationResult) -> tuple[str, str, str, str]:
    """Device name, fill, stroke and symbol of the consumer."""
    drive = ("#f0fdf4", GREEN)
    contactor = ("#fffbeb", AMBER)
    motor = "M 3~" if calc.phases == 3 or calc.drive_part else "M 1~"
    return {
        "motor_inv": ("INVERTER", *drive, motor),
        "servo": ("SERVO DRIVE", *drive, motor),
        "motor_dol": ("CONTACTOR + THR", *contactor, motor),
        "heater": ("SSR / CONTACTOR", *contactor, "E"),
    }[calc.load_type]


def _drives_sheet(chunk: list[LoadCalculationResult], summary: PowerSummary) -> list[str]:
    """Up to four branch circuits. Loads behind -T1 or behind the safety contactors hang on busbars of their own."""
    groups = {g.source_tag: g for g in summary.safety_groups}
    wanted = {(c.source_tag, bool(c.safety_tags)) for c in chunk} or {("-Q0", False)}
    buses = [key for key in (("-Q0", False), ("-Q0", True), ("-T1", False), ("-T1", True)) if key in wanted]
    pitch = 15 if len(buses) <= 2 else 9
    parts: list[str] = []
    bus_lines: dict[tuple[str, bool], list[tuple[str, float]]] = {}
    top = 56.0
    for key in buses:
        source, switched = key
        phases, volts = (summary.transformer_phases, SECONDARY_V) if source == "-T1" else (summary.phases, summary.system_voltage_v)
        names = _line_names(phases)
        bus_lines[key] = [(name, top + i * pitch) for i, name in enumerate(names)]
        parts.append(_text(990, top + 4, f"{'-T1 ' if source == '-T1' else ''}{volts} V", 8.5, MUTED, width=126))
        if switched:
            parts.append(_text(990, top + 14, f"via {_contactors_label(groups[source].switch_tags)}", 8.5, MUTED, width=126))
        for name, y in bus_lines[key]:
            parts += [_line(70, y, 982, y, LINE_COLORS[name], 1.6), _text(50, y + 3, name, 8.5, LINE_COLORS[name], bold=True)]
        top += len(names) * pitch + pitch * 0.6
    if not chunk:
        return parts + [_text(580, 340, "No power loads", 14, "#64748b", anchor="middle")]

    column = 1020 / LOADS_PER_SHEET
    for index, calc in enumerate(chunk):
        cx = 65 + index * column + column / 2
        taps = bus_lines[calc.source_tag, bool(calc.safety_tags)]
        taps = taps if calc.phases == 3 else taps[:2]
        spread = [cx + (i - (len(taps) - 1) / 2) * 18 for i in range(len(taps))]
        for x, (name, y) in zip(spread, taps):
            color = LINE_COLORS[name]
            parts += [_dot(x, y, color), _line(x, y, x, 190, color, 1.4), _line(x, 246, x, 300, color, 1.4)]
        outputs = [name for name, _ in field_conductors(calc.load_type, calc.phases)]
        for i, name in enumerate(outputs):
            x = cx + (i - (len(outputs) - 1) / 2) * 18
            color = LINE_COLORS["PE"] if name == "PE" else INK
            parts += [_line(x, 400, x, 452, color, 1.4, name == "PE"), _line(x, 474, x, 512, color, 1.4, name == "PE")]
        name, fill, stroke, symbol = _load_symbol(calc)
        device_part = calc.drive_part or calc.contactor_part or "-"
        count = f" ×{calc.quantity}" if calc.quantity > 1 else ""
        cable = f"{wire_label(calc.wire_sq, calc.wire_parallel)} ({calc.wire_awg})"
        parts += [
            _device(
                calc.breaker_tag, f"{calc.name}: breaker {calc.breaker_part}, {calc.breaker_rating_a} A, Icu {icu_label(calc.breaker_icu_ka)}",
                _box(cx - 62, 190, 124, 56, BLUE, "#eff6ff"),
                _text(cx, 206, calc.breaker_tag, 9.5, BLUE, bold=True, anchor="middle", width=118),
                _text(cx, 221, f"{calc.breaker_rating_a} A", 9.5, anchor="middle"),
                _text(cx, 236, calc.breaker_part, 8.5, MUTED, anchor="middle", width=118),
            ),
            _device(
                calc.switch_tag or "", f"{calc.name}: {device_part}, {calc.rated_current_a} A{f', coil switched by {calc.relay_tag}' if calc.relay_tag else ''}, macro {calc.eplan_macro}",
                _box(cx - 92, 300, 184, 100, stroke, fill),
                _text(cx, 317, f"{calc.switch_tag}", 9.5, stroke, bold=True, anchor="middle", width=176),
                _text(cx, 333, name, 9, anchor="middle"),
                _text(cx, 348, device_part, 8.5, anchor="middle", width=176),
                _text(cx, 364, f"In {calc.rated_current_a} A, {cable}", 8.5, MUTED, anchor="middle", width=176),
                _text(cx, 379, f"dU {calc.voltage_drop_pct}%, loss {calc.heat_loss_w:g} W", 8.5, MUTED, anchor="middle", width=176),
                _text(cx, 394, calc.eplan_macro.replace("\\", "/").rsplit("/", 1)[-1], 8, BLUE, anchor="middle", width=176),
            ),
            _box(cx - 48, 452, 96, 22, MUTED, "#f1f5f9", 1.2),
            _text(cx, 467, "-X1 " + "/".join(outputs), 8.5, anchor="middle", width=92),
            _device(
                calc.iec_device_tag, f"{calc.tag} {calc.name}. {calc.formula_trace}",
                f'<circle cx="{cx:g}" cy="538" r="26" fill="#ffffff" stroke="{INK}" stroke-width="2"/>',
                _text(cx, 542, symbol, 11.5, bold=True, anchor="middle"),
                _text(cx, 582, f"{calc.iec_device_tag}{count}", 9.5, BLUE, bold=True, anchor="middle", width=240),
                _text(cx, 598, calc.tag, 9.5, bold=True, anchor="middle", width=240),
                _text(cx, 614, calc.name, 9, MUTED, anchor="middle", width=240),
            ),
        ]
    return parts


def _safety_sheet(project: Project, calc: LoadCalculationResult | None, groups: list[SafetyGroup]) -> list[str]:
    parts = [
        _line(80, 95, 1080, 95, RED, 2), _text(46, 99, "+24 V", 9.5, RED, bold=True),
        _line(80, 565, 1080, 565, "#2563eb", 2), _text(46, 569, "0 V", 9.5, "#2563eb", bold=True),
    ]
    if calc is None:
        return parts + [
            _box(270, 250, 620, 110, RED, "#fef2f2"),
            _text(580, 298, "No safety circuit in the design", 15, "#b91c1c", bold=True, anchor="middle"),
            _text(580, 328, "Add a safety circuit unit (IEC 60204-1, ISO 13849-1).", 11, "#7f1d1d", anchor="middle"),
        ]
    load = next(load for load in project.loads if load.id == calc.unit_id)
    level = load.safety_level or "PLd"
    contactors = expand_tag(calc.switch_tag or "")
    channels = 1 if level == "PLc" else 2
    group_of = {tag: group for group in groups for tag in group.switch_tags}
    loop_xs = [210, 270][:channels]
    parts.append(
        _device(
            "-S_EMG", f"{load.quantity} emergency stop station(s), {channels} channel(s), {level}",
            *(_line(x, 95, x, 155, RED, 1.8) for x in loop_xs), _box(165, 155, 150, 62, RED, "#fef2f2"),
            _text(240, 181, f"E-STOP ×{load.quantity}", 11, "#b91c1c", bold=True, anchor="middle"),
            _text(240, 200, f"{channels} NC channel(s) in series", 8.5, "#7f1d1d", anchor="middle", width=144),
            *(_line(x, 217, x, 290, RED, 1.8) for x in loop_xs),
        )
    )
    parts.append(
        _device(
            calc.iec_device_tag, f"Safety relay for {load.name}, required {level}",
            _box(170, 290, 320, 150, AMBER, "#fffbeb", 2),
            _text(330, 318, f"{calc.iec_device_tag} SAFETY RELAY", 13, "#b45309", bold=True, anchor="middle"),
            _text(330, 342, "Inputs S11-S12" + (", S21-S22" if channels == 2 else ""), 10, anchor="middle"),
            _text(330, 362, "Reset and feedback S33-S34", 10, anchor="middle"),
            _text(330, 382, "Status contact to PLC input SAFETY_OK", 10, "#047857", anchor="middle"),
            _text(330, 412, f"Required level {level} (verify per ISO 13849-1)", 10, bold=True, anchor="middle"),
            _line(330, 440, 330, 565, "#2563eb", 1.8),
        )
    )
    # One output of the relay for each channel: it switches one contactor of every supply.
    first_x, step = 575, 140
    for channel in range(channels):
        y = 330 + channel * 26
        members = [first_x + index * step for index in range(len(contactors)) if index % channels == channel]
        parts += [_line(490, y, members[-1], y, RED, 1.8), _text(496, y - 5, f"OUT {channel + 1}", 8, MUTED)]
        parts += [_line(x, y, x, 410, RED, 1.8) for x in members] + [_dot(x, y, RED) for x in members[:-1]]
    for index, tag in enumerate(contactors):
        x = first_x + index * step
        group = group_of.get(tag)
        part = group.contactor_part if group else calc.contactor_part or ""
        use = f"{group.voltage_v} V motors and drives" if group else "main contacts free"
        parts.append(
            _device(
                tag, f"Safety contactor {part}, {use}",
                _box(x - 64, 410, 128, 72, BLUE, "#eff6ff"),
                _text(x, 432, tag, 12, BLUE, bold=True, anchor="middle"), _text(x, 450, part, 9, anchor="middle", width=122),
                _text(x, 468, use, 8, MUTED, anchor="middle", width=124),
                _line(x, 482, x, 565, "#2563eb", 1.8),
            )
        )
    if groups:
        parts.append(_text(first_x - 64, 590, "Main contacts: see the last page of SH-03", 9, MUTED))
    feedback = " + ".join(f"{tag} NC" for tag in contactors)
    parts += [
        _box(560, 155, 440, 70, GREEN, "#f0fdf4"), _text(780, 181, "CONTACTOR FEEDBACK (EDM)", 11, "#047857", bold=True, anchor="middle"),
        _text(780, 203, f"{feedback} + reset button to S34", 9.5, anchor="middle", width=430),
        f'<path d="M 560 190 L 430 190 L 430 290" fill="none" stroke="{GREEN}" stroke-width="1.5" stroke-dasharray="5,3"/>',
    ]
    return parts


def _main_contacts_sheet(summary: PowerSummary, calcs: list[LoadCalculationResult]) -> list[str]:
    """Main contacts of the safety contactors between each supply and the breakers of its motors and drives."""
    parts = [_text(64, 66, "MAIN CONTACTS OF THE SAFETY CONTACTORS", 12, bold=True)]
    for index, group in enumerate(summary.safety_groups):
        cx = 300 + index * 540
        names = _line_names(group.phases)
        xs = [cx + (i - (len(names) - 1) / 2) * 40 for i in range(len(names))]
        behind_t1 = group.source_tag == "-T1"
        ahead = next((c.breaker_tag for c in summary.supply_circuits if c.device_tag == SECONDARY_BUSBAR), "") if behind_t1 else "-Q0"
        wire = f"{wire_label(group.wire_sq, group.wire_parallel)} ({group.wire_awg})"
        fed = [c for c in calcs if c.safety_tags and c.source_tag == group.source_tag]
        step = min(92.0, 290.0 / len(group.switch_tags))
        height = min(52.0, step - 14)
        y_out = 134 + step * len(group.switch_tags)
        parts += [
            _text(cx, 92, f"{group.voltage_v} V busbar behind {ahead}", 10.5, bold=True, anchor="middle"),
            _text(cx, 108, f"{group.current_a:g} A, {wire}", 9.5, MUTED, anchor="middle"),
        ]
        for i, (name, x) in enumerate(zip(names, xs)):
            color, y_bus = LINE_COLORS[name], y_out + 12 + i * 12
            parts += [_text(x + 5, 128, name, 8.5, color, bold=True), _line(x, 116, x, y_bus, color, 1.8), _dot(x, y_bus, color)]
            parts += [_line(cx - 200, y_bus, cx + 200, y_bus, color, 1.8), _text(cx + 206, y_bus + 3, name, 8.5, color, bold=True)]
        for number, tag in enumerate(group.switch_tags):
            y = 134 + number * step
            parts.append(
                _device(
                    tag, f"Safety contactor {group.contactor_part}, {group.contactor_rating_a:g} A, main contacts, {wire}",
                    _box(cx - 78, y, 156, height, BLUE, "#eff6ff"),
                    *(
                        part for name, x in zip(names, xs)
                        for part in (_line(x, y, x, y + height * 0.3, LINE_COLORS[name], 1.8), _line(x - 9, y + height * 0.3, x, y + height * 0.72, INK, 1.8), _line(x, y + height * 0.72, x, y + height, LINE_COLORS[name], 1.8))
                    ),
                    _text(cx + 88, y + height / 2 - 2, tag, 11.5, BLUE, bold=True), _text(cx + 88, y + height / 2 + 12, group.contactor_part, 9, MUTED, width=170),
                )
            )
        shown = [f"{c.breaker_tag}  {c.tag}" for c in fed]
        rows = 7
        if len(shown) > rows * 2:
            shown = [*shown[:rows * 2 - 1], f"+ {len(shown) - rows * 2 + 1} more, see SH-02"]
        parts.append(_text(cx - 200, y_out + 56, "To the breakers of:", 9, MUTED))
        parts += [_text(cx - 200 + (i // rows) * 205, y_out + 72 + (i % rows) * 15, text, 9, width=200) for i, text in enumerate(shown)]
    return parts


def _plc_sheet(modules: list[PlcModule], inputs: list[PlcChannel], outputs: list[PlcChannel]) -> list[str]:
    cpu = next(m for m in modules if m.module_type == "CPU")
    parts = [_text(64, 66, f"PLC -A1: {cpu.manufacturer} {cpu.part_number}, {len(modules)} modules", 11, bold=True)]
    columns = [(64, inputs, "INPUTS", BLUE, "#eff6ff"), (590, outputs, "OUTPUTS", GREEN, "#f0fdf4")]
    for left, channels, title, color, fill in columns:
        parts += [_box(left, 80, 250, 545, color, fill), _text(left + 125, 100, title, 11, color, bold=True, anchor="middle")]
        for index, ch in enumerate(channels):
            y = 128 + index * 41
            parts.append(
                _device(
                    ch.plc_address, f"{ch.io_type} {ch.plc_address}: {ch.signal_name}, {ch.terminal_tag}, wire {ch.wire_number}",
                    _text(left + 10, y + 1, ch.plc_address, 9.5, bold=True, width=150),
                    _text(left + 10, y + 14, f"slot {ch.slot}, wire {ch.wire_number}", 8, MUTED),
                    _line(left + 250, y, left + 282, y, color, 1.4), _box(left + 282, y - 9, 62, 18, MUTED, "#f8fafc", 1),
                    _text(left + 313, y + 3, ch.terminal_tag, 8.5, anchor="middle"),
                    _text(left + 352, y - 1, f"{ch.relay_tag} → {ch.unit_tag}" if ch.relay_tag else ch.unit_tag, 8.5, bold=True, width=165),
                    _text(left + 352, y + 11, ch.signal_name, 8.5, MUTED, width=165),
                )
            )
    return parts


def _paged(code: str, index: int, count: int) -> str:
    """SH-02 for a single page, else SH-02A, SH-02B, ... SH-02Z, SH-02AA."""
    if count == 1:
        return code
    letters = ""
    number = index + 1
    while number:
        number, rest = divmod(number - 1, 26)
        letters = chr(65 + rest) + letters
    return code + letters


def synthesize_schematics(
    project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult],
    modules: list[PlcModule], channels: list[PlcChannel], tenant_name: str,
) -> list[SchematicSheet]:
    """Every power load, safety circuit and PLC channel appears on a sheet."""
    power = [c for c in calcs if c.load_type in POWER_LOADS]
    power_pages = [power[i:i + LOADS_PER_SHEET] for i in range(0, len(power), LOADS_PER_SHEET)] or [[]]
    safety: list[LoadCalculationResult | None] = [c for c in calcs if c.load_type == "safety_circuit"] or [None]
    inputs = [c for c in channels if c.io_type in ("DI", "AI")]
    outputs = [c for c in channels if c.io_type in ("DO", "AO")]
    plc_pages = math.ceil(max(len(inputs), len(outputs)) / CHANNELS_PER_SHEET)

    safety_pages = len(safety) + bool(summary.safety_groups)
    frame = _Frame(project, tenant_name, 1 + len(power_pages) + safety_pages + plc_pages)
    frame.add("SH-01", "Main Power Distribution", _power_sheet(summary))
    for i, chunk in enumerate(power_pages):
        frame.add(_paged("SH-02", i, len(power_pages)), f"Power Circuits ({i + 1}/{len(power_pages)})", _drives_sheet(chunk, summary))
    for i, calc in enumerate(safety):
        frame.add(_paged("SH-03", i, safety_pages), "Safety Circuit", _safety_sheet(project, calc, summary.safety_groups))
    if summary.safety_groups:
        frame.add(_paged("SH-03", len(safety), safety_pages), "Safety Contactors", _main_contacts_sheet(summary, calcs))
    for i in range(plc_pages):
        page = slice(i * CHANNELS_PER_SHEET, (i + 1) * CHANNELS_PER_SHEET)
        frame.add(_paged("SH-04", i, plc_pages), f"PLC I/O Wiring ({i + 1}/{plc_pages})", _plc_sheet(modules, inputs[page], outputs[page]))
    return frame.sheets


# -- DXF -------------------------------------------------------------------------


def export_dxf(project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult], status: str = "") -> str:
    """Power circuits as A3 frames side by side in model space (AutoCAD R12)."""
    dxf = DxfDrawing()
    power = [c for c in calcs if c.load_type in POWER_LOADS]
    pages = [power[i:i + 5] for i in range(0, len(power), 5)] or [[]]
    for page, chunk in enumerate(pages):
        left = page * 450.0
        dxf.rect(left, 0, 420, 297, "BORDER")
        dxf.rect(left + 10, 10, 400, 277, "BORDER")
        dxf.rect(left + 10, 10, 400, 22, "TITLEBLOCK")
        dxf.text(left + 15, 24, f"{project.id} {project.name} | {page + 1:02d}/{len(pages):02d} | {project.settings.standard_profile} | {project.settings.power_system}", 3.5)
        dxf.text(left + 15, 4, status, 2.8)
        dxf.text(left + 15, 15, f"-Q0 {summary.main_breaker_part} | -G1 {summary.smps_selected_part} | -T1 {summary.transformer_part or 'none'}", 2.8)
        dxf.line(left + 25, 245, left + 395, 245, "POWER_BUS")
        dxf.text(left + 25, 248, "/".join(_line_names(summary.phases)) + f" {summary.system_voltage_v} V", 3.0)
        if page == 0:
            dxf.rect(left + 325, 255, 60, 18)
            dxf.text(left + 328, 262, f"-Q0 {summary.main_breaker_rating_a}A", 3.0)
            dxf.line(left + 355, 255, left + 355, 245, "POWER_BUS")
        for index, calc in enumerate(chunk):
            x = left + 60.0 + index * 72.0
            dxf.line(x, 245, x, 215)
            path = [f"-T1 {SECONDARY_V} V"] if calc.source_tag == "-T1" else []
            path += [_contactors_label(calc.safety_tags)] if calc.safety_tags else []
            for line, text in enumerate(path):
                dxf.text(x + 2, 236 - line * 5, f"via {text}", 2.4)
            dxf.rect(x - 30, 192, 60, 23)
            dxf.text(x - 28, 207, calc.breaker_tag, 2.8)
            dxf.text(x - 28, 197, f"{calc.breaker_rating_a}A {calc.breaker_part}"[:34], 2.0)
            dxf.line(x, 192, x, 165)
            dxf.rect(x - 32, 128, 64, 37)
            dxf.text(x - 30, 157, calc.switch_tag or "", 2.8)
            dxf.text(x - 30, 149, (calc.drive_part or calc.contactor_part or "-")[:32], 2.1)
            dxf.text(x - 30, 141, f"In {calc.rated_current_a}A", 2.4)
            dxf.text(x - 30, 133, wire_label(calc.wire_sq, calc.wire_parallel).replace("×", "x"), 2.4)
            dxf.line(x, 128, x, 95)
            dxf.circle(x, 82, 13)
            dxf.text(x - 8, 80, _load_symbol(calc)[3], 3.5)
            dxf.text(x - 30, 62, f"{calc.iec_device_tag} {calc.tag}", 2.8)
            dxf.text(x - 30, 55, calc.name[:28], 2.4)
    return dxf.render()
