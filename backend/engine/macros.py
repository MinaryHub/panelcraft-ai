"""Standard circuit modules and the placeholder data for EPLAN macros."""

from __future__ import annotations

import re
import uuid
import xml.etree.ElementTree as ET
from typing import Optional

from backend.catalog import wire_label
from backend.engine.calculator import POWER_SYSTEM_SPECS
from backend.models import CircuitMacroTemplate, CustomEplanMacro, LoadCalculationResult, LoadUnit, Project

STANDARD_MACROS: list[CircuitMacroTemplate] = [
    CircuitMacroTemplate(
        macro_id="MACRO-CONV-VFD",
        eplan_file="EPLAN_M_VFD_3P.ema",
        name_en="Conveyor VFD Module (2×1.5kW + EMI)",
        name_ko="컨베이어 인버터 표준 모듈 (2×1.5kW + EMI)",
        category="Power Drive",
        description_en="2x 3-phase VFD conveyor motors with EMI input filter, MCCB, and Run/Fault/Speed PLC I/O.",
        description_ko="3상 인버터 컨베이어 2대 + 입력 EMI 필터 + 분기 MCCB + 운전/이상/속도지령 I/O 세트",
        loads=[
            {"tag": "CONV_STD", "name": "Standard VFD Conveyor", "load_type": "motor_inv", "power_kw": 1.5, "quantity": 2, "cable_length_m": 20.0, "has_emi_filter": True}
        ],
    ),
    CircuitMacroTemplate(
        macro_id="MACRO-SERVO-2AX",
        eplan_file="EPLAN_M_SERVO_AX.ema",
        name_en="Dual-Axis AC Servo Transfer Cell (2×750W)",
        name_ko="2축 AC 서보 이송 모듈 (2×750W)",
        category="Motion",
        description_en="2x 750W AC servo drives with 24V holding brake budget, Ready/Alarm/Home I/O, and 220V step-down supply.",
        description_ko="750W AC 서보 2축 + 24V 브레이크 전류 반영 + Ready/Alarm/Home I/O + 220V 강압전원 자동 연계",
        loads=[
            {"tag": "SRV_CELL", "name": "Transfer Servo Axis", "load_type": "servo", "power_kw": 0.75, "quantity": 2, "voltage": 220, "phases": 1, "cable_length_m": 15.0}
        ],
    ),
    CircuitMacroTemplate(
        macro_id="MACRO-HEATER-PID",
        eplan_file="EPLAN_M_HEATER_PID.ema",
        name_en="Process PID Heater Zone (3kW + OTP)",
        name_ko="공정 PID 히터 제어 존 (3kW + 과승온)",
        category="Thermal Process",
        description_en="3kW resistive heater zone with SSR/MC, PID temperature controller, 4-20mA AI, and OTP interlock DI.",
        description_ko="3kW 3상 히터 + SSR/MC + PID 온도조절기 + 4-20mA 온도 AI + 과승온(OTP) 인터록 DI",
        loads=[
            {"tag": "HTR_ZONE", "name": "Process PID Heater Zone", "load_type": "heater", "power_kw": 3.0, "quantity": 1, "power_factor": 1.0, "efficiency": 1.0, "cable_length_m": 12.0}
        ],
    ),
    CircuitMacroTemplate(
        macro_id="MACRO-PUMP-DOL",
        eplan_file="EPLAN_M_DOL_3P.ema",
        name_en="3P DOL Pump / Blower Starter (2.2kW)",
        name_ko="3상 직입 펌프/블로워 기동 모듈 (2.2kW)",
        category="Power Drive",
        description_en="Direct-on-line motor starter with MCCB, magnetic contactor, thermal overload relay, and Aux/Trip I/O.",
        description_ko="MCCB + 전자접촉기(MC) + 열동계전기(THR) + 운전응답/과부하트립 I/O 표준 직입 회로",
        loads=[
            {"tag": "PUMP_DOL", "name": "Utility Pump DOL Motor", "load_type": "motor_dol", "power_kw": 2.2, "quantity": 1, "cable_length_m": 18.0}
        ],
    ),
    CircuitMacroTemplate(
        macro_id="MACRO-PNEU-IO",
        eplan_file="EPLAN_M_SOL_24VDC.ema",
        name_en="Pneumatic Manifold + Sensor Kit (8V / 16S)",
        name_ko="공압 밸브(8점) + 감지센서(16점) 표준 키트",
        category="Pneumatics & I/O",
        description_en="8x 24VDC solenoid valves with flyback diode surge suppressors + 16x proximity/photo sensors + CP protection.",
        description_ko="DC24V 솔레노이드 8개(플라이백 서지억제 포함) + 근접/광전센서 16점 + 제어용 CP 보호회로",
        loads=[
            {"tag": "PNEU_SOL", "name": "Pneumatic Valve Manifold", "load_type": "solenoid_group", "power_kw": 0.0, "quantity": 8, "voltage": 24, "phases": 0, "has_surge_suppressor": True},
            {"tag": "FIELD_SEN", "name": "Cylinder Reed & Prox Sensors", "load_type": "sensor_group", "power_kw": 0.0, "quantity": 16, "voltage": 24, "phases": 0},
        ],
    ),
    CircuitMacroTemplate(
        macro_id="MACRO-SAFETY-PLE",
        eplan_file="EPLAN_M_SAFETY_DUAL.ema",
        name_en="ISO 13849-1 PLe Redundant Safety Module",
        name_ko="ISO 13849-1 PLe 이중화 안전 회로 모듈",
        category="Functional Safety",
        description_en="Dual-channel 2NC E-Stop loop (2 stations), Cat.4 Safety Relay, Dual Safety Contactors with EDM feedback.",
        description_ko="2NC 이중화 비상정지(2개소) + Cat.4 안전릴레이 + 이중화 안전접촉기 + EDM 피드백 루프",
        loads=[
            {"tag": "SAFETY_PLE", "name": "Redundant E-Stop & Door Safety", "load_type": "safety_circuit", "power_kw": 0.0, "quantity": 2, "voltage": 24, "phases": 0, "safety_level": "PLe"}
        ],
    ),
]


