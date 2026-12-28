"""Deterministic electrical capacity, component selection (with custom company catalog priority), thermal & BOM engine.

Design principle: when a required rating is not available the engine records a ``SelectionIssue`` and emits an
explicit "미선정" BOM line. It never substitutes a smaller component.
"""

from __future__ import annotations

import math

from backend.catalog import (
    MIN_POWER_WIRE_SQ,
    PLC_ACCESSORIES,
    PLC_CATALOG,
    SAFETY_RELAY_BY_VENDOR,
    SPD_BY_PHASES,
    BreakerSpec,
    ContactorSpec,
    DriveSpec,
    SmpsSpec,
    TransformerSpec,
    WireChoice,
    max_available,
    next_standard_breaker_rating,
    overload_relay_series,
    select_overload_relay,
    select_breaker,
    select_contactor,
    select_control_transformer,
    select_drive,
    select_emi_filter,
    select_smps,
    select_wire,
    sq_to_awg,
)
from backend.engine.placement import ENCLOSURES, choose_enclosure
from backend.models import (
    BomItem,
    CustomCatalogItem,
    CustomEplanMacro,
    LoadCalculationResult,
    PlateDevice,
    PlcModule,
    PowerSummary,
    Project,
    SelectionIssue,
    SelectivityBranchItem,
    ThermalAnalysis,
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

POWER_LOAD_TYPES = ("motor_dol", "motor_inv", "servo", "heater")
MOTION_LOAD_TYPES = ("motor_dol", "motor_inv", "servo")

STATUS_REFERENCE = "참고품목 (형번·단가 확인 필요)"
STATUS_UNSELECTED = "미선정 (엔지니어 지정 필요)"
UNSELECTED = "미선정"

# A company catalog part may be larger than required, but only within these limits: an oversized breaker no
# longer protects its cable and an oversized drive cannot be tuned to a small motor.
CUSTOM_OVERSIZE_LIMIT = {"MCCB": 1.6, "INVERTER": 2.0, "SERVO": 2.0}
CUSTOM_OVERSIZE_FLOOR = {"MCCB": 15.0, "INVERTER": 0.4, "SERVO": 0.4}

UNIT_BY_CATEGORY = {"MCCB": "A", "MC": "A", "SMPS": "A", "INVERTER": "kW", "SERVO": "kW", "TRANSFORMER": "kVA"}
LABEL_BY_CATEGORY = {
    "MCCB": "차단기",
    "MC": "전자접촉기",
    "SMPS": "SMPS",
    "INVERTER": "인버터",
    "SERVO": "서보 드라이브",
    "TRANSFORMER": "강압 변압기",
}

SMPS_EFFICIENCY = 0.88
RHO_CU_20 = 0.0185  # Ohm*mm2/m
X_CABLE = 0.00008  # Ohm/m
HOT_CONDUCTOR = 1.24  # 20C -> 80C resistance factor for minimum fault current


def _match_custom(
    custom_catalog: list[CustomCatalogItem],
    category: str,
    required_value: float,
) -> CustomCatalogItem | None:
    """Smallest suitable company part, rejecting parts too large to protect or control the load."""
    limit = CUSTOM_OVERSIZE_LIMIT.get(category)
    ceiling = math.inf
    if limit is not None:
        ceiling = max(required_value, CUSTOM_OVERSIZE_FLOOR[category]) * limit
    candidates = [
        c for c in custom_catalog
        if c.category == category and required_value <= c.rated_value <= ceiling
    ]
    return min(candidates, key=lambda x: x.rated_value) if candidates else None


def _compute_iec60909_short_circuit(
    sys_v: int,
    sys_p: int,
    tx_kva: float,
    tx_z_pct: float,
    feeder_len_m: float,
    feeder_sq: float,
) -> tuple[float, float, float, float, float]:
    """Compute IEC 60909-0 prospective short-circuit current at main panel busbar.

    Maximum fault: c=1.05, 20C conductors. Minimum line-to-PE fault (TN): c=0.95, 80C conductors,
    PE cross-section equal to the phase up to 16SQ and half of it above.
    Returns (ik3_main_ka, ip_peak_ka, ik1_min_ka, r_main_ohm, x_main_ohm).
    """
    c_max, c_min = 1.05, 0.95
    s_va = max(tx_kva, 50.0) * 1000.0
    z_tr = (tx_z_pct / 100.0) * (sys_v ** 2) / s_va
    r_tr = z_tr * 0.25
    x_tr = math.sqrt(max(z_tr ** 2 - r_tr ** 2, 1e-9))

    length = max(feeder_len_m, 0.0)
    sq = max(feeder_sq, 1.5)
    r_fdr = RHO_CU_20 * length / sq
    x_fdr = X_CABLE * length

    r_tot = r_tr + r_fdr
    x_tot = x_tr + x_fdr
    z_tot = math.hypot(r_tot, x_tot)
    if sys_p == 3:
        ik3_a = (c_max * sys_v) / (math.sqrt(3.0) * max(z_tot, 1e-6))
    else:
        ik3_a = (c_max * sys_v) / (2.0 * max(z_tot, 1e-6))

    kappa = 1.02 + 0.98 * math.exp(-3.0 * r_tot / max(x_tot, 1e-6))
    ik1_min_a = _min_earth_fault_a(sys_v, sys_p, r_tr, x_tr, [(length, sq)], c_min)
    ik3_ka = round(ik3_a / 1000.0, 2)
    return ik3_ka, round(kappa * math.sqrt(2.0) * ik3_ka, 2), round(ik1_min_a / 1000.0, 2), r_tot, x_tot


def _pe_sq(phase_sq: float) -> float:
    if phase_sq <= 16.0:
        return phase_sq
    return 16.0 if phase_sq <= 35.0 else phase_sq / 2.0


def _min_earth_fault_a(
    sys_v: int, sys_p: int, r_tr: float, x_tr: float, cables: list[tuple[float, float]], c_min: float = 0.95
) -> float:
    """Minimum line-to-PE fault current through a chain of (length_m, phase_sq) cables."""
    u0 = sys_v / math.sqrt(3.0) if sys_p == 3 else float(sys_v)
    r, x = r_tr, x_tr
    for length, sq in cables:
        r += RHO_CU_20 * HOT_CONDUCTOR * length * (1.0 / sq + 1.0 / _pe_sq(sq))
        x += 2.0 * X_CABLE * length
    return c_min * u0 / max(math.hypot(r, x), 1e-6)


# Rittal TopTherm fan, its outlet filter, air flow in m³/h at 60 Hz with this one filter, price
FILTER_FANS = (
    ("SK 3241.100", "SK 3240.200", 182, 185000),
    ("SK 3243.100", "SK 3243.200", 460, 320000),
)
# Rittal Blue e+ wall-mounted units (110-240 V single-phase): total cooling output in W at L35/L35 and L35/L50, price
COOLING_UNITS = (
    ("SK 3179.800", 520, 320, 1180000),
    ("SK 3184.800", 1000, 600, 1650000),
    ("SK 3185.830", 1600, 1200, 2250000),
    ("SK 3187.930", 2600, 1700, 2980000),
)


def _compute_iec60890_thermal(
    enc_w_mm: int,
    enc_h_mm: int,
    enc_d_mm: int,
    install_type: str,
    ambient_c: float,
    max_internal_c: float,
    total_heat_w: float,
) -> tuple[ThermalAnalysis, str, tuple[str, str, str, str, int, int, int, str]]:
    """IEC 60890 effective enclosure surface & cooling unit selection.

    Returns (ThermalAnalysis, cooling_solution_summary, bom_tuple).
    """
    w, h, d = enc_w_mm / 1000.0, enc_h_mm / 1000.0, enc_d_mm / 1000.0

    # IEC 60890 Table 1 mounting surface area factors (m^2)
    if install_type == "wall_mounted":
        ae = 1.4 * w * (h + d) + 1.8 * d * h
    elif install_type == "bayed_side_by_side":
        ae = 1.4 * h * (w + d) + 1.4 * w * d
    else:
        ae = 1.8 * h * (w + d) + 1.4 * w * d

    k_wall = 5.5 * ae  # W/K, painted sheet steel
    delta_t = max_internal_c - ambient_c  # may be <= 0: then the walls heat the panel instead of cooling it
    natural_w = max(0.0, k_wall * delta_t)
    wall_gain_w = max(0.0, -k_wall * delta_t)
    net_cool_w = max(0.0, total_heat_w - natural_w) + wall_gain_w
    uncooled_temp = ambient_c + total_heat_w / max(k_wall, 0.1)
    req_airflow = round(3.1 * net_cool_w / delta_t * 1.2, 1) if net_cool_w > 0 and delta_t >= 1.0 else 0.0
    units = 1

    if net_cool_w <= 0.0 and uncooled_temp <= max_internal_c - 2.0:
        mode, part, cap_w = "NATURAL", "SK 3237.200", int(round(natural_w))
        cooled_temp = round(uncooled_temp, 1)
        sol = f"IEC 60890 자연 대류 방열 충분 (유효면적 {ae:.2f}m², 자연방열 {natural_w:.0f}W ≥ {total_heat_w:.0f}W)"
        bom_item = ("방열 액세서리", "Rittal", part, "배기 필터 116.5×116.5 mm (자연대류 통기, IP54)", 2, 32000, 3, "-E_VENT")
    elif delta_t >= 7.0 and net_cool_w <= 550.0 and req_airflow <= FILTER_FANS[-1][2]:
        mode = "FILTER_FAN"
        part, outlet, fan_flow, price = next(f for f in FILTER_FANS if req_airflow <= f[2])
        cap_w = int(round(fan_flow * delta_t / 3.1))
        # Steady state: walls and air stream (80% of the flow: filters clog in service) carry the heat away.
        cooled_temp = round(ambient_c + total_heat_w / (k_wall + 0.8 * fan_flow / 3.1), 1)
        sol = f"IEC 60890 강제 필터 팬 ({part}, {fan_flow} m³/h | 필요풍량 {req_airflow} m³/h, 순냉각 {net_cool_w:.0f}W)"
        bom_item = ("냉각 팬", "Rittal", part, f"TopTherm 필터팬 {fan_flow} m³/h (배기필터 {outlet} 1개 포함, 230V 1상, 장착 시 IP54)", 1, price, 4, "-M_FAN1")
    else:
        mode = "PANEL_AC"
        req_ac_w = max(500.0, net_cool_w * 1.25)
        # Listed at 35 °C and 50 °C ambient (35 °C inside); in between the output falls about linearly.
        hot = min(max((ambient_c - 35.0) / 15.0, 0.0), 1.0)
        ac_units = [(name, int(w35 + (w50 - w35) * hot), cost) for name, w35, w50, cost in COOLING_UNITS]
        units = max(1, math.ceil(req_ac_w / ac_units[-1][1]))
        part, unit_w, price = next(u for u in ac_units if u[1] * units >= req_ac_w)
        cap_w = unit_w * units
        balance = ambient_c + (total_heat_w - cap_w) / max(k_wall, 0.1)
        cooled_temp = round(max(min(35.0, max_internal_c), balance), 1)
        cnt = f"{units}대 × " if units > 1 else ""
        sol = f"IEC 60890 밀폐형 판넬 에어컨 ({cnt}{part}, 냉각능력 합계 {cap_w}W ≥ 필요 {req_ac_w:.0f}W | 미냉각 시 {uncooled_temp:.1f}°C)"
        tag = "-A_COOL1" if units == 1 else f"-A_COOL1..{units}"
        bom_item = ("판넬 쿨러", "Rittal", part, f"Blue e+ 제어반 냉각기 {unit_w}W (주위 {ambient_c:g}°C 기준, 단상 110-240V 전원 회로 별도)", units, price, 10, tag)

    analysis = ThermalAnalysis(
        enclosure_w_mm=enc_w_mm,
        enclosure_h_mm=enc_h_mm,
        enclosure_d_mm=enc_d_mm,
        install_type=install_type,
        effective_surface_m2=round(ae, 2),
        natural_dissipation_w=round(natural_w, 1),
        net_cooling_required_w=round(net_cool_w, 1),
        predicted_uncooled_temp_c=round(uncooled_temp, 1),
        predicted_cooled_temp_c=cooled_temp,
        required_airflow_m3h=req_airflow,
        cooling_mode=mode,
        recommended_cooling_part=part,
        recommended_cooling_capacity_w=cap_w,
        cooling_unit_count=units,
        thermal_margin_c=round(max_internal_c - cooled_temp, 1),
    )
    return analysis, sol, bom_item


def tag_range(tags: list[str]) -> str:
    if not tags:
        return ""
    return tags[0] if len(tags) == 1 else f"{tags[0]}..{tags[-1].lstrip('-')}"


class _Tags:
    """One running number per IEC 81346 letter code so no designation is ever issued twice."""

    def __init__(self) -> None:
        self._next: dict[str, int] = {}

    def take(self, letter: str, qty: int = 1) -> list[str]:
        start = self._next.get(letter, 1)
        self._next[letter] = start + qty
        return [f"-{letter}{i}" for i in range(start, start + qty)]


class _Selector:
    """Component selection against the company catalog first, then the built-in reference catalog."""

    def __init__(self, vendor: str, custom: list[CustomCatalogItem]) -> None:
        self.vendor = vendor
        self.custom = custom
        self.issues: list[SelectionIssue] = []

    def _missing(self, category: str, required: float, tag: str, kind: str = "") -> str:
        unit = UNIT_BY_CATEGORY[category]
        builtin = max_available(category, self.vendor, kind)
        available = max([builtin, *[c.rated_value for c in self.custom if c.category == category]])
        label = LABEL_BY_CATEGORY[category]
        if builtin:
            looked_in = f"내장 카탈로그(최대 {builtin:g}{unit})"
        else:
            looked_in = f"내장 카탈로그(형번을 확인한 {self.vendor} {label} 없음)"
        self.issues.append(
            SelectionIssue(
                tag=tag,
                category=category,
                required=round(required, 2),
                available_max=available,
                unit=unit,
                message=(
                    f"{label} 필요 정격 {required:.1f}{unit}에 맞는 품목이 {looked_in}와 "
                    f"사내 부품 DB에 없습니다."
                ),
            )
        )
        return f"{UNSELECTED} ({label} ≥{required:.1f}{unit})"

    def breaker(self, req_a: float, tag: str, voltage: float) -> tuple[BreakerSpec, str, str]:
        cust = _match_custom(self.custom, "MCCB", req_a)
        if cust:
            spec = BreakerSpec(
                cust.manufacturer, cust.part_number, int(round(cust.rated_value)), 3, int(cust.icu_ka or 0),
                cust.spec, cust.unit_price_krw, cust.lead_time_days, heat_w=2.5 + cust.rated_value * 0.055,
            )
            return spec, cust.lifecycle_status, "company"
        std = select_breaker(self.vendor, req_a, voltage)
        if std:
            return std, STATUS_REFERENCE, "reference"
        rating = next_standard_breaker_rating(req_a)
        pn = self._missing("MCCB", req_a, tag)
        return BreakerSpec("-", pn, rating, 3, 0, f"MCCB 3P {rating}AT 이상 지정 필요", 0, 0, 2.5 + rating * 0.055), STATUS_UNSELECTED, "unselected"

    def contactor(self, req_a: float, tag: str) -> tuple[ContactorSpec, str, str]:
        cust = _match_custom(self.custom, "MC", req_a)
        if cust:
            spec = ContactorSpec(
                cust.manufacturer, cust.part_number, int(round(cust.rated_value)), "DC 24V",
                cust.spec, cust.unit_price_krw, cust.lead_time_days, heat_w=3.2,
            )
            return spec, cust.lifecycle_status, "company"
        std = select_contactor(self.vendor, req_a)
        if std:
            return std, STATUS_REFERENCE, "reference"
        pn = self._missing("MC", req_a, tag)
        return ContactorSpec("-", pn, math.ceil(req_a), "DC 24V", f"전자접촉기 AC-3 {math.ceil(req_a)}A 이상 지정 필요", 0, 0, 10.0), STATUS_UNSELECTED, "unselected"

    def drive(self, kind: str, req_kw: float, voltage: int, tag: str) -> tuple[DriveSpec, str, str]:
        cat = "INVERTER" if kind == "inverter" else "SERVO"
        cust = _match_custom(self.custom, cat, req_kw)
        if cust:
            spec = DriveSpec(
                cust.manufacturer, cust.part_number, kind, cust.rated_value, voltage,
                cust.spec, cust.unit_price_krw, cust.lead_time_days,
            )
            return spec, cust.lifecycle_status, "company"
        std = select_drive(self.vendor, kind, req_kw)
        # The built-in inverters are 400V class and the servo drives 200V class.
        if std and (voltage >= 340) == (std.voltage_v >= 340):
            return std, STATUS_REFERENCE, "reference"
        if std:
            label = LABEL_BY_CATEGORY[cat]
            self.issues.append(
                SelectionIssue(
                    tag=tag, category=cat, required=round(req_kw, 2), available_max=0.0, unit="kW",
                    message=f"{voltage}V급 {label} {req_kw:g}kW 품목이 내장 카탈로그에 없습니다 (내장 품목은 {std.voltage_v}V급).",
                )
            )
            pn = f"{UNSELECTED} ({label} {voltage}V {req_kw:g}kW)"
        else:
            pn = self._missing(cat, req_kw, tag, kind)
        return DriveSpec("-", pn, kind, req_kw, voltage, f"{voltage}V {req_kw:g}kW 이상 지정 필요", 0, 0), STATUS_UNSELECTED, "unselected"

    def smps(self, req_a: float, sys_v: int, sys_p: int) -> tuple[SmpsSpec, str, str]:
        cust = _match_custom(self.custom, "SMPS", req_a)
        if cust:
            spec = SmpsSpec(
                cust.manufacturer, cust.part_number, cust.rated_value, int(round(cust.rated_value * 24)),
                cust.spec, cust.unit_price_krw, cust.lead_time_days,
            )
            return spec, cust.lifecycle_status, "company"
        std = select_smps(req_a, sys_v, sys_p)
        if std:
            return std, STATUS_REFERENCE, "reference"
        pn = self._missing("SMPS", req_a, "-G1")
        cap = float(math.ceil(req_a))
        return SmpsSpec("-", pn, cap, int(cap * 24), f"DC24V {cap:.0f}A 이상 지정 또는 전원 계통 분할 필요", 0, 0), STATUS_UNSELECTED, "unselected"

    def transformer(self, req_kva: float) -> tuple[TransformerSpec, str, str]:
        cust = _match_custom(self.custom, "TRANSFORMER", req_kva)
        if cust:
            spec = TransformerSpec(
                cust.manufacturer, cust.part_number, cust.rated_value, cust.spec,
                cust.unit_price_krw, cust.lead_time_days, heat_w=cust.rated_value * 18.0,
            )
            return spec, cust.lifecycle_status, "company"
        std = select_control_transformer(req_kva)
        if std:
            return std, STATUS_REFERENCE, "reference"
        pn = self._missing("TRANSFORMER", req_kva, "-T1")
        kva = float(math.ceil(req_kva))
        return TransformerSpec("-", pn, kva, f"강압 변압기 {kva:.0f}kVA 이상 지정 필요", 0, 0, kva * 18.0), STATUS_UNSELECTED, "unselected"

    def wire(self, choice: WireChoice, tag: str, need_a: float) -> None:
        if not choice.ok:
            self.issues.append(
                SelectionIssue(
                    tag=tag, category="WIRE", required=round(need_a, 1), available_max=choice.iz_a, unit="A",
                    message=(
                        f"단일 전선 최대 {choice.sq:g}SQ(허용전류 {choice.iz_a}A, 전압강하 {choice.vdrop_pct}%)로도 "
                        f"필요 전류 {need_a:.1f}A 또는 전압강하 기준을 만족하지 못합니다."
                    ),
                )
            )


def _load_current_a(kw: float, v: int, ph: int, pf: float, eff: float) -> tuple[float, str]:
    if ph == 3:
        amps = (kw * 1000.0) / (math.sqrt(3) * v * pf * eff)
        return amps, f"I = ({kw}kW × 1000) / (√3 × {v}V × {pf:.2f} × {eff:.2f}) = {amps:.2f}A"
    amps = (kw * 1000.0) / (v * pf * eff)
    return amps, f"I = ({kw}kW × 1000) / ({v}V × {pf:.2f} × {eff:.2f}) = {amps:.2f}A"


def is_transformer_fed(load_voltage: int, sys_v: int) -> bool:
    """220V-class loads on a 380V+ system are supplied by the step-down transformer -T1."""
    return sys_v >= 340 and 200 <= load_voltage <= 240


def compute_electrical_and_bom(
    project: Project,
    plc_modules: list[PlcModule],
    custom_catalog: list[CustomCatalogItem] | None = None,
    custom_macros: list[CustomEplanMacro] | None = None,
) -> tuple[PowerSummary, list[LoadCalculationResult], list[BomItem], int]:
    """Run deterministic electrical formulas, IEC 60909/60890 analysis, select components, and compile SSOT BOM."""

    macro_by_type: dict[str, CustomEplanMacro] = {m.target_load_type: m for m in (custom_macros or [])}

    def resolve_macro(ltype: str) -> tuple[str, str]:
        cm = macro_by_type.get(ltype)
        if cm:
            return cm.eplan_file, cm.variant
        return EPLAN_MACRO_MAP.get(ltype, "EPLAN_M_GENERIC.ema"), "A"

    st = project.settings
    sys_v, sys_p = POWER_SYSTEM_SPECS.get(st.power_system, (380, 3))
    vendor = st.preferred_vendor
    ambient = st.ambient_temp_c
    min_power_sq = MIN_POWER_WIRE_SQ.get(st.standard_profile, 1.5)
    pick = _Selector(vendor, custom_catalog or [])
    tags = _Tags()

    results: list[LoadCalculationResult] = []
    bom_acc: dict[tuple[str, str, str], dict] = {}
    plate_devices: list[PlateDevice] = []

    def on_plate(device_tags: list[str], kind: str, label: str, part: str, rating: float = 0.0, heat: float = 0.0) -> None:
        plate_devices.extend(
            PlateDevice(tag=t, label=label, part_number=part, kind=kind, rating=rating, heat_w=round(heat, 1)) for t in device_tags  # type: ignore[arg-type]
        )

    def add_bom(
        category: str,
        manufacturer: str,
        part_number: str,
        spec: str,
        qty: int,
        unit_price: int,
        lead_days: int,
        iec_tag: str,
        lifecycle_status: str = STATUS_REFERENCE,
        source: str = "reference",
    ) -> None:
        key = (category, manufacturer, part_number)
        row = bom_acc.setdefault(
            key,
            {
                "category": category,
                "manufacturer": manufacturer,
                "part_number": part_number,
                "spec": spec,
                "quantity": 0,
                "unit_price_krw": unit_price,
                "lead_time_days": lead_days,
                "iec_tags": [],
                "lifecycle_status": lifecycle_status,
                "source": source,
            },
        )
        row["quantity"] += qty
        if iec_tag and iec_tag not in row["iec_tags"]:
            row["iec_tags"].append(iec_tag)

    total_connected_kw = 0.0
    total_demand_kw = 0.0
    total_rated_ac_a = 0.0
    total_demand_ac_a = 0.0
    motion_rated_a = 0.0
    max_starting_delta_a = 0.0
    total_dc24v_a = 0.0
    total_heat_w = 0.0
    lv220_kva = 0.0
    single_phase_units = 0
    max_single_phase_a = 0.0
    estop_idx = 1

    def common(load, dev_tags: list[str]) -> dict:
        mac_file, mac_var = resolve_macro(load.load_type)
        return {
            "unit_id": load.id,
            "tag": load.tag,
            "name": load.name,
            "load_type": load.load_type,
            "iec_device_tag": tag_range(dev_tags),
            "device_tags": dev_tags,
            "quantity": max(load.quantity, 1),
            "eplan_macro": mac_file,
            "eplan_macro_variant": mac_var,
        }

    for load in project.loads:
        qty = max(load.quantity, 1)

        if load.load_type in POWER_LOAD_TYPES:
            unit_kw = load.power_kw
            v = load.voltage if load.voltage > 0 else sys_v
            ph = load.phases if load.phases in (1, 3) else sys_p
            is_heater = load.load_type == "heater"
            pf, eff = (1.0, 1.0) if is_heater else (load.power_factor, load.efficiency)
            unit_in, formula = _load_current_a(unit_kw, v, ph, pf, eff)

            design_a = unit_in * 1.25
            if load.load_type == "motor_dol":
                start_a, breaker_req = unit_in * 6.0, unit_in * 2.0
            elif is_heater:
                start_a, breaker_req = unit_in * 1.05, unit_in * 1.25
            else:
                start_a, breaker_req = unit_in * 1.5, unit_in * 1.45

            q_tags = tags.take("Q", qty)
            brk, brk_status, brk_src = pick.breaker(breaker_req, load.tag, v)
            # Heaters have no other overload protection, so the breaker must protect the cable (In <= Iz).
            # Motor and drive circuits are overload-protected by the THR / drive electronics.
            wire = select_wire(
                design_a, v, ph, load.cable_length_m, ambient,
                protective_rating_a=float(brk.rated_a) if is_heater else 0.0,
                min_sq=min_power_sq,
            )
            pick.wire(wire, load.tag, max(design_a, brk.rated_a if is_heater else 0.0))
            add_bom("차단기 (MCCB)", brk.vendor, brk.part_number, brk.spec, qty, brk.price_krw, brk.lead_days, tag_range(q_tags), brk_status, brk_src)

            mc_part: str | None = None
            drv_part: str | None = None
            k_tags: list[str] = []
            f_tags: list[str] = []
            u_tags: list[str] = []
            z_tags: list[str] = []
            heat_w = brk.heat_w * qty
            dc24_a = 0.0

            if load.load_type == "motor_dol":
                mc, mc_status, mc_src = pick.contactor(unit_in * 1.15, load.tag)
                mc_part = mc.part_number
                k_tags, f_tags = tags.take("K", qty), tags.take("F", qty)
                dev_tags = tags.take("M", qty)
                add_bom("전자접촉기 (MC)", mc.vendor, mc.part_number, mc.spec, qty, mc.price_krw, mc.lead_days, tag_range(k_tags), mc_status, mc_src)
                relay = select_overload_relay(mc, unit_in)
                if relay:
                    thr_part, note = relay.part_number, f"과부하 계전기 조정범위 {relay.min_a:g}~{relay.max_a:g}A"
                else:
                    thr_part, note = f"{overload_relay_series(mc)} (설정 {unit_in:.1f}A)", f"과부하 계전기, 조정범위에 {unit_in:.1f}A 포함할 것"
                add_bom("열동계전기 (THR)", mc.vendor, thr_part, note, qty, 24000, 3, tag_range(f_tags))
                if relay:
                    row = bom_acc[("열동계전기 (THR)", mc.vendor, thr_part)]
                    row["spec"] += f"{', ' if ' 설정 ' in row['spec'] else ' · 설정 '}{tag_range(f_tags)} {unit_in:.1f}A"
                dc24_a = 0.12 * qty
                heat_w += (mc.heat_w + 3.0) * qty

            elif load.load_type in ("motor_inv", "servo"):
                kind = "inverter" if load.load_type == "motor_inv" else "servo"
                drv, drv_status, drv_src = pick.drive(kind, unit_kw, v, load.tag)
                drv_part = drv.part_number
                u_tags = tags.take("U", qty)
                dev_tags = tags.take("M", qty)
                add_bom("인버터 (VFD)" if kind == "inverter" else "서보 드라이브", drv.vendor, drv.part_number, drv.spec, qty, drv.price_krw, drv.lead_days, tag_range(u_tags), drv_status, drv_src)
                if kind == "inverter":
                    if load.has_emi_filter:
                        z_tags = tags.take("Z", qty)
                        flt = select_emi_filter(unit_in * 1.1)
                        if flt and ph == 3:
                            on_plate(z_tags, "emi_filter", f"{load.name} EMI Filter", flt[1], flt[0])
                            add_bom("노이즈 필터 (EMI)", "Schaffner", flt[1], f"3상 인버터 입력 EMI 필터 {flt[0]}A", qty, 85000, 5, tag_range(z_tags))
                        else:
                            on_plate(z_tags, "emi_filter", f"{load.name} EMI Filter", UNSELECTED, unit_in * 1.1)
                            add_bom("노이즈 필터 (EMI)", "-", f"{UNSELECTED} (EMI 필터 {ph}상 ≥{unit_in * 1.1:.1f}A)", "인버터 제조사 권장 필터 지정 필요", qty, 0, 0, tag_range(z_tags), STATUS_UNSELECTED, "unselected")
                    dc24_a = 0.08 * qty
                    heat_w += (unit_kw * 1000.0 * 0.035) * qty
                else:
                    dc24_a = 0.25 * qty
                    heat_w += (unit_kw * 1000.0 * 0.042 + 12.0) * qty

            else:
                mc, mc_status, mc_src = pick.contactor(unit_in * 1.15, load.tag)
                mc_part = mc.part_number
                k_tags = tags.take("K", qty)
                dev_tags = tags.take("E", qty)
                b_tags = tags.take("B", qty)
                add_bom("SSR / 접촉기", mc.vendor, mc.part_number, f"히터 제어용 {mc.spec}", qty, mc.price_krw, mc.lead_days, tag_range(k_tags), mc_status, mc_src)
                add_bom("온도조절기", "Autonics", "TK4S-14RN", "PID 디지털 온도조절기 48x48", qty, 58000, 2, tag_range(b_tags))
                dc24_a = 0.10 * qty
                heat_w += mc.heat_w * qty

            via_t1 = is_transformer_fed(v, sys_v)
            total_connected_kw += unit_kw * qty
            total_demand_kw += unit_kw * qty * load.demand_factor
            # Refer the branch current to the mains side (single-phase loads as balanced equivalents).
            bus_scale = (v / sys_v) if ph == sys_p else (v / (sys_v * math.sqrt(3)))
            total_rated_ac_a += unit_in * qty * bus_scale
            total_demand_ac_a += unit_in * qty * load.demand_factor * bus_scale
            if load.load_type in MOTION_LOAD_TYPES:
                motion_rated_a += unit_in * qty * bus_scale
            if sys_p == 3 and ph == 1:
                single_phase_units += qty
                max_single_phase_a = max(max_single_phase_a, unit_in * v / sys_v)
            max_starting_delta_a = max(max_starting_delta_a, (start_a - unit_in) * bus_scale)
            total_dc24v_a += dc24_a
            total_heat_w += heat_w
            if via_t1:
                lv220_kva += unit_kw / (pf * eff) * qty

            results.append(
                LoadCalculationResult(
                    **common(load, dev_tags),
                    voltage_v=v,
                    phases=ph,
                    source_tag="-T1" if via_t1 else "-Q0",
                    breaker_tags=q_tags,
                    contactor_tags=k_tags,
                    overload_tags=f_tags,
                    drive_tags=u_tags,
                    filter_tags=z_tags,
                    rated_current_a=round(unit_in, 2),
                    design_current_a=round(design_a, 2),
                    starting_current_a=round(start_a, 2),
                    wire_sq=wire.sq,
                    wire_awg=sq_to_awg(wire.sq),
                    wire_iz_a=wire.iz_a,
                    voltage_drop_pct=wire.vdrop_pct,
                    breaker_rating_a=brk.rated_a,
                    breaker_icu_ka=brk.icu_ka,
                    breaker_part=brk.part_number,
                    contactor_part=mc_part,
                    drive_part=drv_part,
                    dc24v_current_a=round(dc24_a, 2),
                    heat_loss_w=round(heat_w, 1),
                    formula_trace=formula,
                )
            )

        elif load.load_type in ("solenoid_group", "sensor_group"):
            is_sol = load.load_type == "solenoid_group"
            per_point_a = 0.18 if is_sol else 0.04
            grp_a = per_point_a * qty
            design_a = grp_a * 1.25
            # Each point has its own conductor; the group feeder carries the sum.
            wire = select_wire(max(design_a, 0.5), 24, 0, load.cable_length_m, ambient, max_vdrop_pct=5.0)
            pick.wire(wire, load.tag, design_a)
            dev_tags = tags.take("Y" if is_sol else "B", qty)
            cp_a = max(2 if is_sol else 4, int(math.ceil(design_a / 2.0) * 2))
            cp_part = f"CP-2P-{cp_a}A (DC24V)"
            f_tags = tags.take("F")
            add_bom("서킷 프로텍터 (CP)", "-", cp_part, f"DC24V 제어회로 보호용 2P {cp_a}A (제조사·형번 지정 필요)", 1, 26000, 3, f_tags[0])
            on_plate(f_tags, "circuit_protector", f"{load.name} DC24V CP", cp_part, cp_a)
            if is_sol:
                relay_tags = [f"-KR{t[2:]}" for t in dev_tags]
                on_plate(relay_tags, "relay", f"{load.name} Relay", "G2R-1-SN DC24(S)", heat=0.5)
                add_bom("릴레이 보드", "Omron", "G2R-1-SN DC24(S)", "중간 릴레이 1c 10A + DIN 소켓 P2RF-05-E 포함 (솔레노이드 구동)", qty, 9500, 2, tag_range(relay_tags))
                if load.has_surge_suppressor:
                    add_bom("서지 억제기", "-", "플라이백 다이오드 DC24V", "솔레노이드 코일 병렬 서지 억제 (제조사·형번 지정 필요)", qty, 4500, 2, tag_range(dev_tags))
            else:
                add_bom("센서 분배 단자대", "Phoenix Contact", "PT 2.5-3L", "3단 센서용 푸시인 단자대", qty, 3200, 2, tag_range(dev_tags))
            heat_w = qty * (1.2 if is_sol else 0.25)
            total_dc24v_a += grp_a
            total_heat_w += heat_w
            results.append(
                LoadCalculationResult(
                    **common(load, dev_tags),
                    voltage_v=24,
                    phases=0,
                    source_tag="-G1",
                    breaker_tags=f_tags,
                    rated_current_a=round(grp_a, 2),
                    design_current_a=round(design_a, 2),
                    starting_current_a=round(grp_a * (1.1 if is_sol else 1.0), 2),
                    wire_sq=wire.sq,
                    wire_awg=sq_to_awg(wire.sq),
                    wire_iz_a=wire.iz_a,
                    voltage_drop_pct=wire.vdrop_pct,
                    breaker_rating_a=cp_a,
                    breaker_icu_ka=0,
                    breaker_part=cp_part,
                    dc24v_current_a=round(grp_a, 2),
                    heat_loss_w=round(heat_w, 1),
                    formula_trace=f"I_dc24 = {qty}ea × {per_point_a}A = {grp_a:.2f}A (동시율 100% 기준)",
                )
            )

    # Safety contactors break the supply of every motion load, so they are sized after all loads are known.
    safety_part: str | None = None
    safety_contactor_tags: list[str] = []
    saf_idx = 1
    order = {l.id: i for i, l in enumerate(project.loads)}
    for load in project.loads:
        if load.load_type != "safety_circuit":
            continue
        qty = max(load.quantity, 1)
        lvl = load.safety_level or "PLd"
        saf_maker, saf_pn, saf_spec, saf_price, saf_lead = SAFETY_RELAY_BY_VENDOR.get(vendor, SAFETY_RELAY_BY_VENDOR["LS Electric"])
        dev_tag = f"-K_SAF{saf_idx}"
        saf_idx += 1
        redundant = lvl in ("PLd", "PLe")
        mc_cnt = 2 if redundant else 1
        first = len(safety_contactor_tags) + 1
        ks_tags = [f"-K_S{i}" for i in range(first, first + mc_cnt)]
        safety_contactor_tags += ks_tags
        estops = [f"-S_EMG{i}" for i in range(estop_idx, estop_idx + qty)]
        estop_idx += qty

        on_plate([dev_tag], "safety_relay", "Safety Relay", saf_pn, heat=4.0)
        add_bom("안전 릴레이", saf_maker, saf_pn, saf_spec, 1, saf_price, saf_lead, dev_tag)
        add_bom("비상정지 스위치", "IDEC", "XW1E-BV402M-R", "Ø22 2NC 강제개리 비상정지", qty, 28000, 3, tag_range(estops))
        mc_saf, mc_status, mc_src = pick.contactor(max(18.0, motion_rated_a), dev_tag)
        safety_part = mc_saf.part_number
        on_plate(ks_tags, "contactor", "Safety Contactor", mc_saf.part_number, max(18.0, motion_rated_a), mc_saf.heat_w)
        add_bom(
            "안전 이중화 접촉기" if redundant else "안전 접촉기", mc_saf.vendor, mc_saf.part_number,
            f"동력 차단용 {mc_saf.spec} (미러접점 EDM 피드백)", mc_cnt, mc_saf.price_krw, mc_saf.lead_days,
            ", ".join(ks_tags), mc_status, mc_src,
        )
        f_tags = tags.take("F")
        add_bom("서킷 프로텍터 (CP)", "-", "CP-2P-4A (DC24V)", "DC24V 제어회로 보호용 2P 4A (제조사·형번 지정 필요)", 1, 26000, 3, f_tags[0])
        on_plate(f_tags, "circuit_protector", "Safety Circuit DC24V CP", "CP-2P-4A (DC24V)", 4)
        heat_w = (8.0 if redundant else 6.0) + mc_saf.heat_w * mc_cnt
        dc24_a = 0.45 if redundant else 0.25
        total_dc24v_a += dc24_a
        total_heat_w += heat_w
        wire = select_wire(max(dc24_a * 1.25, 0.5), 24, 0, load.cable_length_m, ambient, max_vdrop_pct=5.0)
        pick.wire(wire, load.tag, dc24_a)
        results.append(
            LoadCalculationResult(
                **{**common(load, [dev_tag]), "quantity": qty},
                voltage_v=24,
                phases=0,
                source_tag="-G1",
                breaker_tags=f_tags,
                contactor_tags=ks_tags,
                rated_current_a=round(dc24_a, 2),
                design_current_a=round(dc24_a * 1.25, 2),
                starting_current_a=round(dc24_a, 2),
                wire_sq=wire.sq,
                wire_awg=sq_to_awg(wire.sq),
                wire_iz_a=wire.iz_a,
                voltage_drop_pct=wire.vdrop_pct,
                breaker_rating_a=4,
                breaker_icu_ka=0,
                breaker_part="CP-2P-4A (DC24V)",
                contactor_part=mc_saf.part_number,
                dc24v_current_a=round(dc24_a, 2),
                heat_loss_w=round(heat_w, 1),
                formula_trace=f"안전 접촉기 필요정격 = 모션 부하 정격전류 합 {motion_rated_a:.1f}A (목표 {lvl}, 달성 PL은 별도 계산 필요)",
            )
        )
    results.sort(key=lambda r: order.get(r.unit_id, 0))

    plc_cat = PLC_CATALOG.get(st.plc_vendor, PLC_CATALOG["Mitsubishi Electric"])
    for mod in plc_modules:
        cat_item = plc_cat.get(mod.module_type)
        if cat_item:
            add_bom(f"PLC ({mod.module_type})", cat_item.vendor, cat_item.part_number, cat_item.spec, 1, cat_item.price_krw, cat_item.lead_days, f"-A1.{mod.slot}")
            total_dc24v_a += cat_item.dc24v_a
            total_heat_w += cat_item.heat_w

    if plc_modules:
        add_bom(
            "PLC 베이스·부속", "-", f"{st.plc_vendor} 베이스·부속",
            f"별도 주문 부품: {PLC_ACCESSORIES[st.plc_vendor]} (모듈 {len(plc_modules)}개 기준, 형번 지정 필요)", 1, 0, 0, "-A1",
        )

    smps_req_a = max(total_dc24v_a * 1.25, 2.0)
    smps, smps_status, smps_src = pick.smps(smps_req_a, sys_v, sys_p)
    add_bom("SMPS (DC24V)", smps.vendor, smps.part_number, smps.spec, 1, smps.price_krw, smps.lead_days, "-G1", smps_status, smps_src)
    total_heat_w += (total_dc24v_a * 24.0) * 0.14
    smps_input_va = smps.output_w / SMPS_EFFICIENCY
    smps_from_mains = sys_v < 340 or smps.input_phases == 3

    # Step-down transformer -T1: 220V loads plus the 220V control supply (SMPS, PLC PSU) on 380V+ mains.
    # The mains neutral is not part of the project data, so an L-N control supply is never assumed.
    tr_part: str | None = None
    tr_kva = 0.0
    if sys_v >= 340:
        control_kva = (0.0 if smps_from_mains else smps_input_va / 1000.0) + 0.1
        req_kva = max(1.0, (lv220_kva + control_kva) * 1.25)
        tr, tr_status, tr_src = pick.transformer(req_kva)
        tr_part, tr_kva = tr.part_number, tr.kva
        add_bom("강압 변압기 (Transformer)", tr.vendor, tr.part_number, tr.spec, 1, tr.price_krw, tr.lead_days, "-T1", tr_status, tr_src)
        on_plate(["-T1"], "transformer", "Step-Down Transformer", tr.part_number, tr.kva, tr.heat_w)
        total_heat_w += tr.heat_w
        t1_primary_a = tr_kva * 1000.0 / (math.sqrt(3) * sys_v if sys_p == 3 else sys_v)
        t1_brk, t1_status, t1_src = pick.breaker(t1_primary_a * 1.25, "-T1", sys_v)
        add_bom("차단기 (MCCB)", t1_brk.vendor, t1_brk.part_number, t1_brk.spec, 1, t1_brk.price_krw, t1_brk.lead_days, "-Q_T1", t1_status, t1_src)
        on_plate(["-Q_T1"], "breaker", "Transformer -T1 primary MCCB", t1_brk.part_number, t1_brk.rated_a, t1_brk.heat_w)
        total_heat_w += t1_brk.heat_w

    smps_v = sys_v if smps_from_mains else 220
    smps_ac_branch_a = smps_input_va / (math.sqrt(3) * smps_v if smps.input_phases == 3 else smps_v)
    g1_brk, g1_status, g1_src = pick.breaker(smps_ac_branch_a * 1.45, "-G1", smps_v)
    add_bom("차단기 (MCCB)", g1_brk.vendor, g1_brk.part_number, g1_brk.spec, 1, g1_brk.price_krw, g1_brk.lead_days, "-Q_G1", g1_status, g1_src)
    on_plate(["-Q_G1"], "breaker", "SMPS -G1 supply MCCB", g1_brk.part_number, g1_brk.rated_a, g1_brk.heat_w)
    total_heat_w += g1_brk.heat_w

    smps_ac_a = smps_input_va / (math.sqrt(3) * sys_v if sys_p == 3 else sys_v)
    total_demand_ac_a += smps_ac_a
    total_rated_ac_a += smps_ac_a
    if single_phase_units % 3:
        # One or two single-phase units cannot be balanced over three phases: use the worst line current.
        extra = 0.58 * max_single_phase_a
        total_demand_ac_a += extra
        total_rated_ac_a += extra

    main_req_a = max(total_demand_ac_a * 1.25, total_demand_ac_a + max_starting_delta_a * 0.35, 15.0)
    main_brk, main_brk_status, main_src = pick.breaker(main_req_a, "-Q0", sys_v)
    main_wire = select_wire(
        max(total_demand_ac_a * 1.25, 10.0), sys_v, sys_p, st.feeder_length_m, ambient,
        max_vdrop_pct=2.0, protective_rating_a=float(main_brk.rated_a), min_sq=min_power_sq,
    )
    pick.wire(main_wire, "-Q0", max(total_demand_ac_a * 1.25, main_brk.rated_a))
    main_wire_sq = main_wire.sq

    add_bom("주 차단기 (Main MCCB)", main_brk.vendor, main_brk.part_number, f"주전원 {main_brk.spec}", 1, main_brk.price_krw, main_brk.lead_days, "-Q0", main_brk_status, main_src)
    add_bom("서지 보호기 (SPD)", "Phoenix Contact", *SPD_BY_PHASES[sys_p], 1, 165000, 4, "-F0")
    total_heat_w += main_brk.heat_w

    # Start from the complexity-based enclosure and grow until every plate-mounted device fits.
    power_units = sum(max(l.quantity, 1) for l in project.loads if l.load_type in POWER_LOAD_TYPES)
    complexity_score = power_units * 2 + len(plc_modules)
    if complexity_score <= 8 and total_connected_kw <= 15:
        start_idx = 0
    elif complexity_score <= 18 and total_connected_kw <= 45:
        start_idx = 1
    else:
        start_idx = 2
    terminal_points = sum(m.used_channels for m in plc_modules)
    enc = ENCLOSURES[choose_enclosure(start_idx, results, plc_modules, main_brk.rated_a, plate_devices, terminal_points)]
    add_bom("제어반 외함", enc.manufacturer, enc.part_number, f"{enc.protection} 분체도장 외함 {enc.label}", enc.bays, enc.unit_price_krw, 7, "=A1+P1")
    if "VX" in enc.part_number:
        joining = ", 연립 키트" if enc.bays > 1 else ""
        add_bom("외함 측판·부속", "-", f"VX 외함용 측판{joining}", f"측판 1조{joining} (외함에 포함되지 않음, 형번 지정 필요)", 1, 0, 0, "=A1+P1")

    # IEC 60890 thermal & cooling analysis
    thermal_analysis, cooling_sol, cool_bom = _compute_iec60890_thermal(
        enc_w_mm=enc.w_mm,
        enc_h_mm=enc.h_mm,
        enc_d_mm=enc.d_mm,
        install_type=st.enclosure_install_type,
        ambient_c=ambient,
        max_internal_c=st.max_internal_temp_c,
        total_heat_w=total_heat_w,
    )
    add_bom(*cool_bom)

    # IEC 60909 short-circuit current & breaker selectivity
    feeder_assumed = st.feeder_sq_mm2 is None
    feeder_sq = max(main_wire_sq, 10.0) if st.feeder_sq_mm2 is None else st.feeder_sq_mm2
    ik3_main, ip_peak, ik1_min, r_main, x_main = _compute_iec60909_short_circuit(
        sys_v, sys_p, st.supply_transformer_kva, st.supply_impedance_pct, st.feeder_length_m, feeder_sq,
    )
    ik3_upper, *_ = _compute_iec60909_short_circuit(
        sys_v, sys_p, st.supply_transformer_kva, st.supply_impedance_pct, 0.0, feeder_sq,
    )
    main_margin_pct = round(((main_brk.icu_ka - ik3_main) / max(main_brk.icu_ka, 1)) * 100.0, 1)

    z_tr = (st.supply_impedance_pct / 100.0) * sys_v ** 2 / (st.supply_transformer_kva * 1000.0)
    r_tr, x_tr = z_tr * 0.25, z_tr * math.sqrt(1.0 - 0.25 ** 2)
    length_by_id = {l.id: l.cable_length_m for l in project.loads}
    selectivity_checks: list[SelectivityBranchItem] = []
    for res in results:
        if res.load_type not in POWER_LOAD_TYPES:
            continue
        ik1_end: float | None = None
        if res.load_type in ("motor_dol", "heater") and res.source_tag == "-Q0":
            # Drives switch off output faults electronically; only directly fed circuits rely on the breaker.
            cables = [(st.feeder_length_m, feeder_sq), (length_by_id.get(res.unit_id, 15.0), res.wire_sq)]
            ik1_end = round(_min_earth_fault_a(sys_v, sys_p, r_tr, x_tr, cables), 1)
        # Fault level at the outgoing breaker terminals (2 m of internal wiring).
        r_br = r_main + RHO_CU_20 * 2.0 / max(res.wire_sq, 1.5)
        x_br = x_main + X_CABLE * 2.0
        divisor = math.sqrt(3.0) if sys_p == 3 else 2.0
        ik3_br = (1.05 * sys_v) / (divisor * max(math.hypot(r_br, x_br), 1e-6)) / 1000.0
        if res.source_tag == "-T1" and tr_kva > 0:
            # Behind the step-down transformer its own impedance (assumed 4%) limits the fault current.
            ik3_br = min(ik3_br * sys_v / 220.0, tr_kva / 0.04 / (math.sqrt(3.0) * 220.0) if sys_p == 3 else tr_kva / 0.04 / 220.0)
        ik3_br = round(ik3_br, 2)

        ratio = round(main_brk.rated_a / max(res.breaker_rating_a, 1), 2)
        if ratio >= 2.5:
            coord_status = "TOTAL"
            note = f"정격비 {ratio}x ≥ 2.5x: 과부하 영역 선택성 양호 (추정). 단락 영역은 제조사 선택협조표로 확인"
        elif ratio >= 1.6:
            coord_status = "PARTIAL"
            note = f"정격비 {ratio}x: 부분 선택성 (추정). 순시 트립 협조 검토 필요"
        else:
            coord_status = "NON_SELECTIVE"
            note = f"정격비 {ratio}x < 1.6x: 분기 사고 시 주 차단기 동시 트립 위험"

        selectivity_checks.append(
            SelectivityBranchItem(
                tag=res.tag,
                name=res.name,
                upstream_part=main_brk.part_number,
                upstream_rating_a=main_brk.rated_a,
                downstream_part=res.breaker_part,
                downstream_rating_a=res.breaker_rating_a,
                downstream_icu_ka=res.breaker_icu_ka,
                ik3_branch_ka=ik3_br,
                selectivity_ratio=ratio,
                coordination_status=coord_status,
                breaking_ok=res.breaker_icu_ka >= ik3_br,
                ik1_min_end_a=ik1_end,
                note=note,
            )
        )

    cnt = {s: sum(1 for c in selectivity_checks if c.coordination_status == s) for s in ("TOTAL", "PARTIAL", "NON_SELECTIVE")}
    sel_summary = f"TOTAL {cnt['TOTAL']} / PARTIAL {cnt['PARTIAL']} / NON-SEL {cnt['NON_SELECTIVE']}"

    bom_items, bom_total = _compile_bom(bom_acc)

    branch_icus = [r.breaker_icu_ka for r in results if r.load_type in POWER_LOAD_TYPES]
    breaker_min = min([main_brk.icu_ka, *branch_icus])
    if st.declared_sccr_ka is not None:
        panel_sccr, sccr_basis = int(st.declared_sccr_ka), "시험/인증 조합 SCCR (사용자 입력)"
    elif st.standard_profile == "UL 508A":
        # UL 508A SB4: without a tested combination, motor controllers and drives default to 5 kA.
        default_ka = 5 if branch_icus else 10
        panel_sccr, sccr_basis = min(breaker_min, default_ka), f"UL 508A SB4 미표시 부품 기본값 {default_ka}kA (조합 시험 미반영)"
    else:
        panel_sccr, sccr_basis = breaker_min, "차단기 최소 Icu 기준 추정 (접촉기·드라이브·단자대 미반영)"

    summary = PowerSummary(
        system_voltage_v=sys_v,
        phases=sys_p,
        total_connected_kw=round(total_connected_kw, 2),
        total_demand_kw=round(total_demand_kw, 2),
        total_rated_current_a=round(total_rated_ac_a, 2),
        total_demand_current_a=round(total_demand_ac_a, 2),
        main_breaker_rating_a=main_brk.rated_a,
        main_breaker_icu_ka=main_brk.icu_ka,
        main_breaker_part=main_brk.part_number,
        main_wire_sq=main_wire_sq,
        main_wire_awg=sq_to_awg(main_wire_sq),
        main_wire_iz_a=main_wire.iz_a,
        panel_sccr_ka=panel_sccr,
        sccr_basis=sccr_basis,
        ik3_main_ka=ik3_main,
        ik3_upper_bound_ka=ik3_upper,
        feeder_sq_used_mm2=feeder_sq,
        feeder_sq_assumed=feeder_assumed,
        ip_peak_ka=ip_peak,
        ik1_min_ka=ik1_min,
        main_breaking_margin_pct=main_margin_pct,
        selectivity_summary=sel_summary,
        selectivity_checks=selectivity_checks,
        selection_issues=pick.issues,
        plate_devices=plate_devices,
        thermal_analysis=thermal_analysis,
        transformer_part=tr_part,
        transformer_kva=tr_kva,
        safety_contactor_part=safety_part,
        safety_contactor_tags=safety_contactor_tags,
        smps_feed="-Q0" if smps_from_mains else "-T1",
        smps_input_v=smps_v,
        reference_part_count=sum(1 for b in bom_items if b.source == "reference"),
        total_dc24v_current_a=round(total_dc24v_a, 2),
        smps_required_a=round(smps_req_a, 2),
        smps_selected_part=smps.part_number,
        smps_capacity_a=smps.output_a,
        total_heat_loss_w=round(total_heat_w, 1),
        cooling_required_m3h=thermal_analysis.required_airflow_m3h,
        cooling_solution=cooling_sol,
        enclosure_size_mm=enc.label,
        enclosure_part=enc.part_number if enc.bays == 1 else f"{enc.part_number} × {enc.bays}",
    )

    return summary, results, bom_items, bom_total


BOM_CATEGORY_ORDER = [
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


def _compile_bom(bom_acc: dict[tuple[str, str, str], dict]) -> tuple[list[BomItem], int]:
    def sort_key(item: dict) -> tuple[int, str]:
        cat = item["category"]
        return (BOM_CATEGORY_ORDER.index(cat) if cat in BOM_CATEGORY_ORDER else 99, cat)

    items: list[BomItem] = []
    for idx, raw in enumerate(sorted(bom_acc.values(), key=sort_key), start=1):
        items.append(BomItem(line_no=idx, total_price_krw=raw["quantity"] * raw["unit_price_krw"], **raw))
    return items, sum(i.total_price_krw for i in items)
