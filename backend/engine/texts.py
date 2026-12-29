"""Wording of the deliverables in the document language of the project.

The engines write part descriptions and signal names in Korean, and calculation remarks in English.
The functions below translate whichever does not match ``ProjectSettings.document_language``.
"""

from __future__ import annotations

import re

from backend.models import DocumentLanguage

BOM_CATEGORIES = {
    "주 차단기 (Main MCCB)": "Main breaker (MCCB)",
    "강압 변압기 (Transformer)": "Step-down transformer",
    "서지 보호기 (SPD)": "Surge protective device (SPD)",
    "차단기 (MCCB)": "Breaker (MCCB)",
    "인버터 (VFD)": "Inverter (VFD)",
    "서보 드라이브": "Servo drive",
    "노이즈 필터 (EMI)": "EMI filter",
    "전자접촉기 (MC)": "Contactor",
    "열동계전기 (THR)": "Overload relay",
    "SSR / 접촉기": "Heater contactor / SSR",
    "안전 릴레이": "Safety relay",
    "안전 이중화 접촉기": "Redundant safety contactor",
    "비상정지 스위치": "Emergency stop button",
    "서킷 프로텍터 (CP)": "Circuit protector (CP)",
    "릴레이 보드": "Relay board",
    "서지 억제기": "Surge suppressor",
    "센서 분배 단자대": "Sensor terminal block",
    "온도조절기": "Temperature controller",
    "단자대 (Terminal Block)": "Terminal block",
    "제어반 외함": "Enclosure",
    "방열 액세서리": "Ventilation accessory",
    "냉각 팬": "Filter fan",
    "냉각 팬 배기 필터": "Outlet filter",
    "냉각기 차단기": "Cooler breaker",
    "소형 차단기 (MCB)": "Miniature breaker (MCB)",
    "안전 접촉기": "Safety contactor",
    "외함 측판": "Side panels",
    "외함 연립 키트": "Baying kit",
    "PLC 베이스": "PLC base unit",
    "PLC 증설 케이블": "PLC extension cable",
    "PLC 커넥터": "PLC connector",
    "PLC 종단 저항": "PLC terminating resistor",
    "PLC 설치 레일": "PLC mounting rail",
    "PLC 메모리 카드": "PLC memory card",
    "PLC 섀시": "PLC chassis",
    "PLC 엔드 캡": "PLC end cap",
    "판넬 쿨러": "Panel cooler",
    "판넬 내부 배선 (Panel Wire)": "Panel wiring",
}

