"""Auto-paginated multi-sheet IEC 61082 SVG schematic synthesizer, terminal strip builder, and multi-sheet AutoCAD DXF exporter."""

from __future__ import annotations

import html
import math
from dataclasses import dataclass

from backend.catalog import SPD_BY_PHASES
from backend.engine.dxf import DxfDrawing
from backend.models import (
    LoadCalculationResult,
    PlcChannel,
    PlcModule,
    PowerSummary,
    Project,
    SchematicSheet,
    SupplyCircuit,
    TerminalRow,
)


POWER_LOAD_TYPES = ("motor_dol", "motor_inv", "servo", "heater")


@dataclass(frozen=True)
class Circuit:
    """One physical branch circuit: a load with quantity N yields N of these."""

    calc: LoadCalculationResult
    tag: str
    name: str
    breaker: str
    device: str  # field device, e.g. -M3
    contactor: str = ""
    overload: str = ""
    drive: str = ""

    @property
    def switching_tag(self) -> str:
        return self.drive or " / ".join(t for t in (self.contactor, self.overload) if t)

    @property
    def supply_lines(self) -> int:
        return 3 if self.calc.phases == 3 else 2

    @property
    def output_cores(self) -> list[tuple[str, str]]:
        """Conductors that leave the panel towards the field device (always including PE)."""
        if self.calc.phases == 3 or self.drive:
            return [("U", "BK"), ("V", "BR"), ("W", "GY"), ("PE", "GN/YE")]
        return [("L", "BK"), ("N", "BU"), ("PE", "GN/YE")]


def _ka(value: float) -> str:
    """Breaking capacity or SCCR; 0 means that no part could be selected or no value is known."""
    return f"{value:g}kA" if value > 0 else "TBD"


def expand_circuits(calcs: list[LoadCalculationResult]) -> list[Circuit]:
    circuits: list[Circuit] = []
    for c in calcs:
        if c.load_type not in POWER_LOAD_TYPES:
            continue
        for i in range(c.quantity):
            suffix = f"_{i + 1:02d}" if c.quantity > 1 else ""
            circuits.append(
                Circuit(
                    calc=c,
                    tag=f"{c.tag}{suffix}",
                    name=f"{c.name} #{i + 1}" if c.quantity > 1 else c.name,
                    breaker=c.breaker_tags[i],
                    device=c.device_tags[i],
                    contactor=c.contactor_tags[i] if c.contactor_tags else "",
                    overload=c.overload_tags[i] if c.overload_tags else "",
                    drive=c.drive_tags[i] if c.drive_tags else "",
                )
            )
    return circuits


def page_suffix(idx: int, total: int) -> str:
    """'' for a single page, otherwise A, B, ... Z, AA, AB, ..."""
    if total == 1:
        return ""
    out, n = "", idx + 1
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def _tag_span(tags: list[str]) -> str:
    return tags[0] if len(tags) == 1 else f"{tags[0]}..{tags[-1].lstrip('-')}"


def assign_relays(channels: list[PlcChannel], calcs: list[LoadCalculationResult]) -> None:
    """Name the interposing relay behind each PLC output that switches a contactor coil or a solenoid."""
    relays: dict[tuple[str, str], str] = {}
    for c in calcs:
        role = {"motor_dol": "RUN", "solenoid_group": "VALVE"}.get(c.load_type)
        for i, relay in enumerate(c.relay_tags if role else [], start=1):
            unit = c.tag if role == "RUN" and c.quantity == 1 else f"{c.tag}_{i:02d}"
            relays[unit, role or ""] = relay
    for ch in channels:
        ch.relay_tag = relays.get((ch.unit_tag, ch.role), "") if ch.io_type == "DO" else ""


def build_terminals(
    calcs: list[LoadCalculationResult],
    plc_channels: list[PlcChannel],
    supply: list[SupplyCircuit],
) -> list[TerminalRow]:
    """Build synchronized power (-X1) and control/IO (-X2) terminal strips."""
    rows: list[TerminalRow] = []
    t1 = 1
    for ct in expand_circuits(calcs):
        for core, color in ct.output_cores:
            rows.append(
                TerminalRow(
                    strip="-X1",
                    terminal_no=t1,
                    wire_number=f"P{t1:03d}-{core}",
                    wire_sq=ct.calc.wire_sq,
                    wire_color=color,
                    from_device="PE BAR" if core == "PE" else (ct.drive or ct.overload or ct.contactor or ct.breaker),
                    to_device=f"{ct.device} ({ct.tag})",
                    signal=f"{ct.name} {core}",
                )
            )
            t1 += 1

    for sc in supply:
        if not sc.field:
            continue
        for core, color in (("L", "BK"), ("N", "BU"), ("PE", "GN/YE")):
            rows.append(
                TerminalRow(
                    strip="-X1",
                    terminal_no=t1,
                    wire_number=f"P{t1:03d}-{core}",
                    wire_sq=sc.wire_sq,
                    wire_color=color,
                    from_device="PE BAR" if core == "PE" else sc.breaker_tag,
                    to_device=sc.device_tag,
                    signal=f"{sc.name} {core}",
                )
            )
            t1 += 1

    for idx, ch in enumerate(plc_channels, start=1):
        color = "BU" if ch.io_type in ("DI", "DO") else "WH/SHIELD"
        sq = 0.75 if ch.io_type in ("DI", "DO") else 0.5
        rows.append(
            TerminalRow(
                strip="-X2",
                terminal_no=idx,
                wire_number=ch.wire_number,
                wire_sq=sq,
                wire_color=color,
                from_device=f"PLC Slot {ch.slot} ({ch.plc_address})" + (f" / {ch.relay_tag}" if ch.relay_tag else ""),
                to_device=f"{ch.unit_tag}",
                signal=ch.signal_name,
            )
        )
    return rows


