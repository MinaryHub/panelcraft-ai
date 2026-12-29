"""Industrial automation component catalog covering major global FA vendors.

Electrical Vendors (7):
- LS Electric, Schneider Electric, Siemens, Mitsubishi Electric, ABB, Fuji Electric, Omron

PLC Vendors (6):
- Mitsubishi Electric (MELSEC iQ-R), LS Electric (XGT XGI), Siemens (SIMATIC S7-1500),
  Rockwell Automation (ControlLogix 5580), Omron (Sysmac NX102), Beckhoff (TwinCAT CX/EL)

Part numbers are written out one by one from the manufacturers' catalogues with the rating printed there. Do not
generate them from a pattern, and leave out what the manufacturer does not list. Lines that still need a type have
the manufacturer "-" or ``verified=False``, and the BOM says so. Prices, lead times and heat losses are planning
estimates, not quotations; a price of 0 means that none is known. Company parts always come first.

Selection functions return ``None`` when nothing in the catalog is large enough. They never fall
back to the largest part, because an undersized breaker or cable would look like a valid result.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import Optional


@dataclass(frozen=True)
class BreakerSpec:
    vendor: str
    part_number: str
    rated_a: int | float
    poles: int
    icu_ka: int | float
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float = 4.0
    verified: bool = True
    icu_by_voltage: tuple[tuple[int, int], ...] = ()
    """(mains voltage, Icu in kA), ascending."""

    def at_voltage(self, voltage_v: float) -> BreakerSpec:
        """The same breaker with Icu at this mains voltage; 0 (unknown) above the highest listed voltage."""
        return replace(self, icu_ka=next((ka for volts, ka in self.icu_by_voltage if volts >= voltage_v), 0))


@dataclass(frozen=True)
class ContactorSpec:
    vendor: str
    part_number: str
    rated_a: int | float
    coil_v: str
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float = 3.5
    verified: bool = True


@dataclass(frozen=True)
class DriveSpec:
    vendor: str
    part_number: str
    drive_kind: str  # "inverter" or "servo"
    rated_kw: float
    voltage_v: tuple[int, int]  # supply range, inclusive
    spec: str
    price_krw: int
    lead_days: int
    verified: bool = True
    phases: tuple[int, ...] = (3,)
    """Supplies the drive can be connected to."""
    input_a: dict[int, float] = field(default_factory=dict)
    """Supply phases -> rated input current without a reactor, as stated by the maker."""
    input_v: int = 0
    """Supply voltage that belongs to ``input_a``."""

    def input_current_a(self, phases: int, supply_v: float) -> float | None:
        """Rated input current; at a lower supply voltage the same power takes more. None when the maker does not state it."""
        stated = self.input_a.get(phases)
        return stated * max(1.0, self.input_v / supply_v) if stated else None


@dataclass(frozen=True)
class SmpsSpec:
    vendor: str
    part_number: str
    output_a: float
    output_w: int
    spec: str
    price_krw: int
    lead_days: int
    input_v: tuple[int, int] = (100, 240)  # supply range, inclusive
    input_phases: int = 1


@dataclass(frozen=True)
class PlcCatalogItem:
    vendor: str
    module_type: str  # PSU, CPU, DI, DO, AI, AO
    part_number: str
    channels: int
    spec: str
    price_krw: int
    lead_days: int
    dc24v_a: float = 0.15
    heat_w: float = 4.5


# Current-carrying capacity (A) of PVC-insulated copper conductors at 40 °C ambient. The values are at
# or below IEC 60204-1 Table 6, installation method B1.
WIRE_AMPACITY_TABLE: list[tuple[float, float]] = [
    (0.75, 8.5),
    (1.5, 13.5),
    (2.5, 18.3),
    (4.0, 24.0),
    (6.0, 31.0),
    (10.0, 42.0),
    (16.0, 56.0),
    (25.0, 73.0),
    (35.0, 89.0),
    (50.0, 108.0),
    (70.0, 136.0),
    (95.0, 164.0),
    (120.0, 188.0),
    (150.0, 216.0),
    (185.0, 234.0),
    (240.0, 273.0),
    (300.0, 311.0),
]

# IEC 60204-1 Table D.1: correction of the 40 °C values above for other ambient temperatures.
TEMP_CORRECTION: list[tuple[float, float]] = [
    (30.0, 1.15),
    (35.0, 1.08),
    (40.0, 1.00),
    (45.0, 0.91),
    (50.0, 0.82),
    (55.0, 0.71),
    (60.0, 0.58),
]

GROUPING_FACTOR = 0.85  # several loaded circuits in one duct

# IEC 60364-5-52 Annex G: copper in normal service and reactance of a circuit.
RHO_SERVICE = 0.0225  # ohm mm2 / m
REACTANCE = 0.00008  # ohm / m

SQ_TO_AWG: dict[float, str] = {
    0.75: "18 AWG",
    1.5: "16 AWG",
    2.5: "14 AWG",
    4.0: "12 AWG",
    6.0: "10 AWG",
    10.0: "8 AWG",
    16.0: "6 AWG",
    25.0: "4 AWG",
    35.0: "2 AWG",
    50.0: "1/0 AWG",
    70.0: "2/0 AWG",
    95.0: "4/0 AWG",
    120.0: "250 kcmil",
    150.0: "300 kcmil",
    185.0: "400 kcmil",
    240.0: "500 kcmil",
    300.0: "600 kcmil",
}


def sq_to_awg(sq: float) -> str:
    """AWG size taken for this cross-section: the usual equivalent, and from 50 mm2 upwards never a smaller one.

    An existing cable can have a size between the listed ones, which counts as the next smaller one.
    """
    return SQ_TO_AWG[max((size for size in SQ_TO_AWG if size <= sq), default=0.75)]


# Smallest power conductor in mm2: IEC 60204-1 Table 5, KEC 231.3.1, UL 508A field wiring 14 AWG.
MIN_POWER_WIRE_SQ: dict[str, float] = {"IEC 60204-1": 1.5, "KS C IEC 60364": 2.5, "UL 508A": 2.5}


@dataclass(frozen=True)
class TransformerSpec:
    vendor: str
    part_number: str
    kva: float
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float
    verified: bool = False


# Made to order by many workshops, so there is no manufacturer or type here.
CONTROL_TRANSFORMERS: list[TransformerSpec] = [
    TransformerSpec("-", f"TR {kva:g}kVA 380/480V→220V", kva, f"건식 강압 변압기 {kva:g}kVA (제조사·형번 지정 필요)", price, days, heat)
    for kva, price, days, heat in (
        (1.0, 145000, 4, 28.0), (3.0, 285000, 5, 65.0), (5.0, 440000, 5, 95.0), (10.0, 790000, 7, 165.0),
        (15.0, 0, 7, 225.0), (20.0, 0, 7, 280.0), (30.0, 0, 10, 385.0),  # price on request
    )
]


TRANSFORMER_IMPEDANCE_PCT = 3.0  # assumed; a low value gives the higher, conservative fault current


# One row per frame: series, frame size (A), Icu in kA at 220 / 380 / 440 / 480 V mains, {rated current: part number}.
# Icu is IEC 60947-2 Icu from the same catalogue page. Where the manufacturer prints 500 V but not 480 V, the 500 V value is used.
_BreakerFrame = tuple[str, int, tuple[int, int, int, int], dict[int, str]]

_BREAKER_FRAMES: dict[str, list[_BreakerFrame]] = {
    # Metasol MCCB catalogue (E, 2014-04), S type, order code "ABS103c/100"
    "LS Electric": [
        ("Metasol ABS53c", 50, (35, 22, 18, 10), {a: f"ABS53c/{a}" for a in (15, 20, 30, 40, 50)}),
        ("Metasol ABS63c", 60, (35, 22, 18, 10), {60: "ABS63c/60"}),
        ("Metasol ABS103c", 125, (85, 42, 37, 26), {a: f"ABS103c/{a}" for a in (75, 100, 125)}),
        ("Metasol ABS203c", 250, (85, 42, 37, 26), {a: f"ABS203c/{a}" for a in (150, 175, 200, 225, 250)}),
        ("Metasol ABS403c", 400, (75, 65, 50, 35), {a: f"ABS403c/{a}" for a in (300, 350, 400)}),
    ],
    # se.com product pages C10F3TM016 … C40F3TM400 (NSX400F has no 320 A TMD version); Icu from the NSX100F/250F/400F data sheets
    "Schneider Electric": [
        ("ComPacT NSX100F TMD", 100, (85, 36, 35, 25), {a: f"C10F3TM{a:03d}" for a in (16, 25, 32, 40, 50, 63, 80, 100)}),
        ("ComPacT NSX160F TMD", 160, (85, 36, 35, 30), {125: "C16F3TM125", 160: "C16F3TM160"}),
        ("ComPacT NSX250F TMD", 250, (85, 36, 35, 30), {200: "C25F3TM200", 250: "C25F3TM250"}),
        ("ComPacT NSX400F TMD", 400, (40, 36, 30, 25), {400: "C40F3TM400"}),
    ],
    # Catalogue LV 10 (04/2018), class S, nut keeper kit: TM210 up to 160 A, TM240 above
    "Siemens": [
        ("SENTRON 3VA11 TM210", 160, (55, 36, 25, 7), {
            16: "3VA1196-4ED32-0AA0", 20: "3VA1120-4ED32-0AA0", 25: "3VA1125-4ED32-0AA0", 32: "3VA1132-4ED32-0AA0",
            40: "3VA1140-4ED32-0AA0", 50: "3VA1150-4ED32-0AA0", 63: "3VA1163-4ED32-0AA0", 80: "3VA1180-4ED32-0AA0",
            100: "3VA1110-4ED32-0AA0", 125: "3VA1112-4ED32-0AA0", 160: "3VA1116-4ED32-0AA0",
        }),
        ("SENTRON 3VA12 TM240", 250, (55, 36, 25, 10), {200: "3VA1220-4EF32-0AA0", 250: "3VA1225-4EF32-0AA0"}),
        ("SENTRON 3VA13 TM240", 400, (55, 36, 25, 10), {320: "3VA1332-4EF32-0AA0", 400: "3VA1340-4EF32-0AA0"}),
    ],
    # Catalogue Y-0720 (2023-03). NF63-SV is left out: 7.5 kA is too little for most 380 V mains.
    "Mitsubishi Electric": [
        ("WS-V NF125-SV", 125, (50, 30, 25, 18), {a: f"NF125-SV 3P {a}A" for a in (16, 20, 32, 40, 50, 63, 80, 100, 125)}),
        ("WS-V NF250-SV", 250, (85, 36, 36, 30), {a: f"NF250-SV 3P {a}A" for a in (150, 175, 200, 225, 250)}),
        ("NF400-SW", 400, (85, 50, 42, 30), {a: f"NF400-SW 3P {a}A" for a in (300, 350, 400)}),
    ],
    # SACE Tmax XT catalogue: 3-pole, fixed, front terminals. The number in brackets is ABB's order code.
    "ABB": [
        ("SACE Tmax XT1N", 160, (65, 36, 36, 30), {
            16: "XT1N 160 TMF 16-450 (1SDA080827R1)", 20: "XT1N 160 TMF 20-450 (1SDA080828R1)", 25: "XT1N 160 TMD 25-450 (1SDA080829R1)",
            32: "XT1N 160 TMD 32-450 (1SDA067411R1)", 40: "XT1N 160 TMD 40-450 (1SDA067412R1)", 50: "XT1N 160 TMD 50-500 (1SDA067413R1)",
            63: "XT1N 160 TMD 63-630 (1SDA067414R1)", 80: "XT1N 160 TMD 80-800 (1SDA067415R1)", 100: "XT1N 160 TMD 100-1000 (1SDA067416R1)",
            125: "XT1N 160 TMD 125-1250 (1SDA067417R1)", 160: "XT1N 160 TMD 160-1600 (1SDA067418R1)",
        }),
        ("SACE Tmax XT3N", 250, (50, 36, 25, 20), {200: "XT3N 250 TMD 200-2000 (1SDA068058R1)", 250: "XT3N 250 TMD 250-2500 (1SDA068059R1)"}),
        ("SACE Tmax XT5N", 400, (70, 36, 36, 25), {320: "XT5N 400 TMA 320-3200 (1SDA100344R1)", 400: "XT5N 400 TMA 400-4000 (1SDA100345R1)"}),
    ],
    # G-TWIN catalogue 06/7. The EAG types up to 100 A break only 2.5 to 10 kA at 440 V, so JAG and SAG are used.
    "Fuji Electric": [
        ("G-TWIN BW125JAG", 125, (50, 30, 30, 8), {a: f"BW125JAG-3P{a:03d}" for a in (15, 20, 30, 40, 50, 60, 75, 100, 125)}),
        ("G-TWIN BW250JAG", 250, (50, 30, 30, 8), {a: f"BW250JAG-3P{a:03d}" for a in (175, 200, 225, 250)}),
        ("G-TWIN BW400SAG", 400, (85, 36, 36, 20), {a: f"BW400SAG-3P{a:03d}" for a in (300, 350, 400)}),
    ],
}

# Budget estimate per vendor: base + per frame ampere (up to 250 AF) + per rated ampere, and lead time in days.
_BREAKER_ESTIMATE: dict[str, tuple[int, int, int, int]] = {
    "LS Electric": (38000, 520, 280, 3),
    "Schneider Electric": (62000, 650, 340, 7),
    "Siemens": (68000, 680, 360, 10),
    "Mitsubishi Electric": (54000, 620, 310, 5),
    "ABB": (64000, 660, 330, 7),
    "Fuji Electric": (45000, 560, 290, 4),
}


def _make_breakers() -> dict[str, list[BreakerSpec]]:
    catalog: dict[str, list[BreakerSpec]] = {}
    for vendor, frames in _BREAKER_FRAMES.items():
        base, per_frame, per_a, days = _BREAKER_ESTIMATE[vendor]
        catalog[vendor] = [
            BreakerSpec(
                vendor, part, a, 3, icu[1], f"{series} MCCB 3P {a}A",
                base + min(frame, 250) * per_frame + a * per_a, days, heat_w=2.5 + a * 0.06,
                icu_by_voltage=tuple(zip((220, 380, 440, 480), icu)),
            )
            for series, frame, icu, parts in frames
            for a, part in parts.items()
        ]
    # Omron does not make moulded-case breakers: its panels get LS Electric ones, named as such.
    catalog["Omron"] = catalog["LS Electric"]
    return catalog


BREAKERS_3P = _make_breakers()


# Rated current is AC-3 at 380-440 V; every coil is 24 V DC.
CONTACTORS: dict[str, list[ContactorSpec]] = {
    "LS Electric": [
        ContactorSpec("LS Electric", "MC-9b DC24V", 9, "DC 24V", "Metasol 9A AC3 1a1b", 22000, 2, 2.8),
        ContactorSpec("LS Electric", "MC-18b DC24V", 18, "DC 24V", "Metasol 18A AC3 1a1b", 29000, 2, 3.2),
        ContactorSpec("LS Electric", "MC-32a DC24V", 32, "DC 24V", "Metasol 32A AC3 2a2b", 46000, 2, 4.0),
        ContactorSpec("LS Electric", "MC-50a DC24V", 50, "DC 24V", "Metasol 50A AC3 2a2b", 78000, 3, 5.2),
        ContactorSpec("LS Electric", "MC-85a DC24V", 85, "DC 24V", "Metasol 85A AC3 2a2b", 128000, 4, 7.0),
        ContactorSpec("LS Electric", "MC-150a DC24V", 150, "DC 24V", "Metasol 150A AC3 2a2b", 245000, 5, 9.5),
    ],
    "Schneider Electric": [
        ContactorSpec("Schneider Electric", "LC1D09BD", 9, "DC 24V", "TeSys Deca 9A AC3 1NO+1NC", 34000, 5, 2.5),
        ContactorSpec("Schneider Electric", "LC1D18BD", 18, "DC 24V", "TeSys Deca 18A AC3 1NO+1NC", 45000, 5, 3.0),
        ContactorSpec("Schneider Electric", "LC1D32BD", 32, "DC 24V", "TeSys Deca 32A AC3 1NO+1NC", 68000, 5, 3.8),
        ContactorSpec("Schneider Electric", "LC1D50ABD", 50, "DC 24V", "TeSys Deca 50A AC3 1NO+1NC", 112000, 7, 4.8),
        ContactorSpec("Schneider Electric", "LC1D80BD", 80, "DC 24V", "TeSys Deca 80A AC3 1NO+1NC", 178000, 7, 6.5),
        ContactorSpec("Schneider Electric", "LC1D150BD", 150, "DC 24V", "TeSys Deca 150A AC3 1NO+1NC", 340000, 10, 8.8),
    ],
    "Siemens": [
        ContactorSpec("Siemens", "3RT2016-1BB41", 9, "DC 24V", "SIRIUS 3RT2 9A AC3 1NO", 36000, 7, 2.6),
        ContactorSpec("Siemens", "3RT2025-1BB40", 17, "DC 24V", "SIRIUS 3RT2 17A AC3 1NO+1NC", 49000, 7, 3.1),
        ContactorSpec("Siemens", "3RT2027-1BB40", 32, "DC 24V", "SIRIUS 3RT2 32A AC3 1NO+1NC", 74000, 7, 3.9),
        ContactorSpec("Siemens", "3RT2036-1NB30", 51, "DC 24V", "SIRIUS 3RT2 51A AC3 1NO+1NC", 124000, 10, 4.9),
        ContactorSpec("Siemens", "3RT2038-1NB30", 80, "DC 24V", "SIRIUS 3RT2 80A AC3 1NO+1NC", 195000, 10, 6.4),
        ContactorSpec("Siemens", "3RT2046-1NB30", 95, "DC 24V", "SIRIUS 3RT2 95A AC3 1NO+1NC", 240000, 10, 7.0),
        # Rating of this one is from a distributor (RS), not from Siemens
        ContactorSpec("Siemens", "3RT1055-6NB36", 150, "DC 24V", "SIRIUS 3RT1 150A AC3 2NO+2NC", 360000, 12, 8.6),
    ],
    "Mitsubishi Electric": [
        # S-T is the AC-operated type; SD-T has the DC coil and is made up to 105 A
        ContactorSpec("Mitsubishi Electric", "SD-T12 DC24V", 12, "DC 24V", "MS-T 12A AC3 1a1b", 32000, 4, 2.8),
        ContactorSpec("Mitsubishi Electric", "SD-T20 DC24V", 18, "DC 24V", "MS-T 18A AC3 1a1b", 38000, 4, 3.1),
        ContactorSpec("Mitsubishi Electric", "SD-T35 DC24V", 40, "DC 24V", "MS-T 40A AC3 2a2b", 66000, 4, 4.1),
        ContactorSpec("Mitsubishi Electric", "SD-T50 DC24V", 48, "DC 24V", "MS-T 48A AC3 2a2b", 96000, 5, 5.0),
        ContactorSpec("Mitsubishi Electric", "SD-T65 DC24V", 65, "DC 24V", "MS-T 65A AC3 2a2b", 126000, 5, 5.8),
        ContactorSpec("Mitsubishi Electric", "SD-T80 DC24V", 85, "DC 24V", "MS-T 85A AC3 2a2b", 160000, 5, 6.7),
        ContactorSpec("Mitsubishi Electric", "SD-T100 DC24V", 105, "DC 24V", "MS-T 105A AC3 2a2b", 205000, 6, 7.4),
    ],
    "ABB": [
        ContactorSpec("ABB", "AF09-30-10-11", 9, "DC 24V", "AF Contactor 9A 24-60V AC/DC", 35000, 6, 2.4),
        ContactorSpec("ABB", "AF16-30-10-11", 18, "DC 24V", "AF Contactor 18A 24-60V AC/DC", 47000, 6, 2.9),
        ContactorSpec("ABB", "AF30-30-00-11", 32, "DC 24V", "AF Contactor 32A 24-60V AC/DC, 보조접점 별도", 72000, 6, 3.6),
        ContactorSpec("ABB", "AF52-30-00-11", 53, "DC 24V", "AF Contactor 53A 24-60V AC/DC, 보조접점 별도", 118000, 8, 4.7),
        ContactorSpec("ABB", "AF80-30-00-11", 80, "DC 24V", "AF Contactor 80A 24-60V AC/DC, 보조접점 별도", 185000, 8, 6.1),
        ContactorSpec("ABB", "AF146-30-00-11", 146, "DC 24V", "AF Contactor 146A 24-60V AC/DC, 보조접점 별도", 355000, 10, 8.2),
    ],
    "Fuji Electric": [
        # SC-E7 has an AC/DC coil as standard, the smaller ones need the DC-operated /G type
        ContactorSpec("Fuji Electric", "SC-E02/G DC24V", 9, "DC 24V", "SC-E 9A AC3, 보조접점 별도", 25000, 3, 2.6),
        ContactorSpec("Fuji Electric", "SC-E04/G DC24V", 18, "DC 24V", "SC-E 18A AC3, 보조접점 별도", 34000, 3, 3.1),
        ContactorSpec("Fuji Electric", "SC-E1/G DC24V", 32, "DC 24V", "SC-E 32A AC3, 보조접점 별도", 55000, 3, 3.8),
        ContactorSpec("Fuji Electric", "SC-E2S/G DC24V", 50, "DC 24V", "SC-E 50A AC3, 보조접점 별도", 88000, 4, 4.9),
        ContactorSpec("Fuji Electric", "SC-E4/G DC24V", 80, "DC 24V", "SC-E 80A AC3, 보조접점 별도", 142000, 5, 6.5),
        ContactorSpec("Fuji Electric", "SC-E7 DC24V", 150, "DC 24V", "SC-E 150A AC3 2a2b", 275000, 6, 8.9),
    ],
    "Omron": [
        # J7KN-50 to -74 are sold with AC coils only
        ContactorSpec("Omron", "J7KN-10D-10 24D", 10, "DC 24V", "J7KN 10A AC3 1a", 31000, 4, 2.6),
        ContactorSpec("Omron", "J7KN-18D-10 24D", 18, "DC 24V", "J7KN 18A AC3 1a", 42000, 4, 3.1),
        ContactorSpec("Omron", "J7KN-32 24D", 32, "DC 24V", "J7KN 32A AC3, 보조접점 별도", 65000, 4, 3.8),
        ContactorSpec("Omron", "J7KN-40 24D", 40, "DC 24V", "J7KN 40A AC3, 보조접점 별도", 82000, 5, 4.4),
    ],
}

# Omron has no larger contactor with a 24 V DC coil. As with the breakers, LS Electric ones follow, named as such.
CONTACTORS["Omron"] += [c for c in CONTACTORS["LS Electric"] if c.rated_a > 40]


# Coil power at 24 V DC in W: (pull-in, holding), from the makers' data sheets. LS states 110 V DC and calls the other
# voltages similar; Mitsubishi states 100 V DC and has the current calculated from the same power.
CONTACTOR_COIL_W: dict[str, tuple[float, float]] = {
    "MC-9b DC24V": (6, 6), "MC-18b DC24V": (6, 6), "MC-32a DC24V": (9, 9), "MC-50a DC24V": (9, 9), "MC-85a DC24V": (18, 18), "MC-150a DC24V": (213, 7.5),
    "LC1D09BD": (5.4, 5.4), "LC1D18BD": (5.4, 5.4), "LC1D32BD": (5.4, 5.4), "LC1D50ABD": (19, 7.4), "LC1D80BD": (22, 22), "LC1D150BD": (365, 5.1),
    "3RT2016-1BB41": (4, 4), "3RT2025-1BB40": (5.9, 5.9), "3RT2036-1NB30": (23, 1),
    "SD-T12 DC24V": (3.3, 3.3), "SD-T20 DC24V": (3.3, 3.3), "SD-T35 DC24V": (9, 9), "SD-T50 DC24V": (9, 9), "SD-T65 DC24V": (18, 18), "SD-T80 DC24V": (18, 18), "SD-T100 DC24V": (24, 24),
    "AF09-30-10-11": (50, 2), "AF16-30-10-11": (50, 2), "AF30-30-00-11": (50, 2),
}
# For contactors without a data sheet value: the highest value above for that size, so the 24 V supply is not undersized.
_COIL_W_ASSUMED = ((40.0, 50.0, 9.0), (105.0, 50.0, 24.0), (math.inf, 365.0, 31.0))
RELAY_COIL_A = 0.022  # interposing relay, 24 V DC


@dataclass(frozen=True)
class CoilPower:
    pull_in_w: float
    holding_w: float
    stated: bool

    @property
    def pull_in_a(self) -> float:
        return self.pull_in_w / 24.0

    @property
    def holding_a(self) -> float:
        return self.holding_w / 24.0

    @property
    def label(self) -> str:
        if not self.stated:
            return f"코일 소비전력 미확인 ({self.pull_in_w:g}/{self.holding_w:g}W로 계산)"
        return f"코일 {self.holding_w:g}W" if self.pull_in_w == self.holding_w else f"코일 투입 {self.pull_in_w:g}W / 유지 {self.holding_w:g}W"


def coil_power(part_number: str, rated_a: float) -> CoilPower:
    if part_number in CONTACTOR_COIL_W:
        return CoilPower(*CONTACTOR_COIL_W[part_number], True)
    return CoilPower(*next((pull, hold) for limit, pull, hold in _COIL_W_ASSUMED if rated_a <= limit), False)


@dataclass(frozen=True)
class _DriveSeries:
    name: str
    phases: tuple[int, ...]
    voltage_v: tuple[int, int]
    parts: dict[float, str]
    input_v: int = 0
    input_a: dict[int, dict[float, float]] = field(default_factory=dict)
    """Supply phases -> motor power -> rated input current without a reactor at ``input_v``."""


def _numbered(pattern: str, codes: dict[float, str]) -> dict[float, str]:
    """Part numbers of one series, which differ only in the size code printed in the catalogue."""
    return {kw: pattern.format(code) for kw, code in codes.items()}


_V400 = (380, 480)
_V200 = (200, 240)


def _inputs(phases: int, powers: str, currents: str) -> dict[int, dict[float, float]]:
    """One row of a data sheet: motor powers in kW and the input currents below them."""
    return {phases: dict(zip(map(float, powers.split()), map(float, currents.split()), strict=True))}


# Motor power in kW for 150 % overload during 1 min (heavy duty / constant torque). The input currents are the ones without
# a reactor: G100, FR-E800 and FRENIC-Ace at the voltage of their capacity rating, ATV320 at the lowest supply voltage,
# ACS380 at 480 and 230 V. They are far above the motor current, because a rectifier draws short pulses.
_INVERTERS: dict[str, tuple[_DriveSeries, ...]] = {
    "LS Electric": (
        _DriveSeries("G100", (3,), _V400, _numbered("LSLV{}G100-4EOFN", {
            0.4: "0004", 0.75: "0008", 1.5: "0015", 2.2: "0022", 4.0: "0040", 5.5: "0055", 7.5: "0075", 11.0: "0110", 15.0: "0150",
            18.5: "0185", 22.0: "0220",
        }), 440, _inputs(3, "0.4 0.75 1.5 2.2 4 5.5 7.5 11 15 18.5 22", "1.1 2.4 4.2 5.9 9.8 12.9 17.5 27.2 35.3 44.5 51.9")),
        _DriveSeries("G100", (3,), _V200, _numbered("LSLV{}G100-2EONN", {
            0.4: "0004", 0.75: "0008", 1.5: "0015", 2.2: "0022", 4.0: "0040", 5.5: "0055", 7.5: "0075", 11.0: "0110", 15.0: "0150",
            18.5: "0185", 22.0: "0220",
        }), 230, _inputs(3, "0.4 0.75 1.5 2.2 4 5.5 7.5 11 15 18.5 22", "2.2 4.9 8.4 11.8 18.5 25.8 34.9 53.2 68.4 85.5 101.6")),
    ),
    "Schneider Electric": (
        _DriveSeries("Altivar 320", (3,), _V400, {
            0.37: "ATV320U04N4C", 0.75: "ATV320U07N4C", 1.5: "ATV320U15N4C", 2.2: "ATV320U22N4C", 4.0: "ATV320U40N4C",
            5.5: "ATV320U55N4B", 7.5: "ATV320U75N4B", 11.0: "ATV320D11N4B", 15.0: "ATV320D15N4B",
        }, 380, _inputs(3, "0.37 0.75 1.5 2.2 4 5.5 7.5 11 15", "2.1 3.6 6.5 8.7 13.7 20.7 26.5 36.6 47.3")),
        _DriveSeries("Altivar 320", (3,), _V200, _numbered("ATV320{}M3C", {
            0.18: "U02", 0.37: "U04", 0.55: "U06", 0.75: "U07", 1.1: "U11", 1.5: "U15", 2.2: "U22", 3.0: "U30", 4.0: "U40",
            5.5: "U55", 7.5: "U75", 11.0: "D11", 15.0: "D15",
        }), 200, _inputs(
            3, "0.18 0.37 0.55 0.75 1.1 1.5 2.2 3 4 5.5 7.5 11 15", "2.0 3.6 4.9 6.3 8.6 11.1 14.9 18.7 23.8 35.4 45.3 60.9 79.7",
        )),
        _DriveSeries("Altivar 320", (1,), _V200, _numbered("ATV320{}M2C", {
            0.18: "U02", 0.37: "U04", 0.55: "U06", 0.75: "U07", 1.1: "U11", 1.5: "U15", 2.2: "U22",
        }), 200, _inputs(1, "0.55 0.75 1.1 1.5 2.2", "7.9 10.1 13.6 17.6 23.9")),
    ),
    # G120C order numbers with PROFINET (last letter F), V20 without line filter. No 3-phase 200 V type is listed here,
    # and the 1.1 kW V20 is left out: its present order number could not be confirmed.
    "Siemens": (
        _DriveSeries("SINAMICS G120C PN", (3,), _V400, {
            0.37: "6SL3210-1KE11-8UF2", 0.55: "6SL3210-1KE12-3UF2", 0.75: "6SL3210-1KE13-2UF2", 1.1: "6SL3210-1KE14-3UF2", 1.5: "6SL3210-1KE15-8UF2",
            2.2: "6SL3210-1KE17-5UF1", 3.0: "6SL3210-1KE18-8UF1", 4.0: "6SL3210-1KE21-3UF1", 5.5: "6SL3210-1KE21-7UF1", 7.5: "6SL3210-1KE22-6UF1",
            11.0: "6SL3210-1KE23-2UF1", 15.0: "6SL3210-1KE23-8UF1", 18.5: "6SL3210-1KE24-4UF1", 22.0: "6SL3210-1KE26-0UF1",
        }),
        _DriveSeries("SINAMICS V20", (1,), _V200, {
            0.12: "6SL3210-5BB11-2UV1", 0.25: "6SL3210-5BB12-5UV1", 0.37: "6SL3210-5BB13-7UV1", 0.55: "6SL3210-5BB15-5UV1",
            0.75: "6SL3210-5BB17-5UV1", 1.5: "6SL3210-5BB21-5UV1", 2.2: "6SL3210-5BB22-2UV1", 3.0: "6SL3210-5BB23-0UV1",
        }),
    ),
    "Mitsubishi Electric": (
        _DriveSeries("FREQROL-E800", (3,), _V400, {
            kw: f"FR-E840-{kw:g}K-1" for kw in (0.4, 0.75, 1.5, 2.2, 3.7, 5.5, 7.5, 11.0, 15.0, 18.5, 22.0)
        }, 440, _inputs(3, "0.4 0.75 1.5 2.2 3.7 5.5 7.5 11 15 18.5 22", "2.7 4.4 6.7 9.5 14.1 17.8 24.7 32.1 41 50.8 57.3")),
        _DriveSeries("FREQROL-E800", (3,), _V200, {
            kw: f"FR-E820-{kw:g}K-1" for kw in (0.1, 0.2, 0.4, 0.75, 1.5, 2.2, 3.7, 5.5, 7.5, 11.0, 15.0, 18.5, 22.0)
        }, 230, _inputs(
            3, "0.1 0.2 0.4 0.75 1.5 2.2 3.7 5.5 7.5 11 15 18.5 22", "1.4 2.3 4.5 7 10.7 15 23.1 30.5 41 63.6 79.9 99 114.3",
        )),
        _DriveSeries(
            "FREQROL-E800", (1,), _V200, {kw: f"FR-E820S-{kw:g}K-1" for kw in (0.1, 0.2, 0.4, 0.75, 1.5, 2.2)},
            230, _inputs(1, "0.1 0.2 0.4 0.75 1.5 2.2", "2.3 4.1 7.9 11.2 17.9 25"),
        ),
    ),
    "ABB": (
        _DriveSeries("ACS380", (3,), _V400, _numbered("ACS380-040S-{}-4", {
            0.37: "01A8", 0.55: "02A6", 0.75: "03A3", 1.1: "04A0", 1.5: "05A6", 2.2: "07A2", 3.0: "09A4", 4.0: "12A6",
            5.5: "17A0", 7.5: "25A0", 11.0: "032A", 15.0: "038A", 18.5: "045A", 22.0: "050A",
        }), 480, _inputs(
            3, "0.37 0.55 0.75 1.1 1.5 2.2 3 4 5.5 7.5 11 15 18.5 22", "1.8 2.6 3.4 4.8 5.4 6.4 7.7 12.2 17.6 22.4 29.5 35.5 42.3 48",
        )),
        _DriveSeries("ACS380", (3,), _V200, _numbered("ACS380-040S-{}-2", {
            0.25: "02A4", 0.37: "03A7", 0.55: "04A8", 0.75: "06A9", 1.1: "07A8", 1.5: "09A8", 2.2: "12A2", 3.0: "17A5", 3.7: "25A0",
            5.5: "032A", 7.5: "048A", 11.0: "055A",
        }), 230, _inputs(
            3, "0.25 0.37 0.55 0.75 1.1 1.5 2.2 3 3.7 5.5 7.5 11", "2.7 3.6 5.6 7.2 10.4 11.7 14.7 17.1 24.6 34 36 52.3",
        )),
        _DriveSeries("ACS380", (1,), _V200, _numbered("ACS380-040S-{}-1", {
            0.25: "02A4", 0.37: "03A7", 0.55: "04A8", 0.75: "06A9", 1.1: "07A8", 1.5: "09A8", 2.2: "12A2",
        }), 230, _inputs(1, "0.25 0.37 0.55 0.75 1.1 1.5 2.2", "3.8 5 7.8 10.1 14.5 16.4 20.6")),
    ),
    "Fuji Electric": (
        _DriveSeries("FRENIC-Ace", (3,), _V400, _numbered("FRN{}E2S-4GA", {
            0.4: "0002", 0.75: "0004", 1.5: "0006", 2.2: "0007", 3.7: "0012", 5.5: "0022", 7.5: "0029", 11.0: "0037", 15.0: "0044",
            18.5: "0059", 22.0: "0072",
        }), 400, _inputs(3, "0.4 0.75 1.5 2.2 3.7 5.5 7.5 11 15 18.5 22", "1.7 3.1 5.9 8.2 13 17.3 23.2 33 43.8 52.3 60.6")),
        _DriveSeries("FRENIC-Ace", (3,), _V200, _numbered("FRN{}E2S-2GA", {
            0.1: "0001", 0.2: "0002", 0.4: "0004", 0.75: "0006", 1.5: "0010", 2.2: "0012", 3.7: "0020", 5.5: "0030", 7.5: "0040",
            11.0: "0056", 15.0: "0069", 18.5: "0088", 22.0: "0115",
        }), 200, _inputs(
            3, "0.1 0.2 0.4 0.75 1.5 2.2 3.7 5.5 7.5 11 15 18.5 22", "1.1 1.8 3.1 5.3 9.5 13.2 22.2 31.5 42.7 60.7 80 97 112",
        )),
        _DriveSeries("FRENIC-Ace", (1,), _V200, _numbered("FRN{}E2S-7GA", {
            0.1: "0001", 0.2: "0002", 0.4: "0003", 0.75: "0005", 1.5: "0008", 2.2: "0011",
        }), 200, _inputs(1, "0.1 0.2 0.4 0.75 1.5 2.2", "1.8 3.3 5.4 9.7 16.4 24.8")),
    ),
    "Omron": (
        _DriveSeries("MX2", (3,), _V400, _numbered("3G3MX2-A4{}-EV2", {
            0.4: "004", 0.75: "007", 1.5: "015", 2.2: "022", 3.0: "030", 4.0: "040", 5.5: "055", 7.5: "075", 11.0: "110", 15.0: "150",
        }), 400, _inputs(3, "0.4 0.75 1.5 2.2 3 4 5.5 7.5 11 15", "1.8 3.6 5.2 6.5 7.7 11 16.9 18.8 29.4 35.9")),
        _DriveSeries("MX2", (3,), _V200, _numbered("3G3MX2-A2{}-EV2", {
            0.1: "001", 0.2: "002", 0.4: "004", 0.75: "007", 1.5: "015", 2.2: "022", 3.7: "037", 5.5: "055", 7.5: "075", 11.0: "110",
            15.0: "150",
        }), 200, _inputs(3, "0.1 0.2 0.4 0.75 1.5 2.2 3.7 5.5 7.5 11 15", "1 1.6 3.3 6 9 12.7 20.5 30.8 39.6 57.1 62.6")),
        _DriveSeries("MX2", (1,), _V200, _numbered("3G3MX2-AB{}-EV2", {
            0.1: "001", 0.2: "002", 0.4: "004", 0.75: "007", 1.5: "015", 2.2: "022",
        }), 200, _inputs(1, "0.1 0.2 0.4 0.75 1.5 2.2", "1.3 3 6.3 11.5 16.8 22")),
    ),
}

# Motor power in kW. ABB's MicroFlex e190 is listed by output current only, so it cannot be picked by kW.
_SERVO_DRIVES: dict[str, _DriveSeries] = {
    "LS Electric": _DriveSeries("L7NH, EtherCAT", (1, 3), _V200, _numbered("L7NHA{}U", {
        0.1: "001", 0.2: "002", 0.4: "004", 0.75: "008", 1.0: "010", 2.0: "020", 3.5: "035", 5.0: "050", 7.5: "075",
    })),
    "Schneider Electric": _DriveSeries("Lexium 32M", (1,), _V200, {0.3: "LXM32MU45M2", 0.5: "LXM32MU90M2", 1.0: "LXM32MD18M2", 1.6: "LXM32MD30M2"}),
    "Siemens": _DriveSeries("SINAMICS V90, PROFINET", (1, 3), _V200, {
        0.1: "6SL3210-5FB10-1UF2", 0.2: "6SL3210-5FB10-2UF2", 0.4: "6SL3210-5FB10-4UF1", 0.75: "6SL3210-5FB10-8UF0",
        1.0: "6SL3210-5FB11-0UF1", 1.5: "6SL3210-5FB11-5UF0", 2.0: "6SL3210-5FB12-0UF0",
    }, 200, {**_inputs(3, "0.1 0.2 0.4 0.75 1 1.5 2", "1.5 1.8 3 5 7 11 12"), **_inputs(1, "0.1 0.2 0.4 0.75", "2.5 3 5 10.4")}),
    "Mitsubishi Electric": _DriveSeries("MELSERVO-J5, CC-Link IE TSN", (1, 3), _V200, _numbered("MR-J5-{}G", {
        0.1: "10", 0.2: "20", 0.4: "40", 0.6: "60", 0.75: "70", 1.0: "100", 2.0: "200", 3.5: "350", 5.0: "500", 7.0: "700",
    })),
    "Fuji Electric": _DriveSeries("ALPHA7, EtherCAT", (1, 3), _V200, _numbered("RYT{}F7-VC2", {
        0.1: "101", 0.2: "201", 0.4: "401", 0.75: "751", 1.0: "102", 1.5: "152", 2.0: "202", 3.0: "302", 4.0: "402", 5.0: "502",
    })),
    "Omron": _DriveSeries("1S, EtherCAT", (1, 3), _V200, _numbered("R88D-1SN{}H-ECT", {
        0.1: "01", 0.2: "02", 0.4: "04", 0.75: "08", 1.0: "10", 1.5: "15", 3.0: "30",
    })),
}

_DRIVE_PRICE_FACTOR: dict[str, float] = {
    "LS Electric": 1.00, "Schneider Electric": 1.28, "Siemens": 1.35, "Mitsubishi Electric": 1.22, "ABB": 1.30, "Fuji Electric": 1.08, "Omron": 1.25,
}


def _make_drives() -> dict[str, list[DriveSpec]]:
    data: dict[str, list[DriveSpec]] = {}
    for vendor, factor in _DRIVE_PRICE_FACTOR.items():
        kinds = [("inverter", s) for s in _INVERTERS[vendor]]
        kinds += [("servo", _SERVO_DRIVES[vendor])] if vendor in _SERVO_DRIVES else []
        data[vendor] = []
        for kind, series in kinds:
            low, high = series.voltage_v
            supply = f"{'/'.join(map(str, series.phases))}상 {low}-{high}V"
            base, per_kw, name, days = (185000, 95000, "인버터", 5) if kind == "inverter" else (420000, 260000, "서보 드라이브", 7)
            data[vendor] += [
                DriveSpec(
                    vendor, part, kind, kw, series.voltage_v, f"{series.name} {name} {supply} {kw:g}kW",
                    int((base + kw * per_kw) * factor), days, phases=series.phases,
                    input_a={phases: by_kw[kw] for phases, by_kw in series.input_a.items() if kw in by_kw}, input_v=series.input_v,
                )
                for kw, part in series.parts.items()
            ]
    return data


DRIVES = _make_drives()


def typical_drive_input_a(kind: str, kw: float, supply_v: float, phases: int) -> float | None:
    """Input current to expect of a drive whose maker does not state it: the highest one the other makers state for this power."""
    highest = 0.0
    for drives in DRIVES.values():
        known = [
            (d.rated_kw, d.input_current_a(phases, supply_v) or 0.0)
            for d in drives if d.drive_kind == kind and phases in d.input_a and voltage_matches(int(supply_v), d.voltage_v)
        ]
        if known:
            rated_kw, current_a = min((row for row in known if row[0] >= kw), default=max(known))
            highest = max(highest, current_a * max(1.0, kw / rated_kw))
    return highest or None


SMPS_LIST: list[SmpsSpec] = [
    SmpsSpec("Omron", "S8VK-G12024", 5.0, 120, "DIN Rail SMPS DC 24V 5A (120W)", 54000, 2),
    SmpsSpec("Omron", "S8VK-G24024", 10.0, 240, "DIN Rail SMPS DC 24V 10A (240W)", 82000, 2),
    SmpsSpec("MeanWell", "NDR-480-24", 20.0, 480, "DIN Rail SMPS DC 24V 20A (480W)", 128000, 3),
    SmpsSpec("MeanWell", "TDR-960-24", 40.0, 960, "3P DIN Rail SMPS DC 24V 40A (960W)", 285000, 5, (340, 550), 3),
]


# A vendor without "PSU" has a CPU that is fed with 24 V DC directly; its supply is part of dc24v_a and heat_w of the CPU.
PLC_CATALOG: dict[str, dict[str, PlcCatalogItem]] = {
    "Mitsubishi Electric": {
        "PSU": PlcCatalogItem("Mitsubishi Electric", "PSU", "R61P", 0, "MELSEC iQ-R Power Supply AC100-240V", 210000, 5, 0.0, 8.0),
        "CPU": PlcCatalogItem("Mitsubishi Electric", "CPU", "R04CPU", 0, "MELSEC iQ-R CPU 40K Step", 920000, 7, 0.0, 9.0),
        "DI": PlcCatalogItem("Mitsubishi Electric", "DI", "RX41C4", 32, "DC24V 32pt Digital Input (Sink/Source)", 265000, 5, 0.16, 4.2),
        "DO": PlcCatalogItem("Mitsubishi Electric", "DO", "RY41NT2P", 32, "Transistor 32pt Digital Output (Sink)", 295000, 5, 0.22, 4.8),
        "AI": PlcCatalogItem("Mitsubishi Electric", "AI", "R60AD4", 4, "4ch Analog Input (4-20mA/0-10V)", 410000, 7, 0.12, 4.0),
        "AO": PlcCatalogItem("Mitsubishi Electric", "AO", "R60DA4", 4, "4ch Analog Output (4-20mA/0-10V)", 430000, 7, 0.14, 4.5),
    },
    "LS Electric": {
        "PSU": PlcCatalogItem("LS Electric", "PSU", "XGP-ACF2", 0, "XGT Power Module AC110/220V", 145000, 3, 0.0, 7.5),
        "CPU": PlcCatalogItem("LS Electric", "CPU", "XGI-CPUUN", 0, "XGT IEC Standard CPU (Built-in Ethernet)", 640000, 3, 0.0, 8.0),
        "DI": PlcCatalogItem("LS Electric", "DI", "XGI-D24A", 32, "DC24V 32pt Digital Input Module", 175000, 2, 0.16, 4.0),
        "DO": PlcCatalogItem("LS Electric", "DO", "XGQ-TR4A", 32, "Transistor 32pt Digital Output Module", 195000, 2, 0.22, 4.5),
        "AI": PlcCatalogItem("LS Electric", "AI", "XGF-AD4S", 4, "4ch Isolated Analog Input Module", 280000, 4, 0.12, 3.8),
        "AO": PlcCatalogItem("LS Electric", "AO", "XGF-DV4S", 4, "4ch Isolated Analog Output Module (Voltage)", 310000, 4, 0.14, 4.2),
    },
    "Siemens": {
        "PSU": PlcCatalogItem("Siemens", "PSU", "6EP1333-4BA00", 0, "PM 1507 24V/8A S7-1500 Power Module", 270000, 7, 0.0, 8.5),
        "CPU": PlcCatalogItem("Siemens", "CPU", "6ES7515-2AN03-0AB0", 0, "SIMATIC S7-1500 CPU 1515-2 PN", 1450000, 10, 0.0, 10.0),
        "DI": PlcCatalogItem("Siemens", "DI", "6ES7521-1BL00-0AB0", 32, "DI 32x24VDC HF Module", 360000, 7, 0.18, 4.5),
        "DO": PlcCatalogItem("Siemens", "DO", "6ES7522-1BL01-0AB0", 32, "DQ 32x24VDC/0.5A HF Module", 395000, 7, 0.24, 5.2),
        "AI": PlcCatalogItem("Siemens", "AI", "6ES7531-7KF00-0AB0", 8, "AI 8xU/I/RTD/TC ST Module", 580000, 10, 0.15, 4.2),
        "AO": PlcCatalogItem("Siemens", "AO", "6ES7532-5HD00-0AB0", 4, "AQ 4xU/I ST Module", 540000, 10, 0.16, 4.5),
    },
    "Rockwell Automation": {
        "PSU": PlcCatalogItem("Rockwell Automation", "PSU", "1756-PA75", 0, "ControlLogix AC Power Supply 120/240V", 480000, 10, 0.0, 9.5),
        "CPU": PlcCatalogItem("Rockwell Automation", "CPU", "1756-L81E", 0, "ControlLogix 5580 Controller 3MB EtherNet/IP", 2150000, 14, 0.0, 11.0),
        "DI": PlcCatalogItem("Rockwell Automation", "DI", "1756-IB32", 32, "ControlLogix 32pt 24VDC Sink Input", 420000, 10, 0.18, 5.0),
        "DO": PlcCatalogItem("Rockwell Automation", "DO", "1756-OB32", 32, "ControlLogix 32pt 24VDC Source Output", 465000, 10, 0.25, 5.5),
        "AI": PlcCatalogItem("Rockwell Automation", "AI", "1756-IF8", 8, "ControlLogix 8ch Analog Input", 720000, 12, 0.16, 4.8),
        "AO": PlcCatalogItem("Rockwell Automation", "AO", "1756-OF8", 8, "ControlLogix 8ch Analog Output", 760000, 12, 0.18, 5.0),
    },
    "Omron": {
        "CPU": PlcCatalogItem("Omron", "CPU", "NX102-1000", 0, "Sysmac NX102 Controller (EtherCAT + EtherNet/IP), 24V DC supply", 1180000, 7, 0.85, 9.0),
        "DI": PlcCatalogItem("Omron", "DI", "NX-ID5442", 16, "NX 16pt DC24V Digital Input Unit", 185000, 5, 0.12, 3.5),
        "DO": PlcCatalogItem("Omron", "DO", "NX-OD5256", 16, "NX 16pt DC24V Transistor Output Unit", 210000, 5, 0.16, 4.0),
        "AI": PlcCatalogItem("Omron", "AI", "NX-AD3208", 4, "NX 4ch Analog Input Unit (4-20mA)", 390000, 7, 0.12, 3.8),
        "AO": PlcCatalogItem("Omron", "AO", "NX-DA3605", 4, "NX 4ch Analog Output Unit (-10 to 10V)", 420000, 7, 0.14, 4.0),
    },
    "Beckhoff": {
        "CPU": PlcCatalogItem("Beckhoff", "CPU", "CX5240-0175", 0, "TwinCAT 3 Embedded PC (Intel Atom, EtherCAT), built-in 24V DC supply", 1320000, 10, 1.45, 19.0),
        "DI": PlcCatalogItem("Beckhoff", "DI", "EL1809", 16, "EtherCAT 16ch Digital Input 24VDC", 165000, 5, 0.10, 2.8),
        "DO": PlcCatalogItem("Beckhoff", "DO", "EL2809", 16, "EtherCAT 16ch Digital Output 24VDC 0.5A", 185000, 5, 0.14, 3.2),
        "AI": PlcCatalogItem("Beckhoff", "AI", "EL3054", 4, "EtherCAT 4ch Analog Input 4-20mA", 350000, 7, 0.12, 3.0),
        "AO": PlcCatalogItem("Beckhoff", "AO", "EL4004", 4, "EtherCAT 4ch Analog Output 0-10V", 365000, 7, 0.12, 3.2),
    },
}


# (manufacturer, part number, spec, price, lead days). Vendors without a stand-alone safety relay fall back to Pilz.
SAFETY_RELAY_BY_VENDOR: dict[str, tuple[str, str, str, int, int]] = {
    "LS Electric": ("Pilz", "PNOZ s4 (24VDC)", "Safety Relay PL e / Cat.4 (3NO+1NC)", 245000, 5),
    "Schneider Electric": ("Schneider Electric", "XPSUAF13AP", "Harmony XPSU Safety Module Cat.4, DC 24V", 265000, 7),
    "Siemens": ("Siemens", "3SK1111-1AB30", "SIRIUS 3SK1 Safety Relay PL e / Cat.4 (3NO+1NC)", 280000, 7),
    "Mitsubishi Electric": ("Pilz", "PNOZ s4 (24VDC)", "Safety Relay PL e / Cat.4 (3NO+1NC)", 245000, 5),
    # BSR23 is only an output expansion for another safety relay; SSR10 is 2TLA010050R0000
    "ABB": ("ABB", "Sentry SSR10 (24VDC)", "Jokab Safety Relay PL e / Cat.4 (3NO+1NC)", 255000, 6),
    "Fuji Electric": ("Pilz", "PNOZ s4 (24VDC)", "Safety Relay PL e / Cat.4 (3NO+1NC)", 245000, 5),
    "Omron": ("Omron", "G9SE-201 DC24", "Compact Safety Relay PL e / Cat.4 (2NO)", 235000, 4),
}


# Surge protection for a supply without neutral (three conductors + PE) and for a single-phase supply with neutral.
SPD_BY_PHASES: dict[int, tuple[str, str]] = {
    3: ("VAL-MS 320/3+0", "Type 2 서지 보호기 3극 (3상 3선 + PE, 중성선 없음)"),
    1: ("VAL-MS 320/1+1", "Type 2 서지 보호기 (단상 L-N + N-PE)"),
}


@dataclass(frozen=True)
class EnclosureSpec:
    """Size, protection class and part number as listed by Rittal. Prices are per bay."""

    part_number: str
    width: int
    height: int
    depth: int
    label: str
    price_krw: int
    protection: str = "IP55"
    bays: int = 1
    doors: int = 1

    @property
    def max_cooling_units(self) -> int:
        """One door-mounted cooler per door."""
        return self.bays * self.doors


ENCLOSURES: list[EnclosureSpec] = [
    EnclosureSpec("AX 1281.000", 800, 1200, 400, "wall-mounted", 620000, "IP66"),
    EnclosureSpec("VX 8005.000", 1000, 2000, 500, "free-standing, 1 door", 1280000),
    EnclosureSpec("VX 8206.000", 1200, 2000, 600, "free-standing, 2 doors", 1650000, doors=2),
    # Rows of 800 mm bays up to 4.8 m, and rows of 1200 mm bays for devices such as a long PLC rack that need a wide plate
    *sorted(
        [
            *(EnclosureSpec("VX 8806.000", 800 * bays, 2000, 600, f"{bays} bayed sections, 800 mm each", 1175000, bays=bays) for bays in (2, 3, 4, 5, 6)),
            *(EnclosureSpec("VX 8206.000", 1200 * bays, 2000, 600, f"{bays} bayed sections, 1200 mm each", 1650000, bays=bays, doors=2) for bays in (2, 3, 4)),
        ],
        key=lambda e: e.width,
    ),
]
# VX enclosures are sold without side panels; one set covers both ends of a row. Every joint needs a baying kit.
SIDE_PANELS = {500: "VX 8105.245", 600: "VX 8106.245"}
BAYING_KIT = "VX 8617.500"


def select_breaker(vendor: str, required_a: float, voltage_v: float) -> Optional[BreakerSpec]:
    """Smallest breaker for this current; ``icu_ka`` of the result is the one at ``voltage_v``."""
    return next((b.at_voltage(voltage_v) for b in BREAKERS_3P[vendor] if b.rated_a >= required_a), None)


def select_contactor(vendor: str, required_a: float) -> Optional[ContactorSpec]:
    return next((c for c in CONTACTORS[vendor] if c.rated_a >= required_a), None)


def voltage_matches(supply_v: int, rated: tuple[int, int]) -> bool:
    """Equipment tolerates the usual ±10 % around its rated supply voltage."""
    return rated[0] * 0.9 <= supply_v <= rated[1] * 1.1


def select_drive(vendor: str, kind: str, required_kw: float, supply_v: int, supply_phases: int) -> Optional[DriveSpec]:
    fitting = (
        d
        for d in DRIVES[vendor]
        if d.drive_kind == kind and d.rated_kw >= required_kw and supply_phases in d.phases and voltage_matches(supply_v, d.voltage_v)
    )
    return min(fitting, key=lambda d: d.rated_kw, default=None)


MAX_SMPS_UNITS = 4


def select_smps(required_a: float, supply_v: int, supply_phases: int) -> Optional[tuple[SmpsSpec, int]]:
    """One supply that covers the load, or several of the largest type feeding separate 24 V groups.

    One-phase units run on 220 V mains or behind the step-down transformer; three-phase units need the mains voltage.
    """
    usable = [s for s in SMPS_LIST if s.input_phases == 1 or (supply_phases == 3 and s.input_v[0] <= supply_v <= s.input_v[1])]
    single = next((s for s in usable if s.output_a >= required_a), None)
    if single:
        return single, 1
    count = math.ceil(required_a / usable[-1].output_a)
    return (usable[-1], count) if count <= MAX_SMPS_UNITS else None


def select_control_transformer(required_kva: float) -> Optional[TransformerSpec]:
    return next((t for t in CONTROL_TRANSFORMERS if t.kva >= required_kva), None)


def temperature_correction(ambient_temp_c: float) -> float:
    return next((factor for limit, factor in TEMP_CORRECTION if ambient_temp_c <= limit), TEMP_CORRECTION[-1][1])


@dataclass(frozen=True)
class WireChoice:
    sq: float
    parallel: int
    """Conductors per phase."""
    ampacity_a: float
    """Permissible current of the whole set after temperature and grouping correction (Iz)."""
    voltage_drop_pct: float


def icu_label(icu_ka: float) -> str:
    """Company parts can lack a breaking capacity."""
    return f"{icu_ka} kA" if icu_ka else "unknown"


def wire_label(sq: float, parallel: int = 1) -> str:
    size = f"{sq:g} SQ"
    return size if parallel == 1 else f"{parallel}×{size}"


def voltage_drop_pct(
    sq: float, current_a: float, voltage_v: int, phases: int, length_m: float, power_factor: float = 1.0
) -> float:
    """IEC 60364-5-52 Annex G. Three-phase drop is line to line; one-phase and DC count both wires."""
    k = math.sqrt(3) if phases == 3 else 2.0
    sin_phi = math.sqrt(max(0.0, 1.0 - power_factor**2))
    drop_v = k * length_m * current_a * (RHO_SERVICE / sq * power_factor + REACTANCE * sin_phi)
    return round(drop_v / voltage_v * 100.0, 2)


def select_wire(
    required_ampacity_a: float,
    load_current_a: float,
    voltage_v: int,
    phases: int,
    length_m: float,
    ambient_temp_c: float,
    max_drop_pct: float = 3.0,
    power_factor: float = 1.0,
    min_sq: float = 0.75,
) -> Optional[WireChoice]:
    """Smallest conductor that carries the current and keeps the voltage drop within the limit.

    Up to four conductors per phase are used in parallel, from 50 mm2 upwards.
    """
    correction = temperature_correction(ambient_temp_c) * GROUPING_FACTOR
    for parallel in range(1, 5):
        for sq, base_a in WIRE_AMPACITY_TABLE:
            if sq < min_sq or (parallel > 1 and sq < 50.0):
                continue
            ampacity = base_a * correction * parallel
            drop = voltage_drop_pct(sq, load_current_a / parallel, voltage_v, phases, length_m, power_factor)
            if ampacity >= required_ampacity_a and drop <= max_drop_pct:
                return WireChoice(sq, parallel, round(ampacity, 1), drop)
    return None


def existing_cable(
    area_mm2: float, load_current_a: float, voltage_v: int, phases: int, length_m: float, ambient_temp_c: float, power_factor: float,
) -> WireChoice:
    """Permissible current and voltage drop of a cable that is already there, given by its cross-section per phase.

    One conductor per phase is assumed up to the largest listed size. Sizes in between count as the next smaller one.
    """
    largest = WIRE_AMPACITY_TABLE[-1][0]
    parallel = math.ceil(area_mm2 / largest)
    sq = area_mm2 / parallel
    base_a = next((amps for size, amps in reversed(WIRE_AMPACITY_TABLE) if size <= sq), 0.0)
    ampacity = base_a * temperature_correction(ambient_temp_c) * GROUPING_FACTOR * parallel
    drop = voltage_drop_pct(sq, load_current_a / parallel, voltage_v, phases, length_m, power_factor)
    return WireChoice(round(sq, 2), parallel, round(ampacity, 1), drop)


# Schaffner FN 3258 three-phase filters: rated current -> order number.
EMI_FILTERS_3P: list[tuple[int, str]] = [
    (7, "FN3258-7-44"),
    (16, "FN3258-16-44"),
    (30, "FN3258-30-33"),
    (42, "FN3258-42-33"),
    (55, "FN3258-55-34"),
    (75, "FN3258-75-34"),
    (100, "FN3258-100-35"),
    (130, "FN3258-130-35"),
    (180, "FN3258-180-40"),
]


# Schaffner FN 2090 one-phase filters. The connection suffix has to be confirmed.
EMI_FILTERS_1P: list[tuple[int, str]] = [
    (10, "FN2090-10-06"),
    (16, "FN2090-16-08"),
    (20, "FN2090-20-08"),
    (30, "FN2090-30-08"),
]
