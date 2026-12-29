"""Physical devices that need space on the mounting plate."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from backend.outlines import Size

Zone = Literal["POWER", "DRIVE", "CONTROL", "TERMINAL"]


def tag_range(letter: str, first: int, count: int) -> str:
    return f"-{letter}{first}" if count == 1 else f"-{letter}{first}..{letter}{first + count - 1}"


def expand_tag(tag: str) -> list[str]:
    """Single tags of a range: ``-M1..M3`` -> ``-M1``, ``-M2``, ``-M3``."""
    match = re.fullmatch(r"-(.+?)(\d+)\.\.\1(\d+)", tag)
    if not match:
        return [tag]
    letter, first, last = match.group(1), int(match.group(2)), int(match.group(3))
    return [f"-{letter}{number}" for number in range(first, last + 1)]


def field_conductors(load_type: str, phases: int) -> list[tuple[str, str]]:
    """Conductors from terminal strip -X1 to the load with their IEC 60757 colors."""
    if phases == 3 or load_type in ("motor_inv", "servo"):  # a drive output always has three phases
        return [("U", "BN"), ("V", "BK"), ("W", "GY"), ("PE", "GNYE")]
    return [("L", "BN"), ("N", "BU"), ("PE", "GNYE")]


@dataclass(frozen=True)
class PanelDevice:
    tag: str
    label: str
    part_number: str
    zone: Zone
    size: Size
    heat_w: float = 0.0
    clearance_mm: float = 0.0
    """Free height for cooling air above and below."""
    unit_tag: str = ""
    block: str = ""
    """Devices of the same block, such as the modules on one PLC rack, are mounted side by side."""


def strip_blocks(
    tag: str, label: str, part_number: str, zone: Zone, count: int, pitch_mm: float,
    height_mm: float, depth_mm: float, heat_per_piece_w: float = 0.0, max_width_mm: float = 500.0, unit_tag: str = "",
) -> list[PanelDevice]:
    """Rail-mounted pieces of the same kind, split into blocks that fit on one rail."""
    per_block = int(max_width_mm // pitch_mm)
    blocks: list[PanelDevice] = []
    for index, start in enumerate(range(0, count, per_block)):
        pieces = min(per_block, count - start)
        blocks.append(
            PanelDevice(
                tag=tag if index == 0 else f"{tag}.{index + 1}",
                label=f"{label} ×{pieces}",
                part_number=part_number,
                zone=zone,
                size=(round(pieces * pitch_mm, 1), height_mm, depth_mm),
                heat_w=round(pieces * heat_per_piece_w, 1),
                unit_tag=unit_tag,
            )
        )
    return blocks
