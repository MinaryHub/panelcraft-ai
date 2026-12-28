"""Rule-based reader for Korean / English control panel specifications.

Only what the text states becomes a load. A phrase that names equipment without any capacity or quantity is reported
back instead of being turned into a load, and every filled-in value is marked ``[가정]`` in the load's notes.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Optional

from backend.importers import ASSUMED, DC_LOAD_TYPES, HP_TO_KW, parse_safety_level
from backend.models import LoadUnit, ProjectSettings

_MOTOR = r"모터|전동기|펌프|블로[워어]|송풍기|(?:냉각|배기|급기|환기|송풍|순환|흡입|집진)\s*팬|(?<![가-힣])팬|환풍기|압축기|컴프레[서샤]|교반기|믹서|호이스트|크레인|리프트|승강기|hoists?\b|cranes?\b|motors?\b|pumps?\b|blowers?\b|\bfans?\b|compressors?\b|agitators?\b|mixers?\b"
_KEYWORDS: list[tuple[str, str]] = [
    ("safety_circuit", r"비상\s*정지|e-?\s?stop|emergency stop|\bemo\b|안전\s*(?:회로|도어|릴레이|스위치|매트|커튼|센서|인터록)|라이트\s*커튼|light curtain|safety|도어\s*(?:스위치|인터록|락)"),
    ("servo", r"서보|servo"),
    ("motor_inv", r"인버터|inverter|\bvfds?\b|\bvsds?\b|컨베이어|conveyors?"),
    ("heater", r"히터|heaters?\b|가열기"),
    ("solenoid_group", r"솔레노이드|솔밸브|밸브|solenoids?|valves?\b"),
    ("sensor_group", r"센서|근접\s*스위치|리미트\s*스위치|sensors?\b|limit switch(?:es)?"),
    ("motor_dol", _MOTOR),
]
_ANY_KEYWORD = re.compile("|".join(p for _, p in _KEYWORDS), re.IGNORECASE)
_ANALOG_SENSOR = re.compile(r"(?:온도|압력|유량|레벨|수위)\s*센서|4\s*[-~]\s*20\s*ma|pt\s?100|열전대|thermocouple|transmitter", re.IGNORECASE)
_STAR_DELTA = re.compile(r"스타\s*-?\s*델타|star\s*-?\s*delta|y\s*-\s*[Δd](?![a-z])|소프트\s*스타터|soft\s*-?\s*start", re.IGNORECASE)

_POWER = re.compile(r"(\d+(?:[.,]\d+)*)\s*(kw|㎾|w|hp|마력)(?![a-z])", re.IGNORECASE)
_QTY = re.compile(
    r"(\d+)\s*(?:대|축|개소|개|점|세트|식|기(?![가-힣])|존(?![가-힣])|ea\b|pcs?\b|sets?\b|units?\b|axes\b|axis\b|points?\b|pts?\b|zones?\b)"
    r"|(?:(?<=[\s\dwW)])[x×*]|수량\s*:?|qty\.?\s*:?)\s*(\d+)(?!\s*(?:\d|[.,]\d|kw|w\b|v\b|mm|sq))",
    re.IGNORECASE,
)
# "1/2 HP", "7 1/2 HP": written out as a decimal number before anything else is read
_FRACTION = re.compile(r"(?<![\d./])(?:(\d+)[\s-]+)?(\d{1,2})\s*/\s*(\d{1,2})(?=\s*(?:hp|마력|kw))", re.IGNORECASE)
# "2 x 1.5 kW": the first figure counts the items
_COUNT_FIRST = re.compile(r"(?<![\d.,])(\d{1,3})\s*[x×*]\s*(?=\d+(?:[.,]\d+)?\s*(?:kw|㎾|w|hp|마력)(?![a-z]))", re.IGNORECASE)
_AMBIENT = re.compile(r"(?:주위|주변|외기|사용|설치|ambient|operating|surrounding)[^,;\n]{0,24}?(-?\d+(?:\.\d+)?)\s*(?:℃|°\s*c|도)?\s*(?:(?:~|–|-|to|에서)\s*\+?(\d+(?:\.\d+)?)\s*)?(?:℃|°\s*c|도(?![가-힣]))", re.IGNORECASE)
_VOLT = re.compile(r"(\d{3})\s*V(?:AC)?\b", re.IGNORECASE)
_LENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*(?:m|미터)(?![a-z0-9㎡²]|\s*(?:/|per\b))", re.IGNORECASE)
_FIGURE_ONLY = re.compile(rf"(?:(?:{_POWER.pattern}|{_QTY.pattern}|{_LENGTH.pattern}|수량|용량|각|케이블|cable|length)[\s:]*)+", re.IGNORECASE)
_THREE_PHASE = re.compile(r"3\s*상|삼상|(?<!\d)3\s*(?:ph(?:ase)?|p|φ|Φ|ø)(?![a-z])|three[- ]phase", re.IGNORECASE)
_ONE_PHASE = re.compile(r"단상|(?<!\d)1\s*상|(?<!\d)1\s*(?:ph(?:ase)?|p|φ|Φ|ø)(?![a-z])|single[- ]phase", re.IGNORECASE)

_TAG = {
    "motor_inv": "INV", "motor_dol": "MTR", "servo": "SRV", "heater": "HTR",
    "solenoid_group": "SOL", "sensor_group": "SEN", "safety_circuit": "SAFETY",
}
_DEFAULT_NAME = {
    "motor_inv": "인버터 구동 모터", "motor_dol": "직입 구동 모터", "servo": "서보 축", "heater": "히터",
    "solenoid_group": "솔레노이드 밸브", "sensor_group": "현장 센서", "safety_circuit": "비상정지·안전 회로",
}


def make_load(
    load_type: str,
    seq: int,
    *,
    tag: str = "",
    name: str = "",
    kw: Optional[float] = None,
    qty: Optional[int] = None,
    voltage: Optional[int] = None,
    phases: Optional[int] = None,
    cable_m: Optional[float] = None,
    safety_level: Optional[str] = None,
    system: tuple[int, int] = (380, 3),
    assumed: Optional[list[str]] = None,
) -> LoadUnit:
    """Build a load; everything not given is filled in and listed as assumed."""
    guesses = list(assumed or [])
    is_dc = load_type in DC_LOAD_TYPES
    if not is_dc and not kw:
        guesses.append("용량 미기재(0kW, 입력 필요)")
    if not qty:
        guesses.append("수량 1")
    if is_dc:
        voltage, phases = 24, 0
    else:
        if not voltage:
            voltage = 220 if load_type == "servo" else system[0]
            if load_type == "servo":
                guesses.append("전압 220V")
        if phases not in (1, 3):
            phases = (1 if voltage <= 240 and (kw or 0) < 1.5 else 3) if load_type == "servo" else system[1]
    if not cable_m:
        guesses.append("케이블 길이 15m")
    if load_type == "safety_circuit" and not safety_level:
        safety_level = "PLd"
        guesses.append("안전등급 PLd")
    return LoadUnit(
        id=f"u_{uuid.uuid4().hex[:10]}",
        tag=(re.sub(r"\s+", "_", tag.strip()) or f"{_TAG[load_type]}_{seq:02d}")[:24],
        name=(name.strip() or f"{_DEFAULT_NAME[load_type]} #{seq}")[:60],
        load_type=load_type,  # type: ignore[arg-type]
        power_kw=0.0 if is_dc else (kw or 0.0),
        quantity=qty or 1,
        voltage=voltage,
        phases=phases,
        cable_length_m=max(1.0, cable_m or 15.0),
        power_factor=1.0 if load_type == "heater" else 0.85,
        efficiency=1.0 if load_type == "heater" else 0.88,
        safety_level=safety_level if load_type == "safety_circuit" else None,  # type: ignore[arg-type]
        notes=f"{ASSUMED} {', '.join(guesses)}" if guesses else "",
    )


@dataclass
class SpecResult:
    settings: ProjectSettings
    loads: list[LoadUnit] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)


def _power_kw(text: str) -> list[float]:
    values = []
    for raw, unit in _POWER.findall(text):
        number = float(raw.replace(",", "") if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw) else raw.replace(",", ".", 1).replace(",", ""))
        unit = unit.lower()
        values.append(round(number / 1000.0, 4) if unit == "w" else round(number * HP_TO_KW, 3) if unit in ("hp", "마력") else number)
    return values


def numbers_in(text: str) -> tuple[list[float], set[float]]:
    """Every capacity in kW and every plain number in the text, to check figures an LLM claims to have read."""
    return _power_kw(text), {float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)}


def _quantity(text: str) -> Optional[int]:
    m = _QTY.search(text)
    if m:
        return int(m.group(1) or m.group(2))
    m = _COUNT_FIRST.search(text)
    return int(m.group(1)) if m else None


def _decimal_fractions(text: str) -> str:
    def value(m: re.Match[str]) -> str:
        return f"{int(m.group(1) or 0) + int(m.group(2)) / int(m.group(3)):g}" if int(m.group(3)) else m.group(0)

    return _FRACTION.sub(value, text)


def _ambient(text: str, result: SpecResult, entered: Optional[ProjectSettings]) -> float:
    """Highest ambient temperature the text states; the default stays and is listed as assumed otherwise."""
    stated = [float(high or low) for low, high in _AMBIENT.findall(text)]
    default = ProjectSettings().ambient_temp_c
    if not stated and entered:
        return entered.ambient_temp_c
    if not stated:
        result.assumptions.append(f"주위온도 {default:g}°C")
        return default
    value = min(max(max(stated), 10.0), 55.0)
    if value != max(stated):
        result.assumptions.append(f"원문 주위온도 {max(stated):g}°C를 지원 범위 {value:g}°C로 계산")
    result.notes.append(f"주위온도: {value:g}°C")
    return value


def _clean_name(text: str) -> str:
    for pattern in (re.compile(r"\d+(?:[.,]\d+)?\s*[~–]\s*(?=\d+(?:[.,]\d+)?\s*(?:kw|㎾|w|hp|마력)(?![a-z]))|\d+(?:\.\d+)?\s*(?:m/min|m/s|mpm|rpm|kva)\b|속도(?=\s*:?\s*\d)", re.IGNORECASE), _COUNT_FIRST, _POWER, _QTY, _VOLT, _LENGTH, _THREE_PHASE, _ONE_PHASE, re.compile(r"케이블(?:\s*길이)?|\d+\s*Hz|\bcable\b", re.IGNORECASE)):
        text = pattern.sub(" ", text)
    return re.sub(r"\s+", " ", re.sub(r"^\s*\d+[.)]\s*", "", text)).strip(" ()-×x,.:")


def _load_type(text: str) -> Optional[str]:
    powered = bool(_power_kw(text))
    for load_type, pattern in _KEYWORDS:
        # "Valve actuator motor 0.4 kW", "Safety door motor 1.5 kW": with a power it is the motor that is meant
        if powered and load_type in DC_LOAD_TYPES and re.search("|".join(p for t, p in _KEYWORDS if t not in DC_LOAD_TYPES), text, re.IGNORECASE):
            continue
        if re.search(pattern, text, re.IGNORECASE):
            # "Conveyor motor 2.2kW, direct on line" is not inverter driven
            if load_type == "motor_inv" and re.search(r"직입|\bdol\b|direct[- ]on", text, re.IGNORECASE):
                return "motor_dol"
            return load_type
    if re.search(r"\d\s*축", text) and _power_kw(text):
        return "servo"
    return None


def _segments(text: str) -> list[str]:
    """One segment per load: split at separators, then where a counted load is followed by another one with figures."""
    parts = re.split(r"[;\n•·●■▪]+|(?<!\d),|,(?!\d{3}(?!\d))|\.\s+|\s(?:및|그리고|and)\s", text)
    out: list[str] = []
    for part in parts:
        start = 0
        for m in _ANY_KEYWORD.finditer(part):
            before, after = part[start : m.start()], part[m.start() :]
            if _QTY.search(before) and _ANY_KEYWORD.search(before) and (_QTY.search(after) or _POWER.search(after)):
                out.append(before)
                start = m.start()
        out.append(part[start:])
    merged: list[str] = []
    for seg in (s.strip(" \t-–:") for s in out):
        # "Mixer motor 10 HP, qty 2": a piece that is only a figure belongs to the item before it
        if merged and seg and _FIGURE_ONLY.fullmatch(seg) and _ANY_KEYWORD.search(merged[-1]):
            merged[-1] += f", {seg}"
        elif seg:
            merged.append(seg)
    return merged


def _system(text: str, result: SpecResult, entered: Optional[ProjectSettings]) -> tuple[str, int, int]:
    """Supply system from the first voltage stated outside a load item."""
    kept = (entered.power_system, int(entered.power_system.split("_")[1][:-1]), int(entered.power_system[0])) if entered else None
    candidates = [s for s in _segments(text) if _VOLT.search(s) and not (_load_type(s) and (_power_kw(s) or _quantity(s)))]
    # "Control voltage 220 V" says nothing about the mains
    candidates = [s for s in candidates if not re.search(r"제어\s*(?:전원|전압)|조작\s*(?:전원|전압)|콘센트|조명|control\s*(?:power|voltage|supply|circuit)|outlet|socket|lighting", s, re.IGNORECASE)]
    candidates.sort(key=lambda s: not re.search(r"주\s*전원|수전|전원|supply|mains?|power", s, re.IGNORECASE))
    source = candidates[0] if candidates else ""
    volts = [int(v) for v in _VOLT.findall(source)]
    if not volts and kept:
        return kept
    if not volts and (loads := [int(v) for v in _VOLT.findall(text) if int(v) >= 340]):
        volts = loads
        result.assumptions.append(f"주전원을 부하 전압 {loads[0]}V와 같게 가정")
    ul = bool(re.search(r"\bUL\s?-?\s?508", text, re.IGNORECASE))
    if not volts:
        system = ("3P_480V_60Hz", 480, 3) if ul else ("3P_380V_60Hz", 380, 3)
        result.assumptions.append(f"주전원 3상 {system[1]}V 60Hz (원문에 없음)")
        return system
    volt = volts[0]
    if kept and volt == kept[1] and not _ONE_PHASE.search(source) and not _THREE_PHASE.search(source):
        return kept
    single = bool(_ONE_PHASE.search(source)) and not _THREE_PHASE.search(source)
    if volt <= 240:
        if not single and not _THREE_PHASE.search(source):
            result.assumptions.append("220V 전원을 3상으로 가정")
        system = ("1P_220V_60Hz", 220, 1) if single else ("3P_220V_60Hz", 220, 3)
    else:
        system = next((name, v, 3) for limit, name, v in ((420, "3P_380V_60Hz", 380), (450, "3P_440V_60Hz", 440), (999, "3P_480V_60Hz", 480)) if volt <= limit)
        if single:
            result.assumptions.append(f"단상 {volt}V 전원은 지원하지 않아 3상 {system[1]}V로 계산")
    if abs(volt - system[1]) > 1:
        result.assumptions.append(f"원문 전원 {volt}V를 지원 계통 {system[1]}V로 계산")
    if re.search(r"(?<!\d)50\s*Hz", text, re.IGNORECASE):
        result.assumptions.append("원문은 50Hz이지만 계산 계통은 60Hz")
    result.notes.append(f"주전원: {'단상' if system[2] == 1 else '3상'} {system[1]}V 60Hz")
    return system


_COMPONENT_BRANDS = [
    ("LS Electric", r"\bLS\b|LS\s?(?:산전|일렉트릭|electric)"), ("Schneider Electric", r"슈나이더|schneider"),
    ("Siemens", r"지멘스|siemens"), ("Mitsubishi Electric", r"미[쓰츠]비시|mitsubishi"), ("ABB", r"\bABB\b"),
    ("Fuji Electric", r"후지|\bfuji\b"), ("Omron", r"오므론|옴론|\bomron\b"),
]
_PLC_BRANDS = [
    ("Mitsubishi Electric", r"미[쓰츠]비시|mitsubishi|melsec|iq-?r\b"), ("LS Electric", r"\bLS\b|LS\s?(?:산전|일렉트릭|electric)|\bXG[TIK]\b"),
    ("Siemens", r"지멘스|siemens|\bS7\b|S7-|tia portal"), ("Rockwell Automation", r"rockwell|allen[- ]?bradley|로크웰|controllogix|compactlogix|\bAB\s+PLC"),
    ("Omron", r"오므론|옴론|\bomron\b|sysmac"), ("Beckhoff", r"beckhoff|백호프|베코프|twincat"),
]
_PLC_WORDS = r"(?-i:PLC)|melsec|iq-?r\b|\bXG[TIK]\b|\bS7\b|S7-|controllogix|compactlogix|sysmac|twincat|rockwell|로크웰|beckhoff|백호프|allen[- ]?bradley"


def _vendors(text: str, result: SpecResult, vendor: Optional[str], plc: Optional[str], entered: Optional[ProjectSettings]) -> tuple[str, str]:
    segments = _segments(text)
    plc_parts = " / ".join(s for s in segments if re.search(_PLC_WORDS, s, re.IGNORECASE))
    other_parts = " / ".join(s for s in segments if not re.search(_PLC_WORDS, s, re.IGNORECASE))

    def find(brands: list[tuple[str, str]], where: str) -> Optional[str]:
        return next((name for name, pattern in brands if re.search(pattern, where, re.IGNORECASE)), None)

    if not vendor:
        vendor = find(_COMPONENT_BRANDS, other_parts) or (entered.preferred_vendor if entered else None)
        if not vendor:
            vendor = "LS Electric"
            result.assumptions.append("전장품 제조사 LS Electric")
    if not plc:
        plc = find(_PLC_BRANDS, plc_parts) or (entered.plc_vendor if entered else None)
        if not plc:
            plc = vendor if vendor in dict(_PLC_BRANDS) else "Mitsubishi Electric"
            result.assumptions.append(f"PLC 제조사 {plc}")
    return vendor, plc


def parse_spec(text: str, vendor: Optional[str] = None, plc: Optional[str] = None, entered: Optional[ProjectSettings] = None) -> SpecResult:
    """entered: conditions that stay as they are unless the text states others."""
    text = _decimal_fractions(text)
    result = SpecResult(settings=ProjectSettings())
    power_system, sys_v, sys_p = _system(text, result, entered)
    vendor, plc = _vendors(text, result, vendor, plc, entered)
    usual = entered.standard_profile if entered else "UL 508A" if sys_v == 480 else "IEC 60204-1"
    standard = "UL 508A" if re.search(r"\bUL\s?-?\s?508", text, re.IGNORECASE) else "KS C IEC 60364" if re.search(r"KS\s?C", text) else usual
    read = {"ambient_temp_c": _ambient(text, result, entered), "standard_profile": standard, "power_system": power_system, "preferred_vendor": vendor, "plc_vendor": plc}
    result.settings = ProjectSettings.model_validate({**(entered.model_dump() if entered else {}), **read})
    if entered:
        result.notes.append("원문에 없는 설계 조건은 이 프로젝트에 입력된 값을 그대로 씁니다.")

    counters: dict[str, int] = {}
    ignored: list[str] = []
    for seg in _segments(text):
        load_type = _load_type(seg)
        if not load_type:
            if _POWER.search(seg) or _quantity(seg):
                ignored.append(seg)
            continue
        powers, qty = _power_kw(seg), _quantity(seg)
        level = parse_safety_level(seg) if load_type == "safety_circuit" else None
        usable = bool(qty or level) if load_type in DC_LOAD_TYPES else bool(powers or qty)
        if not usable or (load_type == "sensor_group" and _ANALOG_SENSOR.search(seg)):
            ignored.append(seg)
            continue

        guesses: list[str] = []
        if load_type in ("motor_inv", "motor_dol") and not re.search(r"인버터|inverter|\bv[fs]ds?\b|직입|\bdol\b|direct[- ]on", seg, re.IGNORECASE):
            guesses.append(f"기동방식 {'인버터' if load_type == 'motor_inv' else '직입'}")
        if _STAR_DELTA.search(seg):
            guesses = ["Y-Δ/소프트스타터 기동은 지원하지 않아 직입으로 계산"]
            load_type = "motor_dol"
        if load_type == "servo" and not re.search(r"서보|servo", seg, re.IGNORECASE):
            guesses.append("구동방식 서보")
        if len(powers) > 1:
            guesses.append(f"용량 여러 개 중 첫 값 {powers[0]:g}kW")
        seq = counters[load_type] = counters.get(load_type, 0) + 1
        volts = [int(v) for v in _VOLT.findall(seg)]
        length = _LENGTH.search(seg)
        try:
            load = make_load(
                load_type, seq,
                name=_clean_name(seg) if load_type != "safety_circuit" else "",
                kw=powers[0] if powers else None,
                qty=qty,
                voltage=volts[0] if volts else None,
                phases=1 if _ONE_PHASE.search(seg) else 3 if _THREE_PHASE.search(seg) else None,
                cable_m=float(length.group(1)) if length else None,
                safety_level=level,
                system=(sys_v, sys_p),
                assumed=guesses,
            )
        except ValueError:  # outside the model's range, e.g. 9000 kW
            ignored.append(seg)
            continue
        result.loads.append(load)
        result.notes.append(f"{load.tag}: {load.name} {f'{load.power_kw:g}kW ' if load.power_kw else ''}× {load.quantity}")

    add_missing_safety(result)
    for seg in ignored[:12]:
        result.notes.append(f"부하로 넣지 않은 문장(수치가 없거나 해석 불가): {seg[:80]}")
    if len(ignored) > 12:
        result.notes.append(f"그 밖에 해석하지 못한 문장 {len(ignored) - 12}개")
    return result


def add_missing_safety(result: SpecResult) -> None:
    """A machine with drives needs an emergency stop (IEC 60204-1 §9.2.3.4.2); add it visibly if the text has none."""
    types = {l.load_type for l in result.loads}
    if types & {"motor_dol", "motor_inv", "servo"} and "safety_circuit" not in types:
        result.loads.append(make_load("safety_circuit", 1, name="비상정지 회로 (원문에 없어 추가)", assumed=["원문에 없는 회로 자체를 추가"]))
        result.notes.append("원문에 비상정지가 없어 안전 회로 1개소를 추가했습니다. 위험성 평가로 PL과 개소를 정하세요.")
