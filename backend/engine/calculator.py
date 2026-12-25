"""Electrical sizing, component selection, thermal design and the bill of materials.

Company catalog items take priority over the built-in catalog. A part that no catalog can supply is
recorded in ``PowerSummary.unresolved_parts`` and appears in the BOM as an open line; it is never
replaced by a smaller one.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Literal

from backend.catalog import (
    EMI_FILTERS_1P,
    EMI_FILTERS_3P,
    ENCLOSURES,
    PLC_BASES,
    PLC_CATALOG,
    SAFETY_RELAY_BY_VENDOR,
    TRANSFORMER_IMPEDANCE_PCT,
    BreakerSpec,
    ContactorSpec,
    DriveSpec,
    EnclosureSpec,
    SmpsSpec,
    WireChoice,
    breaker_size,
    contactor_size,
    drive_size,
    select_breaker,
    select_contactor,
    select_control_transformer,
    select_drive,
    select_smps,
    select_wire,
    smps_size,
    sq_to_awg,
    transformer_size,
    voltage_drop_pct,
    voltage_matches,
)
from backend.engine.devices import PanelDevice, field_conductors, strip_blocks, tag_range
from backend.engine.fault import (
    RHO_80C,
    Impedance,
    cable_impedance,
    earth_fault_current_ka,
    fault_current_ka,
    peak_current_ka,
    protective_conductor_sq,
    transformer_impedance,
)
from backend.engine.layout import Placement, place_devices
from backend.engine.thermal import analyse_thermal
from backend.models import (
    BomItem,
    CustomCatalogItem,
    CustomEplanMacro,
    LoadCalculationResult,
    LoadUnit,
    PlcModule,
    PowerSummary,
    Project,
    SelectivityBranchItem,
    UnresolvedItem,
    UnresolvedPart,
)

POWER_SYSTEM_SPECS: dict[str, tuple[int, int]] = {
    "3P_380V_60Hz": (380, 3),
    "3P_440V_60Hz": (440, 3),
    "3P_480V_60Hz": (480, 3),
    "3P_220V_60Hz": (220, 3),
    "1P_220V_60Hz": (220, 1),
}

EPLAN_MACRO_MAP: dict[str, str] = {
    "motor_inv": "EPLAN_M_VFD_3P.ema",
    "motor_dol": "EPLAN_M_DOL_3P.ema",
    "servo": "EPLAN_M_SERVO_AX.ema",
    "heater": "EPLAN_M_HEATER_PID.ema",
    "solenoid_group": "EPLAN_M_SOL_24VDC.ema",
    "sensor_group": "EPLAN_M_SEN_24VDC.ema",
    "safety_circuit": "EPLAN_M_SAFETY_DUAL.ema",
}

POWER_LOADS = ("motor_dol", "motor_inv", "servo", "heater")
MOTION_LOADS = ("motor_dol", "motor_inv", "servo")

SECONDARY_V = 220  # output of the step-down transformer -T1
MAX_WIRE_SQ = 150.0
PANEL_WIRE_M = 2.0  # assumed length between the busbar and a branch breaker

SMPS_EFFICIENCY = 0.88
SMPS_POWER_FACTOR = 0.90
PLC_PSU_VA = 100.0

# Current factors (multiples of the rated current)
WIRE_FACTOR = 1.25
BREAKER_FACTOR = {"motor_dol": 2.0, "motor_inv": 1.45, "servo": 1.45, "heater": 1.25}
STARTING_FACTOR = {"motor_dol": 6.0, "motor_inv": 1.5, "servo": 1.5, "heater": 1.05}
CONTACTOR_FACTOR = 1.15
# A company part may exceed the matching catalog rating by this much; beyond it the catalog part is used.
CUSTOM_OVERSIZE = 1.6

# BOM status of a part number composed from series and rating
UNCONFIRMED = "Confirm part number"
# Start of the text that stands in for a part no catalog can supply
NOT_SELECTED = "NOT SELECTED"
# A main breaker this much larger than the branch breakers is not tripped by every branch fault.
SELECTIVITY_RATIO = 1.6

SOLENOID_A = 0.18
SENSOR_A = 0.04
DC_GROUP_MAX_A = 10.0
CP_RATINGS_A = (2, 4, 6, 10)

CATEGORY_ORDER = [
    "주 차단기 (Main MCCB)",
    "강압 변압기 (Transformer)",
    "서지 보호기 (SPD)",
    "차단기 (MCCB)",
    "인버터 (VFD)",
    "서보 드라이브",
    "노이즈 필터 (EMI)",
    "전자접촉기 (MC)",
    "열동계전기 (THR)",
    "SSR / 접촉기",
    "안전 릴레이",
    "안전 이중화 접촉기",
    "비상정지 스위치",
    "SMPS (DC24V)",
    "서킷 프로텍터 (CP)",
]


@dataclass
class ElectricalDesign:
    summary: PowerSummary
    calcs: list[LoadCalculationResult]
    bom: list[BomItem]
    placement: Placement


def _stated_voltage(spec: str) -> tuple[int, int] | None:
    """Voltage range written in a company catalog text, such as '3P 380-480V' or '220V'."""
    match = re.search(r"(\d{3})\s*(?:[-~/]\s*(\d{3}))?\s*V(?!\w)", spec, re.IGNORECASE)
    if not match:
        return None
    low = int(match.group(1))
    return low, int(match.group(2) or low)


def _stated_icu(spec: str) -> int:
    match = re.search(r"(\d{1,3})\s*kA", spec, re.IGNORECASE)
    return int(match.group(1)) if match else 0


def _status(verified: bool) -> str:
    return "Active" if verified else UNCONFIRMED


@dataclass
class _Selector:
    """Picks parts: company catalog first, then the built-in catalog of the preferred vendor."""

    vendor: str
    custom: list[CustomCatalogItem]

    def _match(self, category: str, required: float, catalog_rating: float | None, supply_v: int | None = None) -> CustomCatalogItem | None:
        def fits(item: CustomCatalogItem) -> bool:
            if item.category != category or item.rated_value < required:
                return False
            if catalog_rating and item.rated_value > catalog_rating * CUSTOM_OVERSIZE:
                return False
            stated = _stated_voltage(item.spec) if supply_v else None
            return stated is None or voltage_matches(supply_v or 0, stated)

        return min(filter(fits, self.custom), key=lambda item: item.rated_value, default=None)

    def breaker(self, required_a: float) -> tuple[BreakerSpec, str] | None:
        standard = select_breaker(self.vendor, required_a)
        own = self._match("MCCB", required_a, standard.rated_a if standard else None)
        if own:
            rated = int(own.rated_value)
            spec = BreakerSpec(
                own.manufacturer, own.part_number, rated, 3, _stated_icu(own.spec), own.spec,
                own.unit_price_krw, own.lead_time_days, heat_w=2.5 + rated * 0.055,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def contactor(self, required_a: float) -> tuple[ContactorSpec, str] | None:
        standard = select_contactor(self.vendor, required_a)
        own = self._match("MC", required_a, standard.rated_a if standard else None)
        if own:
            spec = ContactorSpec(
                own.manufacturer, own.part_number, int(own.rated_value), "DC 24V", own.spec,
                own.unit_price_krw, own.lead_time_days, heat_w=standard.heat_w if standard else 9.5,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def drive(self, kind: str, required_kw: float, supply_v: int) -> tuple[DriveSpec, str] | None:
        standard = select_drive(self.vendor, kind, required_kw, supply_v)
        own = self._match("INVERTER" if kind == "inverter" else "SERVO", required_kw, standard.rated_kw if standard else None, supply_v)
        if own:
            spec = DriveSpec(
                own.manufacturer, own.part_number, kind, own.rated_value, (supply_v, supply_v), own.spec,
                own.unit_price_krw, own.lead_time_days,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def smps(self, required_a: float) -> tuple[SmpsSpec, int, str] | None:
        standard = select_smps(required_a)
        own = self._match("SMPS", required_a, standard and standard[0].output_a * standard[1])
        if own:
            spec = SmpsSpec(
                own.manufacturer, own.part_number, own.rated_value, int(own.rated_value * 24), own.spec,
                own.unit_price_krw, own.lead_time_days, _stated_voltage(own.spec) or (100, 240),
            )
            return spec, 1, own.lifecycle_status
        return (*standard, "Active") if standard else None


@dataclass
class _Bom:
    lines: dict[tuple[str, str, str], BomItem] = field(default_factory=dict)

    def add(
        self, category: str, manufacturer: str, part_number: str, spec: str, qty: int,
        unit_price: int, lead_days: int, tag: str, status: str = "Active",
    ) -> None:
        line = self.lines.get((category, manufacturer, part_number))
        if line is None:
            line = self.lines[(category, manufacturer, part_number)] = BomItem(
                line_no=0, category=category, iec_tags=[], manufacturer=manufacturer, part_number=part_number,
                spec=spec, quantity=0, unit_price_krw=unit_price, total_price_krw=0, lead_time_days=lead_days,
                lifecycle_status=status,
            )
        line.quantity += qty
        line.total_price_krw = line.quantity * line.unit_price_krw
        if tag not in line.iec_tags:
            line.iec_tags.append(tag)

    def sorted_items(self) -> list[BomItem]:
        def position(line: BomItem) -> tuple[int, str]:
            known = line.category in CATEGORY_ORDER
            return (CATEGORY_ORDER.index(line.category) if known else len(CATEGORY_ORDER), line.category)

        items = sorted(self.lines.values(), key=position)
        for number, line in enumerate(items, start=1):
            line.line_no = number
        return items


@dataclass
class _LineCurrents:
    """Current of the busbar with three-phase loads and one-phase loads spread over the phases."""

    phases: int
    three_phase_a: float = 0.0
    pairs_a: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])

    def add(self, current_a: float, load_phases: int, count: int = 1) -> None:
        if self.phases == 1 or load_phases == 3:
            self.three_phase_a += current_a * count
            return
        for _ in range(count):
            lightest = self.pairs_a.index(min(self.pairs_a))
            self.pairs_a[lightest] += current_a

    @property
    def worst_a(self) -> float:
        """Most loaded line. It feeds two line pairs whose currents are 60 degrees apart."""
        _, second, first = sorted(self.pairs_a)
        return self.three_phase_a + math.sqrt(first**2 + second**2 + first * second)


def _overload_relay(contactor: ContactorSpec, current_a: float) -> tuple[str, str, str]:
    """Manufacturer, part and BOM status. Only the LS frame sizes are known by name."""
    setting = f"{current_a:.1f}A"
    if contactor.vendor == "LS Electric" and contactor.rated_a <= 150:
        frame = next(f for f in (32, 63, 95, 150) if contactor.rated_a <= f)
        return contactor.vendor, f"MT-{frame} ({setting})", "Active"
    return contactor.vendor, f"Overload relay class 10A, {setting}", UNCONFIRMED


class _Sizing:
    def __init__(
        self, project: Project, plc_modules: list[PlcModule],
        custom_catalog: list[CustomCatalogItem], custom_macros: list[CustomEplanMacro],
    ) -> None:
        self.project = project
        self.settings = project.settings
        self.plc_modules = plc_modules
        self.macros = {m.target_load_type: m for m in custom_macros}
        self.select = _Selector(project.settings.preferred_vendor, custom_catalog)
        self.sys_v, self.sys_p = POWER_SYSTEM_SPECS[project.settings.power_system]
        self.ambient = project.settings.ambient_temp_c
        # Smallest power conductor: IEC 60204-1 Table 5, or 14 AWG in UL 508A
        self.min_power_sq = 2.5 if project.settings.standard_profile == "UL 508A" else 1.5

        self.bom = _Bom()
        self.unresolved: list[UnresolvedPart] = []
        self.calcs: list[LoadCalculationResult] = []
        self.devices: list[PanelDevice] = []
        self.counters: dict[str, int] = {}
        self.heat_w = 0.0
        self.dc24_a = 0.0
        self.connected_kw = 0.0
        self.demand_kw = 0.0
        self.starting_delta_a = 0.0
        self.motion_a = 0.0
        self.rated = _LineCurrents(self.sys_p)
        self.demand = _LineCurrents(self.sys_p)
        self.secondary_va = 0.0
        self.secondary_demand_va = 0.0
        self.secondary_three_phase = False
        self.largest_branch_a = 0
        self.power_terminals = 0
        self.dc_terminals = 0

    # -- helpers ------------------------------------------------------------

    def next_tags(self, letter: str, count: int) -> int:
        first = self.counters.get(letter, 0) + 1
        self.counters[letter] = first + count - 1
        return first

    def missing(self, item: UnresolvedItem, tag: str, required: str, category: str, qty: int = 1) -> str:
        """Record a part nobody can supply and return the text shown in its place."""
        self.unresolved.append(UnresolvedPart(item=item, target_tag=tag, required=required))
        text = f"{NOT_SELECTED} ({required})"
        self.bom.add(category, "-", text, f"No catalog part: {required}", qty, 0, 0, tag, "Unresolved")
        return text

    def device(self, tag: str, label: str, part: str, zone, size, heat_w: float, clearance: float = 0.0, unit_tag: str = "") -> None:
        self.devices.append(PanelDevice(tag, label, part, zone, size, round(heat_w, 1), clearance, unit_tag))
        self.heat_w += heat_w

    def pick_breaker(self, required_a: float, tag: str, count: int, category: str = "차단기 (MCCB)") -> BreakerSpec:
        found = self.select.breaker(required_a)
        if found:
            spec, status = found
            self.bom.add(category, spec.vendor, spec.part_number, spec.spec, count, spec.price_krw, spec.lead_days, tag, status)
            self.largest_branch_a = max(self.largest_branch_a, spec.rated_a)
            return spec
        rated = math.ceil(required_a)
        text = self.missing("breaker", tag, f">= {rated} A", category, count)
        return BreakerSpec("-", text, rated, 3, 0, text, 0, 0, heat_w=2.5 + rated * 0.06)

    def pick_wire(self, tag: str, required_a: float, load_a: float, volts: int, phases: int, length_m: float, limit_pct: float, pf: float) -> WireChoice:
        min_sq = 0.75 if volts <= 24 else self.min_power_sq
        wire = select_wire(required_a, load_a, volts, phases, length_m, self.ambient, limit_pct, pf, min_sq)
        if wire:
            return wire
        self.unresolved.append(
            UnresolvedPart(item="wire", target_tag=tag, required=f"{required_a:.0f} A, {length_m:g} m, max. {limit_pct:g} % drop")
        )
        largest = select_wire(0.0, 0.0, volts, phases, length_m, self.ambient)
        assert largest is not None
        drop = voltage_drop_pct(MAX_WIRE_SQ, load_a / 4, volts, phases, length_m, pf)
        return WireChoice(MAX_WIRE_SQ, 4, 0.0, drop)

    def add_result(self, load: LoadUnit, dev_tag: str, formula: str, wire: WireChoice, **values) -> None:
        macro = self.macros.get(load.load_type)
        self.calcs.append(
            LoadCalculationResult(
                unit_id=load.id,
                tag=load.tag,
                name=load.name,
                load_type=load.load_type,
                quantity=load.quantity,
                iec_device_tag=dev_tag,
                eplan_macro=macro.eplan_file if macro else EPLAN_MACRO_MAP[load.load_type],
                eplan_macro_variant=macro.variant if macro else "A",
                wire_sq=wire.sq,
                wire_parallel=wire.parallel,
                wire_awg=sq_to_awg(wire.sq),
                wire_ampacity_a=wire.ampacity_a,
                voltage_drop_pct=wire.voltage_drop_pct,
                formula_trace=formula,
                **values,
            )
        )

    # -- loads --------------------------------------------------------------

    def fed_by_transformer(self, load: LoadUnit) -> bool:
        return self.sys_v >= 380 and load.voltage <= SECONDARY_V * 1.1

    def size_power_load(self, load: LoadUnit) -> None:
        qty = load.quantity
        volts = load.voltage
        phases = load.phases if load.phases in (1, 3) else self.sys_p
        kind = load.load_type
        pf, eff = (1.0, 1.0) if kind == "heater" else (load.power_factor, load.efficiency)
        root = math.sqrt(3) if phases == 3 else 1.0
        rated_a = load.power_kw * 1000.0 / (root * volts * pf * eff)
        formula = (
            f"I = {load.power_kw:g} kW × 1000 / ({'√3 × ' if phases == 3 else ''}{volts} V × {pf:.2f} × {eff:.2f}) = {rated_a:.2f} A"
        )
        design_a = rated_a * WIRE_FACTOR
        start_a = rated_a * STARTING_FACTOR[kind]

        q_first = self.next_tags("Q", qty)
        q_tag = tag_range("Q", q_first, qty)
        breaker = self.pick_breaker(rated_a * BREAKER_FACTOR[kind], q_tag, qty)
        # The breaker protects the cable against overload (IEC 60364-4-43: Ib <= In <= Iz). Only a
        # direct-on-line motor has an overload relay for that, so its breaker may be larger.
        required_a = design_a if kind == "motor_dol" else max(design_a, breaker.rated_a)
        wire = self.pick_wire(load.tag, required_a, rated_a, volts, phases, load.cable_length_m, 3.0, pf)

        contactor_part: str | None = None
        drive_part: str | None = None
        letter = "E" if kind == "heater" else "M"
        dev_tag = tag_range(letter, self.next_tags(letter, qty), qty)
        unit_heat = 0.0
        unit_dc_a = {"motor_dol": 0.12, "motor_inv": 0.08, "servo": 0.25, "heater": 0.10}[kind]

        for i in range(qty):
            size = breaker_size(breaker.rated_a)
            self.device(f"-Q{q_first + i}", f"{load.name} MCCB", breaker.part_number, "POWER", size, breaker.heat_w, unit_tag=load.tag)

        if kind in ("motor_dol", "heater"):
            category = "전자접촉기 (MC)" if kind == "motor_dol" else "SSR / 접촉기"
            k_first = self.next_tags("K", qty)
            k_tag = switch_tag = tag_range("K", k_first, qty)
            found = self.select.contactor(rated_a * CONTACTOR_FACTOR)
            contactor_rating = math.ceil(rated_a * CONTACTOR_FACTOR)
            if found:
                contactor, status = found
                contactor_part, contactor_rating, unit_heat = contactor.part_number, contactor.rated_a, contactor.heat_w
                spec = contactor.spec if kind == "motor_dol" else f"히터 제어용 {contactor.spec}"
                self.bom.add(category, contactor.vendor, contactor.part_number, spec, qty, contactor.price_krw, contactor.lead_days, k_tag, status)
            else:
                contactor_part = self.missing("contactor", k_tag, f">= {contactor_rating} A", category, qty)
                unit_heat = contactor_rating * 0.06
            w, h, d = contactor_size(contactor_rating)
            if kind == "motor_dol":
                f_tag = tag_range("F", self.next_tags("F", qty), qty)
                if found:
                    maker, part, status = _overload_relay(contactor, rated_a)
                    self.bom.add("열동계전기 (THR)", maker, part, f"과부하 계전기 설정 {rated_a:.1f}A", qty, 24000, 3, f_tag, status)
                unit_heat += 3.0
                h += 70  # overload relay mounted below the contactor
            else:
                b_tag = tag_range("B", self.next_tags("B", qty), qty)
                self.bom.add("온도조절기", "Autonics", "TK4S-14RN", "PID 디지털 온도조절기 48x48", qty, 58000, 2, b_tag)
            for i in range(qty):
                self.device(f"-K{k_first + i}", f"{load.name} MC", contactor_part, "POWER", (w, h, d), unit_heat, unit_tag=load.tag)
        else:
            drive_kind, category = ("inverter", "인버터 (VFD)") if kind == "motor_inv" else ("servo", "서보 드라이브")
            u_first = self.next_tags("U", qty)
            u_tag = switch_tag = tag_range("U", u_first, qty)
            found_drive = self.select.drive(drive_kind, load.power_kw, volts)
            drive_kw = load.power_kw
            if found_drive:
                drive, status = found_drive
                drive_part, drive_kw = drive.part_number, drive.rated_kw
                self.bom.add(category, drive.vendor, drive.part_number, drive.spec, qty, drive.price_krw, drive.lead_days, u_tag, status)
            else:
                drive_part = self.missing("drive", u_tag, f">= {load.power_kw:g} kW, {volts} V", category, qty)
            unit_heat = load.power_kw * (35.0 if kind == "motor_inv" else 42.0) + (12.0 if kind == "servo" else 0.0)
            z_first = self.add_emi_filter(load, rated_a, phases) if kind == "motor_inv" and load.has_emi_filter else 0
            for i in range(qty):
                if z_first:
                    self.device(f"-Z{z_first + i}", f"{load.name} EMI", "EMI filter", "DRIVE", (55, 200, 90), 0.0, unit_tag=load.tag)
                self.device(
                    f"-U{u_first + i}", f"{load.name} Drive", drive_part, "DRIVE", drive_size(drive_kind, drive_kw),
                    unit_heat, clearance=100.0, unit_tag=load.tag,
                )

        self.connected_kw += load.power_kw * qty
        self.demand_kw += load.power_kw * qty * load.demand_factor
        self.dc24_a += unit_dc_a * qty
        self.power_terminals += qty * len(field_conductors(kind, phases))
        bus_a = rated_a * volts / self.sys_v
        if self.fed_by_transformer(load):
            va = root * volts * rated_a * qty
            self.secondary_va += va
            self.secondary_demand_va += va * load.demand_factor
            self.secondary_three_phase |= phases == 3
        else:
            bus_a = rated_a
            self.rated.add(rated_a, phases, qty)
            self.demand.add(rated_a * load.demand_factor, phases, qty)
        self.starting_delta_a = max(self.starting_delta_a, bus_a * (STARTING_FACTOR[kind] - 1.0))
        if kind in MOTION_LOADS:
            self.motion_a += bus_a * qty

        self.add_result(
            load, dev_tag, formula, wire,
            voltage_v=volts,
            phases=phases,
            rated_current_a=round(rated_a, 2),
            design_current_a=round(design_a, 2),
            starting_current_a=round(start_a, 2),
            breaker_rating_a=breaker.rated_a,
            breaker_icu_ka=breaker.icu_ka,
            breaker_part=breaker.part_number,
            breaker_tag=q_tag,
            switch_tag=switch_tag,
            contactor_part=contactor_part,
            drive_part=drive_part,
            dc24v_current_a=round(unit_dc_a * qty, 2),
            heat_loss_w=round((unit_heat + breaker.heat_w) * qty, 1),
        )

    def add_emi_filter(self, load: LoadUnit, rated_a: float, phases: int) -> int:
        first = self.next_tags("Z", load.quantity)
        tag = tag_range("Z", first, load.quantity)
        match = next((f for f in (EMI_FILTERS_3P if phases == 3 else EMI_FILTERS_1P) if f[0] >= rated_a), None)
        if match:
            rating, part = match
            spec, price = f"{phases}상 인버터 입력 EMI 필터 {rating}A", 85000 + (rating - 7) * 2500
            self.bom.add("노이즈 필터 (EMI)", "Schaffner", part, spec, load.quantity, price, 5, tag, _status(phases == 3))
        else:
            self.missing("emi_filter", tag, f"{phases}-phase, >= {math.ceil(rated_a)} A", "노이즈 필터 (EMI)", load.quantity)
        return first

    def size_dc_group(self, load: LoadUnit) -> None:
        """Solenoid valves and sensors on circuit protectors of at most 10 A each."""
        solenoid = load.load_type == "solenoid_group"
        qty = load.quantity
        unit_a = SOLENOID_A if solenoid else SENSOR_A
        total_a = unit_a * qty
        groups = max(1, math.ceil(total_a * WIRE_FACTOR / DC_GROUP_MAX_A))
        group_a = unit_a * math.ceil(qty / groups)
        minimum = 2 if solenoid else 4
        cp_a = next(r for r in CP_RATINGS_A if r >= max(group_a * WIRE_FACTOR, minimum) or r == CP_RATINGS_A[-1])
        wire = self.pick_wire(load.tag, max(group_a * WIRE_FACTOR, cp_a), group_a, 24, 0, load.cable_length_m, 5.0, 1.0)

        letter = "Y" if solenoid else "B"
        dev_tag = tag_range(letter, self.next_tags(letter, qty), qty)
        cp_part = f"CP-2P-{cp_a}A (DC24V)"
        f_first = self.next_tags("F", groups)
        cp_tag = tag_range("F", f_first, groups)
        self.bom.add("서킷 프로텍터 (CP)", self.settings.preferred_vendor, cp_part, f"DC24V 제어회로 보호용 {cp_a}A", groups, 26000, 3, cp_tag, UNCONFIRMED)
        for i in range(groups):
            self.device(f"-F{f_first + i}", f"{load.name} CP", cp_part, "CONTROL", (36, 90, 70), 1.0, unit_tag=load.tag)

        if solenoid:
            k_first = self.next_tags("KY", qty)
            self.bom.add("릴레이 보드", "Omron", "G2R-1-SN DC24V", "중간 릴레이 + 소켓 세트 (솔레노이드 구동)", qty, 9500, 2, tag_range("KY", k_first, qty))
            if load.has_surge_suppressor:
                self.bom.add("서지 억제기", "Phoenix Contact", "PLC-RSC-24DC/21", "플라이백 다이오드 내장 서지 보호", qty, 4500, 2, dev_tag)
            blocks = strip_blocks(
                f"-KY{k_first}", f"{load.name} relay", "G2R-1-SN DC24V", "CONTROL", qty, 16.0, 90.0, 80.0, 1.2, unit_tag=load.tag
            )
            self.devices.extend(blocks)
        else:
            self.bom.add("센서 분배 단자대", "Phoenix Contact", "PT 2.5-3L", "3단 센서용 푸시인 단자대", qty, 3200, 2, dev_tag)
            self.dc_terminals += qty
        heat = qty * (1.2 if solenoid else 0.25)
        self.heat_w += heat
        self.dc24_a += total_a
        self.add_result(
            load, dev_tag, f"I = {qty} × {unit_a} A = {total_a:.2f} A (DC 24 V, all on), {groups} circuit(s)", wire,
            voltage_v=24,
            phases=0,
            rated_current_a=round(total_a, 2),
            design_current_a=round(total_a * WIRE_FACTOR, 2),
            starting_current_a=round(total_a * (1.1 if solenoid else 1.0), 2),
            breaker_rating_a=cp_a,
            breaker_part=cp_part,
            breaker_tag=cp_tag,
            dc24v_current_a=round(total_a, 2),
            heat_loss_w=round(heat, 1),
        )

    def size_safety(self, load: LoadUnit) -> None:
        """Safety relay, emergency stops and the contactors that disconnect all motion loads."""
        level = load.safety_level or "PLd"
        vendor = self.settings.preferred_vendor
        part, spec, price, lead = SAFETY_RELAY_BY_VENDOR[vendor]
        number = self.next_tags("K_SAF", 1)
        dev_tag = f"-K_SAF{number}"
        self.bom.add("안전 릴레이", vendor, part, spec, 1, price, lead, dev_tag)
        s_first = self.next_tags("S_EMG", load.quantity)
        self.bom.add("비상정지 스위치", "IDEC", "XW1E-BV402M-R", "Ø22 2NC 강제개리 비상정지", load.quantity, 28000, 3, tag_range("S_EMG", s_first, load.quantity))
        self.device(dev_tag, "Safety relay", part, "CONTROL", (45, 100, 120), 6.0, unit_tag=load.tag)

        count = 1 if level == "PLc" else 2
        k_first = self.next_tags("K_S", count)
        k_tag = tag_range("K_S", k_first, count)
        required_a = max(18.0, self.motion_a)
        category = "안전 이중화 접촉기"
        found = self.select.contactor(required_a)
        rating = math.ceil(required_a)
        contactor_heat = rating * 0.06
        if found:
            contactor, status = found
            contactor_part, rating, contactor_heat = contactor.part_number, contactor.rated_a, contactor.heat_w
            self.bom.add(category, contactor.vendor, contactor.part_number, f"안전 차단용 {contactor.spec} (EDM 피드백)", count, contactor.price_krw, contactor.lead_days, k_tag, status)
        else:
            contactor_part = self.missing("contactor", k_tag, f">= {rating} A", category, count)
        for i in range(count):
            self.device(f"-K_S{k_first + i}", "Safety contactor", contactor_part, "POWER", contactor_size(rating), contactor_heat, unit_tag=load.tag)

        dc_a = 0.05 + 0.2 * count
        self.dc24_a += dc_a
        wire = self.pick_wire(load.tag, 4.0, dc_a, 24, 0, load.cable_length_m, 5.0, 1.0)
        cp_part = "CP-2P-4A (DC24V)"
        f_tag = f"-F{self.next_tags('F', 1)}"
        self.bom.add("서킷 프로텍터 (CP)", vendor, cp_part, "DC24V 제어회로 보호용 4A", 1, 26000, 3, f_tag, UNCONFIRMED)
        self.device(f_tag, "Safety circuit CP", cp_part, "CONTROL", (36, 90, 70), 1.0, unit_tag=load.tag)
        self.add_result(
            load, dev_tag,
            f"{level}: {'dual' if count == 2 else 'single'}-channel shutdown, contactors for {self.motion_a:.1f} A of motion loads", wire,
            voltage_v=24,
            phases=0,
            rated_current_a=round(dc_a, 2),
            design_current_a=round(dc_a * WIRE_FACTOR, 2),
            starting_current_a=round(dc_a, 2),
            breaker_rating_a=4,
            breaker_part=cp_part,
            breaker_tag=f_tag,
            switch_tag=k_tag,
            contactor_part=contactor_part,
            dc24v_current_a=round(dc_a, 2),
            heat_loss_w=round(6.0 + contactor_heat * count, 1),
        )

    # -- panel infrastructure ------------------------------------------------

    def add_plc(self) -> None:
        catalog = PLC_CATALOG[self.settings.plc_vendor]
        for mod in self.plc_modules:
            item = catalog[mod.module_type]
            tag = f"-A1.{mod.slot}"
            self.bom.add(f"PLC ({mod.module_type})", item.vendor, item.part_number, item.spec, 1, item.price_krw, item.lead_days, tag)
            self.dc24_a += item.dc24v_a
            width = 55.0 if mod.module_type in ("PSU", "CPU") else 35.0
            self.device(tag, f"PLC {mod.module_type} (slot {mod.slot})", item.part_number, "CONTROL", (width, 125, 115), item.heat_w)
        bases = PLC_BASES.get(self.settings.plc_vendor)
        if not bases:
            return
        io_modules = sum(1 for mod in self.plc_modules if mod.channels > 0)
        base = next((b for b in bases if b.io_slots >= io_modules), None)
        if base:
            self.bom.add("PLC (BASE)", self.settings.plc_vendor, base.part_number, f"베이스 / 레일 (I/O {base.io_slots} slot)", 1, base.price_krw, base.lead_days, "-A1")
        else:
            self.missing("plc_rack", "-A1", f"{io_modules} I/O modules, max. {bases[-1].io_slots} per rack", "PLC (BASE)")

    def add_dc_supply(self) -> tuple[str, float, int, float, bool]:
        """24 V supply. Returns part number, capacity, unit count, required current and whether it is on the mains."""
        required_a = max(self.dc24_a * WIRE_FACTOR, 2.0)
        category = "SMPS (DC24V)"
        found = self.select.smps(required_a)
        output_w = self.dc24_a * 24.0
        va = output_w / (SMPS_EFFICIENCY * SMPS_POWER_FACTOR)
        loss_w = output_w * (1.0 / SMPS_EFFICIENCY - 1.0)
        if found:
            spec, count, status = found
            part, capacity, size = spec.part_number, spec.output_a * count, smps_size(spec.output_a)
            self.bom.add(category, spec.vendor, spec.part_number, spec.spec, count, spec.price_krw, spec.lead_days, tag_range("G", 1, count), status)
            on_mains = self.sys_v < 380 or voltage_matches(self.sys_v, spec.input_v)
        else:
            part, capacity, count, size = self.missing("smps", "-G1", f">= {required_a:.0f} A", category), 0.0, 1, smps_size(9999)
            on_mains = self.sys_v < 380
        for i in range(count):
            self.device(f"-G{i + 1}", "DC 24V SMPS", part, "CONTROL", size, loss_w / count, clearance=40.0)
        self.add_control_load(va, on_mains)
        return part, capacity, count, required_a, on_mains

    def add_control_load(self, va: float, on_mains: bool) -> None:
        if on_mains or self.sys_v < 380:
            self.rated.add(va / self.sys_v, 1)
            self.demand.add(va / self.sys_v, 1)
        else:
            self.secondary_va += va
            self.secondary_demand_va += va

    def add_transformer(self) -> tuple[str | None, float]:
        """Step-down transformer for 220 V loads and the control supply of a 380 to 480 V panel."""
        if self.sys_v < 380 or self.secondary_va == 0:
            return None, 0.0
        required_kva = self.secondary_va * WIRE_FACTOR / 1000.0
        category = "강압 변압기 (Transformer)"
        spec = select_control_transformer(required_kva)
        kva = spec.kva if spec else math.ceil(required_kva)
        if spec:
            part, heat_w = spec.part_number, spec.heat_w
            self.bom.add(category, spec.vendor, part, spec.spec, 1, spec.price_krw, spec.lead_days, "-T1")
        else:
            part, heat_w = self.missing("transformer", "-T1", f">= {required_kva:.1f} kVA", category), kva * 20.0
        phases = 3 if self.secondary_three_phase else 1
        root = math.sqrt(3) if phases == 3 else 1.0
        self.rated.add(self.secondary_va / (root * self.sys_v), phases)
        self.demand.add(self.secondary_demand_va / (root * self.sys_v), phases)
        # Twice the rated primary current lets the inrush pass (IEC 60204-1, 7.2.7).
        breaker = self.pick_breaker(kva * 1000.0 / (root * self.sys_v) * 2.0, "-QT1", 1)
        self.device("-QT1", "Transformer MCCB", breaker.part_number, "POWER", breaker_size(breaker.rated_a), breaker.heat_w)
        self.device("-T1", "Step-down transformer", part, "POWER", transformer_size(kva), heat_w)
        return part, kva

    def add_terminals(self) -> None:
        channels = sum(mod.used_channels for mod in self.plc_modules)
        control = channels + self.dc_terminals
        self.bom.add("단자대 (Terminal Block)", "Phoenix Contact", "UT 4", "동력 배선 단자대 + 엔드브라켓", max(self.power_terminals, 4), 1800, 2, "-X1")
        self.bom.add("단자대 (Terminal Block)", "Phoenix Contact", "PT 2.5", "제어 배선 푸시인 단자대 + 엔드브라켓", max(channels, 4), 1500, 2, "-X2")
        self.devices += strip_blocks("-X1", "Power terminals", "UT 4", "TERMINAL", max(self.power_terminals, 4), 8.2, 65.0, 50.0)
        self.devices += strip_blocks("-X2", "Control terminals", "PT 2.5", "TERMINAL", max(control, 4), 5.2, 65.0, 45.0)

    # -- network -------------------------------------------------------------

    def check_selectivity(
        self, main: BreakerSpec, source: Impedance, earth_loop: Impedance, transformer_kva: float
    ) -> list[SelectivityBranchItem]:
        """``source`` is the path of a short circuit up to the panel, ``earth_loop`` that of an earth fault."""
        internal: dict[float, Impedance] = {}
        lengths = {load.id: load.cable_length_m for load in self.project.loads}
        items = []
        for calc in self.calcs:
            if calc.load_type not in POWER_LOADS:
                continue
            area = calc.wire_sq * calc.wire_parallel
            wiring = internal.setdefault(area, cable_impedance(PANEL_WIRE_M, area))
            behind_t1 = transformer_kva > 0 and self.sys_v >= 380 and calc.voltage_v <= SECONDARY_V * 1.1
            if behind_t1:
                ratio = SECONDARY_V / self.sys_v
                upstream = source.scaled(ratio**2 * (1.0 if self.secondary_three_phase else 2.0))
                upstream += transformer_impedance(transformer_kva, TRANSFORMER_IMPEDANCE_PCT, SECONDARY_V, 0.8)
                volts, phases = SECONDARY_V, 3 if self.secondary_three_phase else 1
                fault_ka = fault_current_ka(volts, phases, upstream, wiring)
                loop = upstream  # the secondary side is earthed in the panel
                upstream_a = main.rated_a / ratio
            else:
                volts, phases = self.sys_v, self.sys_p
                fault_ka = fault_current_ka(volts, phases, source, wiring)
                loop = earth_loop
                upstream_a = float(main.rated_a)
            rating_ratio = round(upstream_a / calc.breaker_rating_a, 2)
            status: Literal["TOTAL", "PARTIAL", "NON_SELECTIVE"]
            # Up to the magnetic trip of the main breaker (about 8 x In) only the branch breaker trips.
            if rating_ratio >= 2.5 and fault_ka * 1000.0 < 8.0 * upstream_a:
                status, note = "TOTAL", f"Rating ratio {rating_ratio}, fault current below the magnetic trip of -Q0"
            elif rating_ratio >= 1.6:
                status, note = "PARTIAL", f"Rating ratio {rating_ratio}. Above {8.0 * upstream_a / 1000:.1f} kA check the vendor's selectivity table"
            else:
                status, note = "NON_SELECTIVE", f"Rating ratio {rating_ratio} is below 1.6: -Q0 may trip as well"
            items.append(
                SelectivityBranchItem(
                    tag=calc.tag,
                    name=calc.name,
                    upstream_part=main.part_number,
                    upstream_rating_a=main.rated_a,
                    downstream_part=calc.breaker_part,
                    downstream_rating_a=calc.breaker_rating_a,
                    downstream_icu_ka=calc.breaker_icu_ka,
                    ik3_branch_ka=fault_ka,
                    # Behind a drive its electronics switch off, not the breaker.
                    ik1_end_a=None if calc.drive_part else round(
                        earth_fault_current_ka(volts, phases, loop, lengths[calc.unit_id], area) * 1000.0
                    ),
                    selectivity_ratio=rating_ratio,
                    coordination_status=status,
                    breaking_ok=calc.breaker_icu_ka >= fault_ka,
                    note=note,
                )
            )
        return items

    # -- everything ----------------------------------------------------------

    def run(self) -> ElectricalDesign:
        # Safety contactors carry all motion loads, so the result must not depend on the order of the loads.
        for load in self.project.loads:
            if load.load_type in POWER_LOADS:
                self.size_power_load(load)
            elif load.load_type != "safety_circuit":
                self.size_dc_group(load)
        for load in self.project.loads:
            if load.load_type == "safety_circuit":
                self.size_safety(load)
        order = {load.id: index for index, load in enumerate(self.project.loads)}
        self.calcs.sort(key=lambda calc: order[calc.unit_id])

        self.add_plc()
        if self.settings.plc_vendor not in ("Omron", "Beckhoff"):  # those are fed with 24 V DC
            self.add_control_load(PLC_PSU_VA, on_mains=False)
        smps_part, smps_capacity, smps_count, smps_required, smps_on_mains = self.add_dc_supply()
        transformer_part, transformer_kva = self.add_transformer()
        self.add_terminals()

        # Main breaker, incoming cable and surge protection
        demand_a = self.demand.worst_a
        required_a = max(demand_a * WIRE_FACTOR, demand_a + self.starting_delta_a * 0.35, 15.0)
        selective_a = max(required_a, self.largest_branch_a * SELECTIVITY_RATIO)
        if self.select.breaker(selective_a):
            required_a = selective_a
        main = self.pick_breaker(required_a, "-Q0", 1, "주 차단기 (Main MCCB)")
        self.heat_w += main.heat_w
        feeder_m = self.settings.feeder_length_m
        main_wire = self.pick_wire("-Q0", main.rated_a, demand_a, self.sys_v, self.sys_p, feeder_m, 2.0, 0.9)
        self.bom.add("서지 보호기 (SPD)", "Phoenix Contact", "VAL-MS 320/3+1", "Type 2 3상 서지 보호기 (40kA)", 1, 165000, 4, "-F0")
        self.heat_w += 1.0
        self.devices[:0] = [
            PanelDevice("-Q0", "Main MCCB", main.part_number, "POWER", breaker_size(main.rated_a), round(main.heat_w, 1)),
            PanelDevice("-F0", "Surge protector (SPD)", "VAL-MS 320/3+1", "POWER", (72, 95, 65), 1.0),
        ]

        enclosure, placement = self.choose_enclosure()
        self.bom.add(
            "제어반 외함", "Rittal", enclosure.part_number,
            f"IP55 분체도장 외함 {enclosure.width // enclosure.bays} × {enclosure.height} × {enclosure.depth} mm",
            enclosure.bays, enclosure.price_krw, 7, "=A1+P1", UNCONFIRMED,
        )
        thermal, cooling_text, cooling = analyse_thermal(
            enclosure.width, enclosure.height, enclosure.depth, self.settings.enclosure_install_type,
            self.ambient, self.settings.max_internal_temp_c, self.heat_w, enclosure.max_cooling_units,
        )
        self.bom.add(cooling.category, "Rittal", cooling.part_number, cooling.spec, cooling.quantity, cooling.price_krw, cooling.lead_days, cooling.tag, UNCONFIRMED)

        transformer = transformer_impedance(self.settings.supply_transformer_kva, self.settings.supply_impedance_pct, self.sys_v)
        feeder = cable_impedance(feeder_m, main_wire.sq * main_wire.parallel)
        at_panel = transformer + (feeder if self.sys_p == 3 else feeder.scaled(2.0))
        ik_main = fault_current_ka(self.sys_v, self.sys_p, transformer, feeder)
        area = main_wire.sq * main_wire.parallel
        earth_loop = transformer + cable_impedance(feeder_m, area, RHO_80C) + cable_impedance(feeder_m, protective_conductor_sq(area), RHO_80C)
        checks = self.check_selectivity(main, at_panel, earth_loop, transformer_kva)
        counts = {status: sum(1 for c in checks if c.coordination_status == status) for status in ("TOTAL", "PARTIAL", "NON_SELECTIVE")}
        on_mains = [c.breaker_icu_ka for c in self.calcs if c.load_type in POWER_LOADS and not (self.sys_v >= 380 and c.voltage_v <= SECONDARY_V * 1.1)]

        summary = PowerSummary(
            system_voltage_v=self.sys_v,
            phases=self.sys_p,
            total_connected_kw=round(self.connected_kw, 2),
            total_demand_kw=round(self.demand_kw, 2),
            total_rated_current_a=round(self.rated.worst_a, 2),
            total_demand_current_a=round(demand_a, 2),
            main_breaker_rating_a=main.rated_a,
            main_breaker_icu_ka=main.icu_ka,
            main_breaker_part=main.part_number,
            main_wire_sq=main_wire.sq,
            main_wire_parallel=main_wire.parallel,
            main_wire_awg=sq_to_awg(main_wire.sq),
            main_wire_ampacity_a=main_wire.ampacity_a,
            panel_sccr_ka=min([main.icu_ka, *on_mains]),
            ik3_main_ka=ik_main,
            ip_peak_ka=peak_current_ka(ik_main, at_panel),
            ik1_min_ka=earth_fault_current_ka(self.sys_v, self.sys_p, transformer, feeder_m, main_wire.sq * main_wire.parallel),
            main_breaking_margin_pct=round((main.icu_ka - ik_main) / main.icu_ka * 100.0, 1) if main.icu_ka else 0.0,
            selectivity_summary=f"TOTAL {counts['TOTAL']} / PARTIAL {counts['PARTIAL']} / NON-SEL {counts['NON_SELECTIVE']}",
            selectivity_checks=checks,
            thermal_analysis=thermal,
            transformer_part=transformer_part,
            transformer_kva=transformer_kva,
            transformer_phases=(3 if self.secondary_three_phase else 1) if transformer_kva else 0,
            total_dc24v_current_a=round(self.dc24_a, 2),
            smps_required_a=round(smps_required, 2),
            smps_selected_part=smps_part,
            smps_capacity_a=smps_capacity,
            smps_count=smps_count,
            smps_on_mains=smps_on_mains,
            total_heat_loss_w=round(self.heat_w, 1),
            cooling_required_m3h=thermal.required_airflow_m3h,
            cooling_solution=cooling_text,
            enclosure_size_mm=f"{enclosure.width} × {enclosure.height} × {enclosure.depth} mm ({enclosure.label})",
            enclosure_part=enclosure.part_number,
            unresolved_parts=self.unresolved,
        )
        return ElectricalDesign(summary, self.calcs, self.bom.sorted_items(), placement)

    def choose_enclosure(self) -> tuple[EnclosureSpec, Placement]:
        """Smallest enclosure whose mounting plate takes every device, else the largest one."""
        for enclosure in ENCLOSURES:
            placement = place_devices(self.devices, enclosure)
            if not placement.overflow:
                return enclosure, placement
        return enclosure, placement  # the layout reports the devices that do not fit


def compute_electrical_and_bom(
    project: Project,
    plc_modules: list[PlcModule],
    custom_catalog: list[CustomCatalogItem],
    custom_macros: list[CustomEplanMacro],
) -> ElectricalDesign:
    return _Sizing(project, plc_modules, custom_catalog, custom_macros).run()