BOM_SPECS = {
    "과부하 계전기 조정범위": "Overload relay, range",
    "과부하 계전기, 조정범위 확인": "Overload relay, range to be checked",
    ", 설정": ", set to",
    "히터 제어용": "Heater control,",
    "안전 차단용": "Safety shutdown,",
    "(EDM 피드백)": "(EDM feedback)",
    "PID 디지털 온도조절기": "PID digital temperature controller",
    "보조접점 별도": "auxiliary contacts separate",
    "코일 소비전력 미확인": "coil power not confirmed",
    "로 계산)": " assumed)",
    "코일 투입": "coil pull-in",
    "/ 유지": "/ holding",
    "코일": "coil",
    "1/3상": "1/3-phase",
    "1상": "1-phase",
    "3상": "3-phase",
    "단상": "1-phase",
    "인버터": "inverter",
    "서보 드라이브": "servo drive",
    "건식 강압 변압기": "Dry-type step-down transformer",
    "(제조사·형번 지정 필요)": "(maker and type to be chosen)",
    ", 부하 ": ", load ",
    "1상 인버터 입력 EMI 필터": "1-phase inverter input EMI filter",
    "3상 인버터 입력 EMI 필터": "3-phase inverter input EMI filter",
    "DC24V 제어회로 보호용": "24 V DC control circuit protection,",
    "중간 릴레이 1c 10A + DIN 소켓 P2RF-05-E (PLC 출력과 코일 사이)": "Interposing relay 1 CO 10 A with DIN socket P2RF-05-E (between PLC output and coil)",
    "솔레노이드 코일 병렬 서지 억제": "Surge suppression across the solenoid coil",
    "3단 센서용 푸시인 단자대": "Three-level push-in terminal for sensors",
    "Ø22 2NC 강제개리 비상정지": "Ø22 emergency stop, 2 NC positive opening",
    "기본 베이스 I/O": "Main base, I/O",
    "증설 베이스 I/O": "Extension base, I/O",
    "슬롯 (CPU 1슬롯 포함)": " slots (one for the CPU)",
    "슬롯": " slots",
    "증설 케이블": "Extension cable",
    "40핀 외부 배선 커넥터, 납땜형 (RX41C4·RY41NT2P 1대에 1개)": "40-pin wiring connector, solder type (one per RX41C4 or RY41NT2P)",
    "40점 외부 배선 커넥터 (XGI-D24A·XGQ-TR4A 1대에 1개)": "40-pin wiring connector (one per XGI-D24A or XGQ-TR4A)",
    "증설 베이스 사용 시 필수 종단 저항": "Terminating resistor, required with extension bases",
    "S7-1500 설치 레일": "S7-1500 mounting rail",
    "(모듈 폭 합계 약": "(total module width about",
    "전면 커넥터 40핀 나사형, 35 mm 모듈용 (I/O 모듈 1대에 1개)": "Front connector, 40 screw terminals, for 35 mm modules (one per I/O module)",
    "SIMATIC 메모리 카드 12 MB (CPU 운전에 필수)": "SIMATIC memory card 12 MB (required by the CPU)",
    "ControlLogix 섀시": "ControlLogix chassis,",
    "착탈식 단자대 20핀 나사형 (1756-OF8용)": "Removable terminal block, 20 screw terminals (for 1756-OF8)",
    "착탈식 단자대 36핀 케이지 클램프 (IB32·OB32·IF8용)": "Removable terminal block, 36 cage clamps (for IB32, OB32, IF8)",
    "빈 슬롯 커버": "Slot filler",
    "EtherCAT 단자 엔드 캡 (단자열 1개에 1개)": "EtherCAT end cap (one per terminal row)",
    "동력 배선 단자대 + 엔드브라켓": "Power terminal with end bracket",
    "제어 배선 푸시인 단자대 + 엔드브라켓": "Push-in control terminal with end bracket",
    "Type 2 서지 보호기 3극 (3상 3선 + PE, 중성선 없음)": "Type 2 surge protective device, 3-pole (3 phases + PE, no neutral)",
    "Type 2 서지 보호기 (단상 L-N + N-PE)": "Type 2 surge protective device (one phase, L-N + N-PE)",
    "분체도장 외함": "powder-coated enclosure",
    "나사 고정 측판": "Screw-fastened side panels",
    "(1조 2장, 외함에 포함되지 않음)": "(set of 2, not included with the enclosure)",
    "내부 연립 브래킷·실 (이음부 1곳에 1조)": "Internal baying bracket and seal (one set per joint)",
    "배기 필터": "outlet filter",
    "(자연대류 통기)": "(natural ventilation)",
    "필터팬": "filter fan",
    "용, 단가는 팬에 포함)": ", price included with the fan)",
    "제어반 냉각기": "enclosure cooler",
    "(주위": "(ambient",
    "냉각기 전원용 차단기": "Breaker for the enclosure cooler",
    "필터팬 전원용": "For the filter fan,",
    "PLC 전원용": "For the PLC power supply,",
    "변압기 2차 과부하 보호용": "Overload protection of the transformer secondary,",
}

SIGNALS = {
    "주전원 정상": "main supply healthy",
    "자동 운전 선택": "automatic mode selected",
    "운전 시작 버튼": "cycle start button",
    "운전 정지 버튼, NC": "cycle stop button, NC",
    "알람 리셋 버튼": "alarm reset button",
    "운전 표시등": "running lamp",
    "대기 표시등": "standby lamp",
    "이상 표시등": "fault lamp",
    "경보 부저": "alarm buzzer",
    "운전 응답": "run feedback",
    "과부하 이상": "overload trip",
    "기동 지령": "run command",
    "인버터 운전중": "inverter running",
    "인버터 이상": "inverter fault",
    "정회전 지령": "forward command",
    "이상 리셋": "fault reset",
    "속도 지령": "speed reference",
    "서보 레디": "servo ready",
    "서보 알람": "servo alarm",
    "원점 센서": "home sensor",
    "서보 온": "servo on",
    "알람 클리어": "alarm clear",
    "과승온 알람": "overtemperature alarm",
    "히터 출력 허가": "heater output enable",
    "온도 센서": "temperature sensor",
    "밸브": "valve",
    "감지 센서": "sensor",
    "안전 릴레이 정상": "safety relay healthy",
    "안전 릴레이 리셋 펄스": "safety relay reset pulse",
    "비상정지": "emergency stop",
    "상태": "status",
}


