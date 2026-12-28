"""Industrial automation component catalog covering major global FA vendors.

Electrical Vendors (7):
- LS Electric, Schneider Electric, Siemens, Mitsubishi Electric, ABB, Fuji Electric, Omron

PLC Vendors (6):
- Mitsubishi Electric (MELSEC iQ-R), LS Electric (XGT XGI), Siemens (SIMATIC S7-1500),
  Rockwell Automation (ControlLogix 5580), Omron (Sysmac NX102), Beckhoff (TwinCAT CX/EL)

IMPORTANT: this built-in table is a *reference* catalog used for sizing and budget estimates.
Part numbers are written out one by one from the manufacturers' catalogues with the rating printed there; do not
generate them from a pattern, and leave out what the manufacturer does not list.
Prices, lead times and heat losses are rough estimates. Everything must be confirmed before purchasing.
Items imported through the company catalog always take priority.

Every ``select_*`` function returns ``None`` when no entry is large enough. Callers must report
that to the engineer; they must never fall back to the largest (undersized) entry.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class BreakerSpec:
    vendor: str
    part_number: str
    rated_a: int
    poles: int
    icu_ka: int
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float = 4.0
    icu_by_voltage: tuple[tuple[int, int], ...] = ()  # (mains voltage, Icu in kA), ascending

    def at_voltage(self, voltage_v: float) -> "BreakerSpec":
        """The same breaker with Icu at this mains voltage; 0 (unknown) above the highest listed voltage."""
        icu = next((ka for volts, ka in self.icu_by_voltage if volts >= voltage_v), 0)
        return replace(self, icu_ka=icu)


@dataclass(frozen=True)
class ContactorSpec:
    vendor: str
    part_number: str
    rated_a: int
    coil_v: str
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float = 3.5


@dataclass(frozen=True)
class DriveSpec:
    vendor: str
    part_number: str
    drive_kind: str  # "inverter" or "servo"
    rated_kw: float
    voltage_v: int
    spec: str
    price_krw: int
    lead_days: int


@dataclass(frozen=True)
class SmpsSpec:
    vendor: str
    part_number: str
    output_a: float
    output_w: int
    spec: str
    price_krw: int
    lead_days: int
    input_v_min: int = 100
    input_v_max: int = 240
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


# PVC insulated copper conductors at 40 °C ambient, laid in conduit or duct (IEC 60204-1 Table 6)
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
    50.0: "1 AWG",
    70.0: "2/0 AWG",
    95.0: "3/0 AWG",
    120.0: "4/0 AWG",
    150.0: "300 kcmil",
    185.0: "400 kcmil",
    240.0: "500 kcmil",
    300.0: "600 kcmil",
}


def sq_to_awg(sq: float) -> str:
    return SQ_TO_AWG.get(sq, "14 AWG")


@dataclass(frozen=True)
class TransformerSpec:
    vendor: str
    part_number: str
    kva: float
    spec: str
    price_krw: int
    lead_days: int
    heat_w: float


# Made to order by many workshops, so there is no manufacturer or type here.
CONTROL_TRANSFORMERS: list[TransformerSpec] = [
    TransformerSpec("-", f"TR {kva:g}kVA 380/480V→220V", kva, f"건식 강압 변압기 {kva:g}kVA (제조사·형번 지정 필요)", price, days, heat)
    for kva, price, days, heat in (
        (1.0, 145000, 4, 28.0), (3.0, 285000, 5, 65.0), (5.0, 440000, 5, 95.0), (10.0, 790000, 7, 165.0),
        (15.0, 0, 7, 225.0), (20.0, 0, 7, 280.0), (30.0, 0, 10, 385.0),  # price on request
    )
]


def select_control_transformer(required_kva: float) -> TransformerSpec | None:
    for tr in CONTROL_TRANSFORMERS:
        if tr.kva >= required_kva:
            return tr
    return None


# WIRE_AMPACITY_TABLE holds for 40 °C. PVC conductors may reach 70 °C, so the factor is sqrt((70 - t) / (70 - 40)),
# which are the figures of IEC 60204-1 Annex D.
TEMP_DERATING: list[tuple[float, float]] = [
    (30.0, 1.15),
    (35.0, 1.08),
    (40.0, 1.00),
    (45.0, 0.91),
    (50.0, 0.82),
    (55.0, 0.71),
    (60.0, 0.58),
]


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


# Motor power in kW for 150 % overload during 1 min (heavy duty / constant torque), 380-480 V three-phase input.
_INVERTERS: dict[str, tuple[str, dict[float, str]]] = {
    "LS Electric": ("G100", {
        kw: f"LSLV{code}G100-4EOFN"
        for kw, code in ((0.4, "0004"), (0.75, "0008"), (1.5, "0015"), (2.2, "0022"), (4.0, "0040"), (5.5, "0055"), (7.5, "0075"), (11.0, "0110"), (15.0, "0150"), (18.5, "0185"), (22.0, "0220"))
    }),
    "Schneider Electric": ("Altivar 320", {
        0.37: "ATV320U04N4C", 0.75: "ATV320U07N4C", 1.5: "ATV320U15N4C", 2.2: "ATV320U22N4C", 4.0: "ATV320U40N4C",
        5.5: "ATV320U55N4B", 7.5: "ATV320U75N4B", 11.0: "ATV320D11N4B", 15.0: "ATV320D15N4B",
    }),
    # Order numbers with PROFINET (last letter F), without line filter
    "Siemens": ("SINAMICS G120C PN", {
        0.37: "6SL3210-1KE11-8UF2", 0.55: "6SL3210-1KE12-3UF2", 0.75: "6SL3210-1KE13-2UF2", 1.1: "6SL3210-1KE14-3UF2", 1.5: "6SL3210-1KE15-8UF2",
        2.2: "6SL3210-1KE17-5UF1", 3.0: "6SL3210-1KE18-8UF1", 4.0: "6SL3210-1KE21-3UF1", 5.5: "6SL3210-1KE21-7UF1", 7.5: "6SL3210-1KE22-6UF1",
        11.0: "6SL3210-1KE23-2UF1", 15.0: "6SL3210-1KE23-8UF1", 18.5: "6SL3210-1KE24-4UF1", 22.0: "6SL3210-1KE26-0UF1",
    }),
    "Mitsubishi Electric": ("FREQROL-E800", {
        kw: f"FR-E840-{kw:g}K-1" for kw in (0.4, 0.75, 1.5, 2.2, 3.7, 5.5, 7.5, 11.0, 15.0, 18.5, 22.0)
    }),
    "ABB": ("ACS380", {
        kw: f"ACS380-040S-{code}-4"
        for kw, code in (
            (0.37, "01A8"), (0.55, "02A6"), (0.75, "03A3"), (1.1, "04A0"), (1.5, "05A6"), (2.2, "07A2"), (3.0, "09A4"), (4.0, "12A6"),
            (5.5, "17A0"), (7.5, "25A0"), (11.0, "032A"), (15.0, "038A"), (18.5, "045A"), (22.0, "050A"),
        )
    }),
    "Fuji Electric": ("FRENIC-Ace", {
        kw: f"FRN{code}E2S-4GA"
        for kw, code in (
            (0.4, "0002"), (0.75, "0004"), (1.5, "0006"), (2.2, "0007"), (3.7, "0012"), (5.5, "0022"), (7.5, "0029"), (11.0, "0037"),
            (15.0, "0044"), (18.5, "0059"), (22.0, "0072"),
        )
    }),
    "Omron": ("MX2", {
        0.4: "3G3MX2-A4004-EV2", 0.75: "3G3MX2-A4007-EV2", 1.5: "3G3MX2-A4015-EV2", 2.2: "3G3MX2-A4022-EV2", 3.0: "3G3MX2-A4030-EV2",
        4.0: "3G3MX2-A4040-EV2", 5.5: "3G3MX2-A4055-EV2", 7.5: "3G3MX2-A4075-EV2", 11.0: "3G3MX2-A4110-EV2", 15.0: "3G3MX2-A4150-EV2",
    }),
}

# Motor power in kW, 200-240 V class. ABB's MicroFlex e190 is listed by output current only, so it cannot be picked by kW.
_SERVO_DRIVES: dict[str, tuple[str, dict[float, str]]] = {
    "LS Electric": ("L7NH, EtherCAT", {
        0.1: "L7NHA001U", 0.2: "L7NHA002U", 0.4: "L7NHA004U", 0.75: "L7NHA008U", 1.0: "L7NHA010U", 2.0: "L7NHA020U", 3.5: "L7NHA035U", 5.0: "L7NHA050U", 7.5: "L7NHA075U",
    }),
    "Schneider Electric": ("Lexium 32M, 1상 230V", {0.3: "LXM32MU45M2", 0.5: "LXM32MU90M2", 1.0: "LXM32MD18M2", 1.6: "LXM32MD30M2"}),
    "Siemens": ("SINAMICS V90, PROFINET", {
        0.1: "6SL3210-5FB10-1UF2", 0.2: "6SL3210-5FB10-2UF2", 0.4: "6SL3210-5FB10-4UF1", 0.75: "6SL3210-5FB10-8UF0",
        1.0: "6SL3210-5FB11-0UF1", 1.5: "6SL3210-5FB11-5UF0", 2.0: "6SL3210-5FB12-0UF0",
    }),
    "Mitsubishi Electric": ("MELSERVO-J5, CC-Link IE TSN", {
        0.1: "MR-J5-10G", 0.2: "MR-J5-20G", 0.4: "MR-J5-40G", 0.6: "MR-J5-60G", 0.75: "MR-J5-70G", 1.0: "MR-J5-100G",
        2.0: "MR-J5-200G", 3.5: "MR-J5-350G", 5.0: "MR-J5-500G", 7.0: "MR-J5-700G",
    }),
    "Fuji Electric": ("ALPHA7, EtherCAT", {
        0.1: "RYT101F7-VC2", 0.2: "RYT201F7-VC2", 0.4: "RYT401F7-VC2", 0.75: "RYT751F7-VC2", 1.0: "RYT102F7-VC2", 1.5: "RYT152F7-VC2",
        2.0: "RYT202F7-VC2", 3.0: "RYT302F7-VC2", 4.0: "RYT402F7-VC2", 5.0: "RYT502F7-VC2",
    }),
    "Omron": ("1S, EtherCAT", {
        0.1: "R88D-1SN01H-ECT", 0.2: "R88D-1SN02H-ECT", 0.4: "R88D-1SN04H-ECT", 0.75: "R88D-1SN08H-ECT",
        1.0: "R88D-1SN10H-ECT", 1.5: "R88D-1SN15H-ECT", 3.0: "R88D-1SN30H-ECT",
    }),
}

_DRIVE_PRICE_FACTOR: dict[str, float] = {
    "LS Electric": 1.00, "Schneider Electric": 1.28, "Siemens": 1.35, "Mitsubishi Electric": 1.22, "ABB": 1.30, "Fuji Electric": 1.08, "Omron": 1.25,
}


def _make_drives() -> dict[str, list[DriveSpec]]:
    data: dict[str, list[DriveSpec]] = {}
    for vendor, factor in _DRIVE_PRICE_FACTOR.items():
        series, inverters = _INVERTERS[vendor]
        items = [
            DriveSpec(vendor, part, "inverter", kw, 380, f"{series} 3상 380-480V 인버터 {kw:g}kW", int((185000 + kw * 95000) * factor), 5)
            for kw, part in inverters.items()
        ]
        series, servos = _SERVO_DRIVES.get(vendor, ("", {}))
        items += [
            DriveSpec(vendor, part, "servo", kw, 220, f"{series} 서보 드라이브 {kw:g}kW", int((420000 + kw * 260000) * factor), 7)
            for kw, part in servos.items()
        ]
        data[vendor] = items
    return data


DRIVES = _make_drives()


SMPS_LIST: list[SmpsSpec] = [
    SmpsSpec("Omron", "S8VK-G12024", 5.0, 120, "DIN Rail SMPS DC 24V 5A (120W)", 54000, 2),
    SmpsSpec("Omron", "S8VK-G24024", 10.0, 240, "DIN Rail SMPS DC 24V 10A (240W)", 82000, 2),
    SmpsSpec("MeanWell", "NDR-480-24", 20.0, 480, "DIN Rail SMPS DC 24V 20A (480W)", 128000, 3, 90, 264, 1),
    SmpsSpec("MeanWell", "TDR-960-24", 40.0, 960, "3P DIN Rail SMPS DC 24V 40A (960W)", 285000, 5, 340, 550, 3),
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


STANDARD_BREAKER_RATINGS_A = [15, 20, 30, 40, 50, 60, 75, 100, 125, 150, 175, 200, 225, 250, 300, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6300]

# Schaffner FN 3258 three-phase input filter frame ratings.
EMI_FILTER_PARTS: list[tuple[int, str]] = [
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

# Surge protection for a supply without neutral (three conductors + PE) and for a single-phase supply with neutral.
SPD_BY_PHASES: dict[int, tuple[str, str]] = {
    3: ("VAL-MS 320/3+0", "Type 2 서지 보호기 3극 (3상 3선 + PE, 중성선 없음)"),
    1: ("VAL-MS 320/1+1", "Type 2 서지 보호기 (단상 L-N + N-PE)"),
}


@dataclass(frozen=True)
class OverloadRelay:
    part_number: str
    min_a: float
    max_a: float


# Series names, used when the exact relay is not listed below.
OVERLOAD_RELAY_SERIES: dict[str, str] = {
    "LS Electric": "Metasol MT",
    "Schneider Electric": "TeSys LRD",
    "Siemens": "SIRIUS 3RU2",
    "Mitsubishi Electric": "TH-T",
    "ABB": "TF/TA",
    "Fuji Electric": "TK-E",
    "Omron": "J7TKN",
}


def _relays(type_name: str, *settings: tuple[str, float, float]) -> tuple[OverloadRelay, ...]:
    return tuple(OverloadRelay(type_name + suffix, low, high) for suffix, low, high in settings)


_TF42 = _relays(
    "TF42-", ("0.13", 0.10, 0.13), ("0.17", 0.13, 0.17), ("0.23", 0.17, 0.23), ("0.31", 0.23, 0.31), ("0.41", 0.31, 0.41),
    ("1.3", 1.0, 1.3), ("1.7", 1.3, 1.7), ("2.3", 1.7, 2.3), ("3.1", 2.3, 3.1), ("4.2", 3.1, 4.2), ("5.7", 4.2, 5.7),
    ("7.6", 5.7, 7.6), ("10", 7.6, 10), ("13", 10, 13), ("16", 13, 16), ("20", 16, 20), ("24", 20, 24), ("29", 24, 29),
    ("35", 29, 35), ("38", 35, 38),
)
_LRD = _relays(
    "LRD", ("01", 0.1, 0.16), ("02", 0.16, 0.25), ("03", 0.25, 0.4), ("04", 0.4, 0.63), ("05", 0.63, 1), ("06", 1, 1.6),
    ("07", 1.6, 2.5), ("08", 2.5, 4), ("10", 4, 6), ("12", 5.5, 8), ("14", 7, 10), ("16", 9, 13), ("21", 12, 18),
    ("22", 16, 24), ("32", 23, 32),
)
_MT32 = _relays(
    "MT-32/3K ", ("0.1~0.16A", 0.1, 0.16), ("0.16~0.25A", 0.16, 0.25), ("0.25~0.4A", 0.25, 0.4), ("0.4~0.63A", 0.4, 0.63),
    ("0.63~1A", 0.63, 1), ("1~1.6A", 1, 1.6), ("1.6~2.5A", 1.6, 2.5), ("2.5~4A", 2.5, 4), ("4~6A", 4, 6), ("5~8A", 5, 8),
    ("6~9A", 6, 9), ("7~10A", 7, 10), ("9~13A", 9, 13), ("12~18A", 12, 18), ("16~22A", 16, 22), ("18~25A", 18, 25),
    ("22~32A", 22, 32),
)
_TH_T18 = _relays(
    "TH-T18KP ", ("0.12A", 0.1, 0.16), ("0.17A", 0.14, 0.22), ("0.24A", 0.2, 0.32), ("0.35A", 0.28, 0.42), ("0.5A", 0.4, 0.6),
    ("0.7A", 0.55, 0.85), ("0.9A", 0.7, 1.1), ("1.3A", 1, 1.6), ("1.7A", 1.4, 2), ("2.1A", 1.7, 2.5), ("2.5A", 2, 3),
    ("3.6A", 2.8, 4.4), ("5A", 4, 6), ("6.6A", 5.2, 8), ("9A", 7, 11), ("11A", 9, 13), ("15A", 12, 18),
)
_TH_T50 = (
    *_relays("TH-T25KP ", ("11A", 9, 13), ("15A", 12, 18), ("22A", 18, 26)),
    *_relays("TH-T50KP ", ("29A", 24, 34), ("35A", 30, 40), ("42A", 34, 50)),
)
_TH_T100 = _relays("TH-T100KP ", ("67A", 54, 80), ("82A", 65, 100), ("95A", 85, 105))
_TK_E02 = _relays(
    "TK-E02 ", ("0.1-0.15A", 0.1, 0.15), ("0.13-0.2A", 0.13, 0.2), ("0.15-0.24A", 0.15, 0.24), ("0.2-0.3A", 0.2, 0.3),
    ("0.24-0.36A", 0.24, 0.36), ("0.3-0.45A", 0.3, 0.45), ("0.36-0.54A", 0.36, 0.54), ("0.48-0.72A", 0.48, 0.72),
    ("0.64-0.96A", 0.64, 0.96), ("0.8-1.2A", 0.8, 1.2), ("0.95-1.45A", 0.95, 1.45), ("1.4-2.2A", 1.4, 2.2),
    ("1.7-2.6A", 1.7, 2.6), ("2.2-3.4A", 2.2, 3.4), ("2.8-4.2A", 2.8, 4.2), ("4-6A", 4, 6), ("5-8A", 5, 8), ("6-9A", 6, 9),
    ("7-11A", 7, 11), ("9-13A", 9, 13), ("12-18A", 12, 18), ("16-22A", 16, 22),
)
_TK_E2 = _relays(
    "TK-E2 ", ("9-13A", 9, 13), ("12-18A", 12, 18), ("18-26A", 18, 26), ("24-36A", 24, 36), ("32-42A", 32, 42),
    ("40-50A", 40, 50),
)
_J7TKN_B = _relays(
    "J7TKN-B-", ("E18", 0.12, 0.18), ("E27", 0.18, 0.27), ("E4", 0.27, 0.4), ("E6", 0.4, 0.6), ("E9", 0.6, 0.9), ("1E2", 0.8, 1.2),
    ("1E8", 1.2, 1.8), ("2E7", 1.8, 2.7), ("4", 2.7, 4), ("6", 4, 6), ("9", 6, 9), ("11", 8, 11), ("14", 10, 14), ("18", 13, 18),
)
_J7TKN_C = _relays("J7TKN-C-", ("42", 22, 42))
_S2 = _relays(
    "3RU2136-", ("4AB0", 11, 16), ("4BB0", 14, 20), ("4DB0", 18, 25), ("4EB0", 22, 32), ("4FB0", 28, 40), ("4GB0", 36, 45),
    ("4HB0", 40, 50), ("4QB0", 47, 57), ("4JB0", 54, 65), ("4KB0", 62, 73), ("4RB0", 70, 80),
)

# Relays with phase-loss protection that the manufacturer lists for mounting on this contactor. Left out: ABB TF42 from
# 0.41 to 1 A and every range that could not be read from a manufacturer's or distributor's table.
OVERLOAD_RELAYS: dict[str, tuple[OverloadRelay, ...]] = {
    "MC-9b DC24V": _MT32,
    "MC-18b DC24V": _MT32,
    "MC-32a DC24V": _MT32,
    "MC-50a DC24V": _relays(
        "MT-63/3K ", ("12~18A", 12, 18), ("16~22A", 16, 22), ("18~25A", 18, 25), ("24~36A", 24, 36), ("28~40A", 28, 40),
        ("34~50A", 34, 50),
    ),
    "MC-85a DC24V": _relays(
        "MT-95/3K ", ("24~36A", 24, 36), ("28~40A", 28, 40), ("34~50A", 34, 50), ("45~65A", 45, 65), ("54~75A", 54, 75),
        ("63~85A", 63, 85),
    ),
    "MC-150a DC24V": _relays(
        "MT-150/3K ", ("45~65A", 45, 65), ("54~75A", 54, 75), ("63~85A", 63, 85), ("80~105A", 80, 105), ("95~130A", 95, 130),
        ("110~150A", 110, 150),
    ),
    "LC1D09BD": _LRD,
    "LC1D18BD": _LRD,
    "LC1D32BD": _LRD,
    "LC1D50ABD": _relays("LRD", ("313", 9, 13), ("318", 12, 18), ("325", 17, 25), ("332", 23, 32), ("340", 30, 40), ("350", 37, 50)),
    "LC1D80BD": _relays(
        "LRD", ("3322", 17, 25), ("3353", 23, 32), ("3355", 30, 40), ("3357", 37, 50), ("3359", 48, 65), ("3361", 55, 70),
        ("3363", 63, 80),
    ),
    "LC1D150BD": _relays("LRD", ("4365", 80, 104), ("4367", 95, 120), ("4369", 110, 140)),
    "3RT2016-1BB41": _relays(
        "3RU2116-", ("0AB0", 0.11, 0.16), ("0BB0", 0.14, 0.2), ("0CB0", 0.18, 0.25), ("0DB0", 0.22, 0.32), ("0EB0", 0.28, 0.4),
        ("0FB0", 0.35, 0.5), ("0GB0", 0.45, 0.63), ("0HB0", 0.55, 0.8), ("0JB0", 0.7, 1), ("0KB0", 0.9, 1.25), ("1AB0", 1.1, 1.6),
        ("1BB0", 1.4, 2), ("1CB0", 1.8, 2.5), ("1DB0", 2.2, 3.2), ("1EB0", 2.8, 4), ("1FB0", 3.5, 5), ("1GB0", 4.5, 6.3),
        ("1HB0", 5.5, 8), ("1JB0", 7, 10),
    ),
    "3RT2025-1BB40": _relays(
        "3RU2126-", ("1GB0", 4.5, 6.3), ("1HB0", 5.5, 8), ("1JB0", 7, 10), ("1KB0", 9, 12.5), ("4AB0", 11, 16), ("4BB0", 14, 20),
    ),
    "3RT2027-1BB40": _relays(
        "3RU2126-", ("4AB0", 11, 16), ("4BB0", 14, 20), ("4CB0", 17, 22), ("4DB0", 20, 25), ("4NB0", 23, 28), ("4EB0", 27, 32),
    ),
    "3RT2036-1NB30": _S2,
    "3RT2038-1NB30": _S2,
    "3RT2046-1NB30": _relays("3RU2146-", ("4HB0", 36, 50), ("4JB0", 45, 63), ("4KB0", 57, 75), ("4LB0", 70, 90), ("4MB0", 80, 100)),
    "SD-T12 DC24V": _TH_T18,
    "SD-T20 DC24V": _TH_T18,
    "SD-T35 DC24V": _TH_T50,
    "SD-T50 DC24V": _TH_T50,
    "SD-T65 DC24V": _relays("TH-T65KP ", ("22A", 18, 26), ("29A", 24, 34), ("35A", 30, 40), ("42A", 34, 50), ("54A", 43, 65)),
    "SD-T80 DC24V": _TH_T100,
    "SD-T100 DC24V": _TH_T100,
    "AF09-30-10-11": _TF42,
    "AF16-30-10-11": _TF42,
    "AF30-30-00-11": _TF42,
    "AF52-30-00-11": _relays("TF65-", ("28", 22, 28), ("33", 25, 33), ("40", 30, 40), ("47", 36, 47), ("53", 44, 53)),
    "AF80-30-00-11": _relays("TF96-", ("51", 40, 51), ("60", 48, 60), ("68", 57, 68), ("78", 65, 78), ("87", 75, 87)),
    "AF146-30-00-11": _relays("TF140DU-", ("90", 66, 90), ("110", 80, 110), ("135", 100, 135), ("142", 110, 142)),
    "SC-E02/G DC24V": _TK_E02,
    "SC-E04/G DC24V": _TK_E02,
    "SC-E1/G DC24V": _TK_E2,
    "SC-E2S/G DC24V": _TK_E2,
    "SC-E4/G DC24V": _relays(
        "TK-E3 ", ("18-26A", 18, 26), ("24-36A", 24, 36), ("28-40A", 28, 40), ("34-50A", 34, 50), ("45-65A", 45, 65),
        ("48-68A", 48, 68), ("64-80A", 64, 80),
    ),
    "SC-E7 DC24V": _relays("TK-E6 ", ("45-65A", 45, 65), ("53-80A", 53, 80), ("65-95A", 65, 95), ("85-125A", 85, 125), ("110-160A", 110, 160)),
    "J7KN-10D-10 24D": _J7TKN_B,
    "J7KN-18D-10 24D": _J7TKN_B,
    "J7KN-32 24D": _J7TKN_C,
    "J7KN-40 24D": _J7TKN_C,
}


def overload_relay_series(contactor: ContactorSpec) -> str:
    if contactor.vendor == "Siemens" and contactor.rated_a > 100:
        return "SIRIUS 3RB2"  # 3RU2 ends at 100 A
    return OVERLOAD_RELAY_SERIES.get(contactor.vendor, "THR")


def select_overload_relay(contactor: ContactorSpec, setting_a: float) -> OverloadRelay | None:
    """The relay for this contactor whose range has the most room on both sides of the setting."""
    fitting = [r for r in OVERLOAD_RELAYS.get(contactor.part_number, ()) if r.min_a <= setting_a <= r.max_a]
    return max(fitting, key=lambda r: min(setting_a / r.min_a, r.max_a / setting_a), default=None)


def max_available(category: str, vendor: str = "", kind: str = "") -> float:
    """Largest rating offered by the built-in catalog (used in out-of-range messages)."""
    if category == "MCCB":
        return float(BREAKERS_3P.get(vendor, BREAKERS_3P["LS Electric"])[-1].rated_a)
    if category == "MC":
        return float(CONTACTORS.get(vendor, CONTACTORS["LS Electric"])[-1].rated_a)
    if category in ("INVERTER", "SERVO"):
        return max((d.rated_kw for d in DRIVES.get(vendor, DRIVES["LS Electric"]) if d.drive_kind == kind), default=0.0)
    if category == "SMPS":
        return SMPS_LIST[-1].output_a
    if category == "TRANSFORMER":
        return CONTROL_TRANSFORMERS[-1].kva
    if category == "WIRE":
        return WIRE_AMPACITY_TABLE[-1][0]
    return 0.0


def next_standard_breaker_rating(required_a: float) -> int:
    for r in STANDARD_BREAKER_RATINGS_A:
        if r >= required_a:
            return r
    return int(required_a) + 1


def select_breaker(vendor: str, required_a: float, voltage_v: float = 380) -> BreakerSpec | None:
    """Smallest breaker for this current; ``icu_ka`` of the result is the one at ``voltage_v``."""
    for b in BREAKERS_3P.get(vendor, BREAKERS_3P["LS Electric"]):
        if b.rated_a >= required_a:
            return b.at_voltage(voltage_v)
    return None


def select_contactor(vendor: str, required_a: float) -> ContactorSpec | None:
    for c in CONTACTORS.get(vendor, CONTACTORS["LS Electric"]):
        if c.rated_a >= required_a:
            return c
    return None


def select_drive(vendor: str, kind: str, required_kw: float) -> DriveSpec | None:
    for d in DRIVES.get(vendor, DRIVES["LS Electric"]):
        if d.drive_kind == kind and d.rated_kw >= required_kw:
            return d
    return None


def select_smps(required_a: float, supply_v: int = 220, supply_phases: int = 3) -> SmpsSpec | None:
    """Pick an SMPS whose *input* range can also be fed from this panel.

    Single-phase 100-240V units are fed from 220V mains or from the control transformer secondary.
    Three-phase units are only usable when the mains voltage is inside their input window.
    """
    for s in SMPS_LIST:
        if s.output_a < required_a:
            continue
        if s.input_phases == 3 and not (supply_phases == 3 and s.input_v_min <= supply_v <= s.input_v_max):
            continue
        return s
    return None


def select_emi_filter(required_a: float) -> tuple[int, str] | None:
    for rating, part in EMI_FILTER_PARTS:
        if rating >= required_a:
            return rating, part
    return None


# Minimum copper cross-section of power circuits (mechanical strength / installation rules):
# IEC 60204-1 Table 5 1.5 SQ, KEC 231.3.1 2.5 SQ, UL 508A field wiring 14 AWG.
MIN_POWER_WIRE_SQ: dict[str, float] = {"IEC 60204-1": 1.5, "KS C IEC 60364": 2.5, "UL 508A": 2.5}


def get_temp_derating(ambient_temp_c: float) -> float:
    for temp, factor in TEMP_DERATING:
        if ambient_temp_c <= temp:
            return factor
    return TEMP_DERATING[-1][1]


def allowable_ampacity(sq: float, ambient_temp_c: float) -> float:
    """Current-carrying capacity Iz after temperature and grouping (0.85) derating."""
    base = next((amp for s, amp in WIRE_AMPACITY_TABLE if s == sq), 0.0)
    return base * get_temp_derating(ambient_temp_c) * 0.85


def voltage_drop_pct(sq: float, current_a: float, voltage_v: int, phases: int, length_m: float) -> float:
    k_factor = 1.73205 if phases == 3 else 2.0
    rho_op = 0.0178 * 1.18
    return (k_factor * rho_op * length_m * current_a) / sq / max(voltage_v, 1) * 100.0


@dataclass(frozen=True)
class WireChoice:
    sq: float
    vdrop_pct: float
    iz_a: float
    ok: bool  # False when even the largest catalog cross-section fails a criterion


def select_wire(
    design_current_a: float,
    voltage_v: int,
    phases: int,
    length_m: float,
    ambient_temp_c: float,
    max_vdrop_pct: float = 3.0,
    protective_rating_a: float = 0.0,
    min_sq: float = 0.0,
) -> WireChoice:
    """Smallest copper cross-section with Iz >= Ib, Iz >= In (if given) and voltage drop within limit."""
    required = max(design_current_a, protective_rating_a)
    choice = WireChoice(0.0, 0.0, 0.0, False)
    for sq, _ in WIRE_AMPACITY_TABLE:
        if sq < min_sq:
            continue
        iz = allowable_ampacity(sq, ambient_temp_c)
        vd = voltage_drop_pct(sq, design_current_a, voltage_v, phases, length_m)
        ok = iz >= required and vd <= max_vdrop_pct
        choice = WireChoice(sq, round(vd, 2), round(iz, 1), ok)
        if ok:
            break
    return choice
