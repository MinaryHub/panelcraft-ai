"""Read load schedules and company part lists (.xlsx, .csv) and the text of RFP documents (.pdf, .txt)."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
import zipfile
from collections.abc import Iterable
from datetime import date
from typing import Any, Optional

from openpyxl import load_workbook
from pydantic import ValidationError
from pypdf import PdfReader
from pypdf.errors import PyPdfError

from backend.config import MIB
from backend.engine.calculator import POWER_SYSTEM_SPECS
from backend.models import CustomCatalogItem, LoadUnit, ProjectSettings
from backend.part_text import stated_icu_ka

MAX_ROWS = 5000
MAX_COLUMNS = 60
MAX_UNPACKED_BYTES = 100 * MIB
MAX_PDF_PAGES = 300
MAX_TEXT_CHARS = 400_000


class ImportFileError(ValueError):
    """The file cannot be read. The message is safe to show to the user."""


# -- tables ------------------------------------------------------------------------


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()


def _read_xlsx(data: bytes) -> list[list[str]]:
    """Rows of the first visible worksheet that has any."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_UNPACKED_BYTES:
                raise ImportFileError("The workbook is too large when unpacked.")
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            rows = [
                [_cell_text(value) for value in row]
                for row in sheet.iter_rows(max_row=MAX_ROWS + 1, max_col=MAX_COLUMNS, values_only=True)
            ]
            rows = [row for row in rows if any(row)]
            if rows:
                return rows
        return []
    except ImportFileError:
        raise
    except Exception as exc:  # openpyxl raises many different types for damaged files
        raise ImportFileError("This is not a readable Excel workbook (.xlsx).") from exc


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportFileError("The text encoding is not supported. Save the file as UTF-8.")


def _read_csv(data: bytes) -> list[list[str]]:
    text = _decode_text(data)
    first_line = text.lstrip().split("\n", 1)[0]
    delimiter = max(",;\t", key=first_line.count)
    try:
        rows = []
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            if any(cell.strip() for cell in row):
                rows.append([cell.strip() for cell in row[:MAX_COLUMNS]])
            if len(rows) > MAX_ROWS + 1:
                break
        return rows
    except csv.Error as exc:
        raise ImportFileError("This is not a readable CSV file.") from exc


def read_tabular_rows(filename: str, data: bytes) -> list[list[str]]:
    if data[:4] == b"\xd0\xcf\x11\xe0" or filename.lower().endswith(".xls"):
        raise ImportFileError("The old .xls format is not supported. Save the file as .xlsx or .csv.")
    rows = _read_xlsx(data) if data[:2] == b"PK" or filename.lower().endswith(".xlsx") else _read_csv(data)
    if len(rows) > MAX_ROWS:
        raise ImportFileError(f"The table has more than {MAX_ROWS} rows.")
    return rows


def _normalize(text: str) -> str:
    return re.sub(r"[\s_\-/·.()\[\]]+", "", text.lower())


_WHOLE_WORDS = ("icu", "amp")  # short names that other words contain


class _Table:
    """Data rows addressed by column names instead of positions."""

    def __init__(self, filename: str, data: bytes, columns: dict[str, tuple[str, ...]]) -> None:
        rows = read_tabular_rows(filename, data)
        if len(rows) < 2:
            raise ImportFileError("The table needs a header row and at least one data row.")
        self.header = [_normalize(cell) for cell in rows[0]]
        self.titles = [cell.lower() for cell in rows[0]]
        self.rows = rows[1:]
        self.index: dict[str, int] = {}
        # An exact header wins over one that only contains the name, and no column is used twice.
        for exact in (True, False):
            for key, names in columns.items():
                if key not in self.index:
                    self._assign(key, names, exact)

    def _assign(self, key: str, names: tuple[str, ...], exact: bool) -> None:
        for name in names:
            for i, header in enumerate(self.header):
                found = header == name if exact else name in header
                if found and name in _WHOLE_WORDS and not re.search(rf"(?<![a-z]){name}(?![a-z])", self.titles[i]):
                    continue  # "Particulars" is not a breaking capacity
                if found and i not in self.index.values():
                    self.index[key] = i
                    return

    def cell(self, row: list[str], key: str) -> str:
        i = self.index.get(key, -1)
        return row[i].strip() if 0 <= i < len(row) else ""


_NUMBER = re.compile(r"-?\d+(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?")


def _number(text: str) -> Optional[float]:
    match = _NUMBER.search(text)
    return float(match.group().replace(",", "")) if match else None


def _breaking_capacity_ka(text: str) -> Optional[float]:
    """``36``, ``36 kA``, ``415V 36kA`` or ``50/36/25``, of which the smallest one is safe at every voltage."""
    stated = stated_icu_ka(text)
    if stated is None and re.fullmatch(r"[\d.\s]+(?:/[\d.\s]+)+", text.strip()):
        stated = stated_icu_ka(f"{text} kA")
    return _number(text) if stated is None else stated


