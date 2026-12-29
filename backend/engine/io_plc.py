"""PLC I/O list, rack configuration, vendor addressing and the Structured Text program frame."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Literal, get_args

from backend.catalog import PLC_CATALOG
from backend.engine import texts
from backend.engine.devices import expand_tag
from backend.models import LoadCalculationResult, PlcChannel, PlcModule, Project, SignalRole

IoType = Literal["DI", "DO", "AI", "AO"]
IO_TYPES: tuple[IoType, ...] = get_args(IoType)

FAULT_ROLES = ("OVERLOAD_TRIP", "DRIVE_FAULT", "SERVO_ALARM", "OVERTEMPERATURE")
RUN_ROLES = ("RUN_COMMAND", "DRIVE_FORWARD", "SERVO_ON", "HEATER_ENABLE")
RESET_ROLES = ("DRIVE_RESET", "SERVO_RESET")
SYSTEM_TAG = "SYS"

LS_SLOTS_PER_BASE = 12
ROCKWELL_SLOTS_PER_CHASSIS = 16  # besides the controller


@dataclass(frozen=True)
class _Signal:
    io_type: IoType
    unit_tag: str
    role: SignalRole
    name: str
    voltage: str = "DC 24V"


# -- signals -------------------------------------------------------------------

_SYSTEM_SIGNALS: list[tuple[IoType, SignalRole, str]] = [
    ("DI", "POWER_OK", "MAIN_POWER_OK (주전원 정상)"),
    ("DI", "AUTO_MODE", "AUTO_MODE_SW (자동 운전 선택)"),
    ("DI", "START_PB", "CYCLE_START_PB (운전 시작 버튼)"),
    ("DI", "STOP_PB", "CYCLE_STOP_PB (운전 정지 버튼, NC)"),
    ("DI", "RESET_PB", "FAULT_RESET_PB (알람 리셋 버튼)"),
    ("DO", "LAMP_GREEN", "TOWER_LAMP_GREEN (운전 표시등)"),
    ("DO", "LAMP_AMBER", "TOWER_LAMP_AMBER (대기 표시등)"),
    ("DO", "LAMP_RED", "TOWER_LAMP_RED (이상 표시등)"),
    ("DO", "BUZZER", "ALARM_BUZZER (경보 부저)"),
]

# Signals of one unit of each load type
_UNIT_SIGNALS: dict[str, list[tuple[IoType, SignalRole, str]]] = {
    "motor_dol": [
        ("DI", "RUN_FEEDBACK", "운전 응답 (MC Aux)"),
        ("DI", "OVERLOAD_TRIP", "과부하 이상 (THR Trip)"),
        ("DO", "RUN_COMMAND", "기동 지령 (MC Coil)"),
    ],
    "motor_inv": [
        ("DI", "DRIVE_RUNNING", "인버터 운전중 (RUN)"),
        ("DI", "DRIVE_FAULT", "인버터 이상 (FAULT)"),
        ("DO", "DRIVE_FORWARD", "정회전 지령 (FWD)"),
        ("DO", "DRIVE_RESET", "이상 리셋 (RST)"),
        ("AO", "SPEED_REFERENCE", "속도 지령 (0-10V)"),
    ],
    "servo": [
        ("DI", "SERVO_READY", "서보 레디 (RDY)"),
        ("DI", "SERVO_ALARM", "서보 알람 (ALM)"),
        ("DI", "SERVO_HOME", "원점 센서 (HOME)"),
        ("DO", "SERVO_ON", "서보 온 (SON)"),
        ("DO", "SERVO_RESET", "알람 클리어 (CLR)"),
    ],
    "heater": [
        ("DI", "OVERTEMPERATURE", "과승온 알람 (OTP)"),
        ("DO", "HEATER_ENABLE", "히터 출력 허가 (EN)"),
        ("AI", "TEMPERATURE", "온도 센서 (4-20mA)"),
    ],
}


def _collect_signals(project: Project) -> list[_Signal]:
    def text(korean: str) -> str:
        return texts.signal(korean, project.settings.document_language)

    signals = [_Signal(io_type, SYSTEM_TAG, role, text(name)) for io_type, role, name in _SYSTEM_SIGNALS]
    analog = {"AI": "4-20mA", "AO": "0-10V"}
    for load in project.loads:
        numbers = range(1, load.quantity + 1)
        if load.load_type == "solenoid_group":
            signals += [_Signal("DO", f"{load.tag}_{i:02d}", "VALVE", f"{load.name} {text('밸브')} #{i:02d}") for i in numbers]
        elif load.load_type == "sensor_group":
            signals += [_Signal("DI", f"{load.tag}_{i:02d}", "SENSOR", f"{load.name} {text('감지 센서')} #{i:02d}") for i in numbers]
        elif load.load_type == "safety_circuit":
            signals.append(_Signal("DI", load.tag, "SAFETY_OK", text("안전 릴레이 정상 (SAFETY_OK)")))
            signals += [_Signal("DI", f"{load.tag}_{i:02d}", "ESTOP_STATUS", text(f"비상정지 #{i:02d} 상태")) for i in numbers]
            signals.append(_Signal("DO", load.tag, "SAFETY_RESET", text("안전 릴레이 리셋 펄스 (SAF_RST)")))
        else:
            for i in numbers:
                suffix = f"_{i:02d}" if load.quantity > 1 else ""
                signals += [
                    _Signal(io_type, f"{load.tag}{suffix}", role, f"{load.name}{suffix} {text(name)}", analog.get(io_type, "DC 24V"))
                    for io_type, role, name in _UNIT_SIGNALS[load.load_type]
                ]
    return signals


# -- addresses -------------------------------------------------------------------


@dataclass
class _AddressSpace:
    """Hands out addresses module by module, so modules never overlap."""

    vendor: str
    next_xy: int = 0  # Mitsubishi: X and Y share one numbering
    next_byte: dict[str, int] = field(default_factory=lambda: {"I": 0, "Q": 0})
    analog_channels: dict[str, int] = field(default_factory=lambda: {"AI": 0, "AO": 0})
    unit_numbers: dict[str, int] = field(default_factory=dict)

    def module(self, io_type: IoType, channels: int, io_slot: int) -> list[str]:
        """Addresses of all channels of the module in the ``io_slot``-th I/O slot (from 0)."""
        digital = io_type in ("DI", "DO")
        area = "I" if io_type in ("DI", "AI") else "Q"
        points = range(channels)

        if self.vendor == "Mitsubishi Electric":
            first_xy = self.next_xy
            self.next_xy += max(16, math.ceil(channels / 16) * 16)  # analog modules occupy 16 points
            if digital:
                return [f"{'X' if io_type == 'DI' else 'Y'}{first_xy + p:03X}" for p in points]
            # Data registers that the analog modules refresh; set the same devices in GX Works3.
            first = self._take_analog(io_type, channels)
            return [f"D{(1000 if io_type == 'AI' else 2000) + first + p}" for p in points]

        if self.vendor == "Rockwell Automation":
            chassis, slot = divmod(io_slot, ROCKWELL_SLOTS_PER_CHASSIS)  # slot 0 holds the controller
            name = "Local" if chassis == 0 else f"CHASSIS{chassis + 1}"
            suffix = "Data.{}" if digital else "Ch{}Data"
            return [f"{name}:{slot + 1}:{'I' if area == 'I' else 'O'}.{suffix.format(p)}" for p in points]

        if self.vendor == "Omron":
            unit = self.unit_numbers.get(io_type, 0)
            self.unit_numbers[io_type] = unit + 1
            return [f"NX_{io_type}{unit}_{'Bit' if digital else 'Ch'}{p:02d}" for p in points]

        if self.vendor == "LS Electric":  # %IX<base>.<slot>.<point>; XG5000 registers the analog values as module variables
            base, slot = divmod(io_slot, LS_SLOTS_PER_BASE)
            return [f"%{area}X{base}.{slot}.{p}" if digital else f"B{base}S{slot:02d}.CH{p}" for p in points]

        # Siemens and Beckhoff: byte addresses, digital modules first
        if digital:
            first_byte = self.next_byte[area]
            self.next_byte[area] += math.ceil(channels / 8)
            prefix = f"%{area}" if self.vendor == "Siemens" else f"%{area}X"
            return [f"{prefix}{first_byte + p // 8}.{p % 8}" for p in points]
        first = self._take_analog(io_type, channels)
        base = max(256, self.next_byte[area] + self.next_byte[area] % 2)
        return [f"%{area}W{base + (first + p) * 2}" for p in points]

    def _take_analog(self, io_type: str, channels: int) -> int:
        first = self.analog_channels[io_type]
        self.analog_channels[io_type] += channels
        return first


# -- symbols -------------------------------------------------------------------


def st_identifier(text: str, fallback: str = "UNIT") -> str:
    """IEC 61131-3 identifier: ASCII letters, digits and single underscores, not starting with a digit."""
    cleaned = re.sub(r"[^A-Z0-9]+", "_", text.upper()).strip("_")
    if not cleaned:
        return fallback
    return cleaned if cleaned[0].isalpha() else f"{fallback}_{cleaned}"


def st_comment(text: str) -> str:
    """Text that cannot close the surrounding (* *) comment."""
    return text.replace("(*", "( *").replace("*)", "* )")


def _symbols(signals: list[_Signal]) -> list[str]:
    used: set[str] = set()
    names = []
    for signal in signals:
        base = f"{signal.io_type}_{st_identifier(signal.unit_tag)}_{signal.role}"
        name, number = base, 2
        while name in used:
            name, number = f"{base}_{number}", number + 1
        used.add(name)
        names.append(name)
    return names


# -- rack ------------------------------------------------------------------------


def build_plc_and_io(project: Project) -> tuple[list[PlcModule], list[PlcChannel], str]:
    """Derive the I/O list from the loads, size the rack with the spare ratio and write the ST frame."""
    vendor = project.settings.plc_vendor
    catalog = PLC_CATALOG[vendor]
    signals = _collect_signals(project)
    addresses = _AddressSpace(vendor)
    modules: list[PlcModule] = []
    channels: list[PlcChannel] = []

    def add_module(module_type: str, size: int, used: int, first: str, last: str) -> int:
        item = catalog[module_type]
        modules.append(
            PlcModule(
                slot=len(modules), module_type=module_type, part_number=item.part_number, manufacturer=item.vendor,
                description=item.spec, channels=size, used_channels=used, start_address=first, end_address=last,
            )
        )
        return len(modules) - 1

    if "PSU" in catalog:  # the other CPUs are fed with 24 V DC directly
        add_module("PSU", 0, 0, "-", "-")
    add_module("CPU", 0, 0, "-", "-")

    io_slot = 0
    for io_type in IO_TYPES:
        wanted = [s for s in signals if s.io_type == io_type]
        if not wanted:
            continue
        names = _symbols(wanted)
        size = catalog[io_type].channels
        count = math.ceil(math.ceil(len(wanted) * (1.0 + project.settings.io_spare_ratio)) / size)
        for index in range(count):
            chunk = range(index * size, min((index + 1) * size, len(wanted)))
            module_addresses = addresses.module(io_type, size, io_slot)
            slot = add_module(io_type, size, len(chunk), module_addresses[0], module_addresses[-1])
            io_slot += 1
            for point, position in enumerate(chunk):
                signal = wanted[position]
                channels.append(
                    PlcChannel(
                        channel_id=f"{io_type}_{slot}_{point:02d}",
                        io_type=io_type,
                        plc_address=module_addresses[point],
                        slot=slot,
                        point_index=point,
                        terminal_tag=f"-X2:{len(channels) + 1:03d}",
                        wire_number=f"{io_type}{slot:02d}{point:02d}",
                        unit_tag=signal.unit_tag,
                        signal_name=signal.name,
                        role=signal.role,
                        symbol=names[position],
                        voltage=signal.voltage,
                    )
                )
    return modules, channels, render_st_program(project, channels)


def assign_relays(channels: list[PlcChannel], calcs: list[LoadCalculationResult]) -> None:
    """Note on every output that switches an interposing relay which one it is."""
    relays: dict[tuple[str, SignalRole], str] = {}
    for calc in calcs:
        tags = expand_tag(calc.relay_tag) if calc.relay_tag else []
        role: SignalRole = "VALVE" if calc.load_type == "solenoid_group" else "RUN_COMMAND"
        for number, relay in enumerate(tags, start=1):
            single = role == "RUN_COMMAND" and calc.quantity == 1
            relays[calc.tag if single else f"{calc.tag}_{number:02d}", role] = relay
    for ch in channels:
        ch.relay_tag = relays.get((ch.unit_tag, ch.role))


# -- structured text ---------------------------------------------------------------


def declared_address(vendor: str, address: str) -> str | None:
    """Address for an ``AT`` declaration, or None where the vendor maps I/O outside the program."""
    return address if vendor in ("LS Electric", "Beckhoff") and address.startswith("%") else None


def _mapping_note(vendor: str) -> str:
    notes = {
        "Siemens": "Create the variables as PLC tags in TIA Portal; the address is in the comment.",
        "Mitsubishi Electric": "Assign the device in the comment to each global label in GX Works3.",
        "Rockwell Automation": "Create the variables as alias tags in Studio 5000; the alias is in the comment.",
        "Omron": "Assign the device variable in the comment in the Sysmac Studio I/O map.",
        "LS Electric": "Digital I/O is declared with AT; link analog values to the module variables of XG5000 (base, slot, channel in the comment).",
    }
    return notes.get(vendor, "I/O addresses are declared with AT.")


def _declaration(vendor: str, ch: PlcChannel, width: int) -> str:
    iec_type = "BOOL" if ch.io_type in ("DI", "DO") else "INT"
    address = declared_address(vendor, ch.plc_address)
    at = f" AT {address}" if address else ""
    return f"    {ch.symbol:<{width}}{at} : {iec_type};  (* {ch.plc_address} | {ch.terminal_tag} | {st_comment(ch.signal_name)} *)"


def program_body(channels: list[PlcChannel]) -> list[str]:
    """Statements of PRG_MainControl. Shared by the .st file and the PLCopen export."""
    def symbols(*roles: str) -> list[str]:
        return [ch.symbol for ch in channels if ch.role in roles]

    def first(role: str) -> str:
        return symbols(role)[0]

    safety = symbols("SAFETY_OK")
    faults = symbols(*FAULT_ROLES)
    lines = [
        "(* 1. Edges: a button that is held down or stuck must not start or reset anything twice *)",
        f"fbStart(CLK := {first('START_PB')});",
        f"fbReset(CLK := {first('RESET_PB')});",
        "",
        "(* 2. Safety relay state. The safety function itself is hard-wired; the PLC only follows it. *)",
        f"bSafetyOK := {' AND '.join(safety) if safety else 'FALSE'};"
        + ("" if safety else "  (* no safety circuit in the design: outputs stay off *)"),
        "",
        "(* 3. Fault collection, latched until the cause is gone and the reset button is pressed *)",
        "bFaultActive := FALSE;",
    ]
    lines += [f"bFaultActive := bFaultActive OR {name};" for name in faults]
    lines += [
        "IF bFaultActive THEN",
        "    bAnyFault := TRUE;",
        "ELSIF fbReset.Q THEN",
        "    bAnyFault := FALSE;",
        "END_IF;",
        "",
        "(* 4. Automatic operation. After a stop, a fault or a safety trip it needs a new start command. *)",
        f"bSystemReady := {first('POWER_OK')} AND bSafetyOK AND NOT bAnyFault;",
        f"IF NOT bSystemReady OR NOT {first('AUTO_MODE')} OR NOT {first('STOP_PB')} THEN",
        "    bAutoRunning := FALSE;",
        "ELSIF fbStart.Q THEN",
        "    bAutoRunning := TRUE;",
        "END_IF;",
        "",
        "(* 5. Motor, drive and heater enables *)",
    ]
    lines += [f"{name} := bAutoRunning;" for name in symbols(*RUN_ROLES)]
    speeds = symbols("SPEED_REFERENCE")
    if speeds:
        lines += ["IF NOT bAutoRunning THEN", *(f"    {name} := 0;" for name in speeds), "END_IF;"]
    lines += ["", "(* 6. Reset outputs follow the button *)"]
    lines += [f"{name} := {first('RESET_PB')};" for name in symbols(*RESET_ROLES, "SAFETY_RESET")]
    lines += [
        "",
        "(* 7. Tower lamp and buzzer *)",
        f"{first('LAMP_GREEN')} := bAutoRunning;",
        f"{first('LAMP_AMBER')} := bSystemReady AND NOT bAutoRunning;",
        f"{first('LAMP_RED')} := bAnyFault OR NOT bSafetyOK;",
        f"{first('BUZZER')} := bAnyFault;",
        "",
        "(* 8. Add the machine sequence here. *)",
    ]
    valves = symbols("VALVE")
    if valves:
        lines.append(f"(*    {len(valves)} valve outputs are declared but not driven: {valves[0]} .. {valves[-1]} *)")
    if speeds:
        lines.append(f"(*    {len(speeds)} speed references need a set point: {speeds[0]} .. {speeds[-1]} *)")
    return lines


# (name, type, comment)
INTERNAL_VARIABLES = [
    ("bSafetyOK", "BOOL", "All safety relays report OK"),
    ("bFaultActive", "BOOL", "A fault input is active in this scan"),
    ("bAnyFault", "BOOL", "Latched fault"),
    ("bSystemReady", "BOOL", "Power, safety and faults are OK"),
    ("bAutoRunning", "BOOL", "Automatic operation is running"),
]
PROGRAM_VARIABLES = [("fbStart", "R_TRIG"), ("fbReset", "R_TRIG")]


def render_st_program(project: Project, channels: list[PlcChannel]) -> str:
    vendor = project.settings.plc_vendor
    width = max([len(ch.symbol) for ch in channels] + [len(name) for name, _, _ in INTERNAL_VARIABLES])
    lines = [
        "(* ========================================================================= *)",
        f"(* Project : {st_comment(project.name)} *)",
        f"(* PLC     : {vendor} | Standard: {project.settings.standard_profile} *)",
        "(* Program frame generated by PanelCraft AI from the I/O list (IEC 61131-3 ST). *)",
        "(* Fault inputs are TRUE when the fault is present. Review and test before use. *)",
        f"(* {_mapping_note(vendor)} *)",
        "(* ========================================================================= *)",
        "",
        "VAR_GLOBAL",
        *(_declaration(vendor, ch, width) for ch in channels),
        *(f"    {name:<{width}} : {kind} := FALSE;  (* {comment} *)" for name, kind, comment in INTERNAL_VARIABLES),
        "END_VAR",
        "",
        "PROGRAM PRG_MainControl",
        "VAR",
        *(f"    {name} : {kind};" for name, kind in PROGRAM_VARIABLES),
        "END_VAR",
        "",
        *program_body(channels),
        "END_PROGRAM",
    ]
    return "\n".join(lines) + "\n"
