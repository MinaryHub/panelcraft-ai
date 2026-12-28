"""Deterministic ERC/DRC validation engine + Knowledge-Base AI Design Reviewer."""

from __future__ import annotations

import math
from collections import Counter

from backend.engine.plc_rack import plan_rack
from backend.models import (
    BomItem,
    LoadCalculationResult,
    PlcChannel,
    PlcModule,
    PowerSummary,
    Project,
    RuleCheckItem,
)


def run_design_verification(
    project: Project,
    summary: PowerSummary,
    calcs: list[LoadCalculationResult],
    plc_modules: list[PlcModule],
    plc_channels: list[PlcChannel],
    bom: list[BomItem] | None = None,
) -> list[RuleCheckItem]:
    """Execute deterministic ERC/DRC checks followed by knowledge-base design reviews."""
    checks: list[RuleCheckItem] = []
    checks += _check_inputs(project, summary)
    checks += _check_selection(summary)
    checks += _check_protection(project, summary, calcs)
    checks += _check_procurement(bom or [])

    # 1. Duplicate Functional Unit Tags (DRC-001)
    tag_counts = Counter(l.tag.strip().upper() for l in project.loads)
    for tag, count in tag_counts.items():
        if count > 1:
            checks.append(
                RuleCheckItem(
                    rule_id="DRC-001",
                    severity="ERROR",
                    category="DRC",
                    standard_ref="IEC 81346-1",
                    target_tag=tag,
                    title="기기 기능 태그(Tag) 중복",
                    detail=f"태그 '{tag}'가 {count}회 중복 정의되었습니다. 도면·BOM·PLC 주소 충돌을 유발합니다.",
                    recommendation="각 기능 유닛에 고유한 태그(예: CONV_01, CONV_02)를 부여하세요.",
                )
            )

    # 2. Safety Circuit Presence & PL Adequacy (SAF-001)
    safety_loads = [l for l in project.loads if l.load_type == "safety_circuit"]
    motion_loads = [l for l in project.loads if l.load_type in ("motor_dol", "motor_inv", "servo")]
    if motion_loads and not safety_loads:
        checks.append(
            RuleCheckItem(
                rule_id="SAF-001",
                severity="ERROR",
                category="SAFETY",
                standard_ref="IEC 60204-1 §9.2.5.4 / ISO 13849-1",
                target_tag="PROJECT",
                title="비상정지 및 안전 회로 누락",
                detail=f"동력/모션 부하가 {len(motion_loads)}건 있으나 비상정지(E-Stop) 및 안전 릴레이 회로가 정의되지 않았습니다.",
                recommendation="최소 PLd 등급 이상의 이중화 안전 회로(safety_circuit) 유닛을 추가하세요.",
            )
        )
    elif safety_loads and any((l.safety_level or "PLc") == "PLc" for l in safety_loads) and any(l.load_type == "servo" for l in motion_loads):
        checks.append(
            RuleCheckItem(
                rule_id="SAF-002",
                severity="WARNING",
                category="SAFETY",
                standard_ref="ISO 13849-1 / IEC 61800-5-2",
                target_tag=safety_loads[0].tag,
                title="서보 모션 축 대비 안전 등급(PLc) 검토 필요",
                detail="서보 모션 축이 포함된 설비에 PLc 등급이 설정되었습니다. 고속/협동 위험 구간은 PLd 이상 이중화(STO)가 권장됩니다.",
                recommendation="안전 등급을 PLd 또는 PLe로 상향하고 서보 STO 이중화 입력을 연결하세요.",
            )
        )

    # 3. Voltage Drop Check (ERC-001)
    for c in calcs:
        limit = 3.0 if c.load_type in ("motor_dol", "motor_inv", "servo", "heater") else 5.0
        if c.voltage_drop_pct > limit:
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-001",
                    severity="ERROR",
                    category="ERC",
                    standard_ref="IEC 60364-5-52 / KEC 232",
                    target_tag=c.tag,
                    title="허용 전압강하 기준 초과",
                    detail=f"{c.name}({c.tag}) 회로의 전압강하가 {c.voltage_drop_pct}%로 허용 기준({limit}%)을 초과합니다.",
                    recommendation=f"현재 전선({c.wire_sq} SQ)을 한 단계 이상 상향하거나 케이블 길이를 단축하세요.",
                )
            )

    # 4. Main Breaker Margin Check (ERC-002)
    unselected = {(i.tag, i.category) for i in summary.selection_issues}
    if summary.main_breaker_rating_a < summary.total_demand_current_a * 1.15:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-002",
                severity="ERROR",
                category="ERC",
                standard_ref="IEC 60204-1 §7.2",
                target_tag="-Q0",
                title="주 차단기 정격 여유율 부족",
                detail=f"수용 전류({summary.total_demand_current_a}A) 대비 주 차단기({summary.main_breaker_rating_a}AT) 여유가 15% 미만입니다.",
                recommendation="차단기 프레임을 상위 정격으로 변경하거나 분기 부하를 2개 제어반으로 분산하세요.",
            )
        )

    # 5. SMPS Load Utilization Check (ERC-003)
    smps_util = (summary.total_dc24v_current_a / max(summary.smps_capacity_a, 0.1)) * 100.0
    if smps_util > 85.0 and ("-G1", "SMPS") not in unselected:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-003",
                severity="ERROR" if smps_util > 100.0 else "WARNING",
                category="ERC",
                standard_ref="IEC 60204-1 §9.1",
                target_tag="-G1",
                title="DC 24V SMPS 과부하 (100% 초과)" if smps_util > 100.0 else "DC 24V SMPS 부하율 85% 초과",
                detail=f"선정된 SMPS({summary.smps_selected_part}, {summary.smps_capacity_a}A)의 부하율이 {smps_util:.1f}%입니다.",
                recommendation="장기 신뢰성 및 돌입전류 여유 확보를 위해 상위 용량 SMPS 또는 2대 병렬/분리 구성을 권장합니다.",
            )
        )

    # 6. PLC Address Uniqueness & Spare Ratio Check (ERC-004)
    addr_counts = Counter(ch.plc_address for ch in plc_channels)
    dup_addrs = [a for a, cnt in addr_counts.items() if cnt > 1]
    if dup_addrs:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-004",
                severity="ERROR",
                category="ERC",
                standard_ref="IEC 61131-3",
                target_tag="PLC",
                title="PLC I/O 주소 중복 감지",
                detail=f"중복 할당된 PLC 주소가 감지되었습니다: {', '.join(dup_addrs[:5])}",
                recommendation="I/O 모듈 자동 재할당을 실행하세요.",
            )
        )

    io_modules = [m for m in plc_modules if m.channels > 0]
    rack = plan_rack(project.settings.plc_vendor, plc_modules)
    if not rack.fits:
        checks.append(
            RuleCheckItem(
                rule_id="DRC-004",
                severity="WARNING",
                category="DRC",
                standard_ref=f"{project.settings.plc_vendor} 랙 구성",
                target_tag="PLC",
                title="PLC 증설 베이스 필요",
                detail=f"I/O 모듈 {len(io_modules)}대는 이 도구가 구성할 수 있는 랙을 넘습니다. 나머지 랙·통신 모듈·전원은 BOM에 없습니다.",
                recommendation="증설 랙 또는 리모트 I/O 구성을 정하고 전원 용량과 주소를 제조사 구성 도구로 확인하세요.",
            )
        )

    if rack.fits and (rack.extension_bases or rack.note):
        checks.append(
            RuleCheckItem(
                rule_id="DRC-004",
                severity="INFO",
                category="DRC",
                standard_ref=f"{project.settings.plc_vendor} 랙 구성",
                target_tag="PLC",
                title="PLC 랙 전원 용량 확인",
                detail=rack.note or f"I/O 모듈 {len(io_modules)}대를 기본 베이스와 증설 베이스 {rack.extension_bases}대로 구성했습니다.",
                recommendation="제조사 구성 도구로 베이스별 DC5V(백플레인) 소비전류와 증설 케이블 길이를 확인하세요.",
            )
        )

    # What switches a contactor coil must carry its closing current: contacts of a safety relay about 5 A,
    # an interposing relay 10 A, the output of a temperature controller 3 A (24 V DC).
    for c in calcs:
        limit, switch = {"safety_circuit": (5.0, "안전 릴레이 접점"), "motor_dol": (10.0, "중간 릴레이 접점"), "heater": (3.0, "온도조절기 출력 접점")}.get(c.load_type, (0.0, ""))
        if limit and c.coil_pull_in_a > limit:
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-013",
                    severity="WARNING",
                    category="ERC",
                    standard_ref="IEC 60947-5-1",
                    target_tag=c.tag,
                    title="접촉기 코일 투입 전류가 구동 접점 용량보다 큼",
                    detail=f"{c.contactor_part} 코일은 투입할 때 {c.coil_pull_in_a:.1f}A(DC24V)를 소비해 {switch}(약 {limit:g}A)으로 직접 구동할 수 없습니다.",
                    recommendation="코일을 AC/DC 겸용 전자식으로 바꾸거나 보조 접촉기를 거쳐 구동하고, 안전 회로에서는 보조 접촉기도 이중화·감시하세요.",
                )
            )

    # Breakers of the panel's own supply circuits (transformer, 24 V supply, coolers) on the mains busbar
    for sc in summary.supply_circuits:
        if sc.source_tag == "-Q0" and 0 < sc.breaker_icu_ka < summary.ik3_main_ka:
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-005",
                    severity="ERROR",
                    category="ERC",
                    standard_ref="IEC 60909-0 / IEC 60947-2",
                    target_tag=sc.breaker_tag,
                    title=f"분기 차단기 차단용량 부족 ({sc.breaker_part})",
                    detail=f"{sc.name} 분기점 단락전류 I''k3={summary.ik3_main_ka}kA > 차단기 Icu={sc.breaker_icu_ka}kA.",
                    recommendation="분기 차단기를 상위 차단용량 모델로 교체하거나 상위 차단기와 캐스케이딩 인증 조합을 적용하세요.",
                )
            )

    for io_type in ("DI", "DO", "AI", "AO"):
        mods = [m for m in plc_modules if m.module_type == io_type]
        total = sum(m.channels for m in mods)
        used = sum(m.used_channels for m in mods)
        if used and (total - used) < used * project.settings.io_spare_ratio - 1e-6:
            checks.append(
                RuleCheckItem(
                    rule_id="DRC-002",
                    severity="WARNING",
                    category="DRC",
                    standard_ref="사내 표준 I/O 예비율 기준",
                    target_tag=f"PLC {io_type}",
                    title=f"{io_type} 예비 포인트 부족",
                    detail=f"{io_type} {used}/{total}점 사용, 예비 {total - used}점으로 목표 예비율 {project.settings.io_spare_ratio * 100:.0f}%에 못 미칩니다.",
                    recommendation="현장 증설에 대비해 모듈 추가를 검토하세요.",
                )
            )

    # 7. IEC 60909 Short-Circuit Breaking Capacity Check (ERC-005)
    if (
        summary.main_breaker_icu_ka > 0
        and ("-Q0", "MCCB") not in unselected
        and summary.main_breaker_icu_ka < summary.ik3_main_ka
    ):
        checks.append(
            RuleCheckItem(
                rule_id="ERC-005",
                severity="ERROR",
                category="ERC",
                standard_ref="IEC 60909-0 / IEC 60947-2",
                target_tag="-Q0",
                title="주 차단기 정격차단용량(Icu) 부족 (IEC 60909)",
                detail=f"예상 3상 단락전류 I''k3={summary.ik3_main_ka}kA(피크 {summary.ip_peak_ka}kA)가 주 차단기({summary.main_breaker_part}) Icu={summary.main_breaker_icu_ka}kA를 초과합니다.",
                recommendation="고차단용량(H/L 타입, Icu ≥ 36~50kA) MCCB로 상향하거나 한류형 퓨즈/백업 보호를 적용하세요.",
            )
        )
    for sc in summary.selectivity_checks:
        if (sc.tag, "MCCB") in unselected:
            continue
        if not sc.breaking_ok and sc.downstream_icu_ka > 0:
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-005",
                    severity="ERROR",
                    category="ERC",
                    standard_ref="IEC 60909-0 / IEC 60947-2",
                    target_tag=sc.tag,
                    title=f"분기 차단기 차단용량 부족 ({sc.downstream_part})",
                    detail=f"{sc.name} 분기점 단락전류 I''k3={sc.ik3_branch_ka}kA > 분기 차단기 Icu={sc.downstream_icu_ka}kA.",
                    recommendation="분기 차단기를 상위 차단용량 모델로 교체하거나 상위 차단기와 캐스케이딩 인증 조합을 적용하세요.",
                )
            )
        elif sc.coordination_status == "NON_SELECTIVE":
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-006",
                    severity="WARNING",
                    category="ERC",
                    standard_ref="IEC 60364-5-53 / 보호협조(Selectivity)",
                    target_tag=sc.tag,
                    title="주-분기 차단기 선택적 보호협조(Selectivity) 미흡",
                    detail=f"주 차단기({sc.upstream_rating_a}AT) 대비 분기({sc.downstream_rating_a}AT) 정격비={sc.selectivity_ratio}x (<1.6x). 분기 사고 시 주 차단기 동시 트립 위험이 있습니다.",
                    recommendation="주 차단기 정격 프레임 상향, 전자식 트립(LSIG) 지연 설정, 또는 부하 분산을 검토하세요.",
                )
            )

    # 8. IEC 60890 Thermal Headroom Check (THM-001)
    thm = summary.thermal_analysis
    if thm and thm.predicted_uncooled_temp_c > project.settings.max_internal_temp_c:
        checks.append(
            RuleCheckItem(
                rule_id="THM-001",
                severity=(
                    "ERROR" if thm.predicted_cooled_temp_c > project.settings.max_internal_temp_c
                    else "WARNING" if thm.cooling_mode == "PANEL_AC" else "INFO"
                ),
                category="THERMAL",
                standard_ref="IEC 60890 / IEC 61439-1",
                target_tag="=A1+P1",
                title=f"IEC 60890 열해석: 강제 냉각 필수 ({thm.cooling_mode})",
                detail=(
                    f"유효 방열면적 Ae={thm.effective_surface_m2}m², 자연방열 {thm.natural_dissipation_w}W 대비 총 발열 {summary.total_heat_loss_w}W. "
                    f"미냉각 시 내부온도 {thm.predicted_uncooled_temp_c}°C 예상 → {thm.recommended_cooling_part}({thm.recommended_cooling_capacity_w}W) 적용 시 {thm.predicted_cooled_temp_c}°C 예상."
                ),
                recommendation="선정된 냉각장치(필터팬 또는 Blue e+ 판넬 에어컨)의 흡·배기 동선과 드라이브 상·하 100mm 이격거리를 유지하세요.",
            )
        )
    elif summary.total_heat_loss_w > 500 and project.settings.ambient_temp_c >= 40:
        checks.append(
            RuleCheckItem(
                rule_id="THM-001",
                severity="WARNING",
                category="THERMAL",
                standard_ref="IEC 60890 / IEC 61439-1",
                target_tag="=A1+P1",
                title="고온 환경(40°C+) 및 고발열 제어반 냉각 주의",
                detail=f"주위온도 {project.settings.ambient_temp_c}°C, 내부 발열 {summary.total_heat_loss_w}W 조건에서는 필터팬만으로 45°C 유지가 어렵습니다.",
                recommendation="밀폐형 제어반 에어컨(판넬 쿨러) 적용 및 인버터 상·하부 100mm 이상 방열 이격거리를 확보하세요.",
            )
        )

    # 8. AI Knowledge-Base Design Reviews (Past Field Troubleshooting Patterns)
    for load in project.loads:
        if load.load_type == "solenoid_group" and not load.has_surge_suppressor:
            checks.append(
                RuleCheckItem(
                    rule_id="AI-KB-101",
                    severity="WARNING",
                    category="AI_REVIEW",
                    standard_ref="사내 트러블슈팅 DB #TR-2024-018",
                    target_tag=load.tag,
                    title="[AI 리뷰] 유도성 솔레노이드 서지 억제기(Flyback Diode) 누락",
                    detail=f"{load.name}({load.quantity}개)에 서지 억제기가 비활성화되어 있습니다. 과거 유사 설비에서 PLC DO 트랜지스터 소손 및 오동작 사례가 다수 발생했습니다.",
                    recommendation="각 솔레노이드 코일 또는 릴레이 소켓에 플라이백 다이오드/바리스터 서지 억제기를 활성화하세요.",
                )
            )
        if load.load_type == "motor_inv" and not load.has_emi_filter:
            checks.append(
                RuleCheckItem(
                    rule_id="AI-KB-102",
                    severity="WARNING",
                    category="AI_REVIEW",
                    standard_ref="IEC 61800-3 / 트러블슈팅 DB #TR-2025-004",
                    target_tag=load.tag,
                    title="[AI 리뷰] 인버터 입력 EMI 노이즈 필터 미적용",
                    detail=f"{load.name} 인버터 입력측에 EMI 필터가 제외되었습니다. 아날로그(4-20mA) 센서 및 서보 엔코더 통신 노이즈 유입 위험이 있습니다.",
                    recommendation="인버터 전단 EMI 필터 추가 및 동력선/신호선 덕트 물리적 분리(100mm 이상)를 적용하세요.",
                )
            )

    # Always include positive confirmation summary if zero ERRORs
    error_cnt = sum(1 for ch in checks if ch.severity == "ERROR")
    if error_cnt == 0:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-PASS",
                severity="INFO",
                category="ERC",
                standard_ref=project.settings.standard_profile,
                target_tag="SYSTEM",
                title="자동 규칙 검사(ERC/DRC) ERROR 0건",
                detail=f"총 {len(calcs)}개 기능 유닛, {len(plc_channels)}개 PLC I/O, 주 차단기 {summary.main_breaker_rating_a}AT 및 SMPS {summary.smps_capacity_a}A에 대한 자동 검사에서 오류가 발견되지 않았습니다. 규격 적합 인증이나 책임 기술자 검토를 대신하지 않습니다.",
                recommendation="WARNING 항목과 참고품목 형번을 확인하고 책임 기술자 검토 후 출도하세요.",
            )
        )

    return checks