def _power_kw(text: str) -> Optional[float]:
    """``1.5``, ``1.5kW``, ``750 W`` or ``2 HP``."""
    value = _number(text)
    if value is None:
        return None
    unit = text.lower()
    if re.search(r"\d\s*(hp|마력)", unit):
        return round(value * 0.7457, 3)
    return round(value / 1000, 4) if re.search(r"\d\s*w\b", unit) else value


def _voltage(text: str) -> Optional[int]:
    """The number next to V, or a single plain number: ``3상 380V`` -> 380."""
    match = re.search(r"(\d+)\s*v", text.lower())
    value = float(match.group(1)) if match else _number(text)
    return int(value) if value else None


def _match_alias(text: str, aliases: dict[str, str]) -> Optional[str]:
    """Exact match, else the longest alias that is contained in the text."""
    normalized = _normalize(text)
    if not normalized:
        return None
    keys = {_normalize(key): value for key, value in aliases.items()}
    if normalized in keys:
        return keys[normalized]
    contained = [key for key in keys if len(key) >= 2 and key in normalized]
    # "AC servo motor" is a servo: the general word only decides when nothing else matches.
    return keys[max(contained, key=lambda key: (key not in ("motor", "모터"), len(key)))] if contained else None


def _reason(exc: ValidationError) -> str:
    first = exc.errors()[0]
    return f"{'.'.join(str(part) for part in first['loc'])}: {first['msg']}"


# -- load schedule -----------------------------------------------------------------

LOAD_TYPE_ALIASES: dict[str, str] = {
    "motor_inv": "motor_inv", "inv": "motor_inv", "inverter": "motor_inv", "vfd": "motor_inv", "인버터": "motor_inv",
    "인버터모터": "motor_inv",
    "motor_dol": "motor_dol", "dol": "motor_dol", "motor": "motor_dol", "pump": "motor_dol", "직입": "motor_dol",
    "직입모터": "motor_dol", "모터": "motor_dol", "펌프": "motor_dol", "블로워": "motor_dol",
    "servo": "servo", "서보": "servo", "서보모터": "servo", "서보축": "servo",
    "heater": "heater", "히터": "heater",
    "solenoid_group": "solenoid_group", "solenoid": "solenoid_group", "valve": "solenoid_group",
    "솔레노이드": "solenoid_group", "밸브": "solenoid_group",
    "sensor_group": "sensor_group", "sensor": "sensor_group", "센서": "sensor_group",
    "safety_circuit": "safety_circuit", "safety": "safety_circuit", "estop": "safety_circuit", "안전": "safety_circuit",
    "안전회로": "safety_circuit", "비상정지": "safety_circuit",
}
DC_LOADS = ("solenoid_group", "sensor_group", "safety_circuit")

_LOAD_COLUMNS: dict[str, tuple[str, ...]] = {
    "tag": ("tag", "태그", "기기태그", "기호"),
    "type": ("type", "loadtype", "유형", "구분", "종류"),
    "name": ("name", "부하명", "유닛명", "품명", "명칭", "설명"),
    "power": ("kw", "power", "용량", "출력"),
    "quantity": ("qty", "quantity", "수량", "대수", "점수"),
    "voltage": ("volt", "voltage", "전압", "전원"),
    "phases": ("phase", "phases", "상수"),
    "cable": ("cable", "length", "케이블", "거리"),
    "safety": ("안전등급", "safety", "pl"),
}


def _supply_of(load_type: str, power_kw: float, voltage_text: str, phases_text: str, settings: ProjectSettings) -> tuple[int, int]:
    """Voltage and phases of a row; empty cells follow the supply of the project."""
    if load_type in DC_LOADS:
        return 24, 0
    supply_v, supply_phases = POWER_SYSTEM_SPECS[settings.power_system]
    volts = _voltage(voltage_text) or (220 if load_type == "servo" else supply_v)
    stated = _number(phases_text)
    if stated is None:
        match = re.search(r"([13])\s*(?:상|p\b|ph)", voltage_text.lower())
        stated = float(match.group(1)) if match else (1.0 if "단상" in voltage_text else None)
    if stated in (1, 3):
        return volts, int(stated)
    if supply_phases == 1:
        return volts, 1
    return volts, 1 if volts <= 240 < supply_v and power_kw < 1.5 else 3


