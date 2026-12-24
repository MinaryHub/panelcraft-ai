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
    "판넬 쿨러": "Panel cooler",
    "판넬 내부 배선 (Panel Wire)": "Panel wiring",
}

BOM_SPECS = {
    "과부하 계전기 설정": "Overload relay, set to",
    "히터 제어용": "Heater control,",
    "안전 차단용": "Safety shutdown,",
    "(EDM 피드백)": "(EDM feedback)",
    "PID 디지털 온도조절기": "PID digital temperature controller",
    "1상 인버터 입력 EMI 필터": "1-phase inverter input EMI filter",
    "3상 인버터 입력 EMI 필터": "3-phase inverter input EMI filter",
    "DC24V 제어회로 보호용": "24 V DC control circuit protection,",
    "중간 릴레이 + 소켓 세트 (솔레노이드 구동)": "Interposing relay with socket (solenoid output)",
    "플라이백 다이오드 내장 서지 보호": "Surge suppression with flyback diode",
    "3단 센서용 푸시인 단자대": "Three-level push-in terminal for sensors",
    "Ø22 2NC 강제개리 비상정지": "Ø22 emergency stop, 2 NC positive opening",
    "베이스 / 레일": "Base / rail",
    "동력 배선 단자대 + 엔드브라켓": "Power terminal with end bracket",
    "제어 배선 푸시인 단자대 + 엔드브라켓": "Push-in control terminal with end bracket",
    "Type 2 3상 서지 보호기": "Type 2 three-phase surge protective device",
    "IP55 분체도장 외함": "IP55 powder-coated enclosure",
    "필터 루버 벤트 세트 (자연대류)": "Filter louver set (natural convection)",
    "TopTherm 필터팬": "TopTherm filter fan",
    "+ 배기필터": "+ exhaust filter",
    "Blue e+ 제어반 냉각기": "Blue e+ enclosure cooler",
    "(IP55 밀폐)": "(IP55 sealed)",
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
    (r"Rating ratio ([\d.]+), fault current below the magnetic trip of -Q0", r"정격비 \1, 단락전류가 -Q0 순시 트립값 미만"),
    (r"Rating ratio ([\d.]+)\. Above ([\d.]+) kA check the vendor's selectivity table", r"정격비 \1, \2 kA 초과 영역은 제조사 협조표 확인 필요"),
    (r"Rating ratio ([\d.]+) is below 1\.6: -Q0 may trip as well", r"정격비 \1 (1.6 미만): -Q0가 함께 트립될 수 있음"),
    (r"Natural convection: (\S+ W) through (\S+ m²) covers (\S+ W)", r"자연 방열: 표면적 \2로 \1까지 방열 가능 (발열 \3)"),
    (r"Filter fan ([^:]+): (\S+ m³/h), (\S+ m³/h) required for (\S+ W)", r"필터 팬 \1: 풍량 \2 (필요 풍량 \3, 초과 발열 \4)"),
    (r"Panel cooler ([^:]+): (\S+ W), (\S+ W) required \((\S+ °C) without cooling\)", r"판넬 쿨러 \1: 냉각 능력 \2 (필요 \3, 냉각 전 \4)"),
    (r"(PL[cde]): dual-channel shutdown, contactors for (\S+ A) of motion loads", r"\1: 이중 채널 차단, 구동 부하 \2용 접촉기"),
    (r"\(DC 24 V, all on\), (\d+) circuit\(s\)", r"(DC 24 V, 전체 동작), 회로 \1개"),
    (r"\(wall-mounted\)", "(벽부형)"),
    (r"\(free-standing, (\d+) doors?\)", r"(자립형, 도어 \1짝)"),
    (r"\((\d+) bayed sections, (\d+ mm) each\)", r"(\1면 열반형, 각 \2)"),
    ("Busbar to branch breaker", "모선 → 분기 차단기"),
    ("Busbar to transformer", "모선 → 변압기"),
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