# Calculation remarks: English pattern and Korean text
REMARKS = [
    (r"Rating ratio ([\d.]+), fault current below the magnetic trip of (-\w+)", r"정격비 \1, 단락전류가 \2 순시 트립값 미만"),
    (r"Rating ratio ([\d.]+)\. Above ([\d.]+) kA check the vendor's selectivity table", r"정격비 \1, \2 kA 초과 영역은 제조사 협조표 확인 필요"),
    (r"Rating ratio ([\d.]+) is below 1\.6: (-\w+) may trip as well", r"정격비 \1 (1.6 미만): \2도 함께 트립될 수 있음"),
    (r"Natural convection: (\S+ W) through (\S+ m²) covers (\S+ W)", r"자연 방열: 표면적 \2로 \1까지 방열 가능 (발열 \3)"),
    (r"Filter fan ([^:]+): (\S+ m³/h), (\S+ m³/h) required for (\S+ W)", r"필터 팬 \1: 풍량 \2 (필요 풍량 \3, 초과 발열 \4)"),
    (r"Panel cooler ([^:]+): (\S+ W), (\S+ W) required \((\S+ °C) without cooling\)", r"판넬 쿨러 \1: 냉각 능력 \2 (필요 \3, 냉각 전 \4)"),
    (r"(PLc): single-channel shutdown, contactors for (.+?) of motion loads", r"\1: 단일 채널 차단, 구동 부하 \2용 접촉기"),
    (r"(PL[cde]): dual-channel shutdown, contactors for (.+?) of motion loads", r"\1: 이중 채널 차단, 구동 부하 \2용 접촉기"),
    (r"\(DC 24 V, all on\), (\d+) circuit\(s\)", r"(DC 24 V, 전체 동작), 회로 \1개"),
    (r"drive input (\S+ A) without reactor \(data sheet\)", r"드라이브 입력 \1 (제조사 자료, 리액터 없음)"),
    (r"drive input (\S+ A) without reactor \(typical value\)", r"드라이브 입력 \1 (타사 자료의 최댓값, 리액터 없음)"),
    (r"\(wall-mounted\)", "(벽부형)"),
    (r"\(free-standing, (\d+) doors?\)", r"(자립형, 도어 \1짝)"),
    (r"\((\d+) bayed sections, (\d+ mm) each\)", r"(\1면 열반형, 각 \2)"),
    ("Busbar to branch breaker", "모선 → 분기 차단기"),
    ("Supply of panel equipment", "제어반 내부 기기 전원"),
    ("Main contacts of the safety contactors", "안전 접촉기 주접점"),
    (r"(\d+ V) busbar$", r"\1 모선"),
    ("Contactor coils", "접촉기 코일"),
    ("Step-down transformer", "강압 변압기"),
    ("24 V DC supply", "DC 24 V 전원장치"),
    ("PLC power supply", "PLC 전원"),
    ("Filter fan$", "필터 팬"),
    ("Panel cooler$", "판넬 쿨러"),
    ("Declared rating of a tested combination", "시험된 조합의 선언값"),
    (r"UL 508A Table SB4\.1 default of (\S+ kA) for components without a marking", r"UL 508A 표 SB4.1 기본값 \1 (표시 없는 부품)"),
    ("Lowest breaking capacity of the breakers on the incoming voltage", "수전 전압 측 차단기의 차단용량 중 최솟값"),
    ("Breaker to drive or contactor", "차단기 → 드라이브·접촉기"),
    ("Drive or contactor to -X1", "드라이브·접촉기 → -X1"),
    ("Control devices to -X2", "제어 기기 → -X2"),
    ("DC 24 V distribution", "DC 24 V 분배"),
    ("PLC I/O to -X2", "PLC I/O → -X2"),
]


def remark(text: str, language: DocumentLanguage) -> str:
    if language == "ko":
        for pattern, korean in REMARKS:
            text = re.sub(pattern, korean, text)
    return text


def _translator(phrases: dict[str, str]):
    pattern = re.compile("|".join(re.escape(ko) for ko in sorted(phrases, key=len, reverse=True)))

    def translate(text: str, language: DocumentLanguage) -> str:
        return text if language == "ko" else pattern.sub(lambda match: phrases[match.group()], text)

    return translate


bom_spec = _translator(BOM_SPECS)
signal = _translator(SIGNALS)


def bom_status(status: str, language: DocumentLanguage) -> str:
    return status if language == "ko" else status.replace("(사내표준)", "(company standard)")


def bom_category(category: str, language: DocumentLanguage) -> str:
    return category if language == "ko" else BOM_CATEGORIES.get(category, category)