def parse_loads_file(
    filename: str, data: bytes, settings: Optional[ProjectSettings] = None
) -> tuple[list[LoadUnit], int, list[str]]:
    """Returns the load units, the number of skipped rows and a message for each of them."""
    settings = settings or ProjectSettings()
    table = _Table(filename, data, _LOAD_COLUMNS)
    if "type" not in table.index and "name" not in table.index:
        raise ImportFileError("No column for the load type or name was found. Use the template as a starting point.")
    units: list[LoadUnit] = []
    warnings: list[str] = []
    skipped = 0
    for number, row in enumerate(table.rows, start=2):
        type_text, name = table.cell(row, "type"), table.cell(row, "name")
        load_type = _match_alias(type_text, LOAD_TYPE_ALIASES) or _match_alias(name, LOAD_TYPE_ALIASES)
        if load_type is None:
            skipped += 1
            warnings.append(f"Row {number} skipped: unknown load type '{type_text}'")
            continue
        power = _power_kw(table.cell(row, "power"))
        if power is None:
            power = 0.0 if load_type in DC_LOADS else 1.5
            if load_type not in DC_LOADS:
                warnings.append(f"Row {number}: no power given, 1.5 kW assumed. Please check it.")
        quantity, cable = _number(table.cell(row, "quantity")), _number(table.cell(row, "cable"))
        stated = {"power_kw": load_type in DC_LOADS or table.cell(row, "power"), "quantity": quantity, "cable_length_m": cable}
        volts, phases = _supply_of(load_type, power, table.cell(row, "voltage"), table.cell(row, "phases"), settings)
        tag = table.cell(row, "tag") or f"UNIT_{number - 1:02d}"
        level = re.search(r"PL\s*([CDE])", table.cell(row, "safety").upper())
        try:
            units.append(
                LoadUnit(
                    id=f"imp_{uuid.uuid4().hex[:12]}", tag=tag, name=name or tag, load_type=load_type,  # type: ignore[arg-type]
                    power_kw=0.0 if load_type in DC_LOADS else power,
                    quantity=1 if quantity is None else round(quantity), voltage=volts, phases=phases,
                    cable_length_m=cable or 15.0,
                    assumed=[name for name, value in stated.items() if not value],  # type: ignore[misc]
                    power_factor=1.0 if load_type == "heater" else 0.85,
                    efficiency=1.0 if load_type == "heater" else 0.88,
                    safety_level=(f"PL{level.group(1).lower()}" if level else "PLd") if load_type == "safety_circuit" else None,  # type: ignore[arg-type]
                )
            )
        except ValidationError as exc:
            skipped += 1
            warnings.append(f"Row {number} skipped: {_reason(exc)}")
    return units, skipped, warnings


# -- company parts -----------------------------------------------------------------

CATEGORY_ALIASES: dict[str, str] = {
    "mccb": "MCCB", "mcb": "MCCB", "breaker": "MCCB", "차단기": "MCCB",
    "mc": "MC", "contactor": "MC", "접촉기": "MC", "전자접촉기": "MC", "전자개폐기": "MC",
    "inverter": "INVERTER", "vfd": "INVERTER", "인버터": "INVERTER",
    "servo": "SERVO", "서보": "SERVO",
    "transformer": "TRANSFORMER", "변압기": "TRANSFORMER", "트랜스": "TRANSFORMER",
    "smps": "SMPS", "powersupply": "SMPS", "전원공급기": "SMPS", "파워서플라이": "SMPS",
}

_CATALOG_COLUMNS: dict[str, tuple[str, ...]] = {
    "category": ("category", "분류", "카테고리", "품목"),
    "part": ("partnumber", "partno", "pn", "파트넘버", "형명", "모델명", "품번"),
    "manufacturer": ("manufacturer", "vendor", "maker", "제조사", "메이커"),
    "price": ("price", "단가", "가격", "krw"),
    "lead": ("leadtime", "lead", "납기"),
    "icu": ("icu", "차단용량", "breakingcapacity"),  # before "용량", which it contains
    "rated": ("rated", "rating", "정격", "용량", "전류", "kw", "kva", "amp"),
    "spec": ("spec", "규격", "사양", "설명"),
}