POWER_LOAD_TYPES = ("motor_dol", "motor_inv", "servo", "heater")


def _check_inputs(project: Project, summary: PowerSummary) -> list[RuleCheckItem]:
    """Input data that makes the calculated result meaningless when it is wrong (INP-xxx)."""
    checks: list[RuleCheckItem] = []
    sys_v, sys_p = summary.system_voltage_v, summary.phases
    if not project.loads:
        checks.append(
            RuleCheckItem(
                rule_id="INP-001", severity="ERROR", category="DRC", standard_ref="입력 데이터", target_tag="PROJECT",
                title="부하가 등록되지 않음", detail="부하 목록이 비어 있어 설계 결과가 의미가 없습니다.",
                recommendation="부하표를 임포트하거나 부하를 추가하세요.",
            )
        )
    for load in project.loads:
        if load.load_type not in POWER_LOAD_TYPES:
            continue
        if load.power_kw <= 0:
            checks.append(
                RuleCheckItem(
                    rule_id="INP-002", severity="ERROR", category="DRC", standard_ref="입력 데이터", target_tag=load.tag,
                    title="정격용량(kW) 미입력",
                    detail=f"{load.name}({load.tag})의 용량이 0kW입니다. 차단기·전선·구동기 선정이 유효하지 않습니다.",
                    recommendation="명판 또는 사양서의 정격용량을 입력하세요.",
                )
            )
        via_t1 = sys_v >= 340 and 200 <= load.voltage <= 240
        if load.voltage > 0 and not via_t1 and abs(load.voltage - sys_v) / sys_v > 0.05:
            checks.append(
                RuleCheckItem(
                    rule_id="INP-003", severity="ERROR", category="ERC", standard_ref="IEC 60204-1 §4.3", target_tag=load.tag,
                    title="부하 전압과 계통 전압 불일치",
                    detail=f"{load.name}({load.tag})은 {load.voltage}V인데 주전원은 {sys_v}V이며, 이 전압을 공급하는 전원이 설계에 없습니다.",
                    recommendation="부하 전압 또는 프로젝트 전원 계통을 수정하거나 별도 변압기를 검토하세요.",
                )
            )
        if load.phases == 3 and sys_p == 1:
            checks.append(
                RuleCheckItem(
                    rule_id="INP-004", severity="ERROR", category="ERC", standard_ref="IEC 60204-1 §4.3", target_tag=load.tag,
                    title="단상 전원에 3상 부하 연결",
                    detail=f"{load.name}({load.tag})은 3상 부하이지만 주전원이 단상입니다.",
                    recommendation="부하 상수를 단상으로 수정하거나 3상 전원을 사용하세요.",
                )
            )
    assumed = [l.tag for l in project.loads if "[가정]" in l.notes]
    if assumed:
        checks.append(
            RuleCheckItem(
                rule_id="INP-005", severity="WARNING", category="DRC", standard_ref="입력 데이터", target_tag=", ".join(assumed[:6]),
                title=f"원문에 없어 가정한 값 {len(assumed)}건",
                detail="AI 초안 또는 임포트에서 빠진 값을 기본값으로 채운 부하입니다: " + ", ".join(assumed),
                recommendation="각 부하의 용량·수량·케이블 길이를 사양서와 대조한 뒤 비고의 [가정] 표시를 지우세요.",
            )
        )
    return checks


