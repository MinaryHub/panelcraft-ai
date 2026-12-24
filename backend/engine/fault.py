"""Prospective short-circuit currents (IEC 60909-0, equivalent voltage source method).

Simplifications: the medium-voltage network is taken as infinite, R/X of the transformer is assumed,
and motor contribution is ignored.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

# Table 1 for systems with ±10 % voltage tolerance
C_MAX = 1.10
C_MIN = 0.90

RHO_20C = 0.0185  # ohm mm2 / m, copper, for the highest fault current
RHO_80C = 0.0230  # ohm mm2 / m, copper, for the lowest fault current
REACTANCE = 0.00008  # ohm / m
TRANSFORMER_R_SHARE = 0.25  # R/Z of a distribution transformer


@dataclass(frozen=True)
class Impedance:
    r: float
    x: float

    def __add__(self, other: Impedance) -> Impedance:
        return Impedance(self.r + other.r, self.x + other.x)

    def scaled(self, factor: float) -> Impedance:
        return Impedance(self.r * factor, self.x * factor)

    @property
    def z(self) -> float:
        return math.hypot(self.r, self.x)


def transformer_impedance(kva: float, impedance_pct: float, voltage_v: int, r_share: float = TRANSFORMER_R_SHARE) -> Impedance:
    z = impedance_pct / 100.0 * voltage_v**2 / (kva * 1000.0)
    r = z * r_share
    return Impedance(r, math.sqrt(z**2 - r**2))


def cable_impedance(length_m: float, sq: float, rho: float = RHO_20C) -> Impedance:
    return Impedance(rho * length_m / sq, REACTANCE * length_m)


def fault_current_ka(voltage_v: int, phases: int, source: Impedance, conductor: Impedance) -> float:
    """Highest symmetrical current: three-phase, or line to neutral over both conductors."""
    if phases == 3:
        amps = C_MAX * voltage_v / (math.sqrt(3) * (source + conductor).z)
    else:
        amps = C_MAX * voltage_v / (source + conductor.scaled(2.0)).z
    return round(amps / 1000.0, 2)


def peak_current_ka(ik_ka: float, path: Impedance) -> float:
    kappa = 1.02 + 0.98 * math.exp(-3.0 * path.r / path.x)
    return round(kappa * math.sqrt(2) * ik_ka, 2)


def protective_conductor_sq(line_sq: float) -> float:
    """IEC 60364-5-54 Table 54.2."""
    if line_sq <= 16.0:
        return line_sq
    return 16.0 if line_sq <= 35.0 else line_sq / 2.0


def earth_fault_current_ka(voltage_v: int, phases: int, source: Impedance, length_m: float, line_sq: float) -> float:
    """Lowest line-to-earth current in a TN system, with warm conductors."""
    phase_voltage = voltage_v / math.sqrt(3) if phases == 3 else voltage_v
    loop = (
        source
        + cable_impedance(length_m, line_sq, RHO_80C)
        + cable_impedance(length_m, protective_conductor_sq(line_sq), RHO_80C)
    )
    return round(C_MIN * phase_voltage / loop.z / 1000.0, 2)
