"""Electrical sizing, component selection, thermal design and the bill of materials.

Company catalog items take priority over the built-in catalog. A part that no catalog can supply is
recorded in ``PowerSummary.unresolved_parts`` and appears in the BOM as an open line; it is never
replaced by a smaller one.

Coolers and fans are chosen last, from the heat of everything else, but they also load the supply. The design is
therefore repeated with the cooling found by the previous pass until the choice no longer changes.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Literal

from backend.catalog import (
    BAYING_KIT,
    EMI_FILTERS_1P,
    EMI_FILTERS_3P,
    ENCLOSURES,
    MIN_POWER_WIRE_SQ,
    PLC_CATALOG,
    RELAY_COIL_A,
    SAFETY_RELAY_BY_VENDOR,
    SIDE_PANELS,
    SPD_BY_PHASES,
    TRANSFORMER_IMPEDANCE_PCT,
    WIRE_AMPACITY_TABLE,
    BreakerSpec,
    CoilPower,
    ContactorSpec,
    DriveSpec,
    EnclosureSpec,
    SmpsSpec,
    TransformerSpec,
    WireChoice,
    coil_power,
    existing_cable,
    select_breaker,
    select_contactor,
    select_control_transformer,
    select_drive,
    select_smps,
    select_wire,
    sq_to_awg,
    typical_drive_input_a,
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
from backend.engine.plc_rack import plan_rack, rack_number
from backend.engine.thermal import COOLER_BREAKERS, COOLING_VOLTAGE, Cooling, analyse_thermal
from backend.models import (
    BomItem,
    CustomCatalogItem,
    CustomEplanMacro,
    LoadCalculationResult,
    LoadUnit,
    PlcModule,
    PowerSummary,
    Project,
    SafetyGroup,
    SelectivityBranchItem,
    SupplyCircuit,
    UnresolvedItem,
    UnresolvedPart,
)
from backend.outlines import (
    CIRCUIT_PROTECTOR,
    PLC_SUPPLY,
    RELAY_DEPTH,
    RELAY_HEIGHT,
    RELAY_PITCH,
    SAFETY_RELAY,
    SMALL_BREAKER,
    SMALL_BREAKER_3P,
    SURGE_PROTECTOR,
    breaker_size,
    contactor_size,
    drive_size,
    emi_filter_size,
    plc_module_size,
    smps_size,
    terminal_pitch_mm,
    transformer_size,
)
from backend.overload_relays import overload_relay_series, select_overload_relay
from backend.part_text import has_ac_coil, plain, stated_icu_ka, stated_phases, stated_poles, stated_voltages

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
SECONDARY_BUSBAR = "-WT1"
MAX_WIRE_SQ = WIRE_AMPACITY_TABLE[-1][0]
PANEL_WIRE_M = 3.0  # assumed length of a supply circuit inside the panel
COOLER_WIRE_M = 5.0

SMPS_EFFICIENCY = 0.88
SMPS_POWER_FACTOR = 0.90

# Current factors (multiples of the rated current)
WIRE_FACTOR = 1.25
BREAKER_FACTOR = {"motor_dol": 2.0, "motor_inv": 1.45, "servo": 1.45, "heater": 1.25}
STARTING_FACTOR = {"motor_dol": 6.0, "motor_inv": 1.5, "servo": 1.5, "heater": 1.05}
CONTACTOR_FACTOR = 1.15
SAFETY_CONTACTOR_MIN_A = 18.0
# A company part may exceed the matching catalog rating by this much; beyond it the catalog part is used.
CUSTOM_OVERSIZE = 1.6

# BOM status of a part number taken from the maker's catalogue, and of one that still has to be chosen or checked
CATALOG_PART = "Catalog part"
UNCONFIRMED = "Confirm part number"
# Start of the text that stands in for a part no catalog can supply
NOT_SELECTED = "NOT SELECTED"
# A main breaker this much larger than the branch breakers is not tripped by every branch fault.
SELECTIVITY_RATIO = 1.6
MAGNETIC_TRIP_MCCB = 8.0  # lowest usual magnetic trip, in multiples of the rated current
MAGNETIC_TRIP_MCB = 5.0  # characteristic C

# Miniature breaker behind the transformer. It protects the winding against overload, so it follows the rated secondary
# current; above it, NEC 450.3(B) allows 125 % as the highest rating.
MCB_RATINGS_A = (1, 2, 3, 4, 5, 6, 8, 10, 13, 16, 20, 25, 32, 40, 50, 63)
SECONDARY_BREAKER_MAX = 1.25

SOLENOID_A = 0.18
SENSOR_A = 0.04
DC_GROUP_MAX_A = 10.0
CP_RATINGS_A = (2, 4, 6, 10)
SAFETY_CP_RATINGS_A = (4, 6, 10, 16, 20)
SAFETY_RELAY_A = 0.2  # electronics of a safety relay and its monitoring circuit

# (manufacturer, part number, specification, price, lead days)
INTERPOSING_RELAY = ("Omron", "G2R-1-SN DC24(S)", "중간 릴레이 1c 10A + DIN 소켓 P2RF-05-E (PLC 출력과 코일 사이)", 9500, 2)

# Terminals of -X1: largest conductor in mm2 and Phoenix Contact type
POWER_TERMINALS = ((4.0, "UT 4"), (6.0, "UT 6"), (10.0, "UT 10"), (16.0, "UT 16"), (35.0, "UT 35"), (50.0, "UKH 50"), (95.0, "UKH 95"), (150.0, "UKH 150"), (240.0, "UKH 240"))

# Without a tested combination, UL 508A Table SB4.1 rates motor controllers and drives of this size at 5 kA.
UL_DEFAULT_SCCR_KA = 5.0
UL_DEFAULT_SCCR_NO_MOTOR_KA = 10.0

MAX_COOLING_PASSES = 12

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
    "안전 접촉기",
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


def _status(verified: bool) -> str:
    return CATALOG_PART if verified else UNCONFIRMED


def _three_phase_va(single_phase_va: list[float]) -> float:
    """Rating a three-phase transformer needs for one-phase loads between its lines.

    The loads are spread over the three line pairs, largest first; the most loaded line decides.
    """
    lines = _LineCurrents(3)
    for va in sorted(single_phase_va, reverse=True):
        lines.add(va, 1)
    return math.sqrt(3) * lines.worst_a


def _runs_on(spec: str, supply_v: int, phases: int) -> bool:
    """Whether a device with this description can be connected to the supply. What the text does not state is accepted."""
    voltages, stated = stated_voltages(spec), stated_phases(spec)
    return (not voltages or any(voltage_matches(supply_v, v) for v in voltages)) and (not stated or phases in stated)


@dataclass
class _Selector:
    """Picks parts: company catalog first, then the built-in catalog of the preferred vendor.

    A company part is only taken when its description does not contradict the circuit.
    """

    vendor: str
    custom: list[CustomCatalogItem]

    def _match(
        self, category: str, required: float, catalog_rating: float | None, suits: Callable[[str], bool], with_part_number: bool = False,
    ) -> CustomCatalogItem | None:
        def fits(item: CustomCatalogItem) -> bool:
            if item.category != category or item.rated_value < required:
                return False
            if catalog_rating and item.rated_value > catalog_rating * CUSTOM_OVERSIZE:
                return False
            return suits(f"{item.part_number} {item.spec}" if with_part_number else item.spec)

        return min(filter(fits, self.custom), key=lambda item: item.rated_value, default=None)

    def breaker(self, required_a: float, voltage_v: int, phases: int) -> tuple[BreakerSpec, str] | None:
        def suits(spec: str) -> bool:
            highest = max((high for _, high in stated_voltages(spec)), default=voltage_v)
            return highest * 1.05 >= voltage_v and (stated_poles(spec) or 3) >= (3 if phases == 3 else 2)

        standard = select_breaker(self.vendor, required_a, voltage_v)
        own = self._match("MCCB", required_a, standard.rated_a if standard else None, suits)
        if own:
            icu_ka = plain(own.icu_ka or stated_icu_ka(own.spec) or 0)
            spec = BreakerSpec(
                own.manufacturer, own.part_number, plain(own.rated_value), 3, icu_ka, own.spec,
                own.unit_price_krw, own.lead_time_days, heat_w=2.5 + own.rated_value * 0.055,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def contactor(self, required_a: float) -> tuple[ContactorSpec, str] | None:
        standard = select_contactor(self.vendor, required_a)
        # All coils are switched with 24 V DC.
        own = self._match("MC", required_a, standard.rated_a if standard else None, lambda spec: not has_ac_coil(spec), with_part_number=True)
        if own:
            spec = ContactorSpec(
                own.manufacturer, own.part_number, plain(own.rated_value), "DC 24V", own.spec,
                own.unit_price_krw, own.lead_time_days, heat_w=standard.heat_w if standard else 9.5,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def drive(self, kind: str, required_kw: float, supply_v: int, phases: int) -> tuple[DriveSpec, str] | None:
        standard = select_drive(self.vendor, kind, required_kw, supply_v, phases)
        own = self._match(
            "INVERTER" if kind == "inverter" else "SERVO", required_kw, standard.rated_kw if standard else None,
            lambda spec: _runs_on(spec, supply_v, phases),
        )
        if own:
            spec = DriveSpec(
                own.manufacturer, own.part_number, kind, own.rated_value, (supply_v, supply_v), own.spec,
                own.unit_price_krw, own.lead_time_days, phases=(phases,),
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def transformer(self, required_kva: float, primary_v: int, phases: int) -> tuple[TransformerSpec, str] | None:
        def suits(spec: str) -> bool:
            stated, stated_v = stated_phases(spec), stated_voltages(spec)
            if stated and phases not in stated:
                return False
            # More than its rated voltage would saturate the core.
            return not stated_v or any(low * 0.94 <= primary_v <= high * 1.06 for low, high in stated_v)

        standard = select_control_transformer(required_kva)
        own = self._match("TRANSFORMER", required_kva, standard.kva if standard else None, suits)
        if own:
            spec = TransformerSpec(
                own.manufacturer, own.part_number, own.rated_value, own.spec, own.unit_price_krw, own.lead_time_days,
                heat_w=own.rated_value * 18.0,
            )
            return spec, own.lifecycle_status
        return (standard, _status(standard.verified)) if standard else None

    def smps(self, required_a: float, supply_v: int, phases: int) -> tuple[SmpsSpec, int, str] | None:
        """24 V supply for the mains or, on a 380 to 480 V system, for 220 V behind the transformer."""
        def suits(spec: str) -> bool:
            return _runs_on(spec, supply_v, phases) or (phases == 3 and _runs_on(spec, supply_v, 1)) or (supply_v >= 380 and _runs_on(spec, SECONDARY_V, 1))

        standard = select_smps(required_a, supply_v, phases)
        own = self._match("SMPS", required_a, standard and standard[0].output_a * standard[1], suits)
        if own:
            stated = stated_voltages(own.spec) or [(100, 240)]
            input_v = next((v for v in stated if voltage_matches(supply_v, v)), stated[0])
            stated_p = stated_phases(own.spec)
            input_phases = (1 if 1 in stated_p else 3) if stated_p else (3 if input_v[0] >= 300 else 1)
            spec = SmpsSpec(
                own.manufacturer, own.part_number, own.rated_value, int(own.rated_value * 24), own.spec,
                own.unit_price_krw, own.lead_time_days, input_v, input_phases=min(input_phases, phases),
            )
            return spec, 1, own.lifecycle_status
        return (*standard, CATALOG_PART) if standard else None


@dataclass
class _Bom:
    lines: dict[tuple[str, str, str], BomItem] = field(default_factory=dict)

    def add(
        self, category: str, manufacturer: str, part_number: str, spec: str, qty: int,
        unit_price: int, lead_days: int, tag: str, status: str = CATALOG_PART,
    ) -> BomItem:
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
        return line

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


@dataclass
class _SafetySide:
    """The safety contactors ahead of the motion loads on one supply."""

    current_a: float
    tags: list[str] = field(default_factory=list)
    part: str = ""
    rating_a: int | float = 0


class _Sizing:
    def __init__(
        self, project: Project, plc_modules: list[PlcModule],
        custom_catalog: list[CustomCatalogItem], custom_macros: list[CustomEplanMacro],
        cooling: Cooling | None = None, smallest_enclosure: int = 0,
    ) -> None:
        self.project = project
        self.cooling = cooling
        self.smallest_enclosure = smallest_enclosure
        self.settings = project.settings
        self.plc_modules = plc_modules
        self.macros = {m.target_load_type: m for m in custom_macros}
        self.select = _Selector(project.settings.preferred_vendor, custom_catalog)
        self.sys_v, self.sys_p = POWER_SYSTEM_SPECS[project.settings.power_system]
        self.ambient = project.settings.ambient_temp_c
        # Every outgoing circuit also runs inside the panel, which may get as warm as its cooling allows.
        self.wire_temp = max(self.ambient, project.settings.max_internal_temp_c)
        self.min_power_sq = MIN_POWER_WIRE_SQ[project.settings.standard_profile]

        self.bom = _Bom()
        self.unresolved: list[UnresolvedPart] = []
        self.calcs: list[LoadCalculationResult] = []
        self.devices: list[PanelDevice] = []
        self.counters: dict[str, int] = {}
        self.heat_w = 0.0
        self.dc24_a = 0.0
        self.coil_peak_a = 0.0
        self.connected_kw = 0.0
        self.demand_kw = 0.0
        self.starting_delta_a = 0.0
        # Motors and drives of each supply, "-Q0" and "-T1": (current, phases, quantity)
        self.motion: dict[str, list[tuple[float, int, int]]] = {}
        self.safety_sides: dict[str, _SafetySide] = {}
        self.rated = _LineCurrents(self.sys_p)
        self.demand = _LineCurrents(self.sys_p)
        # Loads behind the transformer: (VA of one unit, demand factor, phases), one entry per unit
        self.secondary: list[tuple[float, float, int]] = []
        self.secondary_phases = 0
        self.secondary_breaker: SupplyCircuit | None = None
        self.supplies: list[SupplyCircuit] = []
        self.largest_branch_a = 0.0  # breakers directly behind -Q0
        self.power_terminals: dict[float, int] = {}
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

    def device(
        self, tag: str, label: str, part: str, zone, size, heat_w: float, clearance: float = 0.0, unit_tag: str = "", block: str = "",
    ) -> None:
        self.devices.append(PanelDevice(tag, label, part, zone, size, round(heat_w, 1), clearance, unit_tag, block))
        self.heat_w += heat_w

    def pick_breaker(self, required_a: float, tag: str, count: int, volts: int, phases: int, category: str = "차단기 (MCCB)") -> BreakerSpec:
        """``volts`` is the voltage of the busbar, which decides the breaking capacity."""
        found = self.select.breaker(required_a, volts, phases)
        if found:
            spec, status = found
            self.bom.add(category, spec.vendor, spec.part_number, spec.spec, count, spec.price_krw, spec.lead_days, tag, status)
            if volts == self.sys_v:
                self.largest_branch_a = max(self.largest_branch_a, spec.rated_a)
            return spec
        rated = math.ceil(required_a)
        text = self.missing("breaker", tag, f">= {rated} A", category, count)
        return BreakerSpec("-", text, rated, 3, 0, text, 0, 0, heat_w=2.5 + rated * 0.06)

    def pick_wire(
        self, tag: str, required_a: float, load_a: float, volts: int, phases: int, length_m: float, limit_pct: float, pf: float,
        temp_c: float | None = None, min_sq: float | None = None,
    ) -> WireChoice:
        temp_c = self.wire_temp if temp_c is None else temp_c
        if min_sq is None:
            min_sq = 0.75 if volts <= 24 else self.min_power_sq
        wire = select_wire(required_a, load_a, volts, phases, length_m, temp_c, limit_pct, pf, min_sq)
        if wire:
            return wire
        self.unresolved.append(
            UnresolvedPart(item="wire", target_tag=tag, required=f"{required_a:.0f} A, {length_m:g} m, max. {limit_pct:g} % drop")
        )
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

    def count_terminals(self, wire: WireChoice, conductors: int) -> None:
        self.power_terminals[wire.sq] = self.power_terminals.get(wire.sq, 0) + conductors * wire.parallel

    def add_relays(self, letter: str, first: int, count: int, label: str, unit_tag: str) -> str:
        """Interposing relays: most PLC outputs may switch only 0.1 to 0.5 A."""
        maker, part, spec, price, lead = INTERPOSING_RELAY
        tag = tag_range(letter, first, count)
        self.bom.add("릴레이 보드", maker, part, spec, count, price, lead, tag)
        heat_w = RELAY_COIL_A * 24.0
        self.devices += strip_blocks(
            f"-{letter}{first}", f"{label} relay", part, "CONTROL", count, RELAY_PITCH, RELAY_HEIGHT, RELAY_DEPTH, heat_w, unit_tag=unit_tag
        )
        self.heat_w += heat_w * count
        self.dc24_a += RELAY_COIL_A * count
        return tag

    def add_circuit_protector(self, first: int, count: int, rating_a: int, label: str, unit_tag: str) -> tuple[str, str]:
        """Part and tag. The type is still open, so the line has no manufacturer."""
        part, tag = f"CP-2P-{rating_a}A (DC24V)", tag_range("F", first, count)
        self.bom.add("서킷 프로텍터 (CP)", "-", part, f"DC24V 제어회로 보호용 2P {rating_a}A", count, 26000, 3, tag, UNCONFIRMED)
        for i in range(count):
            self.device(f"-F{first + i}", label, part, "CONTROL", CIRCUIT_PROTECTOR, 1.0, unit_tag=unit_tag)
        return part, tag

    def pick_contactor(self, category: str, prefix: str, required_a: float, count: int, tag: str) -> tuple[str, int | float, float, CoilPower, ContactorSpec | None]:
        """Part, rating, heat loss and coil of one contactor, and its catalog entry when there is one."""
        found = self.select.contactor(required_a)
        if found:
            contactor, status = found
            coil = coil_power(contactor.part_number, contactor.rated_a)
            spec = f"{prefix}{contactor.spec}, {coil.label}"
            self.bom.add(category, contactor.vendor, contactor.part_number, spec, count, contactor.price_krw, contactor.lead_days, tag, status)
            return contactor.part_number, contactor.rated_a, contactor.heat_w, coil, contactor
        rating = math.ceil(required_a)
        part = self.missing("contactor", tag, f">= {rating} A", category, count)
        return part, rating, rating * 0.06, coil_power(part, rating), None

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
        drive_kind = {"motor_inv": "inverter", "servo": "servo"}.get(kind, "")
        found_drive = self.select.drive(drive_kind, load.power_kw, volts, phases) if drive_kind else None
        drive_kw = found_drive[0].rated_kw if found_drive else load.power_kw
        if drive_kind:
            # A drive draws short current pulses, so its input current is far above that of the motor formula.
            stated_a = found_drive[0].input_current_a(phases, volts) if found_drive else None
            input_a = stated_a or typical_drive_input_a(drive_kind, drive_kw, volts, phases) or 0.0
            if input_a > rated_a:
                rated_a = input_a
                formula += f"; drive input {input_a:.1f} A without reactor ({'data sheet' if stated_a else 'typical value'})"
        design_a = rated_a * WIRE_FACTOR
        start_a = rated_a * STARTING_FACTOR[kind]
        behind_t1 = self.fed_by_transformer(load)

        q_first = self.next_tags("Q", qty)
        q_tag = tag_range("Q", q_first, qty)
        breaker = self.pick_breaker(rated_a * BREAKER_FACTOR[kind], q_tag, qty, SECONDARY_V if behind_t1 else self.sys_v, phases)
        # The breaker protects the cable against overload (IEC 60364-4-43: Ib <= In <= Iz). Only a
        # direct-on-line motor has an overload relay for that, so its breaker may be larger.
        required_a = design_a if kind == "motor_dol" else max(design_a, breaker.rated_a)
        wire = self.pick_wire(load.tag, required_a, rated_a, volts, phases, load.cable_length_m, 3.0, pf)

        contactor_part: str | None = None
        drive_part: str | None = None
        letter = "E" if kind == "heater" else "M"
        dev_tag = tag_range(letter, self.next_tags(letter, qty), qty)
        relay_tag: str | None = None
        pull_in_a = 0.0
        dc24_before = self.dc24_a

        for i in range(qty):
            size = breaker_size(breaker.rated_a, breaker.part_number)
            self.device(f"-Q{q_first + i}", f"{load.name} MCCB", breaker.part_number, "POWER", size, breaker.heat_w, unit_tag=load.tag)

        if kind in ("motor_dol", "heater"):
            category, prefix = ("전자접촉기 (MC)", "") if kind == "motor_dol" else ("SSR / 접촉기", "히터 제어용 ")
            k_first = self.next_tags("K", qty)
            k_tag = switch_tag = tag_range("K", k_first, qty)
            contactor_part, contactor_rating, unit_heat, coil, contactor = self.pick_contactor(category, prefix, rated_a * CONTACTOR_FACTOR, qty, k_tag)
            pull_in_a = coil.pull_in_a
            self.dc24_a += coil.holding_a * qty
            self.coil_peak_a = max(self.coil_peak_a, coil.pull_in_a - coil.holding_a)
            if kind == "motor_dol":
                f_tag = tag_range("F", self.next_tags("F", qty), qty)
                if contactor:
                    self.add_overload_relay(contactor, rated_a, qty, f_tag)
                unit_heat += 3.0
                relay_tag = self.add_relays("KA", k_first, qty, load.name, load.tag)
            else:
                b_tag = tag_range("B", self.next_tags("B", qty), qty)
                self.bom.add("온도조절기", "Autonics", "TK4S-14RN", "PID 디지털 온도조절기 48x48", qty, 58000, 2, b_tag)
            for i in range(qty):
                self.device(f"-K{k_first + i}", f"{load.name} MC", contactor_part, "POWER", contactor_size(contactor_rating), unit_heat, unit_tag=load.tag)
        else:
            category = "인버터 (VFD)" if kind == "motor_inv" else "서보 드라이브"
            u_first = self.next_tags("U", qty)
            u_tag = switch_tag = tag_range("U", u_first, qty)
            if found_drive:
                drive, status = found_drive
                drive_part = drive.part_number
                self.bom.add(category, drive.vendor, drive.part_number, drive.spec, qty, drive.price_krw, drive.lead_days, u_tag, status)
            else:
                drive_part = self.missing("drive", u_tag, f">= {load.power_kw:g} kW, {volts} V, {phases}-phase", category, qty)
            unit_heat = load.power_kw * (35.0 if kind == "motor_inv" else 42.0) + (12.0 if kind == "servo" else 0.0)
            z_first, z_part = self.add_emi_filter(load, rated_a, phases) if kind == "motor_inv" and load.has_emi_filter else (0, "")
            for i in range(qty):
                if z_first:
                    self.device(f"-Z{z_first + i}", f"{load.name} EMI", z_part, "DRIVE", emi_filter_size(rated_a * 1.1), 0.0, unit_tag=load.tag)
                self.device(
                    f"-U{u_first + i}", f"{load.name} Drive", drive_part, "DRIVE", drive_size(drive_kind, drive_kw, drive_part),
                    unit_heat, clearance=100.0, unit_tag=load.tag,
                )
            self.dc24_a += (0.08 if kind == "motor_inv" else 0.25) * qty

        self.connected_kw += load.power_kw * qty
        self.demand_kw += load.power_kw * qty * load.demand_factor
        self.count_terminals(wire, qty * len(field_conductors(kind, phases)))
        bus_a = rated_a * volts / self.sys_v
        if behind_t1:
            self.secondary += [(root * volts * rated_a, load.demand_factor, phases)] * qty
        else:
            bus_a = rated_a
            self.rated.add(rated_a, phases, qty)
            self.demand.add(rated_a * load.demand_factor, phases, qty)
        self.starting_delta_a = max(self.starting_delta_a, bus_a * (STARTING_FACTOR[kind] - 1.0))
        if kind in MOTION_LOADS:
            self.motion.setdefault("-T1" if behind_t1 else "-Q0", []).append((rated_a, phases, qty))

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
            source_tag="-T1" if behind_t1 else "-Q0",
            switch_tag=switch_tag,
            relay_tag=relay_tag,
            coil_pull_in_a=round(pull_in_a, 2),
            contactor_part=contactor_part,
            drive_part=drive_part,
            dc24v_current_a=round(self.dc24_a - dc24_before, 2),
            heat_loss_w=round((unit_heat + breaker.heat_w) * qty, 1),
        )

    def add_overload_relay(self, contactor: ContactorSpec, rated_a: float, qty: int, tag: str) -> None:
        """The relay the maker lists for this contactor, or its series when no listed range fits."""
        relay = select_overload_relay(contactor, rated_a)
        if relay:
            part, spec, status = relay.part_number, f"과부하 계전기 조정범위 {relay.min_a:g}~{relay.max_a:g}A, 설정", CATALOG_PART
        else:
            part, spec, status = f"{overload_relay_series(contactor)} ({rated_a:.1f}A)", "과부하 계전기, 조정범위 확인, 설정", UNCONFIRMED
        line = self.bom.add("열동계전기 (THR)", contactor.vendor, part, spec, qty, 24000, 3, tag, status)
        line.spec += f"{'' if line.spec.endswith('설정') else ','} {tag} {rated_a:.1f}A"

    def add_emi_filter(self, load: LoadUnit, rated_a: float, phases: int) -> tuple[int, str]:
        """Number of the first filter, and the part."""
        first = self.next_tags("Z", load.quantity)
        tag = tag_range("Z", first, load.quantity)
        match = next((f for f in (EMI_FILTERS_3P if phases == 3 else EMI_FILTERS_1P) if f[0] >= rated_a * 1.1), None)
        if match:
            rating, part = match
            spec, price = f"{phases}상 인버터 입력 EMI 필터 {rating}A", 85000 + (rating - 7) * 2500
            self.bom.add("노이즈 필터 (EMI)", "Schaffner", part, spec, load.quantity, price, 5, tag, _status(phases == 3))
        else:
            part = self.missing("emi_filter", tag, f"{phases}-phase, >= {math.ceil(rated_a * 1.1)} A", "노이즈 필터 (EMI)", load.quantity)
        return first, part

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
        dc24_before = self.dc24_a
        cp_part, cp_tag = self.add_circuit_protector(self.next_tags("F", groups), groups, cp_a, f"{load.name} CP", load.tag)

        relay_tag: str | None = None
        if solenoid:
            relay_tag = self.add_relays("KY", self.next_tags("KY", qty), qty, load.name, load.tag)
            if load.has_surge_suppressor:
                self.bom.add("서지 억제기", "-", "Flyback diode DC24V", "솔레노이드 코일 병렬 서지 억제", qty, 4500, 2, dev_tag, UNCONFIRMED)
        else:
            self.bom.add("센서 분배 단자대", "Phoenix Contact", "PT 2.5-3L", "3단 센서용 푸시인 단자대", qty, 3200, 2, dev_tag)
            self.dc_terminals += qty
        heat = 0.0 if solenoid else qty * 0.25  # the relays of the valves are counted as devices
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
            source_tag="-G1",
            relay_tag=relay_tag,
            dc24v_current_a=round(self.dc24_a - dc24_before, 2),
            heat_loss_w=round(heat + (qty * RELAY_COIL_A * 24.0 if solenoid else 0.0), 1),
        )

    def size_safety(self, load: LoadUnit) -> None:
        """Safety relay, emergency stops and the contactors that disconnect all motion loads."""
        level = load.safety_level or "PLd"
        maker, part, spec, price, lead = SAFETY_RELAY_BY_VENDOR[self.settings.preferred_vendor]
        number = self.next_tags("K_SAF", 1)
        dev_tag = f"-K_SAF{number}"
        self.bom.add("안전 릴레이", maker, part, spec, 1, price, lead, dev_tag)
        s_first = self.next_tags("S_EMG", load.quantity)
        self.bom.add("비상정지 스위치", "IDEC", "XW1E-BV402M-R", "Ø22 2NC 강제개리 비상정지", load.quantity, 28000, 3, tag_range("S_EMG", s_first, load.quantity))
        self.device(dev_tag, "Safety relay", part, "CONTROL", SAFETY_RELAY, 6.0, unit_tag=load.tag)

        # Every supply with motors or drives has contactors of its own, with their main contacts in series.
        count = 1 if level == "PLc" else 2
        category = "안전 이중화 접촉기" if count == 2 else "안전 접촉기"
        sides = self.motion_currents() or {"-Q0": 0.0}
        k_first = self.next_tags("K_S", count * len(sides))
        k_tag = tag_range("K_S", k_first, count * len(sides))
        parts: list[str] = []
        contactor_heat = holding_a = pull_in_a = 0.0
        for index, (source, current_a) in enumerate(sides.items()):
            first = k_first + index * count
            tag = tag_range("K_S", first, count)
            part, rating, heat_w, coil, _ = self.pick_contactor(category, "안전 차단용 (EDM 피드백) ", max(SAFETY_CONTACTOR_MIN_A, current_a), count, tag)
            for i in range(count):
                self.device(f"-K_S{first + i}", "Safety contactor", part, "POWER", contactor_size(rating), heat_w, unit_tag=load.tag)
            side = self.safety_sides.setdefault(source, _SafetySide(current_a))
            side.tags += [f"-K_S{first + i}" for i in range(count)]
            side.part, side.rating_a = part, rating
            parts.append(part)
            contactor_heat += heat_w * count
            holding_a += coil.holding_a
            pull_in_a += coil.pull_in_a

        dc_a = SAFETY_RELAY_A + holding_a * count
        self.dc24_a += dc_a
        self.coil_peak_a = max(self.coil_peak_a, (pull_in_a - holding_a) * count)  # all of them close together
        shown = ", ".join(f"{a:.1f} A" + (f" ({source})" if len(sides) > 1 else "") for source, a in sides.items())
        cp_a = next(r for r in SAFETY_CP_RATINGS_A if r >= dc_a * WIRE_FACTOR or r == SAFETY_CP_RATINGS_A[-1])
        wire = self.pick_wire(load.tag, float(cp_a), dc_a, 24, 0, load.cable_length_m, 5.0, 1.0)
        cp_part, f_tag = self.add_circuit_protector(self.next_tags("F", 1), 1, cp_a, "Safety circuit CP", load.tag)
        self.add_result(
            load, dev_tag,
            f"{level}: {'dual' if count == 2 else 'single'}-channel shutdown, contactors for {shown} of motion loads", wire,
            voltage_v=24,
            phases=0,
            rated_current_a=round(dc_a, 2),
            design_current_a=round(dc_a * WIRE_FACTOR, 2),
            starting_current_a=round(SAFETY_RELAY_A + pull_in_a * count, 2),
            breaker_rating_a=cp_a,
            breaker_part=cp_part,
            breaker_tag=f_tag,
            source_tag="-G1",
            switch_tag=k_tag,
            coil_pull_in_a=round(pull_in_a, 2),
            contactor_part=" / ".join(dict.fromkeys(parts)),
            dc24v_current_a=round(dc_a, 2),
            heat_loss_w=round(6.0 + contactor_heat, 1),
        )

    def motion_currents(self) -> dict[str, float]:
        """Current of all motors and drives of a supply, in the most loaded line."""
        currents: dict[str, float] = {}
        for source in sorted(self.motion):
            loads = self.motion[source]
            # The transformer is chosen later. Without three-phase loads it can have one phase, which is the worst case.
            lines = _LineCurrents(self.sys_p if source == "-Q0" else max(phases for _, phases, _ in loads))
            for current_a, phases, count in loads:
                lines.add(current_a, phases, count)
            currents[source] = lines.worst_a
        return currents

    def safety_groups(self) -> list[SafetyGroup]:
        """The wiring from the supply through the main contacts of the safety contactors to the breakers of the motors and drives."""
        groups: list[SafetyGroup] = []
        for source, side in self.safety_sides.items():
            behind = [c for c in self.calcs if c.load_type in MOTION_LOADS and c.source_tag == source]
            if not behind:
                continue
            for calc in behind:
                calc.safety_tags = side.tags
            volts, phases = (SECONDARY_V, self.secondary_phases) if source == "-T1" else (self.sys_v, self.sys_p)
            # Overload relays and the drives themselves limit the current of every load behind these conductors, so they
            # need no overload protection of their own (IEC 60364-4-43, 433.3.1). The breaker ahead covers a short circuit.
            wire = self.pick_wire(side.tags[0], side.current_a * WIRE_FACTOR, side.current_a, volts, phases, PANEL_WIRE_M, 3.0, 0.9)
            groups.append(
                SafetyGroup(
                    source_tag=source, switch_tags=side.tags, contactor_part=side.part, contactor_rating_a=side.rating_a, voltage_v=volts,
                    phases=phases, current_a=round(side.current_a, 2), wire_sq=wire.sq, wire_parallel=wire.parallel, wire_awg=sq_to_awg(wire.sq),
                )
            )
        return groups

    # -- panel infrastructure ------------------------------------------------

    def add_plc(self) -> None:
        vendor = self.settings.plc_vendor
        catalog = PLC_CATALOG[vendor]
        psu = catalog.get("PSU")
        rack, io_index = 0, 0
        for mod in self.plc_modules:
            if mod.channels:
                if psu and rack_number(vendor, io_index) > rack:  # an extension base has a power supply of its own
                    rack += 1
                    self.bom.add("PLC (PSU)", psu.vendor, psu.part_number, psu.spec, 1, psu.price_krw, psu.lead_days, f"-A{rack + 1}.0")
                    self.device(f"-A{rack + 1}.0", f"PLC PSU (rack {rack + 1})", psu.part_number, "CONTROL", PLC_SUPPLY, psu.heat_w, block=f"-A{rack + 1}")
                io_index += 1
            item = catalog[mod.module_type]
            tag = f"-A1.{mod.slot}"
            self.bom.add(f"PLC ({mod.module_type})", item.vendor, item.part_number, item.spec, 1, item.price_krw, item.lead_days, tag)
            self.dc24_a += item.dc24v_a
            size = plc_module_size(vendor, mod.module_type)
            self.device(tag, f"PLC {mod.module_type} (slot {mod.slot})", item.part_number, "CONTROL", size, item.heat_w, block=f"-A{rack + 1}")
        plan = plan_rack(vendor, self.plc_modules)
        for part in plan.parts:
            self.bom.add(part.category, part.manufacturer, part.part_number, part.spec, part.quantity, 0, 0, part.tag)
        if not plan.fits:
            self.missing("plc_rack", "-A1", f"{io_index} I/O modules", "PLC 베이스")
        if plan.supply is None:
            return
        for n in range(1, plan.supplies + 1):
            # The terminals of PLC power supplies take small conductors, so the minimum of field wiring does not apply.
            self.add_supply(
                f"-A{n}.0", "PLC power supply", f"-QA{n}", plan.supply.va, SECONDARY_V, 1, on_mains=self.sys_v < 380,
                small_breaker=("소형 차단기 (MCB)", "-", "MCB-2P-10A (AC230V)", "PLC 전원용 2P 10A", 10, 0, UNCONFIRMED), min_sq=1.5,
            )

    def add_supply(
        self, device_tag: str, name: str, breaker_tag: str, va: float, volts: int, phases: int, *, on_mains: bool,
        breaker_a: float = 0.0, small_breaker: tuple[str, str, str, str, int, int, str] | None = None,
        length_m: float = PANEL_WIRE_M, min_sq: float | None = None, field: bool = False,
        load_va: float | None = None, demand_va: float | None = None,
    ) -> None:
        """Supply circuit of the panel's own equipment with its breaker, conductor and share of the load.

        ``va`` sizes the circuit. ``load_va`` and ``demand_va`` are what it adds to the busbar when that is less.
        """
        current_a = va / ((math.sqrt(3) if phases == 3 else 1.0) * volts)
        rating: int | float
        icu_ka: int | float
        if small_breaker:
            category, maker, part, spec, rating, icu_ka, status = small_breaker
            self.bom.add(category, maker, part, spec, 1, 0, 0, breaker_tag, status)
            self.device(breaker_tag, f"{device_tag} supply breaker", part, "POWER", SMALL_BREAKER, 2.5)
        else:
            breaker = self.pick_breaker(max(breaker_a, current_a * BREAKER_FACTOR["servo"]), breaker_tag, 1, volts, phases)
            part, rating, icu_ka = breaker.part_number, breaker.rated_a, breaker.icu_ka
            self.device(breaker_tag, f"{device_tag} supply MCCB", part, "POWER", breaker_size(rating, part), breaker.heat_w)
        wire = self.pick_wire(device_tag, max(current_a * WIRE_FACTOR, rating), current_a, volts, phases, length_m, 3.0, SMPS_POWER_FACTOR, min_sq=min_sq)
        if field:
            self.count_terminals(wire, len(field_conductors("heater", phases)))
        self.supplies.append(
            SupplyCircuit(
                device_tag=device_tag, name=name, source_tag="-Q0" if on_mains else "-T1", voltage_v=volts, phases=phases,
                current_a=round(current_a, 2), breaker_tag=breaker_tag, breaker_part=part, breaker_rating_a=rating, breaker_icu_ka=icu_ka,
                wire_sq=wire.sq, wire_parallel=wire.parallel, wire_awg=sq_to_awg(wire.sq), field=field,
            )
        )
        load_va = va if load_va is None else load_va
        demand_va = load_va if demand_va is None else demand_va
        if on_mains:
            self.rated.add(current_a * load_va / va, phases)
            self.demand.add(current_a * demand_va / va, phases)
        else:
            self.secondary.append((load_va, demand_va / load_va, phases))

    def add_cooling(self) -> None:
        """Supply of the fan or the coolers that the previous pass has chosen."""
        if self.cooling is None or self.cooling.supply is None:
            return
        fan = self.cooling.is_fan
        first = "-M_FAN" if fan else "-A_COOL"
        part, spec, icu_ka = COOLER_BREAKERS["UL" if self.settings.standard_profile == "UL 508A" else "IEC"]
        breaker = (
            ("소형 차단기 (MCB)", "-", "MCB-2P-4A (AC230V)", "필터팬 전원용 2P 4A", 4, 0, UNCONFIRMED) if fan
            else ("냉각기 차단기", "Rittal", part, spec, 16, icu_ka, CATALOG_PART)
        )
        for n in range(1, self.cooling.supply[1] + 1):
            self.add_supply(
                f"{first}{n}", "Filter fan" if fan else "Panel cooler", f"-QC{n}", self.cooling.input_a * COOLING_VOLTAGE, COOLING_VOLTAGE, 1,
                on_mains=self.sys_v < 380, small_breaker=breaker, length_m=COOLER_WIRE_M, field=True,
            )

    def add_dc_supply(self) -> tuple[str, float, int, float, bool]:
        """24 V supply. Returns part number, capacity, unit count, required current and whether it is on the mains."""
        # Contactors are taken to close one after the other; only the pair of a safety circuit closes together.
        required_a = max(self.dc24_a * WIRE_FACTOR, self.dc24_a + self.coil_peak_a, 2.0)
        category = "SMPS (DC24V)"
        found = self.select.smps(required_a, self.sys_v, self.sys_p)
        output_w = self.dc24_a * 24.0
        loss_w = output_w * (1.0 / SMPS_EFFICIENCY - 1.0)
        on_mains, phases, unit_w = self.sys_v < 380, 1, required_a * 24.0
        if found:
            spec, count, status = found
            part, capacity, size, unit_w = spec.part_number, spec.output_a * count, smps_size(spec.output_a), spec.output_a * 24.0
            self.bom.add(category, spec.vendor, spec.part_number, spec.spec, count, spec.price_krw, spec.lead_days, tag_range("G", 1, count), status)
            on_mains = on_mains or voltage_matches(self.sys_v, spec.input_v)
            phases = spec.input_phases if on_mains else 1
        else:
            part, capacity, count, size = self.missing("smps", "-G1", f">= {required_a:.0f} A", category), 0.0, 1, smps_size(9999)
        input_factor = 1.0 / (SMPS_EFFICIENCY * SMPS_POWER_FACTOR)
        for i in range(1, count + 1):
            self.device(f"-G{i}", "DC 24V SMPS", part, "CONTROL", size, loss_w / count, clearance=40.0)
            self.add_supply(
                f"-G{i}", "24 V DC supply", f"-QG{i}", unit_w * input_factor, self.sys_v if on_mains else SECONDARY_V, phases,
                on_mains=on_mains, load_va=output_w / count * input_factor,
            )
        return part, capacity, count, required_a, on_mains

    def add_transformer(self) -> tuple[str | None, float]:
        """Step-down transformer for 220 V loads and the control supply of a 380 to 480 V panel."""
        if self.sys_v < 380 or not self.secondary:
            return None, 0.0

        def load_va(factors: list[float]) -> float:
            """Load the rating has to cover, for the chosen number of phases."""
            single = [va * f for (va, _, phases), f in zip(self.secondary, factors) if phases == 1]
            three = sum(va * f for (va, _, phases), f in zip(self.secondary, factors) if phases == 3)
            return three + _three_phase_va(single) if self.secondary_phases == 3 else sum(single)

        full = [1.0] * len(self.secondary)
        single_va = [va for va, _, phases in self.secondary if phases == 1]
        # Without three-phase loads a three-phase unit is only worth it when the loads fill its phases evenly.
        even = sum(single_va) > 3000.0 and _three_phase_va(single_va) < 1.2 * sum(single_va)
        self.secondary_phases = 3 if len(single_va) < len(self.secondary) or even else 1

        required_kva = load_va(full) * WIRE_FACTOR / 1000.0
        category = "강압 변압기 (Transformer)"
        found = self.select.transformer(required_kva, self.sys_v, self.secondary_phases)
        if found:
            spec, status = found
            part, kva, heat_w = spec.part_number, spec.kva, spec.heat_w
            text = f"{spec.spec}, {self.secondary_phases}상, 부하 {load_va(full) / 1000.0:.1f}kVA"
            self.bom.add(category, spec.vendor, part, text, 1, spec.price_krw, spec.lead_days, "-T1", status)
        else:
            kva = float(math.ceil(required_kva))
            part, heat_w = self.missing("transformer", "-T1", f">= {required_kva:.1f} kVA, {self.secondary_phases}-phase", category), kva * 20.0
        primary_a = kva * 1000.0 / ((math.sqrt(3) if self.secondary_phases == 3 else 1.0) * self.sys_v)
        self.device("-T1", "Step-down transformer", part, "POWER", transformer_size(kva), heat_w)
        # Twice the rated primary current lets the inrush pass (IEC 60204-1, 7.2.7).
        self.add_supply(
            "-T1", "Step-down transformer", "-QT1", kva * 1000.0, self.sys_v, self.secondary_phases, on_mains=True,
            breaker_a=primary_a * 2.0, load_va=load_va(full), demand_va=load_va([demand for _, demand, _ in self.secondary]),
        )
        self.add_secondary_breaker(kva * 1000.0, load_va(full))
        return part, kva

    def add_secondary_breaker(self, rated_va: float, load_va: float) -> None:
        """-QT2 between the transformer and its busbar: the breaker ahead of the transformer is too large for its overload protection."""
        root = math.sqrt(3) if self.secondary_phases == 3 else 1.0
        rated_a, load_a = rated_va / (root * SECONDARY_V), load_va / (root * SECONDARY_V)
        highest_a = rated_a * SECONDARY_BREAKER_MAX
        tag, poles = "-QT2", 3 if self.secondary_phases == 3 else 2
        within = [r for r in MCB_RATINGS_A if load_a <= r <= rated_a] or [r for r in MCB_RATINGS_A if load_a <= r <= highest_a][:1]
        larger = [self.select.breaker(a, SECONDARY_V, self.secondary_phases) for a in (load_a, rated_a)]
        mccb = next((found for limit in (rated_a, highest_a) for found in larger if found and found[0].rated_a <= limit), None)
        rating: int | float
        icu_ka: int | float = 0
        if within:
            rating = within[-1]
            part = f"MCB-{poles}P-{rating}A (AC230V)"
            self.bom.add("소형 차단기 (MCB)", "-", part, f"변압기 2차 과부하 보호용 {poles}P {rating}A", 1, 0, 0, tag, UNCONFIRMED)
            self.device(tag, "Transformer secondary MCB", part, "POWER", SMALL_BREAKER_3P if poles == 3 else SMALL_BREAKER, 1.0 + rating * 0.15)
        elif mccb:
            spec, status = mccb
            part, rating, icu_ka = spec.part_number, spec.rated_a, spec.icu_ka
            self.bom.add("차단기 (MCCB)", spec.vendor, part, spec.spec, 1, spec.price_krw, spec.lead_days, tag, status)
            self.device(tag, "Transformer secondary MCCB", part, "POWER", breaker_size(rating, part), spec.heat_w)
        else:
            rating = math.ceil(load_a)
            part = self.missing("breaker", tag, f"{rating}..{highest_a:.0f} A", "차단기 (MCCB)")
            self.device(tag, "Transformer secondary MCCB", part, "POWER", breaker_size(rating), 2.5 + rating * 0.06)
        wire = self.pick_wire(tag, max(load_a * WIRE_FACTOR, rating), load_a, SECONDARY_V, self.secondary_phases, PANEL_WIRE_M, 3.0, 0.9)
        self.secondary_breaker = SupplyCircuit(
            device_tag=SECONDARY_BUSBAR, name=f"{SECONDARY_V} V busbar", source_tag="-T1", voltage_v=SECONDARY_V, phases=self.secondary_phases,
            current_a=round(load_a, 2), breaker_tag=tag, breaker_part=part, breaker_rating_a=rating, breaker_icu_ka=icu_ka,
            wire_sq=wire.sq, wire_parallel=wire.parallel, wire_awg=sq_to_awg(wire.sq),
        )
        self.supplies.append(self.secondary_breaker)

    def add_terminals(self) -> None:
        channels = sum(mod.used_channels for mod in self.plc_modules)
        control = channels + self.dc_terminals
        blocks: list[PanelDevice] = []
        for sq, count in sorted((self.power_terminals or {4.0: 4}).items()):
            part = next((name for limit, name in POWER_TERMINALS if sq <= limit), "")
            if part:
                self.bom.add("단자대 (Terminal Block)", "Phoenix Contact", part, "동력 배선 단자대 + 엔드브라켓", count, 1800 if sq <= 4.0 else 0, 2, "-X1")
            else:
                part = f"Terminal {sq:g} mm2"
                self.bom.add("단자대 (Terminal Block)", "-", part, "동력 배선 단자대 + 엔드브라켓", count, 0, 0, "-X1", UNCONFIRMED)
            blocks += strip_blocks("-X1", "Power terminals", part, "TERMINAL", count, terminal_pitch_mm(sq), 65.0 if sq <= 35.0 else 90.0, 50.0)
        self.devices += [replace(block, tag="-X1" if n == 1 else f"-X1.{n}") for n, block in enumerate(blocks, start=1)]
        self.bom.add("단자대 (Terminal Block)", "Phoenix Contact", "PT 2.5", "제어 배선 푸시인 단자대 + 엔드브라켓", max(channels, 4), 1500, 2, "-X2")
        self.devices += strip_blocks("-X2", "Control terminals", "PT 2.5", "TERMINAL", max(control, 4), 5.2, 65.0, 45.0)

    # -- network -------------------------------------------------------------

    def check_selectivity(
        self, main: BreakerSpec, source: Impedance, earth_loop: Impedance, transformer_kva: float
    ) -> list[SelectivityBranchItem]:
        """``source`` is the path of a short circuit up to the panel, ``earth_loop`` that of an earth fault.

        The breakers sit next to each other, so the short wires ahead of them are not counted on to limit the current.
        """
        no_wiring = Impedance(0.0, 0.0)
        lengths = {load.id: load.cable_length_m for load in self.project.loads}
        ratio = SECONDARY_V / self.sys_v
        behind_t1 = source
        if transformer_kva:
            behind_t1 = source.scaled(ratio**2 * (1.0 if self.secondary_phases == 3 else 2.0))
            behind_t1 += transformer_impedance(transformer_kva, TRANSFORMER_IMPEDANCE_PCT, SECONDARY_V, 0.8)
        mains_fault_ka = fault_current_ka(self.sys_v, self.sys_p, source, no_wiring)
        secondary_fault_ka = fault_current_ka(SECONDARY_V, self.secondary_phases, behind_t1, no_wiring) if transformer_kva else 0.0
        for circuit in self.supplies:
            circuit.fault_ka = secondary_fault_ka if circuit.source_tag == "-T1" else mains_fault_ka
        items = []
        for calc in self.calcs:
            if calc.load_type not in POWER_LOADS:
                continue
            area = calc.wire_sq * calc.wire_parallel
            behind = self.secondary_breaker if calc.source_tag == "-T1" else None
            if behind:
                volts, phases, fault_ka = SECONDARY_V, self.secondary_phases, secondary_fault_ka
                loop = behind_t1  # the secondary side is earthed in the panel
                upstream_tag, upstream_part, upstream_a = behind.breaker_tag, behind.breaker_part, behind.breaker_rating_a
            else:
                volts, phases, fault_ka = self.sys_v, self.sys_p, mains_fault_ka
                loop = earth_loop
                upstream_tag, upstream_part, upstream_a = "-Q0", main.part_number, main.rated_a
            rating_ratio = round(upstream_a / calc.breaker_rating_a, 2)
            magnetic_a = upstream_a * (MAGNETIC_TRIP_MCB if upstream_part.startswith("MCB") else MAGNETIC_TRIP_MCCB)
            status: Literal["TOTAL", "PARTIAL", "NON_SELECTIVE"]
            # Up to the magnetic trip of the breaker ahead only the branch breaker trips.
            if rating_ratio >= 2.5 and fault_ka * 1000.0 < magnetic_a:
                status, note = "TOTAL", f"Rating ratio {rating_ratio}, fault current below the magnetic trip of {upstream_tag}"
            elif rating_ratio >= SELECTIVITY_RATIO:
                status, note = "PARTIAL", f"Rating ratio {rating_ratio}. Above {magnetic_a / 1000:.1f} kA check the vendor's selectivity table"
            else:
                status, note = "NON_SELECTIVE", f"Rating ratio {rating_ratio} is below 1.6: {upstream_tag} may trip as well"
            items.append(
                SelectivityBranchItem(
                    tag=calc.tag,
                    name=calc.name,
                    upstream_tag=upstream_tag,
                    upstream_part=upstream_part,
                    upstream_rating_a=upstream_a,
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

    def run(self) -> tuple[ElectricalDesign, Cooling]:
        """The design, and the cooling it needs: a different one than it was made with calls for another pass."""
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
        self.add_cooling()
        smps_part, smps_capacity, smps_count, smps_required, smps_on_mains = self.add_dc_supply()
        transformer_part, transformer_kva = self.add_transformer()
        self.add_terminals()

        # Main breaker, incoming cable and surge protection
        demand_a = self.demand.worst_a
        required_a = max(demand_a * WIRE_FACTOR, demand_a + self.starting_delta_a * 0.35, 15.0)
        feeder_m, stated_sq = self.settings.feeder_length_m, self.settings.feeder_sq_mm2
        existing = existing_cable(stated_sq, demand_a, self.sys_v, self.sys_p, feeder_m, self.ambient, 0.9) if stated_sq else None
        # A larger main breaker is more selective, but an existing cable may not carry its rating.
        selective = self.select.breaker(max(required_a, self.largest_branch_a * SELECTIVITY_RATIO), self.sys_v, self.sys_p)
        if selective and (existing is None or selective[0].rated_a <= existing.ampacity_a):
            required_a = max(required_a, self.largest_branch_a * SELECTIVITY_RATIO)
        main = self.pick_breaker(required_a, "-Q0", 1, self.sys_v, self.sys_p, "주 차단기 (Main MCCB)")
        self.heat_w += main.heat_w
        main_wire = existing or self.pick_wire("-Q0", main.rated_a, demand_a, self.sys_v, self.sys_p, feeder_m, 2.0, 0.9, temp_c=self.ambient)
        safety_groups = self.safety_groups()
        spd_part, spd_spec = SPD_BY_PHASES[self.sys_p]
        self.bom.add("서지 보호기 (SPD)", "Phoenix Contact", spd_part, spd_spec, 1, 165000, 4, "-F0")
        self.heat_w += 1.0
        self.devices[:0] = [
            PanelDevice("-Q0", "Main MCCB", main.part_number, "POWER", breaker_size(main.rated_a, main.part_number), round(main.heat_w, 1)),
            PanelDevice("-F0", "Surge protector (SPD)", spd_part, "POWER", SURGE_PROTECTOR, 1.0),
        ]

        enclosure, placement = self.choose_enclosure()
        self.add_enclosure(enclosure)
        cooling = analyse_thermal(
            enclosure.width, enclosure.height, enclosure.depth, self.settings.enclosure_install_type,
            self.ambient, self.settings.max_internal_temp_c, self.heat_w, enclosure.max_cooling_units,
        )
        for item in cooling.parts:
            self.bom.add(item.category, "Rittal", item.part_number, item.spec, item.quantity, item.price_krw, item.lead_days, item.tag)
        thermal = cooling.analysis

        transformer = transformer_impedance(self.settings.supply_transformer_kva, self.settings.supply_impedance_pct, self.sys_v)
        area = stated_sq or main_wire.sq * main_wire.parallel
        feeder = cable_impedance(feeder_m, area)
        at_panel = transformer + (feeder if self.sys_p == 3 else feeder.scaled(2.0))
        ik_main = fault_current_ka(self.sys_v, self.sys_p, transformer, feeder)
        earth_loop = transformer + cable_impedance(feeder_m, area, RHO_80C) + cable_impedance(feeder_m, protective_conductor_sq(area), RHO_80C)
        checks = self.check_selectivity(main, at_panel, earth_loop, transformer_kva)
        counts = {status: sum(1 for c in checks if c.coordination_status == status) for status in ("TOTAL", "PARTIAL", "NON_SELECTIVE")}
        sccr_ka, sccr_basis = self.panel_sccr(main)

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
            main_wire_voltage_drop_pct=main_wire.voltage_drop_pct,
            panel_sccr_ka=sccr_ka,
            sccr_basis=sccr_basis,
            ik3_main_ka=ik_main,
            ip_peak_ka=peak_current_ka(ik_main, at_panel),
            ik1_min_ka=earth_fault_current_ka(self.sys_v, self.sys_p, transformer, feeder_m, area),
            feeder_sq_mm2=area,
            feeder_sq_assumed=existing is None,
            ik3_without_feeder_ka=fault_current_ka(self.sys_v, self.sys_p, transformer, Impedance(0.0, 0.0)),
            main_breaking_margin_pct=round((main.icu_ka - ik_main) / main.icu_ka * 100.0, 1) if main.icu_ka else 0.0,
            selectivity_summary=f"TOTAL {counts['TOTAL']} / PARTIAL {counts['PARTIAL']} / NON-SEL {counts['NON_SELECTIVE']}",
            selectivity_checks=checks,
            thermal_analysis=thermal,
            transformer_part=transformer_part,
            transformer_kva=transformer_kva,
            transformer_phases=self.secondary_phases,
            supply_circuits=self.supplies,
            safety_groups=safety_groups,
            total_dc24v_current_a=round(self.dc24_a, 2),
            smps_required_a=round(smps_required, 2),
            smps_selected_part=smps_part,
            smps_capacity_a=smps_capacity,
            smps_count=smps_count,
            smps_on_mains=smps_on_mains,
            total_heat_loss_w=round(self.heat_w, 1),
            cooling_required_m3h=thermal.required_airflow_m3h,
            cooling_solution=cooling.text,
            enclosure_size_mm=f"{enclosure.width} × {enclosure.height} × {enclosure.depth} mm ({enclosure.label})",
            enclosure_part=f"Rittal {enclosure.part_number}" + (f" × {enclosure.bays}" if enclosure.bays > 1 else ""),
            unresolved_parts=self.unresolved,
        )
        return ElectricalDesign(summary, self.calcs, self.bom.sorted_items(), placement), cooling

    def panel_sccr(self, main: BreakerSpec) -> tuple[float, str]:
        """Short-circuit rating of the panel and where it comes from."""
        if self.settings.declared_sccr_ka is not None:
            return self.settings.declared_sccr_ka, "Declared rating of a tested combination"
        power = [c for c in self.calcs if c.load_type in POWER_LOADS]
        on_mains = [c.breaker_icu_ka for c in power if c.source_tag == "-Q0"]
        on_mains += [c.breaker_icu_ka for c in self.supplies if c.source_tag == "-Q0"]
        on_mains.append(main.icu_ka)
        if self.settings.standard_profile == "UL 508A":
            # The default covers parts without a marking, such as a miniature breaker that is still to be chosen.
            default_ka = UL_DEFAULT_SCCR_KA if power else UL_DEFAULT_SCCR_NO_MOTOR_KA
            return float(min([icu for icu in on_mains if icu] + [default_ka])), f"UL 508A Table SB4.1 default of {default_ka:g} kA for components without a marking"
        return float(min(on_mains)), "Lowest breaking capacity of the breakers on the incoming voltage"

    def add_enclosure(self, enclosure: EnclosureSpec) -> None:
        size = f"{enclosure.width // enclosure.bays} × {enclosure.height} × {enclosure.depth} mm"
        self.bom.add("제어반 외함", "Rittal", enclosure.part_number, f"{enclosure.protection} 분체도장 외함 {size}", enclosure.bays, enclosure.price_krw, 7, "=A1+P1")
        if enclosure.part_number.startswith("VX"):
            self.bom.add(
                "외함 측판", "Rittal", SIDE_PANELS[enclosure.depth], f"나사 고정 측판 {enclosure.height} × {enclosure.depth} mm (1조 2장, 외함에 포함되지 않음)",
                1, 0, 7, "=A1+P1",
            )
        if enclosure.bays > 1:
            self.bom.add("외함 연립 키트", "Rittal", BAYING_KIT, "내부 연립 브래킷·실 (이음부 1곳에 1조)", enclosure.bays - 1, 0, 7, "=A1+P1")

    def choose_enclosure(self) -> tuple[EnclosureSpec, Placement]:
        """Smallest enclosure whose mounting plate takes every device, else the largest one."""
        for enclosure in ENCLOSURES[self.smallest_enclosure:]:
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
    design, cooling = _Sizing(project, plc_modules, custom_catalog, custom_macros).run()
    supplied = None
    for _ in range(MAX_COOLING_PASSES):
        if cooling.supply == supplied:
            break
        # The enclosure never shrinks again, so the passes come to an end.
        smallest = ENCLOSURES.index(design.placement.enclosure)
        supplied = cooling.supply
        design, cooling = _Sizing(project, plc_modules, custom_catalog, custom_macros, cooling, smallest).run()
    return design