def parse_catalog_file(filename: str, data: bytes) -> tuple[list[CustomCatalogItem], list[str]]:
    """Returns the parts and a message for each row that needs attention."""
    table = _Table(filename, data, _CATALOG_COLUMNS)
    missing = [key for key in ("category", "part", "rated") if key not in table.index]
    if missing:
        raise ImportFileError(f"Missing columns: {', '.join(missing)}. Use the template as a starting point.")
    items: dict[str, CustomCatalogItem] = {}
    warnings: list[str] = []
    for number, row in enumerate(table.rows, start=2):
        category_text, part = table.cell(row, "category"), table.cell(row, "part")
        category = _match_alias(category_text, CATEGORY_ALIASES)
        if category is None or not part:
            warnings.append(f"Row {number} skipped: category ({category_text}) or part number ({part}) is missing")
            continue
        rated_text = table.cell(row, "rated")
        rated = _power_kw(rated_text) if category in ("INVERTER", "SERVO") else _number(rated_text)
        if not rated or rated <= 0:
            warnings.append(f"Row {number} skipped: no rated value (A, kW or kVA) above 0 ({part})")
            continue
        maker = table.cell(row, "manufacturer") or "사내표준"
        # The same part always gets the same id, and two different parts never share one.
        digest = hashlib.sha256(f"{category}|{maker}|{part}".casefold().encode()).hexdigest()[:16]
        lead = _number(table.cell(row, "lead"))
        icu = _breaking_capacity_ka(table.cell(row, "icu")) if category == "MCCB" else None
        try:
            item = CustomCatalogItem(
                id=f"CUST-{category}-{digest}", category=category,  # type: ignore[arg-type]
                manufacturer=maker, part_number=part, rated_value=rated,
                spec=table.cell(row, "spec") or f"{maker} {category} {rated:g}",
                unit_price_krw=round(_number(table.cell(row, "price")) or 0),
                lead_time_days=3 if lead is None else round(lead), icu_ka=icu,
            )
        except ValidationError as exc:
            warnings.append(f"Row {number} skipped: {_reason(exc)}")
            continue
        if item.id in items:
            warnings.append(f"Row {number}: the part appears twice, the last row is used ({part})")
        if not item.unit_price_krw:
            warnings.append(f"Row {number}: no price given, 0 is used ({part})")
        items[item.id] = item
    return list(items.values()), warnings


# -- RFP documents -----------------------------------------------------------------


def extract_pdf_text(data: bytes) -> str:
    """Text of a PDF, or of a plain text file. Scanned pages contain no text."""
    if not data.lstrip()[:5].startswith(b"%PDF"):
        text = _decode_text(data)
        if re.search(r"[\x00-\x08\x0e-\x1f]", text):
            raise ImportFileError("This is not a PDF or text file.")
        return text[:MAX_TEXT_CHARS]
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ImportFileError("The PDF is protected with a password.")
        parts: list[str] = []
        length = 0
        for page in reader.pages[:MAX_PDF_PAGES]:
            text = page.extract_text()
            parts.append(text)
            length += len(text)
            if length > MAX_TEXT_CHARS:
                break
    except ImportFileError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as exc:
        raise ImportFileError("The PDF is damaged or uses an unsupported feature.") from exc
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in "\n".join(parts).splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT_CHARS]


# -- templates ---------------------------------------------------------------------


def _template(rows: Iterable[Iterable[str]]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer).writerows(rows)
    return "\ufeff" + buffer.getvalue()


def export_load_template_csv() -> str:
    return _template([
        ["태그(Tag)", "부하명(Name)", "유형(Type)", "용량(kW)", "수량(Qty)", "전압(V)", "케이블길이(m)", "안전등급(PL)"],
        ["CONV_01", "메인 컨베이어 인버터", "인버터", "1.5", "4", "380", "20", ""],
        ["LIFT_01", "리프트 서보 축", "서보", "0.75", "2", "220", "15", ""],
        ["PUMP_01", "순환 펌프 모터", "직입모터", "2.2", "1", "380", "18", ""],
        ["HTR_01", "예열 히터 존", "히터", "3.0", "1", "380", "12", ""],
        ["SOL_01", "공압 솔레노이드 그룹", "솔레노이드", "0", "12", "24", "10", ""],
        ["SEN_01", "근접/광전 센서 그룹", "센서", "0", "16", "24", "12", ""],
        ["SAFETY_01", "라인 비상정지 회로", "안전회로", "0", "2", "24", "10", "PLd"],
    ])


def export_catalog_template_csv() -> str:
    return _template([
        ["분류(Category)", "제조사(Manufacturer)", "파트넘버(PartNumber)", "정격값(A, kW 또는 kVA)", "차단용량(Icu, kA)", "규격(Spec)", "단가(KRW)", "납기(Days)"],
        ["MCCB", "LS Electric", "ABS50c-CUST-30A", "30", "14", "사내표준 MCCB 3P 50AF/30AT", "49000", "2"],
        ["MC", "LS Electric", "MC-18b-STD-24V", "18", "", "사내표준 전자접촉기 18A DC24V", "26500", "1"],
        ["INVERTER", "LS Electric", "LSLV0015G100-STD", "1.5", "", "사내표준 인버터 3P 380V 1.5kW", "295000", "3"],
        ["SERVO", "Mitsubishi Electric", "MR-J5-70G-STD", "0.75", "", "사내표준 서보 드라이브 750W", "590000", "5"],
        ["SMPS", "MeanWell", "NDR-240-24-STD", "10", "", "사내표준 SMPS DC24V 10A", "61000", "2"],
        ["TRANSFORMER", "-", "TR-3K-380-220-STD", "3", "", "사내표준 변압기 3kVA 380/220V", "350000", "7"],
    ])
