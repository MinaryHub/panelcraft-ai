"""PLC I/O allocation, rack/slot addressing and IEC 61131-3 ST scaffold generator.

Addressing rules (one physical point = one address, whatever the module mix):

* Mitsubishi iQ-R : X/Y share one hexadecimal I/O number range; every module occupies its own block (digital 32,
  intelligent 16 points). Analog values are buffer memory ``U<start I/O ÷ 16>\\G...`` in R mode.
* LS XGI          : ``%IX<base>.<slot>.<point>``; power supply and CPU take no slot, 12 slots per base.
  Analog values are module variables that XG5000 registers by itself, so only base/slot/channel is given.
* Siemens S7-1500 : byte addresses counted per process image area; analog starts at byte 64 or after the digital area.
* Rockwell        : CPU sits in chassis slot 0, I/O from slot 1 to 16, then remote chassis ``CHASSIS2:...``.
* Omron NX        : names of device variables to be registered in the I/O map, numbered by NX unit.
* Beckhoff        : byte addresses in the process image; in TwinCAT link the variable to the EtherCAT terminal.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from backend.catalog import PLC_CATALOG
from backend.models import PlcChannel, PlcModule, Project

# I/O modules that fit next to the CPU before an expansion base / remote station is needed.
RACK_CAPACITY: dict[str, int] = {
    "Mitsubishi Electric": 12,
    "LS Electric": 12,
    "Siemens": 30,
    "Rockwell Automation": 16,
    "Omron": 32,
}

# Platforms whose address string can follow the IEC ``AT`` keyword. Others get it as a mapping comment.
AT_VENDORS = {"Siemens", "Beckhoff", "LS Electric", "Mitsubishi Electric"}


@dataclass(frozen=True)
class Signal:
    unit_tag: str
    role: str
    name: str
    voltage: str = "DC 24V"


class _Addresser:
    """Hands out non-overlapping addresses while I/O modules are added in slot order."""

    def __init__(self, vendor: str) -> None:
        self.vendor = vendor
        self.index = 0  # I/O module index, 0 = first module after the CPU
        self.head = 0  # Mitsubishi start I/O number
        self.unit: dict[str, int] = {"DI": 0, "DO": 0, "AI": 0, "AO": 0}
        self.byte = {"I": 0, "Q": 0}
        self.analog_ready = {"I": False, "Q": False}

    def module(self, io_type: str, channels: int):
        """Reserve one module and return ``point -> address``."""
        index, self.index = self.index, self.index + 1
        unit, self.unit[io_type] = self.unit[io_type], self.unit[io_type] + 1
        area = "I" if io_type in ("DI", "AI") else "Q"
        analog = io_type in ("AI", "AO")

        if self.vendor == "Mitsubishi Electric":
            head = self.head
            self.head += 16 if analog else max(16, channels)
            if analog:
                first = 400 if io_type == "AI" else 460  # CHn digital output value / digital value, 200 words per channel
                return lambda p: f"U{head // 16:X}\\G{first + 200 * p}"
            return lambda p: f"{'X' if io_type == 'DI' else 'Y'}{head + p:03X}"

        if self.vendor in ("Siemens", "Beckhoff"):
            if analog and not self.analog_ready[area]:
                self.byte[area] = max(64, self.byte[area] + self.byte[area] % 2)
                self.analog_ready[area] = True
            start = self.byte[area]
            self.byte[area] += channels * 2 if analog else math.ceil(channels / 8)
            if analog:
                return lambda p: f"%{area}W{start + 2 * p}"
            bit = "X" if self.vendor == "Beckhoff" else ""
            return lambda p: f"%{area}{bit}{start + p // 8}.{p % 8}"

        if self.vendor == "Rockwell Automation":
            chassis, slot = divmod(index, 16)
            name = "Local" if chassis == 0 else f"CHASSIS{chassis + 1}"
            io = "I" if area == "I" else "O"
            if analog:
                return lambda p: f"{name}:{slot + 1}:{io}.Ch{p}Data"
            return lambda p: f"{name}:{slot + 1}:{io}.Data.{p}"

        if self.vendor == "Omron":
            if analog:
                return lambda p: f"NX_{io_type}{unit + 1}_Ch{p + 1:02d}"
            return lambda p: f"NX_{io_type}{unit + 1}_Bit{p:02d}"

        # LS Electric XGI
        base, slot = divmod(index, 12)
        if analog:
            return lambda p: f"B{base}S{slot:02d}.CH{p}"
        return lambda p: f"%{area}X{base}.{slot}.{p}"


def _signals(project: Project) -> dict[str, list[Signal]]:
    di: list[Signal] = [
        Signal("SYS", "MAIN_POWER_OK", "MAIN_POWER_OK (주전원 정상)"),
        Signal("SYS", "AUTO_MODE", "AUTO_MODE_SW (자동 운전 선택)"),
        Signal("SYS", "START_PB", "CYCLE_START_PB (운전 시작 버튼)"),
        Signal("SYS", "FAULT_RESET_PB", "FAULT_RESET_PB (알람 리셋 버튼)"),
        Signal("SYS", "STOP_PB_NC", "CYCLE_STOP_PB (운전 정지 버튼, NC)"),
    ]
    do: list[Signal] = [
        Signal("SYS", "LAMP_GREEN", "TOWER_LAMP_GREEN (운전 표시등)"),
        Signal("SYS", "LAMP_AMBER", "TOWER_LAMP_AMBER (대기 표시등)"),
        Signal("SYS", "LAMP_RED", "TOWER_LAMP_RED (이상 표시등)"),
        Signal("SYS", "BUZZER", "ALARM_BUZZER (경보 부저)"),
    ]
    ai: list[Signal] = []
    ao: list[Signal] = []

    for load in project.loads:
        qty = max(load.quantity, 1)
        for i in range(1, qty + 1):
            suffix = f"_{i:02d}" if qty > 1 else ""
            tag, name = f"{load.tag}{suffix}", f"{load.name}{suffix}"
            if load.load_type == "motor_dol":
                di.append(Signal(tag, "RUN_FB", f"{name} 운전 응답 (MC Aux)"))
                di.append(Signal(tag, "FAULT", f"{name} 과부하 이상 (THR Trip)"))
                do.append(Signal(tag, "RUN", f"{name} 기동 지령 (MC Coil)"))
            elif load.load_type == "motor_inv":
                di.append(Signal(tag, "RUN_FB", f"{name} 인버터 운전중 (RUN)"))
                di.append(Signal(tag, "FAULT", f"{name} 인버터 이상 (FAULT)"))
                do.append(Signal(tag, "RUN", f"{name} 정회전 지령 (FWD)"))
                do.append(Signal(tag, "DRIVE_RESET", f"{name} 이상 리셋 (RST)"))
                ao.append(Signal(tag, "SPEED", f"{name} 속도 지령 (0-10V)", "0-10V"))
            elif load.load_type == "servo":
                di.append(Signal(tag, "READY", f"{name} 서보 레디 (RDY)"))
                di.append(Signal(tag, "FAULT", f"{name} 서보 알람 (ALM)"))
                di.append(Signal(tag, "HOME", f"{name} 원점 센서 (HOME)"))
                do.append(Signal(tag, "RUN", f"{name} 서보 온 (SON)"))
                do.append(Signal(tag, "DRIVE_RESET", f"{name} 알람 클리어 (CLR)"))
            elif load.load_type == "heater":
                di.append(Signal(tag, "FAULT", f"{name} 과승온 알람 (OTP)"))
                do.append(Signal(tag, "RUN", f"{name} 히터 출력 허가 (EN)"))
                ai.append(Signal(tag, "TEMP", f"{name} 온도 센서 (4-20mA)", "4-20mA"))
            elif load.load_type == "solenoid_group":
                do.append(Signal(f"{load.tag}_{i:02d}", "VALVE", f"{load.name} 밸브 #{i:02d} 구동"))
            elif load.load_type == "sensor_group":
                di.append(Signal(f"{load.tag}_{i:02d}", "SENSE", f"{load.name} 감지 센서 #{i:02d}"))
            elif load.load_type == "safety_circuit":
                if i == 1:
                    di.append(Signal(load.tag, "SAFETY_OK", "안전 릴레이 정상 (SAFETY_OK)"))
                di.append(Signal(f"{load.tag}_{i:02d}", "ESTOP_MON", f"비상정지 #{i:02d} 상태 모니터링"))
    return {"DI": di, "DO": do, "AI": ai, "AO": ao}


def _safe_ident(text: str) -> str:
    """ASCII identifier fragment; characters no PLC editor accepts become underscores."""
    cleaned = "".join(ch if ch.isascii() and (ch.isalnum() or ch == "_") else "_" for ch in text.upper())
    while "__" in cleaned:
        cleaned = cleaned.replace("__", "_")
    return cleaned.strip("_")


def _comment(text: str) -> str:
    return " ".join(str(text).split()).replace("(*", "( *").replace("*)", "* )")


def build_plc_and_io(project: Project) -> tuple[list[PlcModule], list[PlcChannel], str]:
    """Generate I/O signals from SSOT loads, size PLC rack with spare ratio, and emit ST code."""
    signals = _signals(project)
    plc_vendor = project.settings.plc_vendor
    plc_cat = PLC_CATALOG[plc_vendor]
    spare = project.settings.io_spare_ratio

    modules: list[PlcModule] = []
    channels: list[PlcChannel] = []
    slot = 0
    for base_type in ("PSU", "CPU"):
        item = plc_cat.get(base_type)
        if item is None:  # the CPU is fed with 24 V DC directly
            continue
        modules.append(
            PlcModule(
                slot=slot,
                module_type=base_type,
                part_number=item.part_number,
                manufacturer=item.vendor,
                description=item.spec,
                channels=0,
                used_channels=0,
                start_address="-",
                end_address="-",
            )
        )
        slot += 1

    # A unit tag without any ASCII characters (e.g. "펌프") still needs a stable, readable symbol.
    unit_ident: dict[str, str] = {}
    for sigs in signals.values():
        for s in sigs:
            if s.unit_tag not in unit_ident:
                unit_ident[s.unit_tag] = _safe_ident(s.unit_tag) or f"UNIT{len(unit_ident) + 1:03d}"
    used_symbols: set[str] = set()

    addresser = _Addresser(plc_vendor)
    tb_idx = 1
    for io_type in ("DI", "DO", "AI", "AO"):
        sigs = signals[io_type]
        if not sigs:
            continue
        item = plc_cat[io_type]
        per_mod = item.channels
        required = math.ceil(len(sigs) * (1.0 + spare) - 1e-9)
        for m_idx in range(max(1, math.ceil(required / per_mod))):
            chunk = sigs[m_idx * per_mod : (m_idx + 1) * per_mod]
            address = addresser.module(io_type, per_mod)
            modules.append(
                PlcModule(
                    slot=slot,
                    module_type=io_type,
                    part_number=item.part_number,
                    manufacturer=item.vendor,
                    description=item.spec,
                    channels=per_mod,
                    used_channels=len(chunk),
                    start_address=address(0),
                    end_address=address(per_mod - 1),
                )
            )
            for pt_idx, s in enumerate(chunk):
                base_symbol = f"{io_type}_{unit_ident[s.unit_tag]}_{s.role}"
                symbol, n = base_symbol, 2
                while symbol in used_symbols:
                    symbol, n = f"{base_symbol}_{n}", n + 1
                used_symbols.add(symbol)
                channels.append(
                    PlcChannel(
                        channel_id=f"{io_type}_{slot}_{pt_idx:02d}",
                        io_type=io_type,
                        plc_address=address(pt_idx),
                        slot=slot,
                        point_index=pt_idx,
                        terminal_tag=f"-X2:{tb_idx:03d}",
                        wire_number=f"{io_type}{slot}{pt_idx:02d}",
                        unit_tag=s.unit_tag,
                        signal_name=s.name,
                        voltage=s.voltage,
                        role=s.role,
                        symbol=symbol,
                    )
                )
                tb_idx += 1
            slot += 1

    return modules, channels, build_st_program(project, channels).render(project)


@dataclass
class StVar:
    name: str
    type: str
    comment: str = ""
    address: str = ""  # only when it is valid after AT
    initial: str = ""

    def declare(self) -> str:
        at = f" AT {self.address}" if self.address else ""
        init = f" := {self.initial}" if self.initial else ""
        note = f"  (* {_comment(self.comment)} *)" if self.comment else ""
        return f"    {self.name}{at} : {self.type}{init};{note}"


@dataclass
class StProgram:
    """The control scaffold split the way PLCopen needs it: I/O map, shared globals, locals and body."""

    io_vars: list[StVar] = field(default_factory=list)
    shared: list[StVar] = field(default_factory=list)
    local: list[StVar] = field(default_factory=list)
    body: list[str] = field(default_factory=list)

    def render(self, project: Project) -> str:
        return "\n".join(
            [
                "(* ========================================================================= *)",
                f"(* Project : {_comment(project.name)} *)",
                f"(* PLC     : {project.settings.plc_vendor} | Standard: {project.settings.standard_profile} *)",
                "(* PanelCraft AI가 생성한 뼈대 코드입니다. 컴파일·시뮬레이션·현장 시운전 검증 전에는 사용하지 마세요. *)",
                "(* - cmd_* : 공정 시퀀스가 써 주는 기동 요청. 초기값 FALSE라 시퀀스를 작성하기 전에는 아무것도 기동하지 않습니다. *)",
                "(* - FAULT 입력은 TRUE = 이상 기준입니다. NC(페일세이프) 접점으로 배선하면 2번 단락에서 NOT을 붙이세요. *)",
                "(* - 비상정지는 안전 릴레이 하드와이어 회로가 담당하며 이 코드는 안전 기능이 아닙니다. *)",
                "(* - AT 주소를 쓰지 않는 툴(TIA, GX Works3, Studio 5000, Sysmac)은 I/O 표로 태그/라벨을 등록하세요. *)",
                "(* - Rockwell은 TON 대신 TONR 명령으로 바꿔야 합니다. *)" if project.settings.plc_vendor == "Rockwell Automation" else "",
                "(* ========================================================================= *)",
                "",
                "VAR_GLOBAL",
                *(v.declare() for v in self.io_vars),
                *(v.declare() for v in self.shared),
                "END_VAR",
                "",
                "PROGRAM PRG_MainControl",
                "VAR",
                *(v.declare() for v in self.local),
                "END_VAR",
                "",
                *self.body,
                "END_PROGRAM",
            ]
        ).replace("*)\n\n(* ====", "*)\n(* ====") + "\n"


def build_st_program(project: Project, channels: list[PlcChannel]) -> StProgram:
    """Control scaffold that declares every I/O point and drives every output exactly once."""
    vendor = project.settings.plc_vendor
    prog = StProgram()
    units: dict[str, dict[str, str]] = {}
    unit_names: dict[str, str] = {}
    for ch in channels:
        analog = ch.io_type in ("AI", "AO")
        use_at = vendor in AT_VENDORS and not (analog and vendor == "LS Electric")
        prog.io_vars.append(
            StVar(
                ch.symbol,
                ("REAL" if vendor == "Rockwell Automation" else "INT") if analog else "BOOL",
                ch.signal_name if use_at else f"{ch.plc_address} | {ch.signal_name}",
                ch.plc_address if use_at else "",
            )
        )
        units.setdefault(ch.unit_tag, {})[f"{ch.io_type}:{ch.role}"] = ch.symbol
        unit_names.setdefault(ch.unit_tag, ch.symbol[len(ch.io_type) + 1 : -len(ch.role) - 1] if ch.symbol.endswith(ch.role) else ch.symbol[3:])

    sys = units["SYS"]
    safety = [u["DI:SAFETY_OK"] for u in units.values() if "DI:SAFETY_OK" in u]
    prog.shared += [
        StVar("bSystemReady", "BOOL", "전원·안전·무고장", initial="FALSE"),
        StVar("bAnyFault", "BOOL", "래치된 고장 있음", initial="FALSE"),
        StVar("bAutoRunning", "BOOL", "자동 운전 중", initial="FALSE"),
    ]
    prog.local += [
        StVar("bResetEdge", "BOOL"),
        StVar("bResetPrev", "BOOL"),
        StVar("bStartEdge", "BOOL"),
        StVar("bStartPrev", "BOOL"),
        StVar("bBuzzerSilenced", "BOOL"),
    ]

    faults: list[str] = []
    latch: list[str] = []
    clear: list[str] = []
    outputs: list[str] = []
    for tag, u in units.items():
        run, fault = u.get("DO:RUN"), u.get("DI:FAULT")
        name = unit_names[tag]
        if valve := u.get("DO:VALVE"):
            prog.shared.append(StVar(f"cmd_{name}", "BOOL", f"{tag} 구동 요청", initial="FALSE"))
            outputs.append(f"{valve} := bAutoRunning AND cmd_{name};")
            continue
        if not run:
            continue
        prog.shared.append(StVar(f"cmd_{name}", "BOOL", f"{tag} 기동 요청", initial="FALSE"))
        prog.shared.append(StVar(f"flt_{name}", "BOOL", f"{tag} 고장 래치", initial="FALSE"))
        faults.append(f"flt_{name}")
        clear.append(f"    flt_{name} := FALSE;")
        if fault:
            latch.append(f"IF {fault} THEN flt_{name} := TRUE; END_IF;")
        if feedback := u.get("DI:RUN_FB"):
            prog.local.append(StVar(f"tonFb_{name}", "TON"))
            latch.append(f"tonFb_{name}(IN := {run} AND NOT {feedback}, PT := T#3s);")
            latch.append(f"IF tonFb_{name}.Q THEN flt_{name} := TRUE; END_IF;  (* 운전 응답 없음 *)")
        outputs.append(f"{run} := bAutoRunning AND cmd_{name} AND NOT flt_{name};")
        if drive_reset := u.get("DO:DRIVE_RESET"):
            outputs.append(f"{drive_reset} := {sys['DI:FAULT_RESET_PB']} AND {fault};")
        if speed := u.get("AO:SPEED"):
            num = "REAL" if vendor == "Rockwell Automation" else "INT"
            zero = "0.0" if num == "REAL" else "0"
            prog.shared.append(StVar(f"spd_{name}", num, f"{tag} 속도 지령 (모듈 분해능 기준 값)", initial=zero))
            outputs.append(f"IF {run} THEN {speed} := spd_{name}; ELSE {speed} := {zero}; END_IF;")

    prog.body = [
        "(* 1. 버튼 상승 에지 *)",
        f"bResetEdge := {sys['DI:FAULT_RESET_PB']} AND NOT bResetPrev;",
        f"bResetPrev := {sys['DI:FAULT_RESET_PB']};",
        f"bStartEdge := {sys['DI:START_PB']} AND NOT bStartPrev;",
        f"bStartPrev := {sys['DI:START_PB']};",
        "",
        "(* 2. 고장 감지·래치: 리셋해도 원인이 남아 있으면 같은 스캔에서 다시 래치됩니다. *)",
        *(["IF bResetEdge THEN", *clear, "END_IF;"] if clear else []),
        *latch,
        "bAnyFault := FALSE;",
        *(f"IF {f} THEN bAnyFault := TRUE; END_IF;" for f in faults),
        "",
        "(* 3. 시스템 준비 *)",
        *([] if safety else ["(* 주의: 이 프로젝트에는 안전 회로가 등록되어 있지 않습니다. *)"]),
        f"bSystemReady := {' AND '.join([sys['DI:MAIN_POWER_OK'], *safety])} AND NOT bAnyFault;",
        "",
        "(* 4. 자동 운전: 안전 복귀나 고장 리셋만으로 재기동하지 않고 시작 버튼을 다시 눌러야 합니다. *)",
        f"IF NOT bSystemReady OR NOT {sys['DI:AUTO_MODE']} OR NOT {sys['DI:STOP_PB_NC']} THEN",
        "    bAutoRunning := FALSE;",
        "ELSIF bStartEdge THEN",
        "    bAutoRunning := TRUE;",
        "END_IF;",
        "",
        "(* 5. 구동 출력 *)",
        *outputs,
        "",
        "(* 6. 타워램프·부저: 리셋 버튼을 누르면 부저만 먼저 멈춥니다. *)",
        "IF NOT bAnyFault THEN",
        "    bBuzzerSilenced := FALSE;",
        "ELSIF bResetEdge THEN",
        "    bBuzzerSilenced := TRUE;",
        "END_IF;",
        f"{sys['DO:LAMP_GREEN']} := bAutoRunning;",
        f"{sys['DO:LAMP_AMBER']} := bSystemReady AND NOT bAutoRunning;",
        f"{sys['DO:LAMP_RED']} := bAnyFault{''.join(f' OR NOT {s}' for s in safety)};",
        f"{sys['DO:BUZZER']} := bAnyFault AND NOT bBuzzerSilenced;",
    ]
    return prog