def _svg_frame(
    project: Project,
    tenant_name: str,
    sheet_no: int,
    total_sheets: int,
    code: str,
    title: str,
    body: str,
) -> str:
    """Wrap schematic elements inside an IEC 61082 A3 landscape title-block SVG frame."""
    esc = html.escape
    cols = "".join(
        f'<line x1="{40 + i * 135}" y1="20" x2="{40 + i * 135}" y2="38" stroke="#cbd5e1" stroke-width="1"/>'
        f'<text x="{40 + i * 135 + 67}" y="33" text-anchor="middle" font-size="10" fill="#64748b" font-family="monospace">{i + 1}</text>'
        for i in range(8)
    )
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1160 720" class="schematic-svg">
  <rect x="20" y="20" width="1120" height="680" fill="#ffffff" stroke="#1e293b" stroke-width="1.5"/>
  <rect x="40" y="38" width="1080" height="596" fill="#fcfdff" stroke="#94a3b8" stroke-width="0.9"/>
  {cols}
  {body}
  <g transform="translate(40, 634)">
    <rect x="0" y="0" width="1080" height="54" fill="#f8fafc" stroke="#1e293b" stroke-width="1.2"/>
    <line x1="295" y1="0" x2="295" y2="54" stroke="#1e293b" stroke-width="1"/>
    <line x1="650" y1="0" x2="650" y2="54" stroke="#1e293b" stroke-width="1"/>
    <line x1="875" y1="0" x2="875" y2="54" stroke="#1e293b" stroke-width="1"/>
    <line x1="985" y1="0" x2="985" y2="54" stroke="#1e293b" stroke-width="1"/>
    <text x="12" y="17" font-size="8.5" font-weight="700" fill="#475569" font-family="monospace">{esc(tenant_name[:38])}</text>
    <text x="12" y="39" font-size="12.5" font-weight="700" fill="#0f172a" font-family="sans-serif">{esc(project.name[:34])}</text>
    <text x="307" y="17" font-size="8.5" fill="#64748b" font-family="sans-serif">SHEET TITLE ({esc(code)})</text>
    <text x="307" y="39" font-size="12.5" font-weight="700" fill="#1d4ed8" font-family="sans-serif">{esc(title)}</text>
    <text x="662" y="17" font-size="8.5" fill="#64748b" font-family="sans-serif">STANDARD / POWER</text>
    <text x="662" y="38" font-size="10.5" fill="#0f172a" font-family="monospace">{esc(project.settings.standard_profile)} | {esc(project.settings.power_system)}</text>
    <text x="887" y="17" font-size="8.5" fill="#64748b" font-family="sans-serif">VENDOR / PLC</text>
    <text x="887" y="37" font-size="9.5" fill="#0f172a" font-family="monospace">{esc(project.settings.preferred_vendor.split()[0])} / {esc(project.settings.plc_vendor.split()[0])}</text>
    <text x="998" y="17" font-size="8.5" fill="#64748b" font-family="sans-serif">SHEET</text>
    <text x="998" y="39" font-size="13.5" font-weight="700" fill="#0f172a" font-family="monospace">{sheet_no:02d} / {total_sheets:02d}</text>
  </g>
