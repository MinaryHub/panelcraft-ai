"""Enclosure temperature and cooling (effective surface according to IEC 60890)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from backend.engine.devices import tag_range
from backend.models import ThermalAnalysis

K_PAINTED_STEEL = 5.5  # W / (m2 K)
AIR_FACTOR = 3.1  # m3 K / (W h), air at about 100 m above sea level
MIN_FAN_DELTA_K = 5.0  # below this difference to the ambient air, filter fans are not practical
CLOGGED_FILTER = 0.8  # share of the rated air flow left when the filter mats are dirty
AC_SETPOINT_C = 35.0
AC_MARGIN = 1.1
COOLING_VOLTAGE = 220


@dataclass(frozen=True)
class CoolingPart:
    category: str
    part_number: str
    spec: str
    quantity: int
    price_krw: int
    lead_days: int
    tag: str


@dataclass(frozen=True)
class Cooling:
    """Selected solution. Fans and coolers load the supply of the panel, so the design has to include them."""

    analysis: ThermalAnalysis
    text: str
    parts: tuple[CoolingPart, ...]
    input_a: float = 0.0
    """Input current of one unit at 220 V."""

    @property
    def supply(self) -> tuple[str, int] | None:
        """What needs a supply circuit: part number and number of units."""
        return (self.analysis.recommended_cooling_part, self.analysis.cooling_units) if self.input_a else None

    @property
    def is_fan(self) -> bool:
        return self.analysis.cooling_mode == "FILTER_FAN"


@dataclass(frozen=True)
class _Fan:
    """Rittal Blue e+ filter fan. The air flow is with the outlet filter, the lower one of 50 and 60 Hz."""

    part_number: str
    outlet_filter: str
    flow_m3h: int
    price_krw: int  # including the outlet filter
    input_a: float


@dataclass(frozen=True)
class _Cooler:
    """Rittal Blue e+ wall-mounted cooling unit for 110 to 240 V, with its output at 35 °C inside."""

    part_number: str
    output_35c_w: int
    output_50c_w: int
    price_krw: int
    input_a: float  # at 220 V, half of the maker's figure for 110 V

    def output_w(self, ambient_c: float) -> int:
        """Output at this ambient temperature: listed at 35 and 50 °C, about linear in between."""
        hot = min(max((ambient_c - 35.0) / 15.0, 0.0), 1.0)
        return int(self.output_35c_w + (self.output_50c_w - self.output_35c_w) * hot)


FILTER_FANS = (_Fan("SK 3241.700", "SK 3240.300", 242, 185000, 0.32), _Fan("SK 3243.700", "SK 3243.300", 565, 320000, 0.47))
PANEL_COOLERS = (
    _Cooler("SK 3479.800", 500, 230, 1180000, 3.3),
    _Cooler("SK 3484.800", 920, 550, 1650000, 3.7),
    _Cooler("SK 3485.830", 1600, 1100, 2250000, 3.7),
    _Cooler("SK 3487.930", 2600, 1700, 2980000, 5.5),
)
# The coolers need at least 16 A (15 A for UL). These are the maker's own 3-pole breakers: part, spec, Icu in kA.
COOLER_BREAKERS = {
    "IEC": ("SK 3235.610", "냉각기 전원용 차단기 3P 16A (Siemens 3RV2021-4AA10), 55kA", 55),
    "UL": ("SK 3235.620", "냉각기 전원용 차단기 3P (UL/CSA, Siemens 3RV2711-4AD10), 65kA", 65),
}


def effective_surface_m2(width_mm: int, height_mm: int, depth_mm: int, install_type: str) -> float:
    w, h, d = width_mm / 1000.0, height_mm / 1000.0, depth_mm / 1000.0
    if install_type == "wall_mounted":  # single enclosure against a wall
        return 1.4 * w * (h + d) + 1.8 * d * h
    if install_type == "bayed_side_by_side":  # both side panels covered by neighbours
        return 1.8 * w * h + 1.4 * w * d + d * h
    return 1.8 * h * (w + d) + 1.4 * w * d  # single enclosure, accessible on all sides


def analyse_thermal(
    width_mm: int, height_mm: int, depth_mm: int, install_type: str,
    ambient_c: float, max_internal_c: float, heat_w: float, max_cooling_units: int,
) -> Cooling:
    """Pick natural cooling, a filter fan or panel coolers, and predict the resulting temperature."""
    surface = effective_surface_m2(width_mm, height_mm, depth_mm, install_type)
    conductance = K_PAINTED_STEEL * surface  # W/K through the walls
    headroom = max_internal_c - ambient_c
    natural_w = conductance * max(headroom, 0.0)
    uncooled_c = ambient_c + heat_w / conductance
    # Heat the equipment must remove at the temperature limit. A hot environment adds to it.
    excess_w = max(0.0, heat_w - conductance * headroom)
    airflow = round(AIR_FACTOR * excess_w / headroom / CLOGGED_FILTER, 1) if headroom >= MIN_FAN_DELTA_K else 0.0
    fan = next((f for f in FILTER_FANS if f.flow_m3h >= airflow), None) if headroom >= MIN_FAN_DELTA_K else None

    units, input_a = 1, 0.0
    sufficient = True
    mode: Literal["NATURAL", "FILTER_FAN", "PANEL_AC"]
    parts: tuple[CoolingPart, ...]
    if excess_w == 0.0:
        mode, part, capacity, cooled_c = "NATURAL", "SK 3237.200", int(natural_w), uncooled_c
        text = f"Natural convection: {natural_w:.0f} W through {surface:.2f} m² covers {heat_w:.0f} W"
        parts = (CoolingPart("방열 액세서리", part, "배기 필터 116.5×116.5 mm (자연대류 통기)", 2, 32000, 3, "-E_VENT"),)
    elif fan:
        mode, part, input_a = "FILTER_FAN", fan.part_number, fan.input_a
        capacity = int(fan.flow_m3h * headroom / AIR_FACTOR)
        cooled_c = ambient_c + heat_w / (conductance + fan.flow_m3h * CLOGGED_FILTER / AIR_FACTOR)
        text = f"Filter fan {part}: {fan.flow_m3h} m³/h, {airflow:.0f} m³/h required for {excess_w:.0f} W"
        parts = (
            CoolingPart("냉각 팬", part, f"Blue e+ 필터팬 {fan.flow_m3h} m³/h (단상 230V {input_a:g}A)", 1, fan.price_krw, 4, "-M_FAN1"),
            CoolingPart("냉각 팬 배기 필터", fan.outlet_filter, f"배기 필터 ({part}용, 단가는 팬에 포함)", 1, 0, 4, "-E_VENT"),
        )
    else:
        mode = "PANEL_AC"
        needed_w = excess_w * AC_MARGIN
        cooler = next((c for c in PANEL_COOLERS if c.output_w(ambient_c) >= needed_w), PANEL_COOLERS[-1])
        part, unit_w, input_a = cooler.part_number, cooler.output_w(ambient_c), cooler.input_a
        units = math.ceil(needed_w / unit_w)
        if units > max_cooling_units:
            units, sufficient = max_cooling_units, False
        capacity = unit_w * units
        # The thermostat stops the cooler at its set point, so the panel does not get colder than that.
        cooled_c = max(min(AC_SETPOINT_C, max_internal_c), ambient_c + (heat_w - capacity) / conductance)
        text = f"Panel cooler {units}× {part}: {capacity} W, {needed_w:.0f} W required ({uncooled_c:.1f} °C without cooling)"
        spec = f"Blue e+ 제어반 냉각기 {unit_w}W (주위 {ambient_c:g}°C, 단상 110-240V)"
        parts = (CoolingPart("판넬 쿨러", part, spec, units, cooler.price_krw, 10, tag_range("A_COOL", 1, units)),)

    analysis = ThermalAnalysis(
        enclosure_w_mm=width_mm,
        enclosure_h_mm=height_mm,
        enclosure_d_mm=depth_mm,
        install_type=install_type,
        effective_surface_m2=round(surface, 2),
        natural_dissipation_w=round(natural_w, 1),
        net_cooling_required_w=round(excess_w, 1),
        predicted_uncooled_temp_c=round(uncooled_c, 1),
        predicted_cooled_temp_c=round(cooled_c, 1),
        required_airflow_m3h=airflow if mode == "FILTER_FAN" else 0.0,
        cooling_mode=mode,
        recommended_cooling_part=part,
        recommended_cooling_capacity_w=capacity,
        cooling_units=units,
        cooling_sufficient=sufficient,
        thermal_margin_c=round(max_internal_c - cooled_c, 1),
    )
    return Cooling(analysis, text, parts, input_a)
