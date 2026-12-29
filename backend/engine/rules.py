"""Rule checks (ERC, DRC, safety, thermal) and general design advice, in Korean and English.

Every check is deterministic. Passing them does not replace the review by a qualified engineer.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from typing import Literal, NamedTuple

from backend.catalog import voltage_matches, wire_label
from backend.engine.calculator import MOTION_LOADS, NOT_SELECTED, POWER_LOADS, POWER_SYSTEM_SPECS, SECONDARY_V, UNCONFIRMED
from backend.engine.plc_rack import plan_rack
from backend.models import (
    AssumedField,
    BomItem,
    LayoutIssue,
    LoadCalculationResult,
    PlcChannel,
    PlcModule,
    PowerSummary,
    Project,
    RuleCheckItem,
    UnresolvedItem,
)


class Text(NamedTuple):
    title: str
    detail: str
    recommendation: str


_ITEM_NAMES: dict[UnresolvedItem, tuple[str, str]] = {
    "breaker": ("차단기", "circuit breaker"),
    "contactor": ("전자접촉기", "contactor"),
    "drive": ("드라이브", "drive"),
    "wire": ("전선", "cable"),
    "emi_filter": ("EMI 필터", "EMI filter"),
    "smps": ("DC 24V 전원장치", "DC 24 V power supply"),
    "transformer": ("변압기", "transformer"),
    "plc_rack": ("PLC 베이스", "PLC rack"),
}

_ITEM_ADVICE: dict[UnresolvedItem, tuple[str, str]] = {
    "wire": (
        "부하를 분산하거나 케이블 길이를 줄이고, 필요하면 버스바 또는 병렬 케이블을 별도로 설계하세요.",
        "Split the load or shorten the cable; design a busbar or a separate parallel run if needed.",
    ),
    "plc_rack": ("원격 I/O 또는 증설 베이스를 설계에 추가하세요.", "Add remote I/O or an extension rack to the design."),
}
_DEFAULT_ADVICE = (
    "사내 카탈로그에 해당 정격 부품을 등록하거나 부하를 나누세요.",
    "Add a part with this rating to the company catalog, or split the load.",
)


class _Checks:
    def __init__(self) -> None:
        self.items: list[RuleCheckItem] = []

    def add(
        self,
        rule_id: str,
        severity: Literal["ERROR", "WARNING", "INFO"],
        category: Literal["ERC", "DRC", "SAFETY", "THERMAL", "AI_REVIEW"],
        standard: str,
        target: str,
        ko: Text,
        en: Text,
    ) -> None:
        self.items.append(
            RuleCheckItem(
                rule_id=rule_id, severity=severity, category=category, standard_ref=standard, target_tag=target,
                title=ko.title, detail=ko.detail, recommendation=ko.recommendation,
                title_en=en.title, detail_en=en.detail, recommendation_en=en.recommendation,
            )
        )


def _listed(names: Iterable[str], limit: int = 8) -> str:
    names = list(names)
    return ", ".join(names[:limit]) + (f" … (+{len(names) - limit})" if len(names) > limit else "")


_FIELD_NAMES: dict[AssumedField, tuple[str, str]] = {
    "power_kw": ("용량", "power"), "quantity": ("수량", "quantity"), "cable_length_m": ("케이블 길이", "cable length"),
}


def _check_inputs(checks: _Checks, project: Project) -> None:
    """Input that makes every calculated value worthless when it is missing or wrong."""
    if not project.loads:
        checks.add(
            "INP-001", "ERROR", "DRC", "Project data", "PROJECT",
            Text("부하가 없음", "부하 목록이 비어 있어 계산 결과에 의미가 없습니다.", "부하를 추가하거나 부하 목록 파일을 가져오세요."),
            Text("No loads", "The load list is empty, so the calculated results have no meaning.", "Add loads or import a load list."),
        )
    for load in project.loads:
        if load.load_type in POWER_LOADS and load.power_kw <= 0:
            checks.add(
                "INP-002", "ERROR", "DRC", "Project data", load.tag,
                Text("정격 용량 없음", f"{load.name}의 용량이 0 kW입니다. 차단기, 전선, 드라이브 선정이 유효하지 않습니다.", "명판이나 사양서의 정격 용량을 입력하세요."),
                Text("No rated power", f"The power of {load.name} is 0 kW. Its breaker, cable and drive are not valid.", "Enter the rated power from the nameplate or the specification."),
            )
    assumed = [load for load in project.loads if load.assumed]
    if assumed:
        values_ko = _listed(f"{load.tag}({', '.join(_FIELD_NAMES[f][0] for f in load.assumed)})" for load in assumed)
        values_en = _listed(f"{load.tag} ({', '.join(_FIELD_NAMES[f][1] for f in load.assumed)})" for load in assumed)
        checks.add(
            "INP-003", "WARNING", "DRC", "Project data", _listed((load.tag for load in assumed), 4),
            Text(f"확인하지 않은 가정값: 부하 {len(assumed)}개", f"원문에 없어 기본값으로 채운 값입니다: {values_ko}", "부하 목록에 표시된 값을 사양서와 대조해 고치거나, 상세 창에서 확인 처리하세요."),
            Text(f"Assumed values of {len(assumed)} loads are not confirmed", f"The source did not state these values, so defaults were used: {values_en}", "Compare the marked values with the specification. Correct them, or confirm them in the details of the load."),
        )


def _check_parts(checks: _Checks, bom: list[BomItem]) -> None:
    """Parts that must not reach purchasing unnoticed."""
    unconfirmed = [item.part_number for item in bom if item.lifecycle_status == UNCONFIRMED]
    if unconfirmed:
        checks.add(
            "BOM-001", "WARNING", "DRC", "Purchasing", "BOM",
            Text(f"확인이 필요한 품번 {len(unconfirmed)}건", f"정격만 정해졌거나 제조사 자료로 확인하지 못한 품번입니다: {_listed(unconfirmed)}", "발주 전에 제조사와 형번을 정하거나, 확인된 품번을 사내 부품으로 등록하세요."),
            Text(f"{len(unconfirmed)} part numbers have to be confirmed", f"Only the rating is fixed, or the number could not be confirmed with the manufacturer's data: {_listed(unconfirmed)}", "Choose the maker and type before ordering, or import confirmed numbers as company parts."),
        )
    unpriced = [item.part_number for item in bom if item.unit_price_krw <= 0 and item.part_number != "-"]
    if unpriced:
        checks.add(
            "BOM-002", "WARNING", "DRC", "Purchasing", "BOM",
            Text(f"단가가 없는 품목 {len(unpriced)}건", f"합계 금액에 포함되지 않았습니다: {_listed(unpriced)}", "사내 부품에 단가를 등록한 뒤 견적 금액을 확정하세요."),
            Text(f"{len(unpriced)} items have no price", f"The total does not include them: {_listed(unpriced)}", "Add the prices to the company parts before you use the total in a quotation."),
        )
    checks.add(
        "BOM-003", "INFO", "DRC", "Purchasing", "BOM",
        Text("부품표에 없는 자재", "DIN 레일, 배선 덕트, 부스바, 접지 바와 접지 단자, 명판, 압착단자, 도어 조작기기(주 스위치 핸들, 램프, 누름버튼), HMI, 접촉기 보조접점 블록(안전 접촉기의 미러 접점 포함), 통신 케이블, 현장 케이블은 자동으로 산출하지 않습니다.", "제작 도면을 확정한 뒤 견적서와 발주서에 추가하세요."),
        Text("Material that is not in the list", "DIN rails, wiring ducts, busbars, earth bars and terminals, nameplates, ferrules, door devices (main switch handle, lamps, push buttons), HMI, auxiliary contact blocks (including mirror contacts of safety contactors), communication and field cables are not calculated.", "Add them to the quotation and the order once the panel drawings are final."),
    )
    checks.add(
        "BOM-004", "INFO", "DRC", "Purchasing", "BOM",
        Text("단가·납기는 추정값", "내장 부품의 품번과 정격은 제조사 카탈로그에서 옮겼지만 단가와 납기는 추정값이고, 단종 여부는 확인하지 않습니다.", "발주 전에 견적을 받고, 확정 단가를 사내 부품으로 등록하세요."),
        Text("Prices and lead times are estimates", "Part numbers and ratings of the built-in parts come from the makers' catalogues. Prices and lead times are estimates, and discontinued parts are not detected.", "Ask for quotations before ordering and store confirmed prices as company parts."),
    )


def _check_tags(checks: _Checks, project: Project) -> None:
    tags = Counter(load.tag.strip().upper() for load in project.loads)
    for tag, count in tags.items():
        if count > 1:
            checks.add(
                "DRC-001", "ERROR", "DRC", "IEC 81346-1", tag,
                Text("기능 태그 중복", f"태그 '{tag}'가 {count}번 사용되었습니다. 도면, BOM, PLC 변수가 서로 충돌합니다.", "기능 유닛마다 고유한 태그(예: CONV_01, CONV_02)를 사용하세요."),
                Text("Duplicate unit tag", f"Tag '{tag}' is used {count} times. Drawings, BOM and PLC variables would collide.", "Give every unit its own tag, for example CONV_01 and CONV_02."),
            )
    # Loads with several units get numbered names such as CONV_01, which another load may already have as its tag.
    for load in project.loads:
        if load.quantity == 1 and load.load_type not in ("solenoid_group", "sensor_group", "safety_circuit"):
            continue
        own = load.tag.strip().upper()
        taken = [name for name in (f"{own}_{number:02d}" for number in range(1, load.quantity + 1)) if name in tags]
        if taken:
            checks.add(
                "DRC-001", "ERROR", "DRC", "IEC 81346-1", own,
                Text("기능 태그 충돌", f"'{own}'의 {load.quantity}대에는 {own}_01처럼 번호가 붙는데, 다른 부하가 같은 태그를 쓰고 있습니다: {_listed(taken)}", "둘 중 한 부하의 태그를 바꾸세요."),
                Text("Unit tags collide", f"The {load.quantity} units of '{own}' are numbered like {own}_01, and another load already has this tag: {_listed(taken)}", "Rename one of the two loads."),
            )


def _check_safety(checks: _Checks, project: Project) -> None:
    safety = [load for load in project.loads if load.load_type == "safety_circuit"]
    motion = [load for load in project.loads if load.load_type in MOTION_LOADS]
    if motion and not safety:
        checks.add(
            "SAF-001", "ERROR", "SAFETY", "IEC 60204-1 §9.2 / ISO 13850", "PROJECT",
            Text("비상정지 회로 없음", f"모터·서보 부하가 {len(motion)}건 있지만 비상정지 및 안전 회로가 없습니다.", "위험성 평가로 요구 성능 등급(PLr)을 정하고 안전 회로 유닛을 추가하세요."),
            Text("No emergency stop circuit", f"The design has {len(motion)} motor or servo loads but no emergency stop or safety circuit.", "Determine the required performance level (PLr) in the risk assessment and add a safety circuit unit."),
        )
    low = [load for load in safety if load.safety_level in (None, "PLc")]
    if low and any(load.load_type == "servo" for load in motion):
        checks.add(
            "SAF-002", "WARNING", "SAFETY", "ISO 13849-1 / IEC 61800-5-2", low[0].tag,
            Text("서보 축의 안전 등급 확인 필요", "서보 축이 있는 설비에 PLc 이하의 안전 회로가 지정되었습니다.", "위험성 평가에서 PLd 이상이 요구되면 등급을 올리고 이중화 STO를 연결하세요."),
            Text("Check the safety level for the servo axes", "The machine has servo axes but its safety circuit is rated PLc or lower.", "If the risk assessment asks for PLd or higher, raise the level and wire the dual-channel STO inputs."),
        )


def _check_safety_scope(checks: _Checks, calcs: list[LoadCalculationResult]) -> None:
    """The safety contactors disconnect the input of a drive, whose DC link still holds energy."""
    drives = [calc for calc in calcs if calc.load_type in ("motor_inv", "servo") and calc.safety_tags]
    if drives:
        listed, contactors = _listed(calc.tag for calc in drives), _listed(sorted({tag for calc in drives for tag in calc.safety_tags}, key=lambda tag: (len(tag), tag)))
        checks.add(
            "SAF-004", "WARNING", "SAFETY", "IEC 60204-1 §9.2.2 / IEC 61800-5-2", _listed((calc.tag for calc in drives), 4),
            Text("드라이브의 STO 배선 확인", f"안전 접촉기 {contactors}은(는) {listed}의 입력 전원을 끊습니다. 드라이브 내부에 남은 에너지로 축이 잠시 더 움직일 수 있고, 도면에는 STO 배선이 없습니다.", "안전 릴레이 출력을 드라이브의 STO 입력에 이중으로 배선하고, 정지 시간을 위험성 평가에 반영하세요."),
            Text("Check the STO wiring of the drives", f"The safety contactors {contactors} disconnect the input of {listed}. The energy left in a drive can still move the axis for a moment, and the drawings do not show STO wiring.", "Wire the outputs of the safety relay to both STO inputs of the drives, and include the stopping time in the risk assessment."),
        )


def _check_safety_level(checks: _Checks, project: Project) -> None:
    circuits = [load for load in project.loads if load.load_type == "safety_circuit"]
    if circuits:
        levels = ", ".join(sorted({load.safety_level or "PLd" for load in circuits}))
        checks.add(
            "SAF-003", "INFO", "SAFETY", "ISO 13849-1 / ISO 13849-2", circuits[0].tag,
            Text(f"달성 성능 등급({levels})은 별도 검증 필요", "목표 등급에 맞는 회로 구성을 제안할 뿐, MTTFd, DCavg, CCF로 달성 등급을 계산하지 않습니다.", "위험성 평가로 요구 등급을 정하고 SISTEMA 같은 도구로 안전 기능마다 계산하세요."),
            Text(f"The achieved performance level ({levels}) needs its own proof", "The circuit follows the target level, but the level is not calculated from MTTFd, DCavg and CCF.", "Set the required level with a risk assessment and calculate each safety function, for example with SISTEMA."),
        )


MAIN_CABLE_DROP_PCT = 2.0


def _check_supply(checks: _Checks, project: Project, summary: PowerSummary) -> None:
    supply_v, supply_phases = POWER_SYSTEM_SPECS[project.settings.power_system]
    available = [supply_v] + ([SECONDARY_V] if supply_v >= 380 else [])
    for load in project.loads:
        if load.load_type not in POWER_LOADS:
            continue
        if not any(voltage_matches(volts, (load.voltage, load.voltage)) for volts in available):
            listed = ", ".join(f"{volts} V" for volts in available)
            checks.add(
                "ERC-008", "ERROR", "ERC", "IEC 60204-1 §4.3", load.tag,
                Text("부하 전압과 공급 전압 불일치", f"{load.name}의 전압은 {load.voltage} V이지만 이 제어반에서 쓸 수 있는 전압은 {listed}입니다.", "부하 전압 또는 주전원 방식을 고치거나 해당 전압의 변압기를 추가하세요."),
                Text("Load voltage is not available", f"{load.name} needs {load.voltage} V, but this panel provides {listed}.", "Correct the load voltage or the supply system, or add a transformer for this voltage."),
            )
        elif supply_phases == 1 and load.phases == 3:
            checks.add(
                "ERC-008", "ERROR", "ERC", "IEC 60204-1 §4.3", load.tag,
                Text("단상 전원에 3상 부하", f"{load.name}은(는) 3상 부하이지만 주전원은 단상입니다.", "3상 전원으로 바꾸거나 부하의 입력을 단상으로 지정하세요."),
                Text("Three-phase load on a one-phase supply", f"{load.name} is a three-phase load but the supply has one phase.", "Use a three-phase supply or set the load input to one phase."),
            )
        if load.load_type == "servo" and load.phases == 1 and load.power_kw >= 1.0:
            checks.add(
                "ERC-014", "WARNING", "ERC", "Drive data sheet", load.tag,
                Text("단상 입력 서보의 출력 확인", f"{load.name}({load.power_kw:g} kW)은(는) 단상 입력입니다. 이 용량의 서보 드라이브는 단상에서 출력이 줄거나 3상만 허용하는 경우가 많습니다.", "드라이브 자료에서 단상 입력 시 정격을 확인하거나 3상 입력으로 바꾸세요."),
                Text("Servo drive on one phase", f"{load.name} ({load.power_kw:g} kW) has a one-phase input. Many servo drives of this size deliver less on one phase or need three phases.", "Check the rating for one-phase input in the drive manual, or use a three-phase input."),
            )
    if summary.main_breaker_rating_a < summary.total_demand_current_a * 1.15:
        checks.add(
            "ERC-002", "ERROR", "ERC", "IEC 60204-1 §7.2", "-Q0",
            Text("주 차단기 여유 부족", f"수용 전류 {summary.total_demand_current_a} A에 비해 주 차단기 {summary.main_breaker_rating_a} A의 여유가 15% 미만입니다.", "더 큰 정격을 선택하거나 부하를 나누세요."),
            Text("Main breaker margin too small", f"The main breaker ({summary.main_breaker_rating_a} A) is less than 15% above the demand current of {summary.total_demand_current_a} A.", "Choose a higher rating or split the loads."),
        )
    if not summary.feeder_sq_assumed:
        size = wire_label(summary.main_wire_sq, summary.main_wire_parallel)
        if summary.main_wire_ampacity_a < summary.main_breaker_rating_a:
            checks.add(
                "ERC-015", "ERROR", "ERC", "IEC 60364-4-43 §433.1", "-Q0",
                Text("기존 인입 케이블이 주 차단기로 보호되지 않음", f"인입 케이블 {size}의 허용전류 약 {summary.main_wire_ampacity_a:g} A가 주 차단기 정격 {summary.main_breaker_rating_a:g} A보다 작습니다(상당 도체 1가닥, 덕트 배선 기준).", "인입 케이블을 굵은 것으로 바꾸거나 부하를 줄이세요. 상당 여러 가닥이거나 허용전류가 더 큰 배선 방식이면 케이블 자료로 확인하세요."),
                Text("The main breaker does not protect the existing incoming cable", f"The incoming cable of {size} may carry about {summary.main_wire_ampacity_a:g} A (one conductor per phase in a duct), less than the {summary.main_breaker_rating_a:g} A of the main breaker.", "Use a larger incoming cable or reduce the load. With several conductors per phase or another installation method, check the cable data."),
            )
        if summary.main_wire_voltage_drop_pct > MAIN_CABLE_DROP_PCT:
            checks.add(
                "ERC-016", "WARNING", "ERC", "IEC 60364-5-52 / KEC 232", "-Q0",
                Text("인입 케이블의 전압강하가 큼", f"인입 케이블 {size}의 전압강하가 {summary.main_wire_voltage_drop_pct:g}%입니다. 분기 회로까지 합하면 허용값을 넘을 수 있어 인입에는 {MAIN_CABLE_DROP_PCT:g}%까지를 기준으로 합니다.", "인입 케이블을 굵게 하거나 전원에서 부하까지의 전체 전압강하를 확인하세요."),
                Text("High voltage drop in the incoming cable", f"The drop in the incoming cable of {size} is {summary.main_wire_voltage_drop_pct:g}%. This design keeps it to {MAIN_CABLE_DROP_PCT:g}%, because the branch circuits add their own.", "Use a larger incoming cable, or check the total drop from the supply to the loads."),
            )
    if summary.smps_capacity_a and summary.total_dc24v_current_a > summary.smps_capacity_a * 0.85:
        used = summary.total_dc24v_current_a / summary.smps_capacity_a * 100.0
        checks.add(
            "ERC-003", "WARNING", "ERC", "IEC 60204-1 §7.2", "-G1",
            Text("DC 24V 전원 부하율 85% 초과", f"DC 24V 전원장치({summary.smps_selected_part})의 부하율이 {used:.0f}%입니다.", "용량을 늘리거나 DC 24V 회로를 나누세요."),
            Text("DC 24 V supply loaded above 85%", f"The DC 24 V supply ({summary.smps_selected_part}) is loaded to {used:.0f}%.", "Use a larger supply or split the DC 24 V circuits."),
        )


def _check_circuits(checks: _Checks, project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult]) -> None:
    for part in summary.unresolved_parts:
        name_ko, name_en = _ITEM_NAMES[part.item]
        advice_ko, advice_en = _ITEM_ADVICE.get(part.item, _DEFAULT_ADVICE)
        checks.add(
            "ERC-007", "ERROR", "ERC", "PanelCraft catalog", part.target_tag,
            Text(f"{name_ko} 미선정", f"조건을 만족하는 {name_ko}이(가) 카탈로그에 없습니다: {part.required}.", advice_ko),
            Text(f"No {name_en} selected", f"The catalog has no {name_en} for this requirement: {part.required}.", advice_en),
        )
    for calc in calcs:
        limit = 3.0 if calc.load_type in POWER_LOADS else 5.0
        size = wire_label(calc.wire_sq, calc.wire_parallel)
        if calc.voltage_drop_pct > limit:
            checks.add(
                "ERC-001", "ERROR", "ERC", "IEC 60364-5-52 / KEC 232", calc.tag,
                Text("허용 전압강하 초과", f"{calc.name}({size})의 전압강하가 {calc.voltage_drop_pct}%로 기준 {limit:g}%를 넘습니다.", "전선을 굵게 하거나 케이블 길이를 줄이세요."),
                Text("Voltage drop too high", f"The drop to {calc.name} ({size}) is {calc.voltage_drop_pct}%, above the limit of {limit:g}%.", "Use a larger conductor or a shorter cable."),
            )
        # Direct-on-line motors have an overload relay, so only the other circuits rely on In <= Iz.
        if calc.wire_ampacity_a and calc.load_type != "motor_dol" and calc.breaker_rating_a > calc.wire_ampacity_a:
            checks.add(
                "ERC-009", "ERROR", "ERC", "IEC 60364-4-43 §433", calc.tag,
                Text("전선 과부하 보호 불충분", f"차단기 {calc.breaker_rating_a} A가 전선 허용전류 {calc.wire_ampacity_a} A보다 큽니다.", "전선을 굵게 하거나 차단기 정격을 낮추세요."),
                Text("Cable not protected against overload", f"The breaker ({calc.breaker_rating_a} A) exceeds the cable's permissible current of {calc.wire_ampacity_a} A.", "Use a larger conductor or a lower breaker rating."),
            )


# What switches the coil of a contactor, and the 24 V DC its contact can make: Korean and English name, ampere
_COIL_SWITCHES: dict[str, tuple[str, str, float]] = {
    "safety_circuit": ("안전 릴레이", "safety relay", 5.0),
    "motor_dol": ("중간 릴레이", "interposing relay", 10.0),
    "heater": ("온도조절기", "temperature controller", 3.0),
}


def _check_coils(checks: _Checks, calcs: list[LoadCalculationResult]) -> None:
    for calc in calcs:
        name_ko, name_en, limit = _COIL_SWITCHES.get(calc.load_type, ("", "", math.inf))
        if calc.coil_pull_in_a > limit:
            checks.add(
                "ERC-012", "WARNING", "ERC", "IEC 60947-5-1", calc.tag,
                Text("접촉기 코일 투입 전류가 접점 용량보다 큼", f"{calc.contactor_part} 코일은 투입할 때 {calc.coil_pull_in_a:g} A(DC 24 V)를 쓰지만 {name_ko} 접점은 약 {limit:g} A까지 투입할 수 있습니다.", "전자식 코일의 접촉기를 쓰거나 보조 접촉기를 거쳐 구동하세요. 안전 회로에서는 보조 접촉기도 이중화하고 감시해야 합니다."),
                Text("Contactor coil exceeds the contact rating", f"The coil of {calc.contactor_part} takes {calc.coil_pull_in_a:g} A (24 V DC) while it closes. The contact of the {name_en} can make about {limit:g} A.", "Use a contactor with an electronic coil, or switch it through an auxiliary contactor. In a safety circuit this one must be redundant and monitored as well."),
            )


MAGNETIC_TRIP = 10  # times the rated current, typical for thermal-magnetic breakers
SMALLEST_MCB_ICU_KA = 4.5  # miniature breakers for distribution boards have at least this much


def _check_fault_level(checks: _Checks, project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult]) -> None:
    standard = "IEC 60909-0 / IEC 60947-2"

    def breaking(tag: str, part: str, icu_ka: float, fault_ka: float) -> None:
        if icu_ka >= fault_ka or part.startswith(NOT_SELECTED):
            return
        if icu_ka == 0:
            checks.add(
                "ERC-005", "WARNING", "ERC", standard, tag,
                Text("차단용량 확인 필요", f"{part}의 차단용량(Icu)을 알 수 없습니다. 이 지점의 예상 단락전류는 {fault_ka} kA입니다.", "데이터시트를 확인하고 사내 카탈로그의 사양에 'Icu 36kA'처럼 적으세요."),
                Text("Breaking capacity unknown", f"The breaking capacity (Icu) of {part} is not known. The prospective fault current here is {fault_ka} kA.", "Check the data sheet and state it in the company catalog, for example 'Icu 36kA'."),
            )
            return
        checks.add(
            "ERC-005", "ERROR", "ERC", standard, tag,
            Text("차단용량 부족", f"예상 단락전류 {fault_ka} kA가 {part}의 Icu {icu_ka} kA를 넘습니다.", "차단용량이 더 큰 차단기를 쓰거나 제조사가 인증한 백업 보호 조합을 적용하세요."),
            Text("Breaking capacity too low", f"The prospective fault current of {fault_ka} kA exceeds the Icu of {part} ({icu_ka} kA).", "Use a breaker with a higher breaking capacity or a back-up combination certified by the vendor."),
        )

    breaking("-Q0", summary.main_breaker_part, summary.main_breaker_icu_ka, summary.ik3_main_ka)
    for circuit in summary.supply_circuits:
        if circuit.breaker_icu_ka or circuit.fault_ka > SMALLEST_MCB_ICU_KA:
            breaking(circuit.breaker_tag, circuit.breaker_part, circuit.breaker_icu_ka, circuit.fault_ka)
    if summary.feeder_sq_assumed:
        mains = [("-Q0", summary.main_breaker_icu_ka)]
        mains += [(c.breaker_tag, c.breaker_icu_ka) for c in summary.supply_circuits if c.source_tag == "-Q0"]
        mains += [(c.breaker_tag, c.breaker_icu_ka) for c in calcs if c.load_type in POWER_LOADS and c.source_tag == "-Q0"]
        weak = [(tag, icu_ka) for tag, icu_ka in mains if summary.ik3_main_ka <= icu_ka < summary.ik3_without_feeder_ka]
        if weak:
            listed, lowest = _listed((tag for tag, _ in weak), 6), min(icu_ka for _, icu_ka in weak)
            checks.add(
                "ERC-013", "WARNING", "ERC", "IEC 60909-0", _listed((tag for tag, _ in weak), 4),
                Text("간선 굵기에 따라 단락전류가 커질 수 있음", f"간선을 {summary.feeder_sq_mm2:g} SQ로 보고 {summary.ik3_main_ka:g} kA로 계산했습니다. 실제 간선이 더 굵으면 최대 {summary.ik3_without_feeder_ka:g} kA까지 커져 {listed}의 Icu(최소 {lowest:g} kA)를 넘을 수 있습니다.", "프로젝트 설정에 실제 간선 굵기를 입력하세요."),
                Text("The fault current depends on the incoming cable", f"The {summary.ik3_main_ka:g} kA are based on an incoming cable of {summary.feeder_sq_mm2:g} mm². With a larger cable it can reach {summary.ik3_without_feeder_ka:g} kA, above the Icu of {listed} (lowest: {lowest:g} kA).", "Enter the cross-section of the real incoming cable in the project settings."),
            )
    for upstream in dict.fromkeys(b.upstream_tag for b in summary.selectivity_checks):
        poor = [b for b in summary.selectivity_checks if b.upstream_tag == upstream and b.coordination_status == "NON_SELECTIVE"]
        if poor:
            tags, rating = _listed(f"{b.tag} ({b.downstream_rating_a:g} A)" for b in poor), poor[0].upstream_rating_a
            checks.add(
                "ERC-006", "WARNING", "ERC", "IEC 60364-5-53 §536", _listed((b.tag for b in poor), 4),
                Text("상위·분기 차단기 선택성 부족", f"{upstream}({rating:g} A)의 정격이 분기 차단기의 1.6배보다 작습니다: {tags}. 분기 사고에 {upstream}도 함께 트립할 수 있습니다.", "차단기 정격이나 지연 트립을 조정하고 제조사 선택성 표를 확인하세요."),
                Text("Poor selectivity", f"{upstream} ({rating:g} A) is less than 1.6 times as large as these branch breakers: {tags}. A branch fault may trip {upstream} as well.", "Adjust the ratings or the trip delay, and check the vendor's selectivity table."),
            )
    for branch in summary.selectivity_checks:
        breaking(branch.tag, branch.downstream_part, branch.downstream_icu_ka, branch.ik3_branch_ka)
        if branch.ik1_end_a is not None and branch.ik1_end_a < MAGNETIC_TRIP * branch.downstream_rating_a:
            trip = f"{MAGNETIC_TRIP * branch.downstream_rating_a:g}"
            checks.add(
                "ERC-010", "WARNING", "SAFETY", "IEC 60364-4-41 §411.3.2 / IEC 60204-1 §18.2", branch.tag,
                Text("지락 시 순시 차단이 보장되지 않음", f"부하 측 최소 지락전류 약 {branch.ik1_end_a:.0f} A가 차단기 순시 동작 추정값 {trip} A(10 × In)보다 작습니다.", "전선을 굵게 하거나 누전차단기를 적용하고, 실제 트립 곡선으로 차단 시간을 확인하세요."),
                Text("Instant disconnection of an earth fault is not certain", f"The lowest earth fault current at the load is about {branch.ik1_end_a:.0f} A, below the estimated magnetic trip of the breaker at {trip} A (10 × In).", "Use a larger conductor or a residual current device, and check the disconnection time with the real trip curve."),
            )
    # Adiabatic check with a trip after 10 ms that does not limit the current, k = 115 (copper, PVC).
    area = {calc.tag: calc.wire_sq * calc.wire_parallel for calc in calcs}
    thin = [b.tag for b in summary.selectivity_checks if b.ik3_branch_ka * 1000.0 * math.sqrt(0.01) / 115.0 > area.get(b.tag, math.inf)]
    fault_ka = {b.upstream_tag: b.ik3_branch_ka for b in summary.selectivity_checks}
    thin += [
        g.switch_tags[0] for g in summary.safety_groups
        if fault_ka.get("-QT2" if g.source_tag == "-T1" else "-Q0", 0.0) * 1000.0 * math.sqrt(0.01) / 115.0 > g.wire_sq * g.wire_parallel
    ]
    if thin:
        checks.add(
            "ERC-011", "INFO", "ERC", "IEC 60364-4-43 §434.5.2", _listed(thin, 4),
            Text(f"전선 단락 내량 확인 필요: 회로 {len(thin)}개", f"차단기가 전류를 제한하지 않고 10 ms에 끊는다고 가정하면 전선이 가늡니다: {_listed(thin)}", "차단기 제조사의 I²t 곡선이 전선의 k²S² 이하인지 확인하세요."),
            Text(f"Check the short-circuit rating of the conductors in {len(thin)} circuits", f"They are too thin for a breaker that trips after 10 ms without limiting the current: {_listed(thin)}", "Check that the I²t curve of the breaker stays below k²S² of the conductor."),
        )
    if project.settings.standard_profile == "UL 508A":
        sccr = f"{summary.panel_sccr_ka:g} kA"
        if summary.panel_sccr_ka < summary.ik3_main_ka:
            checks.add(
                "UL-002", "ERROR", "ERC", "UL 508A Supplement SB / NEC 409.22", "=A1+P1",
                Text("SCCR이 설치점 단락전류보다 작음", f"제어반 SCCR {sccr}이(가) 예상 단락전류 {summary.ik3_main_ka:g} kA보다 작습니다.", "시험된 고 SCCR 조합이나 한류 퓨즈를 적용하고 그 값을 프로젝트 설정의 SCCR에 입력하거나, 전원 측 단락전류를 낮추세요."),
                Text("SCCR below the available fault current", f"The panel SCCR of {sccr} is below the prospective fault current of {summary.ik3_main_ka:g} kA.", "Use a tested high-SCCR combination or current-limiting fuses and enter its value as SCCR in the project settings, or reduce the fault current of the supply."),
            )
        if project.settings.declared_sccr_ka is None:
            checks.add(
                "UL-001", "WARNING", "ERC", "UL 508A Supplement SB", "=A1+P1",
                Text("SCCR 별도 평가 필요", f"표시된 {sccr}은(는) 표 SB4.1의 기본값과 차단기 정격 중 작은 값입니다. 각 부품에 표시된 SCCR은 반영되지 않았습니다.", "UL 508A SB4 절차로 제어반 SCCR을 평가하고 그 값을 프로젝트 설정에 입력하세요."),
                Text("SCCR needs a separate evaluation", f"The {sccr} shown is the lower one of the default in Table SB4.1 and the breaker ratings. SCCR markings of the components are not included.", "Evaluate the panel SCCR with the UL 508A SB4 procedure and enter it in the project settings."),
            )


def _check_plc(checks: _Checks, project: Project, modules: list[PlcModule], channels: list[PlcChannel]) -> None:
    duplicates = [address for address, count in Counter(ch.plc_address for ch in channels).items() if count > 1]
    if duplicates:
        listed = ", ".join(duplicates[:5])
        checks.add(
            "ERC-004", "ERROR", "ERC", "IEC 61131-3", "PLC",
            Text("PLC 주소 중복", f"같은 주소가 두 번 이상 할당되었습니다: {listed}", "I/O 구성을 다시 확인하세요."),
            Text("Duplicate PLC addresses", f"Addresses assigned more than once: {listed}", "Check the I/O configuration."),
        )
    plan = plan_rack(project.settings.plc_vendor, modules)
    if plan.extension_bases or plan.check_backplane_power:
        count = sum(1 for module in modules if module.channels)
        checks.add(
            "DRC-003", "INFO", "DRC", "PLC system manual", "-A1",
            Text("PLC 랙의 전원 용량 확인", f"I/O 모듈이 {count}대입니다. 백플레인 소비 전력과 증설 케이블 길이는 계산하지 않습니다.", "제조사의 구성 도구로 랙별 공급 전력을 확인하고 필요하면 시스템 전원을 추가하세요."),
            Text("Check the power budget of the PLC racks", f"There are {count} I/O modules. The backplane power and the length of the extension cables are not calculated.", "Check the power budget of every rack with the manufacturer's configuration tool and add a system power supply if needed."),
        )
    # The spare ratio applies to all points of one type, not to every single module.
    for io_type in ("DI", "DO", "AI", "AO"):
        size = sum(m.channels for m in modules if m.module_type == io_type)
        used = sum(m.used_channels for m in modules if m.module_type == io_type)
        if used and size < used * (1.0 + project.settings.io_spare_ratio):
            checks.add(
                "DRC-002", "WARNING", "DRC", "Project spare ratio", f"PLC {io_type}",
                Text(f"{io_type} 예비점 부족", f"{io_type} {size}점 중 {used}점을 사용합니다.", "모듈을 추가하세요."),
                Text(f"Not enough spare {io_type} points", f"{used} of {size} {io_type} points are used.", "Add a module."),
            )


def _check_thermal(checks: _Checks, project: Project, summary: PowerSummary) -> None:
    thermal = summary.thermal_analysis
    if thermal is None or thermal.cooling_mode == "NATURAL":
        return
    limit = project.settings.max_internal_temp_c
    capacity = f"{thermal.recommended_cooling_part} × {thermal.cooling_units}, {thermal.recommended_cooling_capacity_w} W"
    if not thermal.cooling_sufficient:
        checks.add(
            "THM-002", "ERROR", "THERMAL", "IEC 60890 / IEC 61439-1", "=A1+P1",
            Text("냉각 용량 부족", f"발열 {summary.total_heat_loss_w} W를 제거할 수 없습니다. {capacity}를 적용해도 내부 온도는 {thermal.predicted_cooled_temp_c} °C로 한계 {limit:g} °C를 넘습니다.", "드라이브를 별도 외함으로 옮기거나 외부 방열형 드라이브, 수냉식 냉각을 검토하세요."),
            Text("Not enough cooling", f"The heat loss of {summary.total_heat_loss_w} W cannot be removed. With {capacity} the panel still reaches {thermal.predicted_cooled_temp_c} °C, above the limit of {limit:g} °C.", "Move drives to another enclosure, or use drives with external heat sinks or water cooling."),
        )
        return
    checks.add(
        "THM-001", "WARNING" if thermal.cooling_mode == "PANEL_AC" else "INFO", "THERMAL", "IEC 60890 / IEC 61439-1", "=A1+P1",
        Text("강제 냉각 필요", f"냉각이 없으면 내부 온도가 {thermal.predicted_uncooled_temp_c} °C까지 올라 한계 {limit:g} °C를 넘습니다. {capacity} 적용 시 예상 온도는 {thermal.predicted_cooled_temp_c} °C입니다.", "공기 흐름을 막지 말고 드라이브 위아래 100 mm를 비워 두세요."),
        Text("Active cooling required", f"Without cooling the panel reaches {thermal.predicted_uncooled_temp_c} °C, above the limit of {limit:g} °C. With {capacity} it is expected to stay at {thermal.predicted_cooled_temp_c} °C.", "Keep the air path clear and leave 100 mm above and below the drives."),
    )


def _advise(checks: _Checks, project: Project) -> None:
    for load in project.loads:
        if load.load_type == "solenoid_group" and not load.has_surge_suppressor:
            checks.add(
                "AI-KB-101", "WARNING", "AI_REVIEW", "IEC 60204-1 §4.4.2 (EMC)", load.tag,
                Text("솔레노이드 서지 억제기 없음", f"{load.name}({load.quantity}개)에 서지 억제기가 없습니다. 코일을 끌 때 생기는 과전압이 PLC 출력 트랜지스터를 손상시킬 수 있습니다.", "코일마다 플라이백 다이오드나 바리스터를 적용하세요."),
                Text("Solenoids without surge suppression", f"{load.name} ({load.quantity} valves) has no surge suppressors. The voltage spike at switch-off can damage PLC transistor outputs.", "Fit a flyback diode or varistor to every coil."),
            )
        if load.load_type == "motor_inv" and not load.has_emi_filter:
            checks.add(
                "AI-KB-102", "WARNING", "AI_REVIEW", "IEC 61800-3", load.tag,
                Text("인버터 입력 EMI 필터 없음", f"{load.name}에 EMI 필터가 없습니다. 아날로그 센서와 엔코더 신호에 노이즈가 들어갈 수 있습니다.", "입력 EMI 필터를 추가하고 동력선과 신호선을 분리하세요."),
                Text("Inverter without EMI filter", f"{load.name} has no EMI filter. Interference may reach analog sensors and encoder signals.", "Add an input EMI filter and keep power and signal cables apart."),
            )
        if load.load_type == "motor_dol" and load.power_kw > 11.0:
            checks.add(
                "AI-KB-103", "WARNING", "AI_REVIEW", "IEC 60364-5-52 §525", load.tag,
                Text("대용량 모터 직입 기동", f"{load.name}({load.power_kw:g} kW)을 직입 기동하면 정격의 약 6배 전류가 흐릅니다.", "소프트 스타터, 인버터 또는 Y-Δ 기동을 검토하세요."),
                Text("Large motor started direct on line", f"{load.name} ({load.power_kw:g} kW) draws about six times its rated current when started direct on line.", "Consider a soft starter, an inverter or star-delta starting."),
            )


def _check_layout(checks: _Checks, issues: list[LayoutIssue]) -> None:
    titles = {
        "LAY-001": ("중판 부품 겹침", "Components overlap"),
        "LAY-002": ("중판 범위 초과", "Component beyond the plate"),
        "LAY-003": ("방열 간격 부족", "Cooling clearance too small"),
        "LAY-004": ("중판 공간 부족", "Not enough space on the plate"),
        "LAY-005": ("외함 이음부에 걸친 부품", "Component across a bay joint"),
    }
    for issue in issues:
        title_ko, title_en = titles[issue.code]
        overflow = issue.code == "LAY-004"
        ko, en = "부하를 두 개 이상의 제어반으로 나누세요.", "Divide the loads between two or more panels."
        if any(tag.startswith("-A1.") for tag in issue.targets):
            ko, en = "PLC 랙은 한 면의 중판에 이어서 설치해야 합니다. I/O 일부를 원격 I/O로 옮기거나 제어반을 나누세요.", "A PLC rack has to stay on one mounting plate. Move some of the I/O to a remote station, or divide the panel."
        checks.add(
            issue.code, issue.severity, "DRC", "Mounting plate layout", ", ".join(issue.targets[:6]),
            Text(title_ko, issue.message_ko, ko if overflow else "2D 배치도에서 위치를 옮기거나 자동 배치로 되돌리세요."),
            Text(title_en, issue.message, en if overflow else "Move the component in the 2D layout or restore the automatic layout."),
        )


def run_design_verification(
    project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule], plc_channels: list[PlcChannel], layout_issues: list[LayoutIssue], bom: list[BomItem],
) -> list[RuleCheckItem]:
    checks = _Checks()
    _check_inputs(checks, project)
    _check_layout(checks, layout_issues)
    _check_tags(checks, project)
    _check_safety(checks, project)
    _check_safety_scope(checks, calcs)
    _check_safety_level(checks, project)
    _check_supply(checks, project, summary)
    _check_circuits(checks, project, summary, calcs)
    _check_coils(checks, calcs)
    _check_fault_level(checks, project, summary, calcs)
    _check_plc(checks, project, plc_modules, plc_channels)
    _check_thermal(checks, project, summary)
    _check_parts(checks, bom)
    _advise(checks, project)
    severity_order = {"ERROR": 0, "WARNING": 1, "INFO": 2}
    checks.items.sort(key=lambda item: severity_order[item.severity])
    if not any(item.severity == "ERROR" for item in checks.items):
        counts = f"{len(calcs)} / {len(plc_channels)}"
        checks.add(
            "ERC-PASS", "INFO", "ERC", project.settings.standard_profile, "SYSTEM",
            Text("자동 점검 오류 없음", f"기능 유닛 / PLC I/O {counts}건을 점검했고 오류가 없습니다.", "제작 전에 자격을 갖춘 기술자가 계산값과 부품 번호를 확인해야 합니다."),
            Text("No errors in the automatic checks", f"Units / PLC I/O checked: {counts}. No errors were found.", "A qualified engineer must confirm the calculations and part numbers before the panel is built."),
        )
    return checks.items
