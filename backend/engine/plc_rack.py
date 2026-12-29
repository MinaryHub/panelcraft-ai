"""Racks, connectors and other parts a PLC needs besides its modules, and the mains supply of each rack.

Part numbers and slot counts are from the makers' documents (Mitsubishi base unit page and RX41C4/RY41NT2P data,
LS XGI CPU manual, Siemens S7-1500 catalogue, Rockwell 1756-TD002, Beckhoff EL9011). Prices are not known here.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from backend.models import PlcModule


@dataclass(frozen=True)
class RackPart:
    category: str
    manufacturer: str
    part_number: str
    spec: str
    quantity: int
    tag: str


@dataclass(frozen=True)
class RackSupply:
    """Mains input of the rack power supply. ``va`` is the maker's figure when ``stated``, otherwise a safe estimate."""

    part_number: str
    va: float
    stated: bool


@dataclass
class PlcRack:
    parts: list[RackPart] = field(default_factory=list)
    supplies: int = 0  # number of mains-fed power supplies, one per rack
    supply: RackSupply | None = None
    extension_bases: int = 0
    fits: bool = True
    check_backplane_power: bool = False
    """The CPU alone may not feed all I/O modules."""


RACK_SUPPLIES: dict[str, RackSupply] = {
    "Mitsubishi Electric": RackSupply("R61P", 130.0, True),
    "LS Electric": RackSupply("XGP-ACF2", 100.0, False),  # 5 V 6 A at 65 % efficiency is 46 W; power factor not stated
    "Siemens": RackSupply("6EP1333-4BA00", 400.0, False),  # 24 V 8 A output
    "Rockwell Automation": RackSupply("1756-PA75", 150.0, False),  # 75 W output
}

# I/O slots -> base unit
_MITSUBISHI_MAIN = ((5, "R35B"), (8, "R38B"), (12, "R312B"))
_MITSUBISHI_EXTENSION = ((5, "R65B"), (8, "R68B"), (12, "R612B"))
_LS_MAIN = ((4, "XGB-M04A"), (6, "XGB-M06A"), (8, "XGB-M08A"), (12, "XGB-M12A"))
_LS_EXTENSION = ((4, "XGB-E04A"), (6, "XGB-E06A"), (8, "XGB-E08A"), (12, "XGB-E12A"))
# Chassis slots including the one of the controller
_ROCKWELL_CHASSIS = ((4, "1756-A4"), (7, "1756-A7"), (10, "1756-A10"), (13, "1756-A13"), (17, "1756-A17"))
_SIEMENS_RAIL = ((160, "6ES7590-1AB60-0AA0"), (245, "6ES7590-1AC40-0AA0"), (482, "6ES7590-1AE80-0AA0"), (530, "6ES7590-1AF30-0AA0"), (830, "6ES7590-1AJ30-0AA0"), (2000, "6ES7590-1BC00-0AA0"))
MAX_EXTENSION_BASES = 7
MODULES_PER_BASE = 12


def rack_number(vendor: str, io_index: int) -> int:
    """Rack of the n-th I/O module, both counted from 0. Only these two makers continue on extension bases here."""
    return io_index // MODULES_PER_BASE if vendor in ("Mitsubishi Electric", "LS Electric") else 0


def _smallest(table: tuple[tuple[int, str], ...], needed: int) -> tuple[int, str]:
    return next((row for row in table if row[0] >= needed), table[-1])


def _based(vendor: str, count: int, main: tuple, extension: tuple, cable: tuple[str, str]) -> tuple[list[RackPart], int]:
    """Main base and extension bases of up to 12 modules, each full before the next one starts (as the addresses are)."""
    slots, part = _smallest(main, min(count, MODULES_PER_BASE))
    parts = [RackPart("PLC 베이스", vendor, part, f"기본 베이스 I/O {slots}슬롯", 1, "-A1")]
    rest, extensions = max(count - MODULES_PER_BASE, 0), 0
    while rest > 0:
        extensions += 1
        slots, part = _smallest(extension, min(rest, MODULES_PER_BASE))
        parts.append(RackPart("PLC 베이스", vendor, part, f"증설 베이스 I/O {slots}슬롯", 1, f"-A{extensions + 1}"))
        parts.append(RackPart("PLC 증설 케이블", vendor, cable[0], cable[1], 1, f"-A{extensions + 1}"))
        rest -= MODULES_PER_BASE
    return parts, extensions