def instantiate_macro_units(macro_id: str, project: Project) -> list[LoadUnit]:
    """New load units of a standard macro with free tags and the supply voltage of the project."""
    macro = next((m for m in STANDARD_MACROS if m.macro_id == macro_id), None)
    if not macro:
        return []
    volts, phases = POWER_SYSTEM_SPECS[project.settings.power_system]
    used = {load.tag.upper() for load in project.loads}
    created: list[LoadUnit] = []
    for template in macro.loads:
        tag, number = template["tag"], 2
        while tag.upper() in used:
            tag, number = f"{template['tag']}_{number:02d}", number + 1
        used.add(tag.upper())
        supply = {"voltage": volts, "phases": phases} if template["load_type"] in ("motor_dol", "motor_inv", "heater") else {}
        created.append(LoadUnit(**{**supply, **template, "id": f"mac_{uuid.uuid4().hex[:12]}", "tag": tag}))
    return created


class UnknownMacroError(ValueError):
    """No circuit of the project uses the requested macro file."""


DEFAULT_PLACEHOLDERS = {
    "<DeviceTag>": "{iec_device_tag}",
    "<MCCB_Part>": "{breaker_part}",
    "<MCCB_Rating_A>": "{breaker_rating_a}",
    "<Drive_or_MC>": "{drive_or_mc}",
    "<Wire_SQ>": "{wire_sq}",
    "<Wire_AWG>": "{wire_awg}",
}


def _placeholder_values(calc: LoadCalculationResult) -> dict[str, str]:
    return {
        "tag": calc.tag,
        "name": calc.name,
        "iec_device_tag": calc.iec_device_tag,
        "breaker_tag": calc.breaker_tag,
        "breaker_part": calc.breaker_part,
        "breaker_rating_a": str(calc.breaker_rating_a),
        "breaker_icu_ka": str(calc.breaker_icu_ka),
        "switch_tag": calc.switch_tag or "",
        "drive_or_mc": calc.drive_part or calc.contactor_part or "-",
        "wire_sq": wire_label(calc.wire_sq, calc.wire_parallel).removesuffix(" SQ"),
        "wire_awg": calc.wire_awg,
        "rated_current_a": str(calc.rated_current_a),
    }


def _resolve(binding: str, values: dict[str, str]) -> str:
    """Fill in ``{name}`` placeholders. Unknown names stay visible in the text."""
    return re.sub(r"\{(\w+)\}", lambda match: values.get(match.group(1), match.group(0)), binding)


def generate_eplan_ema_xml(
    project: Project,
    calcs: list[LoadCalculationResult],
    custom_macros: Optional[list[CustomEplanMacro]] = None,
    target_macro_file: Optional[str] = None,
) -> tuple[str, str]:
    """Placeholder values of all circuits that use one macro file. Returns (file name, XML).

    The file is an exchange format of PanelCraft for scripts that fill EPLAN placeholder objects.
    It is not a macro drawing: the drawing itself stays in the EPLAN macro library.
    """
    macro_file = target_macro_file or (calcs[0].eplan_macro if calcs else "")
    selected = [c for c in calcs if c.eplan_macro == macro_file]
    if not selected:
        raise UnknownMacroError(f"No circuit of this project uses the macro file '{macro_file}'.")
    custom = next((m for m in custom_macros or [] if m.eplan_file == macro_file), None)
    variant = custom.variant if custom else selected[0].eplan_macro_variant
    representation = custom.representation_type if custom else "Multi-line"
    bindings = (custom.placeholder_vars if custom else None) or DEFAULT_PLACEHOLDERS

    root = ET.Element("EplanPxfRoot", {"Name": project.name, "Type": "WindowMacro", "Version": "2024.0", "Generator": "PanelCraft AI"})
    root.append(ET.Comment(" Placeholder values for an EPLAN macro. This is not a native EPLAN macro drawing. "))
    meta = ET.SubElement(root, "MacroMetadata")
    for key, value in (
        ("MacroFile", macro_file), ("Variant", variant), ("RepresentationType", representation),
        ("Standard", project.settings.standard_profile), ("PowerSystem", project.settings.power_system),
    ):
        ET.SubElement(meta, key).text = value
    placeholder = ET.SubElement(
        root, "O117", {"MacroName": macro_file, "Variant": variant, "RepresentationType": representation}
    )
    variables = ET.SubElement(placeholder, "PlaceholderVariables")
    for name, binding in bindings.items():
        ET.SubElement(variables, "Variable", {"Name": name, "Binding": binding})
    value_sets = ET.SubElement(placeholder, "ValueSets")
    for number, calc in enumerate(selected, start=1):
        values = _placeholder_values(calc)
        value_set = ET.SubElement(value_sets, "ValueSet", {"Name": f"{calc.tag}_SET{number}", "UnitTag": calc.tag})
        for name, binding in bindings.items():
            ET.SubElement(value_set, "Value", {"Variable": name}).text = _resolve(binding, values)
    ET.indent(root)
    content = ET.tostring(root, encoding="utf-8", xml_declaration=True).decode("utf-8") + "\n"
    file_name = macro_file.replace("\\", "/").rsplit("/", 1)[-1]
    return file_name if file_name.lower().endswith(".ema") else f"{file_name}.ema", content