_CATEGORY_NAMES = {"MCCB": "차단기", "MC": "전자접촉기", "INVERTER": "인버터", "SERVO": "서보 드라이브", "SMPS": "24V 전원(SMPS)", "TRANSFORMER": "변압기", "WIRE": "전선"}


def _check_selection(summary: PowerSummary) -> list[RuleCheckItem]:
    """Components that no catalog can supply (ERC-007)."""
    return [
        RuleCheckItem(
            rule_id="ERC-007",
            severity="ERROR",
            category="ERC",
            standard_ref="기기 선정 범위",
            target_tag=i.tag,
            title=f"{_CATEGORY_NAMES.get(i.category, '기기')} 선정 불가: 필요 {i.required:g}{i.unit}",
            detail=i.message + " 부족한 용량의 제품으로 대체하지 않고 BOM에 '미선정'으로 표시했습니다."
            if i.category != "WIRE" else i.message,
            recommendation="병렬 포설, 부하 분할 또는 부스바 적용을 검토하세요." if i.category == "WIRE"
            else "사내 부품 DB에 해당 정격의 제품을 등록하면 자동으로 선정됩니다.",
        )
        for i in summary.selection_issues
    ]


def _check_protection(project: Project, summary: PowerSummary, calcs: list[LoadCalculationResult]) -> list[RuleCheckItem]:
    """Breaking capacity data, fault protection, cable coordination, SCCR and safety function."""
    checks: list[RuleCheckItem] = []
    st = project.settings
    missing = {(i.tag, i.category) for i in summary.selection_issues}
    power = [c for c in calcs if c.load_type in POWER_LOAD_TYPES]

    unknown_icu = [c.tag for c in power if c.breaker_icu_ka <= 0 and (c.tag, "MCCB") not in missing]
    if summary.main_breaker_icu_ka <= 0 and ("-Q0", "MCCB") not in missing:
        unknown_icu.insert(0, "-Q0")
    if unknown_icu:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-008", severity="ERROR", category="ERC", standard_ref="IEC 60947-2", target_tag=", ".join(unknown_icu[:6]),
                title="차단기 차단용량(Icu) 정보 없음",
                detail=f"차단기의 사용 전압 기준 Icu를 알 수 없어 단락 차단 능력을 검증할 수 없습니다: {', '.join(unknown_icu)}",
                recommendation="사내 부품 DB에 Icu(kA) 열을 추가해 다시 임포트하세요.",
            )
        )

    ik_by_tag = {s.tag: s for s in summary.selectivity_checks}
    let_through: list[str] = []
    for c in power:
        sc = ik_by_tag.get(c.tag)
        if not sc:
            continue
        # Adiabatic check with a 10 ms non-current-limiting trip (k = 115, PVC copper).
        min_sq = sc.ik3_branch_ka * 1000.0 * math.sqrt(0.01) / 115.0
        if min_sq > c.wire_sq:
            let_through.append(f"{c.tag}({c.wire_sq:g}SQ<{min_sq:.1f}SQ)")
        if sc.ik1_min_end_a is not None and sc.ik1_min_end_a < 10.0 * c.breaker_rating_a:
            checks.append(
                RuleCheckItem(
                    rule_id="ERC-010", severity="WARNING", category="SAFETY", standard_ref="IEC 60364-4-41 §411.3.2 / IEC 60204-1 §18.2", target_tag=c.tag,
                    title="지락 시 순시 차단이 보장되지 않음",
                    detail=(
                        f"케이블 말단 최소 지락전류 약 {sc.ik1_min_end_a:.0f}A가 차단기 순시 동작 추정치 "
                        f"{10 * c.breaker_rating_a}A(10×In)보다 작습니다. 자동 차단 시간을 만족하지 못할 수 있습니다."
                    ),
                    recommendation="전선 굵기 상향, 누전차단기(RCD) 적용 또는 실제 트립 곡선으로 차단 시간을 확인하세요.",
                )
            )
    if let_through:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-009", severity="INFO", category="ERC", standard_ref="IEC 60364-4-43 §434.5.2", target_tag=", ".join(s.split("(")[0] for s in let_through[:6]),
                title=f"전선 단락 내량 확인 필요 {len(let_through)}회로",
                detail="비한류 10ms 차단 가정 시 전선 단면적이 부족합니다. 차단기 통과에너지(I²t) 자료로 확인해야 합니다: " + ", ".join(let_through),
                recommendation="선정 차단기의 제조사 I²t 곡선이 전선의 k²S² 이하인지 확인하세요.",
            )
        )

    if summary.feeder_sq_assumed and 0 < summary.main_breaker_icu_ka < summary.ik3_upper_bound_ka:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-011", severity="WARNING", category="ERC", standard_ref="IEC 60909-0", target_tag="-Q0",
                title="간선 굵기 미입력: 단락전류가 과소평가될 수 있음",
                detail=(
                    f"간선 {summary.feeder_sq_used_mm2:g}SQ를 가정해 I''k3={summary.ik3_main_ka}kA로 계산했습니다. 간선이 더 굵으면 최대 "
                    f"{summary.ik3_upper_bound_ka}kA까지 커질 수 있고, 이는 주 차단기 Icu {summary.main_breaker_icu_ka}kA를 넘습니다."
                ),
                recommendation="설계 조건에 실제 인입 전선 굵기(SQ)를 입력하세요.",
            )
        )

    if st.standard_profile == "UL 508A" and summary.panel_sccr_ka < summary.ik3_main_ka:
        checks.append(
            RuleCheckItem(
                rule_id="ERC-012", severity="ERROR", category="ERC", standard_ref="UL 508A Supplement SB / NEC 409.22", target_tag="PANEL",
                title="패널 SCCR이 설치점 단락전류보다 작음",
                detail=f"SCCR {summary.panel_sccr_ka}kA ({summary.sccr_basis}) < 예상 단락전류 {summary.ik3_main_ka}kA.",
                recommendation="조합 시험된 고 SCCR 조합 또는 한류 보호기를 적용하고, 확인된 값을 '인증 SCCR'에 입력하세요.",
            )
        )

    safety = [c for c in calcs if c.load_type == "safety_circuit"]
    t1_motion = [c.tag for c in calcs if c.load_type in ("motor_dol", "motor_inv", "servo") and c.source_tag == "-T1"]
    if safety and t1_motion:
        checks.append(
            RuleCheckItem(
                rule_id="SAF-004", severity="WARNING", category="SAFETY", standard_ref="IEC 60204-1 §9.2.3 / IEC 61800-5-2", target_tag=", ".join(t1_motion[:6]),
                title="-T1 계통 구동기의 비상정지 차단 경로 확인",
                detail=(
                    f"{', '.join(t1_motion)}은 강압 변압기 -T1에서 급전되어 주회로 안전 접촉기 {', '.join(summary.safety_contactor_tags)}로 차단되지 않습니다. "
                    "이 도구는 해당 구동기의 STO 배선을 도면에 그리지 않습니다."
                ),
                recommendation="안전 릴레이 출력을 구동기 STO 1/2에 이중으로 배선하거나 -T1 2차측에 안전 접촉기를 추가하세요.",
            )
        )
    for c in safety:
        load = next((l for l in project.loads if l.id == c.unit_id), None)
        checks.append(
            RuleCheckItem(
                rule_id="SAF-003", severity="INFO", category="SAFETY", standard_ref="ISO 13849-1 §4.5 / ISO 13849-2", target_tag=c.tag,
                title=f"목표 PL({(load.safety_level if load else None) or 'PLd'}) 달성은 별도 검증 필요",
                detail="이 도구는 목표 PL에 맞는 회로 구성을 제안할 뿐, MTTFd·DCavg·CCF에 따른 달성 PL을 계산하지 않습니다.",
                recommendation="위험성 평가로 PLr을 정하고 SISTEMA 등으로 안전 기능별 PL을 계산·검증하세요.",
            )
        )
    return checks


