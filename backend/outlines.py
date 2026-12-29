"""Outline dimensions of panel devices in mm (width, height, depth).

Breakers and most drives have the size stated by their maker, found by the beginning of the part number. The other
outlines are typical frame sizes for the rating: they reserve space, the vendor drawing decides the drilling plan.
"""

from __future__ import annotations

Size = tuple[float, float, float]

# 3-pole breakers. The depth is that of the body; the handle stands out by another 20 to 45 mm.
_BREAKERS: dict[str, Size] = {
    "ABS53c": (75, 130, 60), "ABS63c": (75, 130, 60), "ABS103c": (90, 155, 60), "ABS203c": (105, 165, 60), "ABS403c": (140, 257, 109),
    "C10F3": (105, 161, 86), "C16F3": (105, 161, 86), "C25F3": (105, 161, 86), "C40F3": (140, 255, 110),
    "3VA11": (77, 130, 70), "3VA12": (105, 158, 70), "3VA13": (138, 248, 110),
    "NF125-SV": (90, 130, 68), "NF250-SV": (105, 165, 68),
    "XT1N": (77, 130, 70), "XT3N": (105, 150, 70), "XT5N": (140, 205, 104),
    "BW125JAG": (90, 155, 68), "BW250JAG": (105, 165, 68), "BW400SAG": (140, 257, 103),
}
_BREAKER_HANDLE = 45

# Servo drives of LS, Mitsubishi, Fuji and Omron and the 200 V inverters of Mitsubishi, Schneider and Omron are
# missing: their sizes could not be read in a maker's document, and drive_size() gives a typical one.
_DRIVES_BY_SIZE: dict[Size, str] = {
    (87, 164, 132): "LSLV0004G100 LSLV0008G100",
    (101, 177, 151): "LSLV0015G100 LSLV0022G100",
    (135, 193, 151): "LSLV0040G100",
    (180, 240, 144): "LSLV0055G100 LSLV0075G100",
    (180, 290, 173): "LSLV0110G100 LSLV0150G100-4",
    (220, 345, 187): "LSLV0185G100-4 LSLV0220G100-4",
    (260, 400, 187): "LSLV0185G100-2 LSLV0220G100-2",
    (105, 142, 158): "ATV320U04N4C ATV320U07N4C ATV320U15N4C",
    (140, 184, 158): "ATV320U22N4C ATV320U40N4C",
    (150, 308, 232): "ATV320U55N4B ATV320U75N4B",
    (180, 404, 232): "ATV320D11N4B ATV320D15N4B",
    (68, 270, 237): "LXM32M",
    (73, 173, 155): "6SL3210-1KE11-8 6SL3210-1KE12-3 6SL3210-1KE13-2 6SL3210-1KE14-3 6SL3210-1KE15-8",
    (73, 196, 203): "6SL3210-1KE17-5 6SL3210-1KE18-8",
    (100, 196, 203): "6SL3210-1KE21-3 6SL3210-1KE21-7",
    (140, 295, 203): "6SL3210-1KE22-6 6SL3210-1KE23-2 6SL3210-1KE23-8",
    (200, 472, 237): "6SL3210-1KE24-4 6SL3210-1KE26-0",
    (68, 142, 108): "6SL3210-5BB11-2 6SL3210-5BB12-5 6SL3210-5BB13-7",
    (68, 142, 128): "6SL3210-5BB15-5 6SL3210-5BB17-5",
    (91, 161, 147): "6SL3210-5BB21-5",
    (136, 176.5, 160): "6SL3210-5BB22-2 6SL3210-5BB23-0",
    (45, 170, 170): "6SL3210-5FB10-1 6SL3210-5FB10-2",
    (55, 170, 170): "6SL3210-5FB10-4",
    (80, 170, 195): "6SL3210-5FB10-8",
    (95, 170, 195): "6SL3210-5FB11 6SL3210-5FB12",
    (108, 128, 135): "FR-E840-0.4K FR-E840-0.75K FR-E840-1.5K",
    (140, 150, 135): "FR-E840-2.2K FR-E840-3.7K",
    (220, 150, 147): "FR-E840-5.5K FR-E840-7.5K",
    (220, 260, 190): "FR-E840-11K FR-E840-15K",
    (220, 350, 190): "FR-E840-18.5K FR-E840-22K",
    # The frame of an ACS380 follows from its current code and the voltage digit at the end
    (70, 220, 191): (
        "ACS380-040S-01A8-4 ACS380-040S-02A6-4 ACS380-040S-03A3-4 ACS380-040S-04A0-4 ACS380-040S-05A6-4 ACS380-040S-07A2-4 ACS380-040S-09A4-4 "
        "ACS380-040S-02A4 ACS380-040S-03A7 ACS380-040S-04A8 ACS380-040S-06A9 ACS380-040S-07A8 ACS380-040S-09A8"
    ),
    (95, 220, 191): "ACS380-040S-12A6-4 ACS380-040S-12A2",
    (169, 220, 191): "ACS380-040S-17A0-4 ACS380-040S-25A0 ACS380-040S-17A5-2 ACS380-040S-032A-2",
    (260, 220, 191): "ACS380-040S-032A-4 ACS380-040S-038A-4 ACS380-040S-045A-4 ACS380-040S-050A-4 ACS380-040S-048A-2 ACS380-040S-055A-2",
    (110, 130, 143): "FRN0002E2S-4 FRN0004E2S-4 FRN0006E2S-4 FRN0007E2S-4",
    (140, 130, 143): "FRN0012E2S-4",
    (180, 220, 158): "FRN0022E2S-4 FRN0029E2S-4",
    (220, 260, 195): "FRN0037E2S-4 FRN0044E2S-4",
    (250, 400, 195): "FRN0059E2S-4 FRN0072E2S-4",
    (108, 128, 174): "3G3MX2-A4004 3G3MX2-A4007 3G3MX2-A4015 3G3MX2-A4022 3G3MX2-A4030",
    (140, 128, 174): "3G3MX2-A4040",
    (140, 260, 158): "3G3MX2-A4055 3G3MX2-A4075",
    (180, 296, 168): "3G3MX2-A4110 3G3MX2-A4150",
}
_DRIVES = {prefix: size for size, prefixes in _DRIVES_BY_SIZE.items() for prefix in prefixes.split()}

