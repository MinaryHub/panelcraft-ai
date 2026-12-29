"""Ratings that a company part states only in its description, such as '3P 380-480V Icu 36kA'."""

from __future__ import annotations

import re

_VOLTS = re.compile(r"((?:\d{3}\s*V?\s*[-~/,→]\s*(?:AC\s*)?)*\d{3})\s*V(?!\w)", re.IGNORECASE)
_KILOAMPERE = re.compile(r"(\d+(?:\.\d+)?(?:\s*(?:kA)?\s*/\s*\d+(?:\.\d+)?)*)\s*kA", re.IGNORECASE)
_PHASES = re.compile(r"(?<![\d.])([13])(?:\s*/\s*([13]))?\s*(?:P\b|PH\b|[- ]?phase|상|~|Φ)", re.IGNORECASE)
# Makers write the coil voltage behind the type ("MC-32a AC220V"); main contacts are listed for 380 V and more.
_AC_COIL = re.compile(r"\bAC\s*(?:24|48|1[0-2]\d|2[0-4]\d)\s*V|\b(?:24|48|1[0-2]\d|2[0-4]\d)\s*V?\s*AC(?![\s-]*[1-4]\b)", re.IGNORECASE)


def plain(value: float) -> int | float:
    """16.0 as 16, but 12.5 unchanged."""
    return int(value) if value == int(value) else value


def stated_voltages(text: str) -> list[tuple[int, int]]:
    """'380-480V' is one range, '380/220V' are two voltages."""
    ranges: list[tuple[int, int]] = []
    for match in _VOLTS.finditer(text):
        for part in re.split(r"[/,→]", match.group(1)):
            numbers = [int(n) for n in re.findall(r"\d{3}", part)]
            ranges.append((min(numbers), max(numbers)))
    return ranges


def stated_poles(text: str) -> int | None:
    match = re.search(r"(?<![\d.])([1-4])\s*P\b|(?<![\d.])([1-4])\s*(?:극|poles?\b)", text, re.IGNORECASE)
    return int(match.group(1) or match.group(2)) if match else None


def stated_phases(text: str) -> set[int]:
    """Phases of the supply; empty when the text does not tell."""
    phases = {int(n) for match in _PHASES.finditer(text) for n in match.groups() if n}
    if re.search(r"단상|single[- ]phase|one[- ]phase", text, re.IGNORECASE):
        phases.add(1)
    if re.search(r"삼상|three[- ]phase", text, re.IGNORECASE):
        phases.add(3)
    return phases


def stated_icu_ka(text: str) -> float | None:
    """Breaking capacity. A maker lists one for each voltage ('50/36/25 kA'), so the smallest one is the safe one."""
    values = [float(n) for match in _KILOAMPERE.finditer(text) for n in re.findall(r"\d+(?:\.\d+)?", match.group(1))]
    return min((value for value in values if 0 < value <= 200), default=None)


def has_ac_coil(text: str) -> bool:
    """Whether a contactor needs AC for its coil. A coil for AC and DC also runs on 24 V DC."""
    return bool(_AC_COIL.search(text)) and not re.search(r"DC\s*24|24\s*V?\s*DC", text, re.IGNORECASE)
