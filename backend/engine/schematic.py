"""Schematic sheets as SVG and DXF, and the terminal strips -X1 and -X2."""

from __future__ import annotations

import html
import math
import unicodedata

from backend.catalog import icu_label, voltage_matches, wire_label
from backend.engine.calculator import POWER_LOADS, SECONDARY_V
from backend.engine.devices import expand_tag, field_conductors
from backend.engine.dxf import DxfDrawing
from backend.models import (
    LoadCalculationResult,
    PlcChannel,
    PlcModule,
    PowerSummary,
    Project,
    SchematicSheet,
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


def build_terminals(calcs: list[LoadCalculationResult], channels: list[PlcChannel]) -> list[TerminalRow]:
    """Power strip -X1 with every conductor of every unit, and control strip -X2 with every PLC channel."""
    rows: list[TerminalRow] = []
    for calc in calcs:
        if calc.load_type not in POWER_LOADS:
            continue
        units = expand_tag(calc.iec_device_tag)
        switches = expand_tag(calc.switch_tag or "")
        for number, (unit, switch) in enumerate(zip(units, switches), start=1):
            suffix = f" #{number}" if len(units) > 1 else ""
            for conductor, color in field_conductors(calc.load_type, calc.phases):
                position = len(rows) + 1
                rows.append(
                    TerminalRow(
                        strip="-X1", terminal_no=position, wire_number=f"P{position:03d}-{conductor}", wire_sq=calc.wire_sq,
                        wire_color=color, from_device=f"{switch}:{conductor}", to_device=f"{unit} ({calc.tag}{suffix})",
                        signal=f"{calc.name}{suffix} {conductor}",
                    )
                )
    for position, ch in enumerate(channels, start=1):
        digital = ch.io_type in ("DI", "DO")
        rows.append(
            TerminalRow(
                strip="-X2", terminal_no=position, wire_number=ch.wire_number,
                wire_sq=DC_WIRE_SQ if digital else ANALOG_WIRE_SQ, wire_color="BU" if digital else "WH (shielded)",
                from_device=f"-A1.{ch.slot} ({ch.plc_address})", to_device=ch.unit_tag, signal=ch.signal_name,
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


def _behind_transformer(calc: LoadCalculationResult, summary: PowerSummary) -> bool:
    return summary.transformer_kva > 0 and voltage_matches(SECONDARY_V, (calc.voltage_v, calc.voltage_v))


# -- sheets ----------------------------------------------------------------------


def _power_sheet(summary: PowerSummary) -> list[str]:
    lines = _line_names(summary.phases)
    cable = f"{wire_label(summary.main_wire_sq, summary.main_wire_parallel)} ({summary.main_wire_awg})"
    parts = [
        _text(64, 66, f"INCOMING {summary.phases}P {summary.system_voltage_v} V 60 Hz", 12, bold=True),
        _text(64, 84, f"Cable {cable}, demand {summary.total_demand_current_a:g} A, Ik {summary.ik3_main_ka:g} kA", 10, MUTED),
    ]
    xs = {name: 110 + i * 26 for i, name in enumerate([*lines, "PE"])}
    bus_y = {name: 330 + i * 24 for i, name in enumerate([*lines, "PE"])}
    for name, x in xs.items():
        color, dashed = LINE_COLORS[name], name == "PE"
        parts.append(_text(x, 108, name, 9, color, bold=True, anchor="middle"))
        if dashed:
            parts.append(_line(x, 114, x, bus_y[name], color, 1.8, True))
        else:
            parts += [_line(x, 114, x, 200, color, 1.8), _line(x, 270, x, bus_y[name], color, 1.8)]
        parts += [_dot(x, bus_y[name], color), _line(x, bus_y[name], 1080, bus_y[name], color, 1.8, dashed), _text(1086, bus_y[name] + 4, name, 9.5, color, bold=True)]
    x_last = xs[lines[-1]]
    parts.append(
        _device(
            "-Q0", f"Main breaker {summary.main_breaker_part}, {summary.main_breaker_rating_a} A, Icu {icu_label(summary.main_breaker_icu_ka)}",
            _box(94, 200, x_last - 78, 70, BLUE, "#eff6ff"),
            *(_line(xs[n], 200, xs[n] - 8, 248, BLUE, 2) for n in lines),
            _line(98, 226, x_last - 2, 226, BLUE, 1, True),
        )
    )
    label_x = xs["PE"] + 14
    parts += [
        _text(label_x, 218, "-Q0 MAIN BREAKER", 11.5, BLUE, bold=True),
        _text(label_x, 235, summary.main_breaker_part, 10),
        _text(label_x, 251, f"{summary.main_breaker_rating_a} A, Icu {icu_label(summary.main_breaker_icu_ka)}", 10, MUTED),
    ]

    def tap(x: float, names: list[str], y_end: float) -> list[str]:
        return [p for i, n in enumerate(names) for p in (_dot(x + i * 16, bus_y[n], LINE_COLORS[n]), _line(x + i * 16, bus_y[n], x + i * 16, y_end, LINE_COLORS[n]))]

    parts += tap(240, lines, 465)
    parts.append(
        _device(
            "-F0", "Type 2 surge protector VAL-MS 320/3+1, 40 kA", _box(225, 465, 86, 60, AMBER, "#fffbeb"),
            _text(268, 490, "-F0 SPD", 11, "#b45309", bold=True, anchor="middle"), _text(268, 508, "Type 2, 40 kA", 9, MUTED, anchor="middle"),
            _line(268, 525, 268, 566, LINE_COLORS["PE"], 1.8, True), _line(254, 566, 282, 566, LINE_COLORS["PE"], 2), _line(260, 572, 276, 572, LINE_COLORS["PE"], 1.5),
        )
    )
    smps_names = lines if summary.smps_on_mains and summary.system_voltage_v >= 380 else lines[:2]
    if summary.transformer_part:
        names = lines if summary.transformer_phases == 3 else lines[:2]
        parts += tap(420, names, 440)
        parts.append(_device("-QT1", "Primary breaker of the step-down transformer", _box(404, 440, 66, 30, BLUE, "#eff6ff"), _text(437, 459, "-QT1", 10, BLUE, bold=True, anchor="middle")))
        parts.append(_line(437, 470, 437, 490, INK))
        parts.append(
            _device(
                "-T1", f"Step-down transformer {summary.transformer_part}, {summary.transformer_kva:g} kVA, {summary.system_voltage_v}/{SECONDARY_V} V",
                _box(382, 490, 180, 92, BLUE, "#eff6ff"),
                f'<circle cx="408" cy="526" r="14" fill="none" stroke="{BLUE}" stroke-width="1.6"/><circle cx="408" cy="546" r="14" fill="none" stroke="{BLUE}" stroke-width="1.6"/>',
                _text(434, 514, f"-T1 {summary.transformer_kva:g} kVA", 11, BLUE, bold=True, width=122),
                _text(434, 532, f"{summary.system_voltage_v}/{SECONDARY_V} V, {summary.transformer_phases}P", 9.5, width=122),
                _text(434, 550, summary.transformer_part, 9, MUTED, width=122),
            )
        )
        parts += [_line(562, 536, 620, 536, INK, 1.8), _text(566, 604, f"{SECONDARY_V} V loads: see SH-02", 9, MUTED)]
    if summary.smps_on_mains:
        parts += tap(720, smps_names, 490)
    else:
        parts += [_line(620, 536, 690, 536, INK, 1.8), _text(626, 528, f"{SECONDARY_V} V", 9, MUTED)]
    count = f"{summary.smps_count}× " if summary.smps_count > 1 else ""
    parts.append(
        _device(
            "-G1", f"DC 24 V supply {count}{summary.smps_selected_part}, {summary.smps_capacity_a:g} A, load {summary.total_dc24v_current_a:g} A",
            _box(690, 490, 190, 92, GREEN, "#f0fdf4"),
            _text(785, 514, "-G1 DC 24 V", 11.5, "#047857", bold=True, anchor="middle"),
            _text(785, 534, f"{count}{summary.smps_selected_part}", 10, anchor="middle", width=180),
            _text(785, 554, f"{summary.smps_capacity_a:g} A, load {summary.total_dc24v_current_a:g} A", 10, MUTED, anchor="middle"),
        )
    )
    parts += [
        _line(880, 514, 1040, 514, RED, 2), _text(1046, 518, "+24 V", 9.5, RED, bold=True),
        _line(880, 556, 1040, 556, "#2563eb", 2), _text(1046, 560, "0 V", 9.5, "#2563eb", bold=True),
    ]
    facts = [
        ("Connected / demand", f"{summary.total_connected_kw:g} / {summary.total_demand_kw:g} kW"),
        ("Lowest breaker Icu", icu_label(summary.panel_sccr_ka)),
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
    """Up to four branch circuits; loads behind -T1 hang on their own busbar."""
    buses = [("mains", 58, _line_names(summary.phases), f"{summary.system_voltage_v} V")]
    if any(_behind_transformer(c, summary) for c in chunk):
        buses.append(("T1", 112, _line_names(summary.transformer_phases), f"-T1 {SECONDARY_V} V"))
    parts: list[str] = []
    bus_lines: dict[str, list[tuple[str, float]]] = {}
    for key, top, names, label in buses:
        bus_lines[key] = [(name, top + i * 15) for i, name in enumerate(names)]
        parts.append(_text(1092, top + 4, label, 8.5, MUTED, anchor="end"))
        for name, y in bus_lines[key]:
            parts += [_line(70, y, 1020, y, LINE_COLORS[name], 1.6), _text(50, y + 3, name, 8.5, LINE_COLORS[name], bold=True)]
    if not chunk:
        return parts + [_text(580, 340, "No power loads", 14, "#64748b", anchor="middle")]

    column = 1020 / LOADS_PER_SHEET
    for index, calc in enumerate(chunk):
        cx = 65 + index * column + column / 2
        taps = bus_lines["T1" if _behind_transformer(calc, summary) else "mains"]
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
                calc.switch_tag or "", f"{calc.name}: {device_part}, {calc.rated_current_a} A, macro {calc.eplan_macro}",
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


def _safety_sheet(project: Project, calc: LoadCalculationResult | None) -> list[str]:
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
    channels = len(contactors)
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
    parts.append(_line(490, 350, 640 + (channels - 1) * 170, 350, RED, 1.8))
    for index, tag in enumerate(contactors):
        x = 640 + index * 170
        parts.append(
            _device(
                tag, f"Safety contactor {calc.contactor_part}, disconnects all motion loads",
                _line(x, 350, x, 410, RED, 1.8), _box(x - 65, 410, 130, 72, BLUE, "#eff6ff"),
                _text(x, 437, tag, 12, BLUE, bold=True, anchor="middle"), _text(x, 457, calc.contactor_part or "", 9, MUTED, anchor="middle", width=122),
                _line(x, 482, x, 565, "#2563eb", 1.8),
            )
        )
    feedback = " + ".join(f"{tag} NC" for tag in contactors)
    parts += [
        _box(560, 155, 330, 70, GREEN, "#f0fdf4"), _text(725, 181, "CONTACTOR FEEDBACK (EDM)", 11, "#047857", bold=True, anchor="middle"),
        _text(725, 203, f"{feedback} + reset button to S34", 9.5, anchor="middle", width=320),
        f'<path d="M 560 190 L 430 190 L 430 290" fill="none" stroke="{GREEN}" stroke-width="1.5" stroke-dasharray="5,3"/>',
    ]
    return parts


def _plc_sheet(modules: list[PlcModule], inputs: list[PlcChannel], outputs: list[PlcChannel]) -> list[str]:
    parts = [_text(64, 66, f"PLC -A1: {modules[1].manufacturer} {modules[1].part_number}, {len(modules)} modules", 11, bold=True)]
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
                    _text(left + 352, y - 1, ch.unit_tag, 8.5, bold=True, width=150),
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

    frame = _Frame(project, tenant_name, 1 + len(power_pages) + len(safety) + plc_pages)
    frame.add("SH-01", "Main Power Distribution", _power_sheet(summary))
    for i, chunk in enumerate(power_pages):
        frame.add(_paged("SH-02", i, len(power_pages)), f"Power Circuits ({i + 1}/{len(power_pages)})", _drives_sheet(chunk, summary))
    for i, calc in enumerate(safety):
        frame.add(_paged("SH-03", i, len(safety)), "Safety Circuit", _safety_sheet(project, calc))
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
            if _behind_transformer(calc, summary):
                dxf.text(x + 2, 228, f"via -T1 {SECONDARY_V} V", 2.4)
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