# Typical sizes by rating: (up to, size)
_CONTACTORS: list[tuple[float, Size]] = [(32, (68, 115, 95)), (85, (90, 165, 125)), (150, (125, 210, 155)), (9999, (170, 280, 215))]
_INVERTERS: list[tuple[float, Size]] = [(2.2, (140, 220, 191)), (7.5, (220, 308, 232)), (22, (260, 472, 237)), (55, (300, 550, 280)), (9999, (400, 750, 350))]
_SERVOS: list[tuple[float, Size]] = [(1.0, (85, 185, 200)), (5.0, (130, 250, 200)), (9999, (250, 370, 210))]
_TRANSFORMERS: list[tuple[float, Size]] = [
    (1.0, (170, 160, 150)), (3.0, (230, 210, 200)), (5.0, (270, 250, 230)), (10.0, (340, 330, 290)), (20.0, (420, 420, 350)), (9999, (520, 520, 450)),
]
_SMPS: list[tuple[float, Size]] = [(5.0, (40, 125, 115)), (10.0, (60, 125, 125)), (20.0, (86, 130, 129)), (9999, (125, 130, 150))]
_EMI_FILTERS: list[tuple[float, Size]] = [
    (7, (40, 190, 70)), (16, (45, 250, 70)), (30, (50, 270, 85)), (42, (50, 310, 85)), (55, (85, 250, 90)), (130, (90, 270, 150)), (9999, (120, 380, 170)),
]

SAFETY_RELAY: Size = (45, 115, 110)
CIRCUIT_PROTECTOR: Size = (36, 100, 80)
SMALL_BREAKER: Size = (45, 100, 100)
SMALL_BREAKER_3P: Size = (63, 100, 100)
SURGE_PROTECTOR: Size = (72, 95, 65)
PLC_SUPPLY: Size = (44, 124, 110)
# Width of the CPU and of an I/O module. Other makers' modules are 27 to 35 mm wide.
_PLC_MODULE_WIDTHS: dict[str, tuple[float, float]] = {"Omron": (72.0, 12.0), "Beckhoff": (142.0, 12.0)}
RELAY_PITCH = 21.0  # socket and end stop share
RELAY_HEIGHT, RELAY_DEPTH = 80.0, 65.0


def _by_rating(table: list[tuple[float, Size]], rating: float) -> Size:
    return next((size for limit, size in table if rating <= limit), table[-1][1])


def breaker_size(rated_a: float, part_number: str = "") -> Size:
    """Size of the breaker; for a type that is not in the table the largest one of its rating."""
    for prefix, (width, height, depth) in _BREAKERS.items():
        if part_number.startswith(prefix):
            return width, height, depth + _BREAKER_HANDLE
    if rated_a <= 250:
        return 105, 165, 86 + _BREAKER_HANDLE
    if rated_a <= 630:
        return 140, 257, 110 + _BREAKER_HANDLE
    return 210, 330, 200


def contactor_size(rated_a: float) -> Size:
    """Contactor with its overload relay below it."""
    return _by_rating(_CONTACTORS, rated_a)


def drive_size(kind: str, rated_kw: float, part_number: str = "") -> Size:
    known = next((size for prefix, size in _DRIVES.items() if part_number.startswith(prefix)), None)
    return known or _by_rating(_INVERTERS if kind == "inverter" else _SERVOS, rated_kw)


def transformer_size(kva: float) -> Size:
    """Open dry-type transformer."""
    return _by_rating(_TRANSFORMERS, kva)


def smps_size(output_a: float) -> Size:
    return _by_rating(_SMPS, output_a)


def emi_filter_size(rated_a: float) -> Size:
    """Book-type input filter mounted upright."""
    return _by_rating(_EMI_FILTERS, rated_a)


def terminal_pitch_mm(wire_sq: float) -> float:
    for limit, pitch in ((4.0, 6.2), (6.0, 8.2), (10.0, 10.2), (16.0, 12.2), (35.0, 16.0), (70.0, 20.5), (120.0, 27.0)):
        if wire_sq <= limit:
            return pitch
    return 36.0


def plc_module_size(vendor: str, module_type: str) -> Size:
    cpu_w, io_w = _PLC_MODULE_WIDTHS.get(vendor, (55.0, 35.0))
    return cpu_w if module_type in ("PSU", "CPU") else io_w, 125, 115