def plan_rack(vendor: str, modules: list[PlcModule]) -> PlcRack:
    io = [m for m in modules if m.channels > 0]
    kinds = Counter(m.module_type for m in io)
    digital = kinds["DI"] + kinds["DO"]
    rack = PlcRack(supply=RACK_SUPPLIES.get(vendor))
    if not modules:
        return rack
    rack.supplies = 1 if rack.supply else 0

    if vendor == "Mitsubishi Electric":
        rack.parts, rack.extension_bases = _based(vendor, len(io), _MITSUBISHI_MAIN, _MITSUBISHI_EXTENSION, ("RC06B", "증설 케이블 0.6 m"))
        if digital:
            rack.parts.append(RackPart("PLC 커넥터", vendor, "A6CON1", "40핀 외부 배선 커넥터, 납땜형 (RX41C4·RY41NT2P 1대에 1개)", digital, "-A1"))

    elif vendor == "LS Electric":
        rack.parts, rack.extension_bases = _based(vendor, len(io), _LS_MAIN, _LS_EXTENSION, ("XGC-E061", "증설 케이블 0.6 m"))
        if rack.extension_bases:
            rack.parts.append(RackPart("PLC 종단 저항", vendor, "XGT-TERA", "증설 베이스 사용 시 필수 종단 저항", 1, "-A1"))
        if digital:
            rack.parts.append(RackPart("PLC 커넥터", vendor, "1473381-1", "40점 외부 배선 커넥터 (XGI-D24A·XGQ-TR4A 1대에 1개)", digital, "-A1"))

    elif vendor == "Siemens":
        # 35 mm I/O modules; power module 75 mm and CPU 70 mm are typical widths, so one module of reserve is kept
        width = 75 + 70 + 35 * (len(io) + 1)
        length, part = _smallest(_SIEMENS_RAIL, width)
        rack.fits = len(io) <= 30
        rack.parts.append(RackPart("PLC 설치 레일", vendor, part, f"S7-1500 설치 레일 {length} mm (모듈 폭 합계 약 {width - 35} mm)", 1, "-A1"))
        if io:
            rack.parts.append(RackPart("PLC 커넥터", vendor, "6ES7592-1AM00-0XB0", "전면 커넥터 40핀 나사형, 35 mm 모듈용 (I/O 모듈 1대에 1개)", len(io), "-A1"))
        rack.parts.append(RackPart("PLC 메모리 카드", vendor, "6ES7954-8LE04-0AA0", "SIMATIC 메모리 카드 12 MB (CPU 운전에 필수)", 1, "-A1"))
        rack.check_backplane_power = len(io) > 8

    elif vendor == "Rockwell Automation":
        slots, part = _smallest(_ROCKWELL_CHASSIS, len(io) + 1)
        rack.fits = len(io) + 1 <= slots
        rack.parts.append(RackPart("PLC 섀시", vendor, part, f"ControlLogix 섀시 {slots}슬롯 (CPU 1슬롯 포함)", 1, "-A1"))
        if kinds["AO"]:
            rack.parts.append(RackPart("PLC 커넥터", vendor, "1756-TBNH", "착탈식 단자대 20핀 나사형 (1756-OF8용)", kinds["AO"], "-A1"))
        if digital + kinds["AI"]:
            rack.parts.append(RackPart("PLC 커넥터", vendor, "1756-TBCH", "착탈식 단자대 36핀 케이지 클램프 (IB32·OB32·IF8용)", digital + kinds["AI"], "-A1"))
        spare = slots - 1 - len(io)
        if spare > 0:
            rack.parts.append(RackPart("PLC 섀시", vendor, "1756-N2", "빈 슬롯 커버", spare, "-A1"))

    elif vendor == "Beckhoff":
        rack.parts.append(RackPart("PLC 엔드 캡", vendor, "EL9011", "EtherCAT 단자 엔드 캡 (단자열 1개에 1개)", 1, "-A1"))

    # The end cover NX-END02 of an Omron NX102 is supplied with the CPU
    elif vendor == "Omron":
        rack.fits = len(io) <= 32

    if rack.extension_bases:
        rack.supplies = 1 + rack.extension_bases  # every base unit has a power supply of its own
        rack.fits = rack.extension_bases <= MAX_EXTENSION_BASES
    return rack