def _check_procurement(bom: list[BomItem]) -> list[RuleCheckItem]:
    """Reference parts and unpriced lines must not reach purchasing unnoticed (BOM-xxx)."""
    checks: list[RuleCheckItem] = []
    reference = [b for b in bom if b.source == "reference"]
    if reference:
        checks.append(
            RuleCheckItem(
                rule_id="BOM-001", severity="WARNING", category="DRC", standard_ref="구매 사양 확인", target_tag="BOM",
                title=f"참고품목 {len(reference)}건: 형번·단가 미확인",
                detail="내장 카탈로그의 차단기·접촉기·드라이브 형번과 정격은 제조사 카탈로그에서 옮겼지만 단종 여부와 최신판은 확인되지 않았고, 단가·납기는 추정값입니다. 견적·발주에 그대로 쓰면 안 됩니다.",
                recommendation="사내 부품 DB에 확인된 형번과 단가를 등록하거나 발주 전에 제조사 자료로 확인하세요.",
            )
        )
    checks.append(
        RuleCheckItem(
            rule_id="BOM-003", severity="INFO", category="DRC", standard_ref="구매 사양 확인", target_tag="BOM",
            title="자동 산출 범위 밖 자재: 별도 추가 필요",
            detail="BOM과 배치도에 포함되지 않는 자재: PLC 베이스·확장·프런트 커넥터·통신/프로그래밍 케이블, 접촉기 보조접점 블록(안전 접촉기의 미러 b접점 포함), HMI, 도어 기기(주 스위치 핸들, 램프, 누름버튼), DIN 레일, 배선 덕트, 접지바·부스바, 단자대 엔드/마킹, 명판, 압착단자, 외부 현장 케이블. 온도조절기는 도어 취부로 보고 중판 배치에서 제외합니다.",
            recommendation="실제 PLC 구성과 외함 도면을 확정한 뒤 해당 자재를 견적·발주서에 추가하세요.",
        )
    )
    unpriced = [b for b in bom if b.unit_price_krw <= 0]
    if unpriced:
        checks.append(
            RuleCheckItem(
                rule_id="BOM-002", severity="WARNING", category="DRC", standard_ref="구매 사양 확인", target_tag="BOM",
                title=f"단가 없는 품목 {len(unpriced)}건: 합계 금액 과소",
                detail="단가가 0원인 품목이 합계에 반영되지 않았습니다: " + ", ".join(b.part_number for b in unpriced[:8]),
                recommendation="해당 품목의 단가를 등록한 뒤 견적 금액을 확정하세요.",
            )
        )
    return checks
