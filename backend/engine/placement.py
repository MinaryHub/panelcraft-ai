"""Mounting-plate device list and shelf packing, shared by enclosure sizing and the 2D layout engine.

Every power circuit is expanded by quantity, so a load with quantity 4 yields four breakers and four drives.
Devices that do not fit are returned explicitly; nothing is dropped silently. Device outlines are typical
frame sizes for the rating, not vendor drawings.
"""

from __future__ import annotations

from dataclasses import dataclass

from backend.catalog import SPD_BY_PHASES
from backend.models import LoadCalculationResult, PlateDevice, PlcModule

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


def breaker_outline(rating_a: int) -> tuple[float, float, float]:
    if rating_a <= 100:
        return 75.0, 130.0, 80.0
    if rating_a <= 250:
        return 105.0, 165.0, 95.0
    if rating_a <= 630:
        return 140.0, 257.0, 110.0
    return 210.0, 330.0, 150.0


def contactor_outline(amps: float) -> tuple[float, float, float]:
    """Contactor including its thermal overload relay."""
    if amps <= 32:
        return 68.0, 115.0, 95.0
    if amps <= 85:
        return 90.0, 165.0, 125.0
    if amps <= 150:
        return 125.0, 210.0, 155.0
    return 170.0, 280.0, 215.0


def drive_outline(load_type: str, kw: float) -> tuple[float, float, float]:
    if load_type == "servo":
        if kw <= 1.0:
            return 85.0, 185.0, 155.0
        return (130.0, 250.0, 200.0) if kw <= 5.0 else (250.0, 370.0, 210.0)
    if kw <= 2.2:
        return 115.0, 185.0, 155.0
    if kw <= 7.5:
        return 150.0, 260.0, 185.0
    if kw <= 22.0:
        return 220.0, 330.0, 210.0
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
        return breaker_outline(int(dev.rating))
    if dev.kind == "contactor":
        return contactor_outline(dev.rating)
    if dev.kind == "transformer":
        return transformer_outline(dev.rating)
    if dev.kind == "emi_filter":
        return emi_filter_outline(dev.rating)
    return {"safety_relay": (45.0, 115.0, 110.0), "circuit_protector": (36.0, 100.0, 80.0), "relay": (20.0, 80.0, 65.0)}[dev.kind]


# Row and EMC zone of the devices that do not belong to a load circuit. Filters and the heavy, warm transformer
# go next to the drives; everything on DC24V goes to the control row.
PLATE_ROW_ZONE = {
    "breaker": ("POWER", "POWER"),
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
    w, h, d = breaker_outline(max(main_breaker_a, 101))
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
                Device(c.breaker_tags[i], f"{name} MCCB", c.breaker_part, "POWER", *breaker_outline(c.breaker_rating_a), breaker_heat)
            )
            if is_drive:
                w, h, d = drive_outline(c.load_type, _circuit_kw(c))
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
    if dev.tag.startswith("-KR"):
        return 1.0
    return 14.0


def terminal_pitch_mm(wire_sq: float) -> float:
    for limit, pitch in ((4.0, 6.2), (6.0, 8.2), (10.0, 10.2), (16.0, 12.2), (35.0, 16.0), (70.0, 20.5), (120.0, 27.0)):
        if wire_sq <= limit:
            return pitch
    return 36.0


def terminal_lengths(calcs: list[LoadCalculationResult], io_points: int) -> tuple[float, float]:
    """Required rail length of -X1 (power) and -X2 (control) including end brackets."""
    x1 = sum(4 * c.quantity * terminal_pitch_mm(c.wire_sq) for c in calcs if c.load_type in POWER_LOAD_TYPES)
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
    plate_devices: list[PlateDevice],
    io_points: int,
) -> int:
    """First enclosure from ``start_idx`` upwards whose plate holds every device (largest one if none does)."""
    x1_len, x2_len = terminal_lengths(calcs, io_points)
    for idx in range(start_idx, len(ENCLOSURES)):
        enc = ENCLOSURES[idx]
        rows = build_device_rows(calcs, plc_modules, main_breaker_a, plate_devices)
        plate_w, plate_h = plate_size(enc.w_mm, enc.h_mm)
        _, _, unplaced = pack(rows, plate_w, plate_h, x1_len, x2_len)
        depth_ok = all(dev.d <= enc.d_mm - 80 for devs in rows.values() for dev in devs)
        if not unplaced and depth_ok:
            return idx
    return len(ENCLOSURES) - 1
