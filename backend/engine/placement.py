"""Mounting-plate device list and shelf packing, shared by enclosure sizing and the 2D layout engine.

Every power circuit is expanded by quantity, so a load with quantity 4 yields four breakers and four drives.
Devices that do not fit are returned explicitly; nothing is dropped silently. Breakers and most drives have the size
stated by their maker; the other outlines are typical frame sizes for the rating, not vendor drawings.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.catalog import SPD_BY_PHASES
from backend.models import LoadCalculationResult, PlateDevice, PlcModule, SupplyCircuit

POWER_LOAD_TYPES = ("motor_dol", "motor_inv", "servo", "heater")

SIDE_MARGIN = 75.0
TOP_MARGIN = 70.0
BOTTOM_MARGIN = 15.0
DUCT_H = 50.0
DUCT_GAP = 45.0  # free space between a device row and the wire duct above/below it


@dataclass(frozen=True)
class Enclosure:
    w_mm: int
    h_mm: int
    d_mm: int
    manufacturer: str
    part_number: str
    label: str
    unit_price_krw: int
    protection: str
    bays: int = 1  # enclosures of this part number standing side by side


BAY_W = 800  # width of one bay of the bayed enclosures
JOINT = 60.0  # plates of neighbouring bays end 50 mm before the joint; 10 mm more keeps devices off the plate edge

# Sizes and protection as listed by Rittal; the price of the bay is the same for every number of bays.
ENCLOSURES: list[Enclosure] = [
    Enclosure(800, 1200, 400, "Rittal", "Rittal AX 1281.000", "800 × 1200 × 400 mm (벽부/자립형)", 620000, "IP66"),
    Enclosure(1000, 2000, 500, "Rittal", "Rittal VX 8005.000", "1000 × 2000 × 500 mm (자립형 1면)", 1280000, "IP55"),
    Enclosure(1600, 2000, 600, "Rittal", "Rittal VX 8806.000", "1600 × 2000 × 600 mm (800폭 2면 연립)", 1175000, "IP55", 2),
    Enclosure(2400, 2000, 600, "Rittal", "Rittal VX 8806.000", "2400 × 2000 × 600 mm (800폭 3면 연립)", 1175000, "IP55", 3),
    Enclosure(3200, 2000, 600, "Rittal", "Rittal VX 8806.000", "3200 × 2000 × 600 mm (800폭 4면 연립)", 1175000, "IP55", 4),
]


def plate_size(enc_w: int, enc_h: int) -> tuple[int, int]:
    return enc_w - 100, enc_h - 140


def bay_joints(plate_w: int) -> list[float]:
    """Plate coordinates of the joints between the bays; every bay has its own mounting plate."""
    enc_w = plate_w + 100
    bays = next((e.bays for e in ENCLOSURES if e.w_mm == enc_w), 1)
    return [k * BAY_W - 50.0 for k in range(1, bays)]


@dataclass
class Device:
    tag: str
    label: str
    part_number: str
    zone: str
    w: float
    h: float
    d: float
    heat_w: float = 0.0
    clearance: float = 0.0
    legacy_tag: str = ""  # tag used by layouts saved before circuits were expanded by quantity
    x: float = 0.0
    y: float = 0.0


# Width, height and depth of the 3-pole breakers in the makers' catalogues, by the beginning of the part number.
# The depth is that of the body; the handle stands out by another 20 to 45 mm.
BREAKER_OUTLINES: dict[str, tuple[float, float, float]] = {
    "ABS53c": (75.0, 130.0, 60.0), "ABS63c": (75.0, 130.0, 60.0), "ABS103c": (90.0, 155.0, 60.0), "ABS203c": (105.0, 165.0, 60.0), "ABS403c": (140.0, 257.0, 109.0),
    "C10F3": (105.0, 161.0, 86.0), "C16F3": (105.0, 161.0, 86.0), "C25F3": (105.0, 161.0, 86.0), "C40F3": (140.0, 255.0, 110.0),
    "3VA11": (77.0, 130.0, 70.0), "3VA12": (105.0, 158.0, 70.0), "3VA13": (138.0, 248.0, 110.0),
    "NF125-SV": (90.0, 130.0, 68.0), "NF250-SV": (105.0, 165.0, 68.0),
    "XT1N": (77.0, 130.0, 70.0), "XT3N": (105.0, 150.0, 70.0), "XT5N": (140.0, 205.0, 104.0),
    "BW125JAG": (90.0, 155.0, 68.0), "BW250JAG": (105.0, 165.0, 68.0), "BW400SAG": (140.0, 257.0, 103.0),
}
BREAKER_HANDLE = 45.0


def breaker_outline(rating_a: float, part_number: str = "") -> tuple[float, float, float]:
    """Size of the breaker; for a type that is not in the table the largest one of its rating."""
    for prefix, (w, h, d) in BREAKER_OUTLINES.items():
        if part_number.startswith(prefix):
            return w, h, d + BREAKER_HANDLE
    if rating_a <= 250:
        return 105.0, 165.0, 86.0 + BREAKER_HANDLE
    if rating_a <= 630:
        return 140.0, 257.0, 110.0 + BREAKER_HANDLE
    return 210.0, 330.0, 200.0


def contactor_outline(amps: float) -> tuple[float, float, float]:
    """Contactor including its thermal overload relay."""
    if amps <= 32:
        return 68.0, 115.0, 95.0
    if amps <= 85:
        return 90.0, 165.0, 125.0
    if amps <= 150:
        return 125.0, 210.0, 155.0
    return 170.0, 280.0, 215.0


# Width, height and depth of the drives in the makers' documents. Servo drives of LS, Mitsubishi, Fuji and Omron
# are missing: their sizes could not be read there, and drive_outline() gives a typical one.
_DRIVES_BY_SIZE: dict[tuple[float, float, float], str] = {
    (87.0, 164.0, 132.0): "LSLV0004G100 LSLV0008G100",
    (101.0, 177.0, 151.0): "LSLV0015G100 LSLV0022G100",
    (135.0, 193.0, 151.0): "LSLV0040G100",
    (180.0, 240.0, 144.0): "LSLV0055G100 LSLV0075G100",
    (180.0, 290.0, 173.0): "LSLV0110G100 LSLV0150G100",
    (220.0, 345.0, 187.0): "LSLV0185G100 LSLV0220G100",
    (105.0, 142.0, 158.0): "ATV320U04N4C ATV320U07N4C ATV320U15N4C",
    (140.0, 184.0, 158.0): "ATV320U22N4C ATV320U40N4C",
    (150.0, 308.0, 232.0): "ATV320U55N4B ATV320U75N4B",
    (180.0, 404.0, 232.0): "ATV320D11N4B ATV320D15N4B",
    (68.0, 270.0, 237.0): "LXM32M",
    (73.0, 173.0, 155.0): "6SL3210-1KE11-8 6SL3210-1KE12-3 6SL3210-1KE13-2 6SL3210-1KE14-3 6SL3210-1KE15-8",
    (73.0, 196.0, 203.0): "6SL3210-1KE17-5 6SL3210-1KE18-8",
    (100.0, 196.0, 203.0): "6SL3210-1KE21-3 6SL3210-1KE21-7",
    (140.0, 295.0, 203.0): "6SL3210-1KE22-6 6SL3210-1KE23-2 6SL3210-1KE23-8",
    (200.0, 472.0, 237.0): "6SL3210-1KE24-4 6SL3210-1KE26-0",
    (45.0, 170.0, 170.0): "6SL3210-5FB10-1 6SL3210-5FB10-2",
    (55.0, 170.0, 170.0): "6SL3210-5FB10-4",
    (80.0, 170.0, 195.0): "6SL3210-5FB10-8",
    (95.0, 170.0, 195.0): "6SL3210-5FB11 6SL3210-5FB12",
    (108.0, 128.0, 135.0): "FR-E840-0.4K FR-E840-0.75K FR-E840-1.5K",
    (140.0, 150.0, 135.0): "FR-E840-2.2K FR-E840-3.7K",
    (220.0, 150.0, 147.0): "FR-E840-5.5K FR-E840-7.5K",
    (220.0, 260.0, 190.0): "FR-E840-11K FR-E840-15K",
    (220.0, 350.0, 190.0): "FR-E840-18.5K FR-E840-22K",
    (70.0, 220.0, 191.0): "ACS380-040S-01A8 ACS380-040S-02A6 ACS380-040S-03A3 ACS380-040S-04A0 ACS380-040S-05A6 ACS380-040S-07A2 ACS380-040S-09A4",
    (95.0, 220.0, 191.0): "ACS380-040S-12A6",
    (169.0, 220.0, 191.0): "ACS380-040S-17A0 ACS380-040S-25A0",
    (260.0, 220.0, 191.0): "ACS380-040S-032A ACS380-040S-038A ACS380-040S-045A ACS380-040S-050A",
    (110.0, 130.0, 143.0): "FRN0002E2S FRN0004E2S FRN0006E2S FRN0007E2S",
    (140.0, 130.0, 143.0): "FRN0012E2S",
    (180.0, 220.0, 158.0): "FRN0022E2S FRN0029E2S",
    (220.0, 260.0, 195.0): "FRN0037E2S FRN0044E2S",
    (250.0, 400.0, 195.0): "FRN0059E2S FRN0072E2S",
    (108.0, 128.0, 174.0): "3G3MX2-A4004 3G3MX2-A4007 3G3MX2-A4015 3G3MX2-A4022 3G3MX2-A4030",
    (140.0, 128.0, 174.0): "3G3MX2-A4040",
    (140.0, 260.0, 158.0): "3G3MX2-A4055 3G3MX2-A4075",
    (180.0, 296.0, 168.0): "3G3MX2-A4110 3G3MX2-A4150",
}
DRIVE_OUTLINES = {prefix: size for size, prefixes in _DRIVES_BY_SIZE.items() for prefix in prefixes.split()}


def drive_outline(load_type: str, kw: float, part_number: str = "") -> tuple[float, float, float]:
    for prefix, size in DRIVE_OUTLINES.items():
        if part_number.startswith(prefix):
            return size
    if load_type == "servo":
        if kw <= 1.0:
            return 85.0, 185.0, 200.0
        return (130.0, 250.0, 200.0) if kw <= 5.0 else (250.0, 370.0, 210.0)
    if kw <= 2.2:
        return 140.0, 220.0, 191.0
    if kw <= 7.5:
        return 220.0, 308.0, 232.0
    if kw <= 22.0:
        return 260.0, 472.0, 237.0
    if kw <= 55.0:
        return 300.0, 550.0, 280.0
    return 400.0, 750.0, 350.0


def transformer_outline(kva: float) -> tuple[float, float, float]:
    """Open dry-type control transformer."""
    for limit, size in ((1.0, (170.0, 160.0, 150.0)), (3.0, (230.0, 210.0, 200.0)), (5.0, (270.0, 250.0, 230.0)), (10.0, (340.0, 330.0, 290.0)), (20.0, (420.0, 420.0, 350.0))):
        if kva <= limit:
            return size
    return 520.0, 520.0, 450.0


def emi_filter_outline(amps: float) -> tuple[float, float, float]:
    """Book-type three-phase input filter mounted upright."""
    for limit, size in ((7, (40.0, 190.0, 70.0)), (16, (45.0, 250.0, 70.0)), (30, (50.0, 270.0, 85.0)), (42, (50.0, 310.0, 85.0)), (55, (85.0, 250.0, 90.0)), (130, (90.0, 270.0, 150.0))):
        if amps <= limit:
            return size
    return 120.0, 380.0, 170.0


def plate_device_outline(dev: PlateDevice) -> tuple[float, float, float]:
    if dev.kind == "breaker":
        return breaker_outline(dev.rating, dev.part_number)
    if dev.kind == "contactor":
        return contactor_outline(dev.rating)
    if dev.kind == "transformer":
        return transformer_outline(dev.rating)
    if dev.kind == "emi_filter":
        return emi_filter_outline(dev.rating)
    return {"safety_relay": (45.0, 115.0, 110.0), "circuit_protector": (36.0, 100.0, 80.0), "relay": (20.0, 80.0, 65.0), "plc_supply": (44.0, 124.0, 110.0), "small_breaker": (45.0, 100.0, 100.0)}[dev.kind]


# Interposing relays: -KRn for solenoid -Yn, -KAn for contactor -Kn
RELAY_TAGS = ("-KR", "-KA")

# Row and EMC zone of the devices that do not belong to a load circuit. Filters and the heavy, warm transformer
# go next to the drives; everything on DC24V goes to the control row.
PLATE_ROW_ZONE = {
    "breaker": ("POWER", "POWER"),
    "small_breaker": ("POWER", "POWER"),
    "emi_filter": ("DRIVE", "DRIVE"),
    "transformer": ("DRIVE", "POWER"),
}


def _circuit_kw(c: LoadCalculationResult) -> float:
    """Approximate drive frame size from the rated current (kW is not part of the calculation result)."""
    k = 1.732 if c.phases == 3 else 1.0
    return c.rated_current_a * c.voltage_v * k * 0.75 / 1000.0


def build_device_rows(
    calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule],
    main_breaker_a: int,
    plate_devices: list[PlateDevice],
    main_breaker_part: str = "",
    smps_part: str = "",
    smps_heat_w: float = 0.0,
    smps_a: float = 10.0,
    phases: int = 3,
) -> dict[str, list[Device]]:
    """All plate-mounted devices grouped in the order they are placed from top to bottom."""
    w, h, d = breaker_outline(main_breaker_a, main_breaker_part)
    power = [
        Device("-Q0", "Main MCCB", main_breaker_part, "POWER", w, h, d, round(2.5 + main_breaker_a * 0.06, 1)),
        Device("-F0", f"{phases}P Surge Protector (SPD)", SPD_BY_PHASES[phases][0], "POWER", 72, 95, 65, 1.0),
    ]
    drives: list[Device] = []
    control = [Device("-G1", "DC 24V SMPS", smps_part, "CONTROL", 85 if smps_a <= 20 else 125, 130, 125, smps_heat_w, 40.0)]
    rows = {"POWER": power, "DRIVE": drives, "CONTROL": control}
    extra: dict[str, list[Device]] = {"POWER": [], "DRIVE": [], "CONTROL": []}
    for dev in plate_devices:
        row, zone = PLATE_ROW_ZONE.get(dev.kind, ("CONTROL", "CONTROL"))
        extra[row].append(Device(dev.tag, dev.label, dev.part_number, zone, *plate_device_outline(dev), dev.heat_w))
    power.extend(extra["POWER"])

    circuits = [c for c in calcs if c.load_type in POWER_LOAD_TYPES]
    for load_no, c in enumerate(circuits, start=1):
        is_drive = c.load_type in ("motor_inv", "servo")
        dev_tags = c.drive_tags if is_drive else c.contactor_tags
        unit_heat = c.heat_loss_w / max(c.quantity, 1)
        breaker_heat = round(min(unit_heat * 0.15, 8.0), 1)
        for i in range(c.quantity):
            name = c.name if c.quantity == 1 else f"{c.name} #{i + 1}"
            power.append(
                Device(c.breaker_tags[i], f"{name} MCCB", c.breaker_part, "POWER", *breaker_outline(c.breaker_rating_a, c.breaker_part or ""), breaker_heat)
            )
            if is_drive:
                w, h, d = drive_outline(c.load_type, _circuit_kw(c), c.drive_part or "")
            else:
                w, h, d = contactor_outline(c.rated_current_a * 1.15)
            drives.append(
                Device(
                    dev_tags[i],
                    f"{name} ({'Drive' if is_drive else 'MC'})",
                    c.drive_part or c.contactor_part or c.breaker_part,
                    "DRIVE" if is_drive else "POWER",
                    w, h, d,
                    heat_w=round(unit_heat - breaker_heat, 1),
                    clearance=100.0 if is_drive else 0.0,
                    legacy_tag=c.tag if i == 0 else "",
                )
            )

    drives.extend(extra["DRIVE"])
    control.extend(extra["CONTROL"])
    for mod in plc_modules:
        base = mod.module_type in ("PSU", "CPU")
        control.append(
            Device(
                f"S{mod.slot}", f"PLC {mod.module_type} (Slot {mod.slot})", mod.part_number, "CONTROL",
                44 if base else 34, 124, 110, 6.5 if base else 4.2,
            )
        )

    return rows


def _spacing(dev: Device) -> float:
    if dev.zone == "DRIVE":
        return 26.0
    if dev.tag.startswith("S") and dev.zone == "CONTROL":
        return 3.0
    if dev.tag.startswith(RELAY_TAGS):
        return 1.0
    if dev.tag.startswith("-Q"):
        return 8.0  # LS and Schneider allow 0 mm; without any gap Mitsubishi limits the current to 80 %
    return 14.0


def terminal_pitch_mm(wire_sq: float) -> float:
    for limit, pitch in ((4.0, 6.2), (6.0, 8.2), (10.0, 10.2), (16.0, 12.2), (35.0, 16.0), (70.0, 20.5), (120.0, 27.0)):
        if wire_sq <= limit:
            return pitch
    return 36.0


def terminal_lengths(calcs: list[LoadCalculationResult], io_points: int, supply: list[SupplyCircuit]) -> tuple[float, float]:
    """Required rail length of -X1 (power) and -X2 (control) including end brackets."""
    x1 = sum(4 * c.quantity * terminal_pitch_mm(c.wire_sq) for c in calcs if c.load_type in POWER_LOAD_TYPES)
    x1 += sum(3 * terminal_pitch_mm(s.wire_sq) for s in supply if s.field)
    # one signal terminal per point plus shared 24V/0V distribution terminals
    x2 = io_points * 5.2 * 1.25
    return x1 + 25.0, x2 + 25.0


def pack(
    rows: dict[str, list[Device]],
    plate_w: int,
    plate_h: int,
    x1_len: float,
    x2_len: float,
) -> tuple[list[Device], list[float], list[Device]]:
    """Shelf packing. Returns (placed devices, duct y positions, devices that do not fit on the plate)."""
    left, right = SIDE_MARGIN, plate_w - SIDE_MARGIN
    usable = right - left
    placed: list[Device] = []
    unplaced: list[Device] = []
    ducts: list[float] = []

    joints = bay_joints(plate_w)

    def clear_of_joints(start: float, width: float) -> float:
        for joint in joints:
            if left + start < joint + JOINT and left + start + width > joint - JOINT:
                start = joint + JOINT - left
        return start

    shelves: list[list[Device]] = []
    for zone in ("POWER", "DRIVE", "CONTROL"):
        shelf: list[Device] = []
        cur = 0.0
        for dev in rows[zone]:
            if dev.w > usable:
                unplaced.append(dev)
                continue
            cur = clear_of_joints(cur, dev.w)
            if shelf and cur + dev.w > usable:
                shelves.append(shelf)
                shelf, cur = [], clear_of_joints(0.0, dev.w)
            dev.x = left + cur
            cur += dev.w + _spacing(dev)
            shelf.append(dev)
        if shelf:
            shelves.append(shelf)

    # Terminal strips: side by side when both fit in one row, otherwise stacked in tiers of full width.
    # The rails are interrupted at every joint between two bays; with an even number of bays one joint is in the middle.
    lost = 2 * JOINT * len(joints)
    gap = 2 * JOINT if len(joints) % 2 else 30.0
    half = (usable - gap) / 2.0
    if max(x1_len, x2_len) <= half - 2 * JOINT * (len(joints) // 2):
        strips = [(left, half, 1), (left + half + gap, half, 1)]
        terminal_rows = 1
    else:
        t1 = max(1, -int(-x1_len // (usable - lost)))
        t2 = max(1, -int(-x2_len // (usable - lost)))
        strips = [(left, usable, t1), (left, usable, t2)]
        terminal_rows = 2
    tier_h = 65.0
    terminal_h = strips[0][2] * tier_h if terminal_rows == 1 else (strips[0][2] + strips[1][2]) * tier_h + 30.0

    limit = plate_h - BOTTOM_MARGIN - terminal_h
    y = TOP_MARGIN
    for shelf in shelves:
        height = max(d.h for d in shelf)
        if y + height + 2 * DUCT_GAP + DUCT_H > limit + 0.5:
            unplaced.extend(shelf)
            continue
        for dev in shelf:
            dev.y = y + (height - dev.h) / 2.0
            placed.append(dev)
        ducts.append(y + height + DUCT_GAP)
        y += height + 2 * DUCT_GAP + DUCT_H

    y_term = min(y, limit) if ducts else limit
    x2_y = y_term if terminal_rows == 1 else y_term + strips[0][2] * tier_h + 30.0
    placed.append(Device("-X1", "Power Terminal Strip", "Phoenix UT 4 / UT 10", "TERMINAL", strips[0][1], strips[0][2] * tier_h, 50, 2.0, x=strips[0][0], y=y_term))
    placed.append(Device("-X2", "Control / PLC I/O Terminal Strip", "Phoenix PT 2.5 Push-In", "TERMINAL", strips[1][1], strips[1][2] * tier_h, 45, 1.5, x=strips[1][0], y=x2_y))
    return placed, ducts, unplaced


def choose_enclosure(
    start_idx: int,
    calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule],
    main_breaker_a: int,
    main_breaker_part: str,
    smps_a: float,
    plate_devices: list[PlateDevice],
    io_points: int,
    supply: list[SupplyCircuit],
) -> int:
    """First enclosure from ``start_idx`` upwards whose plate holds every device (largest one if none does)."""
    x1_len, x2_len = terminal_lengths(calcs, io_points, supply)
    for idx in range(start_idx, len(ENCLOSURES)):
        enc = ENCLOSURES[idx]
        rows = build_device_rows(calcs, plc_modules, main_breaker_a, plate_devices, main_breaker_part, smps_a=smps_a)
        plate_w, plate_h = plate_size(enc.w_mm, enc.h_mm)
        _, _, unplaced = pack(rows, plate_w, plate_h, x1_len, x2_len)
        depth_ok = all(dev.d <= enc.d_mm - 80 for devs in rows.values() for dev in devs)
        if not unplaced and depth_ok:
            return idx
    return len(ENCLOSURES) - 1
