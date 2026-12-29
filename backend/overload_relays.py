"""Thermal overload relays by contactor, with the setting ranges printed in the makers' tables."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from backend.catalog import ContactorSpec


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


def select_overload_relay(contactor: ContactorSpec, setting_a: float) -> Optional[OverloadRelay]:
    """The relay for this contactor whose range has the most room on both sides of the setting."""
    fitting = [r for r in OVERLOAD_RELAYS.get(contactor.part_number, ()) if r.min_a <= setting_a <= r.max_a]
    return max(fitting, key=lambda r: min(setting_a / r.min_a, r.max_a / setting_a), default=None)
