"""Enclosure temperature and cooling (effective surface according to IEC 60890)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from backend.models import ThermalAnalysis

K_PAINTED_STEEL = 5.5  # W / (m2 K)
AIR_FACTOR = 3.1  # m3 K / (W h), air at about 100 m above sea level
MIN_FAN_DELTA_K = 5.0  # below this difference to the ambient air, filter fans are not practical
AC_SETPOINT_C = 35.0
AC_MARGIN = 1.1


@dataclass(frozen=True)
class CoolingPart:
    category: str
    part_number: str
    spec: str
    quantity: int
    price_krw: int
    lead_days: int
    tag: str


# (part number, air flow m3/h with outlet filter, price)
FILTER_FANS = [("SK 3240.100", 180, 185000), ("SK 3243.100", 550, 320000)]
# (part number, cooling capacity W, price)
PANEL_COOLERS = [("SK 3185.830", 500, 1180000), ("SK 3304.500", 1000, 1650000), ("SK 3186.930", 1600, 2250000), ("SK 3188.940", 2500, 2980000)]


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
) -> tuple[ThermalAnalysis, str, CoolingPart]:
    """Pick natural cooling, a filter fan or panel coolers, and predict the resulting temperature."""
    surface = effective_surface_m2(width_mm, height_mm, depth_mm, install_type)
    conductance = K_PAINTED_STEEL * surface  # W/K through the walls
    headroom = max_internal_c - ambient_c
    natural_w = conductance * max(headroom, 0.0)
    uncooled_c = ambient_c + heat_w / conductance
    # Heat the equipment must remove at the temperature limit. A hot environment adds to it.
    excess_w = max(0.0, heat_w - conductance * headroom)
    airflow = round(AIR_FACTOR * excess_w / headroom, 1) if headroom >= MIN_FAN_DELTA_K else 0.0
    fan = next((f for f in FILTER_FANS if f[1] >= airflow), None) if headroom >= MIN_FAN_DELTA_K else None

    units = 1
    sufficient = True
    mode: Literal["NATURAL", "FILTER_FAN", "PANEL_AC"]
    if excess_w == 0.0:
        mode, part, capacity, cooled_c = "NATURAL", "SK 3237.200", int(natural_w), uncooled_c
        text = f"Natural convection: {natural_w:.0f} W through {surface:.2f} m² covers {heat_w:.0f} W"
        item = CoolingPart("방열 액세서리", part, "필터 루버 벤트 세트 (자연대류)", 2, 32000, 3, "-E_VENT")
    elif fan:
        part, flow, price = fan
        mode, capacity = "FILTER_FAN", int(flow * headroom / AIR_FACTOR)
        cooled_c = ambient_c + heat_w / (conductance + flow / AIR_FACTOR)
        text = f"Filter fan {part}: {flow} m³/h, {airflow:.0f} m³/h required for {excess_w:.0f} W"
        item = CoolingPart("냉각 팬", part, f"TopTherm 필터팬 {flow} m³/h + 배기필터", 1, price, 4, "-M_FAN1")
    else:
        mode = "PANEL_AC"
        needed_w = excess_w * AC_MARGIN
        cooler = next((c for c in PANEL_COOLERS if c[1] >= needed_w), PANEL_COOLERS[-1])
        part, unit_w, price = cooler
        units = math.ceil(needed_w / unit_w)
        if units > max_cooling_units:
            units, sufficient = max_cooling_units, False
        capacity = unit_w * units
        # The thermostat stops the cooler at its set point, so the panel does not get colder than that.
        cooled_c = max(min(AC_SETPOINT_C, max_internal_c), ambient_c + (heat_w - capacity) / conductance)
        text = f"Panel cooler {units}× {part}: {capacity} W, {needed_w:.0f} W required ({uncooled_c:.1f} °C without cooling)"
        item = CoolingPart("판넬 쿨러", part, f"Blue e+ 제어반 냉각기 {unit_w}W (IP55 밀폐)", units, price, 10, "-A_COOL1" if units == 1 else f"-A_COOL1..{units}")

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
    return analysis, text, item