</svg>'''


def _sheet_power(project: Project, tenant_name: str, summary: PowerSummary, total_sheets: int) -> str:
    esc = html.escape
    wire_txt = f"{summary.main_wire_sq} SQ ({summary.main_wire_awg})" if project.settings.standard_profile == "UL 508A" else f"{summary.main_wire_sq} SQ"
    parts = [
        f'<text x="72" y="84" font-size="12" font-weight="700" fill="#0f172a" font-family="monospace">INCOMING {summary.phases}P {summary.system_voltage_v}V 60Hz | SCCR: {_ka(summary.panel_sccr_ka)}</text>',
        f'<text x="72" y="102" font-size="10" fill="#475569" font-family="monospace">MAIN CABLE: {esc(wire_txt)} | DEMAND: {summary.total_demand_current_a}A</text>',
    ]
    incoming = (
        [("L1", "#1e293b"), ("L2", "#92400e"), ("L3", "#64748b"), ("PE", "#15803d")]
        if summary.phases == 3
        else [("L", "#1e293b"), ("N", "#2563eb"), ("PE", "#15803d")]
    )
    for i, (lbl, clr) in enumerate(incoming):
        x = 120 + (3 if lbl == "PE" else i) * 28
        dash = 'stroke-dasharray="6,3"' if lbl == "PE" else ""
        parts.append(f'<line x1="{x}" y1="118" x2="{x}" y2="210" stroke="{clr}" stroke-width="2" {dash}/>')
        parts.append(f'<text x="{x}" y="113" text-anchor="middle" font-size="9" font-family="monospace" fill="{clr}">{lbl}</text>')

    # Main MCCB -Q0
    parts.append(f'''
    <g class="sch-device" data-device="-Q0" data-desc="Main MCCB {esc(summary.main_breaker_part)} ({summary.main_breaker_rating_a}AT / Icu {_ka(summary.main_breaker_icu_ka)})">
      <rect x="98" y="210" width="110" height="78" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.8"/>
      <line x1="120" y1="210" x2="112" y2="257" stroke="#1d4ed8" stroke-width="2"/>
      <line x1="148" y1="210" x2="140" y2="257" stroke="#1d4ed8" stroke-width="2"/>
      <line x1="176" y1="210" x2="168" y2="257" stroke="#1d4ed8" stroke-width="2"/>
      <line x1="114" y1="238" x2="174" y2="238" stroke="#1d4ed8" stroke-width="1.2" stroke-dasharray="3,2"/>
      <text x="218" y="232" font-size="12" font-weight="700" fill="#1d4ed8" font-family="monospace">-Q0 (MAIN MCCB)</text>
      <text x="218" y="250" font-size="10" fill="#0f172a" font-family="monospace">{esc(summary.main_breaker_part)}</text>
      <text x="218" y="266" font-size="10" fill="#475569" font-family="monospace">{summary.main_breaker_rating_a}AT / {_ka(summary.main_breaker_icu_ka)} | {esc(wire_txt)}</text>
    </g>''')

    bus_ys = [("L1", 336, "#1e293b"), ("L2", 361, "#92400e"), ("L3", 386, "#64748b"), ("PE", 411, "#15803d")]
    if summary.phases == 1:
        bus_ys = [("L", 336, "#1e293b"), ("N", 361, "#2563eb"), ("PE", 411, "#15803d")]
    for i, (lbl, y, clr) in enumerate(bus_ys):
        i = 3 if lbl == "PE" else i
        x = 120 + i * 28
        dash = 'stroke-dasharray="6,3"' if lbl == "PE" else ""
        parts.append(f'<line x1="{x}" y1="{288 if i < 3 else 210}" x2="{x}" y2="{y}" stroke="{clr}" stroke-width="2" {dash}/>')
        parts.append(f'<circle cx="{x}" cy="{y}" r="3.5" fill="{clr}"/>')
        parts.append(f'<line x1="{x}" y1="{y}" x2="1040" y2="{y}" stroke="{clr}" stroke-width="2" {dash}/>')
        parts.append(f'<text x="1046" y="{y + 4}" font-size="9.5" font-weight="700" fill="{clr}" font-family="monospace">{lbl} → SH-02</text>')

    # Safety contactor main poles in the feeder of the motion circuits
    for i, mc_tag in enumerate(summary.safety_contactor_tags[:2]):
        x = 890 + i * 75
        parts.append(
            f'<g class="sch-device" data-device="{esc(mc_tag)}" data-desc="Safety cutoff contactor main poles {esc(summary.safety_contactor_part or "")}">'
            f'<rect x="{x}" y="324" width="60" height="74" rx="4" fill="#fef2f2" fill-opacity="0.92" stroke="#dc2626" stroke-width="1.6"/>'
            f'<text x="{x + 30}" y="357" text-anchor="middle" font-size="10" font-weight="700" fill="#b91c1c" font-family="monospace">{esc(mc_tag)}</text>'
            f'<text x="{x + 30}" y="373" text-anchor="middle" font-size="8" fill="#7f1d1d" font-family="monospace">E-STOP</text></g>'
        )

    # SPD -F0
    parts.append(f'''
    <g class="sch-device" data-device="-F0" data-desc="Type 2 {summary.phases}-Phase Surge Protector {SPD_BY_PHASES[summary.phases][0]} (40kA)">
      <line x1="250" y1="336" x2="250" y2="465" stroke="#1e293b" stroke-width="1.5"/>
      <line x1="270" y1="361" x2="270" y2="465" stroke="#92400e" stroke-width="1.5"/>
      <line x1="290" y1="386" x2="290" y2="465" stroke="#64748b" stroke-width="1.5"/>
      <rect x="235" y="465" width="84" height="72" rx="4" fill="#fffbeb" stroke="#d97706" stroke-width="1.6"/>
      <text x="277" y="494" text-anchor="middle" font-size="11" font-weight="700" fill="#b45309" font-family="monospace">-F0 SPD</text>
      <text x="277" y="512" text-anchor="middle" font-size="9" fill="#475569" font-family="monospace">Type2 40kA</text>
      <line x1="277" y1="537" x2="277" y2="574" stroke="#15803d" stroke-width="1.8" stroke-dasharray="4,2"/>
      <line x1="263" y1="574" x2="291" y2="574" stroke="#15803d" stroke-width="2"/>
      <line x1="268" y1="580" x2="286" y2="580" stroke="#15803d" stroke-width="1.5"/>
    </g>''')

    # Optional Step-Down Transformer -T1 (380/480V -> 220V for Servos/Control)
    if summary.transformer_part:
        t1 = next((sc for sc in summary.supply_circuits if sc.device_tag == "-T1"), None)
        if t1 and t1.phases == 3:
            parts.append('<line x1="535" y1="386" x2="535" y2="465" stroke="#64748b" stroke-width="1.5"/>')
        parts.append(f'''
        <g class="sch-device" data-device="-T1" data-desc="Step-Down Transformer {esc(summary.transformer_part)} ({summary.transformer_kva}kVA, {summary.system_voltage_v}V→220V)">
          <line x1="450" y1="336" x2="450" y2="465" stroke="#1e293b" stroke-width="1.5"/>
          <line x1="490" y1="361" x2="490" y2="465" stroke="#92400e" stroke-width="1.5"/>
          <rect x="425" y="465" width="155" height="90" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>
          <circle cx="472" cy="500" r="14" fill="none" stroke="#1d4ed8" stroke-width="1.6"/>
          <circle cx="472" cy="522" r="14" fill="none" stroke="#1d4ed8" stroke-width="1.6"/>
          <text x="498" y="430" font-size="9" font-weight="700" fill="#334155" font-family="monospace">-Q_T1</text>
          <text x="530" y="494" text-anchor="middle" font-size="11" font-weight="700" fill="#1d4ed8" font-family="monospace">-T1 TR</text>
          <text x="530" y="512" text-anchor="middle" font-size="9" fill="#0f172a" font-family="monospace">{summary.transformer_kva}kVA</text>
          <text x="530" y="528" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">{summary.system_voltage_v}→220V</text>
          <text x="502" y="548" text-anchor="middle" font-size="8" fill="#475569" font-family="monospace">{esc(summary.transformer_part[:28])}</text>
        </g>''')

    # Control Power SMPS -G1: fed from the mains only when its input range allows it, otherwise from -T1
    if summary.smps_feed == "-T1":
        parts.append('''
        <path d="M 580 484 L 640 484 L 640 440 L 720 440 L 720 465" fill="none" stroke="#7c3aed" stroke-width="1.6"/>
        <path d="M 580 500 L 655 500 L 655 450 L 755 450 L 755 465" fill="none" stroke="#7c3aed" stroke-width="1.6"/>
        <text x="646" y="432" font-size="9" font-weight="700" fill="#6d28d9" font-family="monospace">-T1 220V (-Q_G1)</text>''')
    else:
        parts.append('''
        <line x1="720" y1="336" x2="720" y2="465" stroke="#1e293b" stroke-width="1.5"/>
        <line x1="755" y1="361" x2="755" y2="465" stroke="#92400e" stroke-width="1.5"/>
        <text x="762" y="450" font-size="9" font-weight="700" fill="#334155" font-family="monospace">-Q_G1</text>''')
    parts.append(f'''
    <g class="sch-device" data-device="-G1" data-desc="DC 24V SMPS {esc(summary.smps_selected_part)} (Input {summary.smps_input_v}V from {summary.smps_feed}, Rated {summary.smps_capacity_a}A / Load {summary.total_dc24v_current_a}A)">
      <rect x="695" y="465" width="175" height="90" rx="4" fill="#f0fdf4" stroke="#059669" stroke-width="1.8"/>
      <text x="782" y="488" text-anchor="middle" font-size="12" font-weight="700" fill="#047857" font-family="monospace">-G1 SMPS (DC 24V)</text>
      <text x="782" y="508" text-anchor="middle" font-size="10" fill="#0f172a" font-family="monospace">{esc(summary.smps_selected_part[:26])}</text>
      <text x="782" y="526" text-anchor="middle" font-size="10" fill="#475569" font-family="monospace">CAP: {summary.smps_capacity_a}A | LOAD: {summary.total_dc24v_current_a}A</text>
      <line x1="870" y1="492" x2="1030" y2="492" stroke="#dc2626" stroke-width="2"/>
      <text x="1036" y="496" font-size="9.5" font-weight="700" fill="#dc2626" font-family="monospace">+24V → SH-03</text>
      <line x1="870" y1="530" x2="1030" y2="530" stroke="#2563eb" stroke-width="2"/>
      <text x="1036" y="534" font-size="9.5" font-weight="700" fill="#2563eb" font-family="monospace">0V (COM)</text>
    </g>''')

    # Mains-fed power supply of the PLC racks
    plc = [sc for sc in summary.supply_circuits if sc.breaker_tag.startswith("-Q_A")]
    if plc:
        sc = plc[0]
        breakers, devices = _tag_span([c.breaker_tag for c in plc]), _tag_span([c.device_tag for c in plc])
        top_l, top_n, colors = (555, 555, ("#7c3aed", "#7c3aed")) if sc.source_tag == "-T1" else (336, 361, ("#1e293b", "#92400e"))
        parts.append(f'''
        <line x1="440" y1="{top_l}" x2="440" y2="576" stroke="{colors[0]}" stroke-width="1.5"/>
        <line x1="456" y1="{top_n}" x2="456" y2="576" stroke="{colors[1]}" stroke-width="1.5"/>
        <g class="sch-device" data-device="{esc(breakers)}" data-desc="Supply of {esc(devices)}: {esc(sc.breaker_part)}">
          <rect x="425" y="576" width="96" height="40" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>
          <text x="473" y="593" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1d4ed8" font-family="monospace">{esc(breakers)}</text>
          <text x="473" y="608" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">2P {sc.breaker_rating_a}A</text>
        </g>
        <line x1="405" y1="588" x2="425" y2="588" stroke="#1e293b" stroke-width="1.5"/>
        <line x1="405" y1="604" x2="425" y2="604" stroke="#2563eb" stroke-width="1.5"/>
        <g class="sch-device" data-device="{esc(devices)}" data-desc="PLC power supply {sc.voltage_v}V 1~ {sc.current_a}A ({sc.source_tag})">
          <rect x="305" y="576" width="100" height="40" rx="4" fill="#f0fdf4" stroke="#059669" stroke-width="1.6"/>
          <text x="355" y="593" text-anchor="middle" font-size="9.5" font-weight="700" fill="#047857" font-family="monospace">{esc(devices)}</text>
          <text x="355" y="608" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">PLC PSU {sc.current_a}A</text>
        </g>''')

    # Coolers or filter fans: 220 V single-phase, wired through -X1
    cooling = [sc for sc in summary.supply_circuits if sc.field]
    if cooling and summary.thermal_analysis:
        sc = cooling[0]
        breakers, devices = _tag_span([c.breaker_tag for c in cooling]), _tag_span([c.device_tag for c in cooling])
        if sc.source_tag == "-T1":
            feed = '<path d="M 580 520 L 616 520 L 616 588 L 640 588" fill="none" stroke="#7c3aed" stroke-width="1.6"/><path d="M 580 536 L 606 536 L 606 604 L 640 604" fill="none" stroke="#7c3aed" stroke-width="1.6"/>'
        else:
            feed = '<path d="M 616 336 L 616 588 L 640 588" fill="none" stroke="#1e293b" stroke-width="1.5"/><path d="M 606 361 L 606 604 L 640 604" fill="none" stroke="#92400e" stroke-width="1.5"/>'
        parts.append(f'''
        {feed}
        <g class="sch-device" data-device="{esc(breakers)}" data-desc="Supply of {esc(devices)}: {esc(sc.breaker_part)} ({sc.breaker_rating_a}A)">
          <rect x="640" y="576" width="104" height="40" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>
          <text x="692" y="593" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1d4ed8" font-family="monospace">{esc(breakers)}</text>
          <text x="692" y="608" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">{esc(sc.breaker_part[:14])} {sc.breaker_rating_a}A</text>
        </g>
        <line x1="744" y1="588" x2="800" y2="588" stroke="#1e293b" stroke-width="1.5"/>
        <line x1="744" y1="604" x2="800" y2="604" stroke="#2563eb" stroke-width="1.5"/>
        <text x="772" y="583" text-anchor="middle" font-size="8" fill="#475569" font-family="monospace">-X1 {sc.wire_sq:g}SQ</text>
        <g class="sch-device" data-device="{esc(devices)}" data-desc="{esc(summary.cooling_solution)}">
          <rect x="800" y="576" width="250" height="40" rx="4" fill="#ecfeff" stroke="#0891b2" stroke-width="1.6"/>
          <text x="925" y="593" text-anchor="middle" font-size="10" font-weight="700" fill="#0e7490" font-family="monospace">{esc(devices)} {esc(summary.thermal_analysis.recommended_cooling_part)}</text>
          <text x="925" y="608" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">{sc.voltage_v}V 1~ {sc.current_a}A{f" x {len(cooling)}" if len(cooling) > 1 else ""} ({sc.source_tag})</text>
        </g>''')

    parts.append(f'''
    <g transform="translate(695, 110)">
      <rect x="0" y="0" width="385" height="172" rx="6" fill="#f8fafc" stroke="#cbd5e1" stroke-width="1.2"/>
      <text x="16" y="25" font-size="11" font-weight="700" fill="#0f172a" font-family="sans-serif">Enclosure, SCCR &amp; Thermal Summary</text>
      <line x1="16" y1="35" x2="369" y2="35" stroke="#e2e8f0"/>
      <text x="16" y="56" font-size="10" fill="#334155" font-family="monospace">Power / SCCR : {summary.total_connected_kw}kW (Dem {summary.total_demand_kw}kW) | {_ka(summary.panel_sccr_ka)}</text>
      <text x="16" y="78" font-size="10" fill="#334155" font-family="monospace">Heat Loss    : {summary.total_heat_loss_w} W ({summary.cooling_required_m3h} m³/h)</text>
      <text x="16" y="100" font-size="10" fill="#334155" font-family="monospace">Enclosure    : {esc(summary.enclosure_part)}</text>
      <text x="16" y="122" font-size="10" fill="#334155" font-family="monospace">Dimensions   : {esc(summary.enclosure_size_mm[:34])}</text>
      <text x="16" y="144" font-size="10" fill="#1d4ed8" font-family="monospace">Transformer  : {esc(summary.transformer_part or "Not required (Direct Mains)")}</text>
    </g>''')

    return _svg_frame(project, tenant_name, 1, total_sheets, "SH-01", "Main Power Distribution & Control Supply", "\n".join(parts))


PHASE_COLORS = ["#1e293b", "#92400e", "#64748b"]


def _sheet_drives_page(
    project: Project,
    tenant_name: str,
    chunk: list[Circuit],
    page_idx: int,
    total_drive_pages: int,
    sheet_no: int,
    total_sheets: int,
    phases: int = 3,
) -> tuple[str, str, str]:
    """Render one paginated Power Drive sheet (up to 4 physical circuits per page with EPLAN macro tags)."""
    esc = html.escape
    code = f"SH-02{page_suffix(page_idx, total_drive_pages)}"
    title = f"Power Drive Circuits ({page_idx + 1}/{total_drive_pages})"
    parts = []

    bus = [("L1", 72), ("L2", 90), ("L3", 108)] if phases == 3 else [("L", 72), ("N", 90)]
    for i, (lbl, y) in enumerate(bus):
        clr = PHASE_COLORS[i]
        parts.append(f'<line x1="65" y1="{y}" x2="1095" y2="{y}" stroke="{clr}" stroke-width="1.8"/>')
        parts.append(f'<text x="48" y="{y + 4}" font-size="9" font-weight="700" fill="{clr}" font-family="monospace">{lbl}</text>')
        if page_idx + 1 < total_drive_pages:
            nxt = f"SH-02{page_suffix(page_idx + 1, total_drive_pages)}"
            parts.append(f'<text x="1098" y="{y + 4}" font-size="8.5" font-weight="700" fill="{clr}" font-family="monospace">→{nxt}</text>')

    if not chunk:
        parts.append('<text x="580" y="340" text-anchor="middle" font-size="14" fill="#64748b">No power loads registered.</text>')
        return code, title, _svg_frame(project, tenant_name, sheet_no, total_sheets, code, title, "\n".join(parts))

    col_w = 1020 / max(len(chunk), 1)
    for idx, ct in enumerate(chunk):
        c = ct.calc
        cx = int(75 + idx * col_w + col_w / 2)
        in_x = [cx - 18 + i * 18 for i in range(3)] if ct.supply_lines == 3 else [cx - 9, cx + 9]
        cores = [core for core, _ in ct.output_cores if core != "PE"]
        out_x = [cx - 18 + i * 18 for i in range(3)] if len(cores) == 3 else [cx - 9, cx + 9]

        from_t1 = c.source_tag == "-T1"
        if from_t1:
            parts.append(
                f'<rect x="{cx - 52}" y="118" width="104" height="17" rx="3" fill="#f5f3ff" stroke="#7c3aed" stroke-width="1.2"/>'
                f'<text x="{cx}" y="130" text-anchor="middle" font-size="9" font-weight="700" fill="#6d28d9" font-family="monospace">FROM -T1 {c.voltage_v}V</text>'
            )
        for i, wx in enumerate(in_x):
            clr = "#7c3aed" if from_t1 else PHASE_COLORS[i]
            top = 135 if from_t1 else bus[min(i, len(bus) - 1)][1]
            if not from_t1:
                parts.append(f'<circle cx="{wx}" cy="{top}" r="2.8" fill="{clr}"/>')
            parts.append(f'<line x1="{wx}" y1="{top}" x2="{wx}" y2="160" stroke="{clr}" stroke-width="1.4"/>')
            parts.append(f'<line x1="{wx}" y1="220" x2="{wx}" y2="290" stroke="{clr}" stroke-width="1.4"/>')
        for i, wx in enumerate(out_x):
            parts.append(f'<line x1="{wx}" y1="385" x2="{wx}" y2="460" stroke="{PHASE_COLORS[i]}" stroke-width="1.4"/>')
            parts.append(f'<line x1="{wx}" y1="480" x2="{wx}" y2="522" stroke="{PHASE_COLORS[i]}" stroke-width="1.4"/>')
        parts.append(
            f'<path d="M {cx + 40} 470 L {cx + 58} 470 L {cx + 58} 548 L {cx + 26} 548" fill="none" stroke="#15803d" stroke-width="1.4" stroke-dasharray="4,2"/>'
            f'<text x="{cx + 62}" y="512" font-size="8.5" fill="#15803d" font-family="monospace">PE</text>'
        )

        parts.append(f'''
        <g class="sch-device" data-device="{esc(ct.breaker)}" data-desc="{esc(ct.name)} MCCB {esc(c.breaker_part)} ({c.breaker_rating_a}AT / {c.breaker_icu_ka}kA) | Macro: {esc(c.eplan_macro)}">
          <rect x="{cx - 52}" y="160" width="104" height="60" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.5"/>
          <text x="{cx}" y="180" text-anchor="middle" font-size="10.5" font-weight="700" fill="#1d4ed8" font-family="monospace">{esc(ct.breaker)}</text>
          <text x="{cx}" y="195" text-anchor="middle" font-size="9.5" font-weight="700" fill="#1d4ed8" font-family="monospace">MCCB {c.breaker_rating_a}A</text>
          <text x="{cx}" y="210" text-anchor="middle" font-size="8.5" fill="#334155" font-family="monospace">{esc(c.breaker_part[:18])}</text>
        </g>''')

        mid_label = {"motor_inv": "INVERTER", "servo": "SERVO", "heater": "SSR/MC"}.get(c.load_type, "MC + THR")
        mid_part = c.drive_part or c.contactor_part or "-"
        is_drive = c.load_type in ("motor_inv", "servo")
        mid_fill, mid_stroke = ("#f0fdf4", "#059669") if is_drive else ("#fffbeb", "#d97706")
        wire_lbl = f"{c.wire_sq}SQ/{c.wire_awg}" if project.settings.standard_profile == "UL 508A" else f"{c.wire_sq} SQ"

        parts.append(f'''
        <g class="sch-device" data-device="{esc(ct.switching_tag)}" data-desc="{esc(ct.name)} {mid_label}: {esc(mid_part)} | In={c.rated_current_a}A | {esc(wire_lbl)} (ΔV {c.voltage_drop_pct}%) | EPLAN: {esc(c.eplan_macro)}">
          <rect x="{cx - 72}" y="290" width="144" height="95" rx="5" fill="{mid_fill}" stroke="{mid_stroke}" stroke-width="1.6"/>
          <text x="{cx}" y="310" text-anchor="middle" font-size="10" font-weight="700" fill="{mid_stroke}" font-family="monospace">{esc(ct.switching_tag)} {mid_label}</text>
          <text x="{cx}" y="328" text-anchor="middle" font-size="8.5" fill="#0f172a" font-family="monospace">{esc(mid_part[:24])}</text>
          <text x="{cx}" y="346" text-anchor="middle" font-size="8.5" fill="#475569" font-family="monospace">In={c.rated_current_a}A | {esc(wire_lbl)}</text>
          <text x="{cx}" y="363" text-anchor="middle" font-size="8" fill="#64748b" font-family="monospace">ΔV={c.voltage_drop_pct}% | {c.voltage_v}V {c.phases}P</text>
          <text x="{cx}" y="378" text-anchor="middle" font-size="7.5" fill="#1d4ed8" font-family="monospace">{esc(c.eplan_macro.replace(chr(92), "/").split("/")[-1][:30])}</text>
        </g>''')

        parts.append(f'''
        <rect x="{cx - 40}" y="460" width="80" height="20" fill="#f1f5f9" stroke="#475569" stroke-width="1.2"/>
        <text x="{cx}" y="474" text-anchor="middle" font-size="9" font-family="monospace" fill="#0f172a">-X1 {"/".join(cores)}</text>''')

        sym_lbl = "E" if c.load_type == "heater" else ("M 3~" if len(cores) == 3 else "M 1~")
        parts.append(f'''
        <g class="sch-device" data-device="{esc(ct.device)}" data-desc="{esc(ct.tag)} ({esc(ct.name)}) | {esc(c.formula_trace)}">
          <circle cx="{cx}" cy="548" r="26" fill="#ffffff" stroke="#0f172a" stroke-width="2"/>
          <text x="{cx}" y="553" text-anchor="middle" font-size="12" font-weight="700" fill="#0f172a" font-family="monospace">{sym_lbl}</text>
          <text x="{cx}" y="591" text-anchor="middle" font-size="10" font-weight="700" fill="#1d4ed8" font-family="monospace">{esc(ct.device)} · {esc(ct.tag)}</text>
          <text x="{cx}" y="607" text-anchor="middle" font-size="9" fill="#334155" font-family="sans-serif">{esc(ct.name[:28])}</text>
        </g>''')

    return code, title, _svg_frame(project, tenant_name, sheet_no, total_sheets, code, title, "\n".join(parts))


def _sheet_safety(
    project: Project,
    tenant_name: str,
    sheet_no: int,
    total_sheets: int,
    calc: LoadCalculationResult | None = None,
    code: str = "SH-03",
) -> str:
    esc = html.escape
    saf = next((l for l in project.loads if calc and l.id == calc.unit_id), None)
    lvl = (saf.safety_level or "PLd") if saf else "None"
    estop_cnt = saf.quantity if saf else 0
    relay_tag = calc.device_tags[0] if calc else ""
    mc_tags = calc.contactor_tags if calc else []
    redundant = len(mc_tags) >= 2

    parts = [
        '<line x1="80" y1="95" x2="1080" y2="95" stroke="#dc2626" stroke-width="2"/>',
        '<text x="50" y="99" font-size="10" font-weight="700" fill="#dc2626" font-family="monospace">+24V</text>',
        '<line x1="80" y1="565" x2="1080" y2="565" stroke="#2563eb" stroke-width="2"/>',
        '<text x="50" y="569" font-size="10" font-weight="700" fill="#2563eb" font-family="monospace">0V</text>',
    ]

    if not saf:
        parts.append('''
        <rect x="270" y="250" width="620" height="120" rx="8" fill="#fef2f2" stroke="#dc2626" stroke-width="1.5"/>
        <text x="580" y="300" text-anchor="middle" font-size="15" font-weight="700" fill="#b91c1c">No Safety Circuit (E-Stop / Safety Relay) Configured</text>
        <text x="580" y="330" text-anchor="middle" font-size="11" fill="#7f1d1d">Add a Safety Circuit unit (PLd/PLe) for IEC 60204-1 / ISO 13849-1 compliance.</text>
        ''')
    else:
        parts.append(f'''
        <g class="sch-device" data-device="-S_EMG" data-desc="Dual-Channel 2NC Emergency Stop Loop ({estop_cnt} stations, {esc(lvl)})">
          <line x1="210" y1="95" x2="210" y2="210" stroke="#dc2626" stroke-width="1.8"/>
          <line x1="270" y1="95" x2="270" y2="210" stroke="#dc2626" stroke-width="1.8"/>
          <rect x="175" y="155" width="130" height="65" rx="5" fill="#fef2f2" stroke="#dc2626" stroke-width="1.6"/>
          <text x="240" y="182" text-anchor="middle" font-size="11" font-weight="700" fill="#b91c1c" font-family="monospace">E-STOP ({estop_cnt}EA)</text>
          <text x="240" y="202" text-anchor="middle" font-size="9" fill="#7f1d1d" font-family="monospace">Dual-CH 2NC</text>
          <line x1="210" y1="220" x2="210" y2="290" stroke="#dc2626" stroke-width="1.8"/>
          <line x1="270" y1="220" x2="270" y2="290" stroke="#dc2626" stroke-width="1.8"/>
        </g>

        <g class="sch-device" data-device="{esc(relay_tag)}" data-desc="Safety Relay Module (target {esc(lvl)}) — {esc(calc.eplan_macro if calc else '')}">
          <rect x="170" y="290" width="320" height="165" rx="6" fill="#fffbeb" stroke="#d97706" stroke-width="2"/>
          <text x="330" y="320" text-anchor="middle" font-size="13" font-weight="700" fill="#b45309" font-family="monospace">{esc(relay_tag)} SAFETY RELAY</text>
          <text x="330" y="344" text-anchor="middle" font-size="10" fill="#334155" font-family="monospace">CH1 / CH2 INPUT | MONITORED RESET + EDM</text>
          <text x="330" y="368" text-anchor="middle" font-size="10" fill="#334155" font-family="monospace">SAFETY OUT → {esc(", ".join(mc_tags))}</text>
          <text x="330" y="392" text-anchor="middle" font-size="10" fill="#047857" font-family="monospace">AUX STATUS → PLC DI (SAFETY_OK)</text>
          <text x="330" y="414" text-anchor="middle" font-size="9" fill="#475569" font-family="monospace">단자번호는 선정 릴레이 매뉴얼을 따를 것</text>
          <text x="330" y="438" text-anchor="middle" font-size="11" font-weight="700" fill="#0f172a" font-family="monospace">TARGET {esc(lvl)} ({"REDUNDANT" if redundant else "SINGLE"} CUTOFF)</text>
          <line x1="240" y1="455" x2="240" y2="565" stroke="#2563eb" stroke-width="1.8"/>
        </g>''')
        parts.append('<line x1="490" y1="350" x2="670" y2="350" stroke="#dc2626" stroke-width="1.8"/>')
        for i, mc_tag in enumerate(mc_tags[:2]):
            x = 670 + i * 150
            if i:
                parts.append(f'<line x1="670" y1="350" x2="{x}" y2="350" stroke="#dc2626" stroke-width="1.8"/>')
            parts.append(f'''
        <g class="sch-device" data-device="{esc(mc_tag)}" data-desc="Safety power cutoff contactor {esc(calc.contactor_part or '') if calc else ''} with mirror-contact EDM feedback">
          <line x1="{x}" y1="350" x2="{x}" y2="410" stroke="#dc2626" stroke-width="1.8"/>
          <rect x="{x - 55}" y="410" width="110" height="72" rx="4" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>
          <text x="{x}" y="440" text-anchor="middle" font-size="12" font-weight="700" fill="#1d4ed8" font-family="monospace">{esc(mc_tag)} (COIL)</text>
          <text x="{x}" y="460" text-anchor="middle" font-size="9" fill="#475569" font-family="monospace">Safety MC #{i + 1}</text>
          <line x1="{x}" y1="482" x2="{x}" y2="565" stroke="#2563eb" stroke-width="1.8"/>
        </g>''')
        edm = " ─ ".join(f"{t}(NC)" for t in mc_tags)
        parts.append(f'''
        <g class="sch-device" data-device="EDM" data-desc="External device monitoring: mirror contacts in series with the reset push button">
          <rect x="615" y="155" width="290" height="80" rx="5" fill="#f0fdf4" stroke="#059669" stroke-width="1.5"/>
          <text x="760" y="184" text-anchor="middle" font-size="11" font-weight="700" fill="#047857" font-family="monospace">EDM FEEDBACK LOOP</text>
          <text x="760" y="206" text-anchor="middle" font-size="9.5" fill="#334155" font-family="monospace">{esc(edm)} ─ RESET PB</text>
          <path d="M 615 195 L 430 195 L 430 290" fill="none" stroke="#059669" stroke-width="1.5" stroke-dasharray="5,3"/>
        </g>''')

    return _svg_frame(project, tenant_name, sheet_no, total_sheets, code, "Safety Circuit (ISO 13849-1)", "\n".join(parts))


def _relay_symbol(tag: str, y: int) -> str:
    """Interposing relay in the line between a PLC output and its terminal."""
    if not tag:
        return ""
    return (
        f'<rect x="841" y="{y - 8}" width="48" height="16" rx="2" fill="#fffbeb" stroke="#d97706" stroke-width="1.2"/>'
        f'<text x="865" y="{y + 3}" text-anchor="middle" font-size="8" font-weight="700" fill="#b45309" font-family="monospace">{html.escape(tag)}</text>'
    )


def _sheet_plc_page(
    project: Project,
    tenant_name: str,
    modules: list[PlcModule],
    inputs: list[PlcChannel],
    outputs: list[PlcChannel],
    page_idx: int,
    total_plc_pages: int,
    sheet_no: int,
    total_sheets: int,
) -> tuple[str, str, str]:
    esc = html.escape
    code = f"SH-04{page_suffix(page_idx, total_plc_pages)}"
    title = f"PLC I/O Wiring ({page_idx + 1}/{total_plc_pages})"
    parts = [
        f'<text x="75" y="76" font-size="12" font-weight="700" fill="#0f172a" font-family="monospace">PLC RACK: {esc(project.settings.plc_vendor)} ({len(modules)} SLOTS | SHEET {page_idx + 1}/{total_plc_pages})</text>',
        '''<rect x="75" y="96" width="235" height="500" rx="5" fill="#eff6ff" stroke="#1d4ed8" stroke-width="1.6"/>
        <text x="192" y="120" text-anchor="middle" font-size="11" font-weight="700" fill="#1d4ed8" font-family="monospace">PLC INPUT (DI / AI)</text>
        <line x1="75" y1="130" x2="310" y2="130" stroke="#93c5fd"/>''',
    ]
    for idx, ch in enumerate(inputs):
        y = 158 + idx * 36
        parts.append(f'''
        <g class="sch-device" data-device="{esc(ch.plc_address)}" data-desc="{esc(ch.io_type)} {esc(ch.plc_address)} | {esc(ch.signal_name)} | {esc(ch.terminal_tag)} / {esc(ch.wire_number)}">
          <text x="86" y="{y + 4}" font-size="9.5" font-weight="700" fill="#0f172a" font-family="monospace">{esc(ch.plc_address[:16])}</text>
          <text x="235" y="{y + 4}" font-size="8.5" fill="#475569" font-family="monospace">{esc(ch.wire_number)}</text>
          <line x1="310" y1="{y}" x2="372" y2="{y}" stroke="#1d4ed8" stroke-width="1.4"/>
          <rect x="372" y="{y - 9}" width="62" height="18" fill="#f8fafc" stroke="#475569"/>
          <text x="403" y="{y + 3}" text-anchor="middle" font-size="8.5" font-family="monospace" fill="#0f172a">{esc(ch.terminal_tag)}</text>
          <text x="442" y="{y + 4}" font-size="8.5" fill="#334155" font-family="sans-serif">{esc(ch.signal_name[:20])}</text>
        </g>''')

    parts.append('''
    <rect x="600" y="96" width="235" height="500" rx="5" fill="#f0fdf4" stroke="#059669" stroke-width="1.6"/>
    <text x="717" y="120" text-anchor="middle" font-size="11" font-weight="700" fill="#047857" font-family="monospace">PLC OUTPUT (DO / AO)</text>
    <line x1="600" y1="130" x2="835" y2="130" stroke="#86efac"/>''')

    for idx, ch in enumerate(outputs):
        y = 158 + idx * 36
        parts.append(f'''
        <g class="sch-device" data-device="{esc(ch.plc_address)}" data-desc="{esc(ch.io_type)} {esc(ch.plc_address)} | {esc(ch.signal_name)} | {esc(ch.terminal_tag)} / {esc(ch.wire_number)}">
          <text x="612" y="{y + 4}" font-size="9.5" font-weight="700" fill="#0f172a" font-family="monospace">{esc(ch.plc_address[:16])}</text>
          <text x="760" y="{y + 4}" font-size="8.5" fill="#475569" font-family="monospace">{esc(ch.wire_number)}</text>
          <line x1="835" y1="{y}" x2="895" y2="{y}" stroke="#059669" stroke-width="1.4"/>
          {_relay_symbol(ch.relay_tag, y)}
          <rect x="895" y="{y - 9}" width="62" height="18" fill="#f8fafc" stroke="#475569"/>
          <text x="926" y="{y + 3}" text-anchor="middle" font-size="8.5" font-family="monospace" fill="#0f172a">{esc(ch.terminal_tag)}</text>
          <text x="965" y="{y + 4}" font-size="8.5" fill="#334155" font-family="sans-serif">{esc(ch.signal_name[:18])}</text>
        </g>''')

    return code, title, _svg_frame(project, tenant_name, sheet_no, total_sheets, code, title, "\n".join(parts))


def synthesize_schematics(
    project: Project,
    summary: PowerSummary,
    calcs: list[LoadCalculationResult],
    modules: list[PlcModule],
    channels: list[PlcChannel],
    tenant_name: str = "PanelCraft Organization",
) -> list[SchematicSheet]:
    """Synthesize auto-paginated multi-sheet IEC 61082 schematics covering every power circuit & PLC I/O point."""
    circuits = expand_circuits(calcs)
    drive_pages = [circuits[i : i + 4] for i in range(0, max(len(circuits), 1), 4)]
    safety_calcs: list[LoadCalculationResult | None] = [c for c in calcs if c.load_type == "safety_circuit"] or [None]

    all_in = [c for c in channels if c.io_type in ("DI", "AI")]
    all_out = [c for c in channels if c.io_type in ("DO", "AO")]
    plc_page_count = max(1, math.ceil(max(len(all_in), len(all_out)) / 12))

    total_sheets = 1 + len(drive_pages) + len(safety_calcs) + plc_page_count
    sheets: list[SchematicSheet] = []
    sn = 1

    # Sheet 01: Power Distribution
    sheets.append(
        SchematicSheet(
            sheet_no=sn,
            code="SH-01",
            title="Main Power Distribution",
            svg=_sheet_power(project, tenant_name, summary, total_sheets),
        )
    )
    sn += 1

    # Sheet 02x: Auto-Paginated Drive Circuits
    for idx, chunk in enumerate(drive_pages):
        code, title, svg = _sheet_drives_page(project, tenant_name, chunk, idx, len(drive_pages), sn, total_sheets, summary.phases)
        sheets.append(SchematicSheet(sheet_no=sn, code=code, title=title, svg=svg))
        sn += 1

    # Sheet 03x: one sheet per safety circuit
    for idx, saf_calc in enumerate(safety_calcs):
        code = f"SH-03{page_suffix(idx, len(safety_calcs))}"
        sheets.append(
            SchematicSheet(
                sheet_no=sn,
                code=code,
                title="Safety Circuit (ISO 13849-1)",
                svg=_sheet_safety(project, tenant_name, sn, total_sheets, saf_calc, code),
            )
        )
        sn += 1

    # Sheet 04x: Auto-Paginated PLC I/O Wiring
    for p_idx in range(plc_page_count):
        in_chunk = all_in[p_idx * 12 : (p_idx + 1) * 12]
        out_chunk = all_out[p_idx * 12 : (p_idx + 1) * 12]
        code, title, svg = _sheet_plc_page(project, tenant_name, modules, in_chunk, out_chunk, p_idx, plc_page_count, sn, total_sheets)
        sheets.append(SchematicSheet(sheet_no=sn, code=code, title=title, svg=svg))
        sn += 1

    return sheets


def export_dxf(
    project: Project,
    summary: PowerSummary,
    calcs: list[LoadCalculationResult],
    channels: list[PlcChannel] | None = None,
    status: str = "",
) -> str:
    """Export power circuits and PLC I/O lists as a multi-sheet AutoCAD R12 DXF (A3 frames side by side)."""
    dwg = DxfDrawing()
    circuits = expand_circuits(calcs)
    pages = [circuits[i : i + 5] for i in range(0, max(len(circuits), 1), 5)]
    io = channels or []
    io_pages = [io[i : i + 60] for i in range(0, len(io), 60)]
    supply = summary.supply_circuits
    supply_pages = [supply[i : i + 30] for i in range(0, len(supply), 30)]
    total = len(pages) + len(supply_pages) + len(io_pages)

    def frame(ox: float, no: int, title: str) -> None:
        dwg.rect(ox, 0, 420, 297, "BORDER")
        dwg.rect(ox + 10, 10, 400, 277, "BORDER")
        dwg.rect(ox + 10, 10, 400, 22, "TITLEBLOCK")
        dwg.text(ox + 15, 24, f"PANELCRAFT AI - {project.id} {project.name} | {title} | {no:02d}/{total:02d}", 3.8)
        if status:
            dwg.text(ox + 15, 281, status[:150], 3.0)
        dwg.text(ox + 15, 17, f"{project.settings.standard_profile} | {project.settings.power_system} | MAIN: {summary.main_breaker_part} ({summary.main_breaker_rating_a}A) SCCR {_ka(summary.panel_sccr_ka)}", 2.8)
        dwg.text(ox + 15, 12, f"SMPS: {summary.smps_selected_part} (FROM {summary.smps_feed}) | TR: {summary.transformer_part or 'NONE'}", 2.8)

    for page_idx, chunk in enumerate(pages):
        ox = page_idx * 450.0
        frame(ox, page_idx + 1, "POWER CIRCUITS")
        dwg.line(ox + 25, 245, ox + 395, 245, "POWER_BUS")
        dwg.text(ox + 15, 249, "L1-L3" if summary.phases == 3 else "L/N", 3.0)
        if page_idx == 0:
            dwg.rect(ox + 25, 255, 38, 18)
            dwg.text(ox + 28, 262, f"-Q0 {summary.main_breaker_rating_a}A", 3.0)
            dwg.line(ox + 44, 255, ox + 44, 245, "POWER_BUS")
        for i, ct in enumerate(chunk):
            c = ct.calc
            cx = ox + 60.0 + i * 68.0
            if c.source_tag == "-T1":
                dwg.text(cx - 16, 237, f"FROM -T1 {c.voltage_v}V", 2.5)
                dwg.line(cx, 235, cx, 215)
            else:
                dwg.line(cx, 245, cx, 215)
            dwg.rect(cx - 17, 195, 34, 20)
            dwg.text(cx - 15, 207, f"{ct.breaker} {c.breaker_rating_a}A", 2.8)
            dwg.text(cx - 15, 199, c.breaker_part[:22], 2.0)
            dwg.line(cx, 195, cx, 165)
            dwg.rect(cx - 25, 128, 50, 37)
            dwg.text(cx - 23, 157, ct.switching_tag, 2.8)
            dwg.text(cx - 23, 149, (c.drive_part or c.contactor_part or "-")[:28], 2.0)
            dwg.text(cx - 23, 141, f"In={c.rated_current_a}A {c.wire_sq:g}SQ", 2.4)
            dwg.text(cx - 23, 133, f"{c.voltage_v}V {c.phases}P dV={c.voltage_drop_pct}%", 2.2)
            dwg.line(cx, 128, cx, 95)
            dwg.circle(cx, 82, 13)
            dwg.text(cx - 5, 80, "E" if c.load_type == "heater" else ("M3~" if len(ct.output_cores) == 4 else "M1~"), 3.5)
            dwg.text(cx - 20, 61, f"{ct.device} {ct.tag}", 3.0)
            dwg.text(cx - 20, 55, ct.name[:24], 2.5)

    for s_idx, circuits_on_page in enumerate(supply_pages):
        ox = (len(pages) + s_idx) * 450.0
        frame(ox, len(pages) + s_idx + 1, "CONTROL SUPPLY AND COOLING")
        for i, sc in enumerate(circuits_on_page):
            y = 270 - i * 7.8
            dwg.text(ox + 15, y, f"{sc.source_tag} {sc.voltage_v}V {sc.phases}P", 2.4)
            dwg.text(ox + 70, y, f"{sc.breaker_tag} {sc.breaker_part} {sc.breaker_rating_a}A", 2.4)
            dwg.text(ox + 190, y, f"{sc.wire_sq:g}SQ ({sc.wire_awg})", 2.4)
            dwg.text(ox + 250, y, f"{sc.device_tag}{' VIA -X1' if sc.field else ''} {sc.current_a}A", 2.4)

    for io_idx, rows in enumerate(io_pages):
        ox = (len(pages) + len(supply_pages) + io_idx) * 450.0
        frame(ox, len(pages) + len(supply_pages) + io_idx + 1, "PLC I/O LIST")
        for i, ch in enumerate(rows):
            x = ox + 15 + (i // 30) * 200
            y = 275 - (i % 30) * 7.8
            dwg.text(x, y, f"{ch.plc_address}", 2.4)
            dwg.text(x + 42, y, f"{ch.terminal_tag} {ch.wire_number}", 2.4)
            dwg.text(x + 82, y, f"{ch.unit_tag} {ch.signal_name}"[:46], 2.2)
    return dwg.render()
