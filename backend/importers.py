"""Importers for Excel (.xlsx) / CSV load schedules and part lists, and for RFP documents (PDF / text).

A value that is missing or unreadable is never replaced silently: a missing capacity stays 0 (which the design check
reports as an ERROR) and any other default is written into the load's notes with the ``[가정]`` marker.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import uuid
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import Optional

from pydantic import ValidationError

from backend.models import CustomCatalogItem, LoadUnit

ASSUMED = "[가정]"
MAX_ROWS = 5000
MAX_COLUMNS = 256
MAX_UNZIPPED_BYTES = 80 * 1024 * 1024
MAX_PDF_PAGES = 300
MAX_TEXT_CHARS = 200_000
HP_TO_KW = 0.7457


class ImportFileError(ValueError):
    """The uploaded file cannot be read at all; the message is shown to the user."""


# ---------------------------------------------------------------------------
# Generic Excel (.xlsx) & CSV Tabular Reader
# ---------------------------------------------------------------------------

def _col_letters_to_index(col_ref: str) -> int:
    idx = 0
    for ch in col_ref:
        if not ch.isalpha():
            break
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return max(0, idx - 1)


def _parse_xml(data: bytes) -> ET.Element:
    if b"<!DOCTYPE" in data[:4096]:
        raise ImportFileError("지원하지 않는 형식의 엑셀 파일입니다.")
    return ET.fromstring(data)


def _first_sheet_path(zf: zipfile.ZipFile) -> Optional[str]:
    """The first visible sheet as ordered in the workbook, not by file name."""
    names = set(zf.namelist())
    fallback = sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    if {"xl/workbook.xml", "xl/_rels/workbook.xml.rels"} <= names:
        targets = {r.attrib.get("Id"): r.attrib.get("Target", "") for r in _parse_xml(zf.read("xl/_rels/workbook.xml.rels"))}
        for sheet in _parse_xml(zf.read("xl/workbook.xml")).iter():
            if not sheet.tag.endswith("}sheet") or sheet.attrib.get("state", "visible") != "visible":
                continue
            rel = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
            target = targets.get(rel, "")
            path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            if path in names:
                return path
    return fallback[0] if fallback else None


def read_xlsx_rows(data: bytes) -> list[list[str]]:
    """Parse the first visible worksheet of an .xlsx file using the standard library only."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_UNZIPPED_BYTES:
                raise ImportFileError("압축을 풀면 너무 큰 엑셀 파일입니다. 부하표 시트만 남겨 다시 저장하세요.")
            shared_strings: list[str] = []
            if "xl/sharedStrings.xml" in zf.namelist():
                for si in _parse_xml(zf.read("xl/sharedStrings.xml")):
                    if si.tag.endswith("}si"):
                        shared_strings.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
            sheet_path = _first_sheet_path(zf)
            if not sheet_path:
                return []
            sheet_root = _parse_xml(zf.read(sheet_path))
    except (zipfile.BadZipFile, ET.ParseError, KeyError, RuntimeError, NotImplementedError) as exc:
        raise ImportFileError("엑셀 파일을 읽을 수 없습니다. 손상되었거나 암호가 걸린 파일인지 확인하세요.") from exc

    rows: list[list[str]] = []
    for row_el in sheet_root.iter():
        if not row_el.tag.endswith("}row"):
            continue
        row_map: dict[int, str] = {}
        next_col = 0
        for c_el in row_el:
            if not c_el.tag.endswith("}c"):
                continue
            ref = c_el.attrib.get("r", "")
            col_idx = _col_letters_to_index(ref) if ref else next_col
            next_col = col_idx + 1
            if col_idx >= MAX_COLUMNS:
                continue
            cell_type = c_el.attrib.get("t", "")
            val = ""
            if cell_type == "inlineStr":
                val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t"))
            elif cell_type != "e":  # an error cell such as #REF! has no usable value
                v_el = next((ch for ch in c_el if ch.tag.endswith("}v")), None)
                if v_el is not None and v_el.text is not None:
                    val = v_el.text
                    if cell_type == "s":
                        s_idx = int(val) if val.strip().isdigit() else -1
                        val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
            row_map[col_idx] = val.strip()
        row_vals = [row_map.get(i, "") for i in range(max(row_map) + 1)] if row_map else []
        if any(row_vals):
            rows.append(row_vals)
        if len(rows) > MAX_ROWS:
            raise ImportFileError(f"행이 너무 많습니다 (최대 {MAX_ROWS}행).")
    return rows


def _decode_text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for enc in ("utf-8-sig", "cp949"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def read_tabular_rows(filename: str, data: bytes) -> list[list[str]]:
    """Read rows from .xlsx or .csv (UTF-8 / UTF-8-BOM / UTF-16 / CP949; comma, semicolon or tab)."""
    if data[:4] == b"\xd0\xcf\x11\xe0":
        raise ImportFileError("구형 .xls 이거나 암호가 걸린 파일입니다. 엑셀에서 암호 없는 .xlsx 또는 .csv로 저장한 뒤 올려 주세요.")
    if data[:2] == b"PK":
        return read_xlsx_rows(data)
    if filename.lower().endswith(".xlsx"):
        raise ImportFileError("엑셀(.xlsx) 파일이 아닙니다.")
    text = _decode_text(data)
    sample = "\n".join(text.splitlines()[:20])
    delimiter = max(",;\t", key=sample.count) if sample else ","
    rows: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            if any(c.strip() for c in row):
                rows.append([cell.strip() for cell in row[:MAX_COLUMNS]])
            if len(rows) > MAX_ROWS:
                raise ImportFileError(f"행이 너무 많습니다 (최대 {MAX_ROWS}행).")
    except csv.Error as exc:
        raise ImportFileError(f"CSV를 읽을 수 없습니다: {exc}") from exc
    return rows


def _norm(text: str) -> str:
    return re.sub(r"[\s_\-]+", "", text.lower())


def _find_col(headers: list[str], candidates: list[str], exclude: tuple[int, ...] = ()) -> int:
    """Index of the first header matching a candidate. Short ASCII names must stand alone ("pl" is not "supplier")."""
    for cand in candidates:
        c = _norm(cand)
        pattern = rf"(?<![a-z]){re.escape(c)}(?![a-z])" if len(c) <= 3 and c.isascii() else re.escape(c)
        for i, h in enumerate(headers):
            if i not in exclude and re.search(pattern, _norm(h)):
                return i
    return -1


def _header_row(rows: list[list[str]], groups: list[list[str]], minimum: int) -> int:
    """Real schedules carry title rows above the header: take the first row that names enough known columns."""
    for idx, row in enumerate(rows[:30]):
        if sum(1 for g in groups if _find_col(row, g) >= 0) >= minimum:
            return idx
    return -1


_NUMBER = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:[.,]\d+)?"


def _numbers(text: str) -> list[float]:
    found = []
    for raw in re.findall(_NUMBER, text or ""):
        grouped = re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", raw)
        found.append(float(raw.replace(",", "") if grouped else raw.replace(",", ".")))
    return found


def _number(text: str) -> Optional[float]:
    """The number in a cell; ``None`` when there is none, it is negative or it is ambiguous ("380/220", "1.5~2.2")."""
    if re.match(r"\s*-\s*\d", text or ""):
        return None
    sci = re.fullmatch(r"\s*(\d+(?:\.\d+)?[eE][+-]?\d+)\s*", text or "")  # how Excel stores some values
    if sci:
        return float(sci.group(1))
    values = _numbers(text)
    return values[0] if len(values) == 1 else None


def parse_kw(cell: str, header: str = "") -> Optional[float]:
    """Capacity in kW. The unit comes from the cell, else from the column header, else kW."""
    value = _number(cell)
    if value is None:
        return None
    for text in (cell.lower(), header.lower()):
        if re.search(r"kw|㎾", text):
            return value
        if re.search(r"hp|마력", text):
            return round(value * HP_TO_KW, 3)
        if re.search(r"(?<![a-z])w(?![a-z])|와트", text):
            return round(value / 1000.0, 4)
    return value


# ---------------------------------------------------------------------------
# Load Schedule Importer (Excel / CSV -> list[LoadUnit])
# ---------------------------------------------------------------------------

DC_LOAD_TYPES = ("solenoid_group", "sensor_group", "safety_circuit")
LOAD_TYPE_LABEL = {
    "motor_inv": "인버터", "motor_dol": "직입 모터", "servo": "서보", "heater": "히터",
    "solenoid_group": "솔레노이드", "sensor_group": "센서", "safety_circuit": "안전 회로",
}

LOAD_TYPE_ALIASES: dict[str, str] = {
    "motor_inv": "motor_inv",
    "inv": "motor_inv",
    "vfd": "motor_inv",
    "인버터": "motor_inv",
    "인버터모터": "motor_inv",
    "motor_dol": "motor_dol",
    "dol": "motor_dol",
    "motor": "motor_dol",
    "펌프": "motor_dol",
    "블로워": "motor_dol",
    "송풍기": "motor_dol",
    "직입": "motor_dol",
    "직입모터": "motor_dol",
    "모터": "motor_dol",
    "servo": "servo",
    "서보": "servo",
    "서보축": "servo",
    "heater": "heater",
    "히터": "heater",
    "solenoid_group": "solenoid_group",
    "solenoid": "solenoid_group",
    "솔레노이드": "solenoid_group",
    "밸브": "solenoid_group",
    "sensor_group": "sensor_group",
    "sensor": "sensor_group",
    "센서": "sensor_group",
    "safety_circuit": "safety_circuit",
    "safety": "safety_circuit",
    "안전": "safety_circuit",
    "안전회로": "safety_circuit",
    "비상정지": "safety_circuit",
    "estop": "safety_circuit",
}


def _match_alias(text: str, aliases: dict[str, str]) -> Optional[str]:
    """Exact name first, then the longest alias contained in the text (so "MCCB" is not read as "MC")."""
    key = _norm(text)
    if not key:
        return None
    if key in aliases:
        return aliases[key]
    for alias in sorted(aliases, key=len, reverse=True):
        a = _norm(alias)
        pattern = rf"(?<![a-z]){re.escape(a)}(?![a-z])" if len(a) <= 3 and a.isascii() else re.escape(a)
        if re.search(pattern, key):
            return aliases[alias]
    return None


def parse_safety_level(text: str) -> Optional[str]:
    """PLc / PLd / PLe. "PLC" in capitals is a controller, not a performance level."""
    m = re.search(r"(?<![A-Za-z])PL\s?[=:]?\s?([cde]|[DE])(?![A-Za-z])", text or "")
    return f"PL{m.group(1).lower()}" if m else None


_LOAD_COLUMNS = {
    "tag": ["태그", "tag", "기기번호", "unittag"],
    "name": ["부하명", "유닛명", "명칭", "품명", "name", "description", "설명"],
    "type": ["유형", "부하종류", "기동방식", "종류", "구분", "loadtype", "type"],
    "kw": ["용량", "정격출력", "kw", "power", "출력", "hp"],
    "qty": ["수량", "대수", "점수", "qty", "quantity"],
    "volt": ["전압", "volt"],
    "cable": ["케이블", "거리", "cable", "length"],
    "safety": ["안전등급", "safety", "pl"],
}


def parse_loads_file(
    filename: str, data: bytes, system_voltage: int = 380, system_phases: int = 3
) -> tuple[list[LoadUnit], int, list[str]]:
    """Parse an Excel/CSV load schedule into SSOT LoadUnit records."""
    rows = read_tabular_rows(filename, data)
    head = _header_row(rows, [_LOAD_COLUMNS["name"] + _LOAD_COLUMNS["tag"], _LOAD_COLUMNS["type"], _LOAD_COLUMNS["kw"], _LOAD_COLUMNS["qty"]], 2)
    if head < 0 or len(rows) < head + 2:
        return [], 0, ["머리글 행을 찾지 못했습니다. 부하명·유형·용량(kW)·수량 열이 있어야 합니다. 템플릿 파일을 참고하세요."]

    headers = rows[head]
    col: dict[str, int] = {}
    for key, names in _LOAD_COLUMNS.items():
        col[key] = _find_col(headers, names, exclude=tuple(i for i in col.values() if i >= 0))
    kw_header = headers[col["kw"]] if col["kw"] >= 0 else ""

    units: list[LoadUnit] = []
    skipped = 0
    warnings: list[str] = []
    used_tags: set[str] = set()

    for r_idx, row in enumerate(rows[head + 1 :], start=head + 2):
        def cell(key: str) -> str:
            return row[col[key]].strip() if 0 <= col[key] < len(row) else ""

        def skip(reason: str) -> None:
            nonlocal skipped
            skipped += 1
            warnings.append(f"{r_idx}행 건너뜀: {reason}")

        assumed: list[str] = []
        load_type = _match_alias(cell("type"), LOAD_TYPE_ALIASES)
        if not load_type:
            load_type = _match_alias(cell("name"), LOAD_TYPE_ALIASES)
            if not load_type:
                skip(f"인식할 수 없는 부하 유형 '{cell('type')}' ({cell('name') or cell('tag') or '이름 없음'})")
                continue
            assumed.append(f"유형 {LOAD_TYPE_LABEL[load_type]}(부하명으로 추정)")
        is_dc = load_type in DC_LOAD_TYPES

        qty = _number(cell("qty"))
        if cell("qty") and (qty is None or qty < 1 or qty != int(qty)):
            skip(f"수량 '{cell('qty')}'을(를) 읽을 수 없습니다")
            continue
        if qty is None:
            assumed.append("수량 1")
            qty = 1

        kw = 0.0
        if not is_dc:
            parsed = parse_kw(cell("kw"), kw_header)
            if parsed is None or parsed <= 0:
                warnings.append(f"{r_idx}행: 용량 '{cell('kw')}'을(를) 읽을 수 없어 0kW로 넣었습니다. 정격용량을 입력해야 설계가 완료됩니다.")
            else:
                kw = parsed

        if is_dc:
            volt, phases = 24, 0
        else:
            default_v = 220 if load_type == "servo" else system_voltage
            parsed_v = _number(cell("volt"))
            if parsed_v is None:
                volt = default_v
                assumed.append(f"전압 {volt}V" + (f"(원문 '{cell('volt')}')" if cell("volt") else ""))
            else:
                volt = int(round(parsed_v))
            single = re.search(r"단상|1\s*상|1\s*(?:ph|p|φ|Φ)(?![a-z])", " ".join((cell("volt"), cell("name"))), re.IGNORECASE)
            if load_type == "servo":
                phases = 1 if single or (volt <= 240 and kw < 1.5) else 3
            else:
                phases = 1 if single or system_phases == 1 else 3

        cable = _number(cell("cable"))
        if cable is None or cable <= 0:
            cable = 15.0
            assumed.append("케이블 길이 15m")

        safety_level = None
        if load_type == "safety_circuit":
            safety_level = parse_safety_level(cell("safety")) or parse_safety_level(cell("name"))
            if not safety_level:
                safety_level = "PLd"
                assumed.append("안전등급 PLd")

        base_tag = tag = re.sub(r"\s+", "_", cell("tag")) or f"UNIT_{r_idx - head - 1:02d}"
        seq = 2
        while tag.upper() in used_tags:
            tag = f"{base_tag}_{seq:02d}"
            seq += 1
        if tag != base_tag:
            warnings.append(f"{r_idx}행: 태그 '{base_tag}'이(가) 중복되어 '{tag}'로 바꿨습니다.")
        used_tags.add(tag.upper())

        try:
            units.append(
                LoadUnit(
                    id=f"imp_{uuid.uuid4().hex[:10]}",
                    tag=tag,
                    name=cell("name") or tag,
                    load_type=load_type,  # type: ignore[arg-type]
                    power_kw=kw,
                    quantity=int(qty),
                    voltage=volt,
                    phases=phases,
                    cable_length_m=max(1.0, cable),
                    power_factor=1.0 if load_type == "heater" else 0.85,
                    efficiency=1.0 if load_type == "heater" else 0.88,
                    safety_level=safety_level,  # type: ignore[arg-type]
                    notes=f"{ASSUMED} {', '.join(assumed)}" if assumed else "",
                )
            )
        except ValidationError as exc:
            fields = ", ".join(str(err["loc"][-1]) for err in exc.errors())
            skip(f"허용 범위를 벗어난 값이 있습니다 ({fields})")
            continue
        if assumed:
            warnings.append(f"{r_idx}행 ({tag}): 비어 있어 가정한 값 — {', '.join(assumed)}")

    return units, skipped, warnings


# ---------------------------------------------------------------------------
# Company Custom Component Catalog Importer (Excel / CSV)
# ---------------------------------------------------------------------------

CAT_ALIASES: dict[str, str] = {
    "mccb": "MCCB",
    "mcb": "MCCB",
    "elcb": "MCCB",
    "차단기": "MCCB",
    "breaker": "MCCB",
    "mc": "MC",
    "접촉기": "MC",
    "전자접촉기": "MC",
    "contactor": "MC",
    "inverter": "INVERTER",
    "vfd": "INVERTER",
    "인버터": "INVERTER",
    "servo": "SERVO",
    "서보": "SERVO",
    "smps": "SMPS",
    "전원공급기": "SMPS",
    "powersupply": "SMPS",
    "transformer": "TRANSFORMER",
    "변압기": "TRANSFORMER",
    "트랜스": "TRANSFORMER",
}

_CAT_COLUMNS = {
    "icu": ["icu", "차단용량", "breakingcapacity"],
    "category": ["분류", "카테고리", "품목", "category"],
    "manufacturer": ["제조사", "메이커", "manufacturer", "vendor", "maker"],
    "part": ["파트넘버", "형명", "모델명", "품번", "partnumber", "partno", "model", "pn"],
    "rated": ["정격", "rated", "전류", "용량", "amp", "kw"],
    "price": ["단가", "가격", "price", "krw"],
    "lead": ["납기", "lead"],
    "spec": ["규격", "사양", "설명", "spec"],
}


def _rated_value(category: str, cell: str) -> Optional[float]:
    """Rated value in the unit the selection uses: A (breaker, contactor, SMPS), kW (drives) or kVA (transformer)."""
    text = cell.lower()
    if category in ("INVERTER", "SERVO"):
        return parse_kw(cell)
    value = _number(cell)
    if value is None:
        return None
    watts = re.search(r"\d\s*w(?![a-z])", text)
    if category == "SMPS" and watts:
        return round(value / 24.0, 2)
    if category == "TRANSFORMER" and re.search(r"\d\s*va", text):
        return value / 1000.0
    if watts or "kw" in text:
        return None  # a power rating cannot be compared with an ampere rating
    return value


def parse_catalog_file(filename: str, data: bytes) -> tuple[list[CustomCatalogItem], list[str]]:
    """Parse an Excel/CSV company parts database into CustomCatalogItem list."""
    rows = read_tabular_rows(filename, data)
    head = _header_row(rows, [_CAT_COLUMNS[k] for k in ("category", "part", "rated")], 3)
    if head < 0 or len(rows) < head + 2:
        return [], ["머리글 행을 찾지 못했습니다. 분류·파트넘버·정격값 열이 있어야 합니다. 템플릿 파일을 참고하세요."]

    headers = rows[head]
    col: dict[str, int] = {}
    for key, names in _CAT_COLUMNS.items():
        col[key] = _find_col(headers, names, exclude=tuple(i for i in col.values() if i >= 0))

    items: dict[str, CustomCatalogItem] = {}
    warnings: list[str] = []

    for r_idx, row in enumerate(rows[head + 1 :], start=head + 2):
        def cell(key: str) -> str:
            return row[col[key]].strip() if 0 <= col[key] < len(row) else ""

        category = _match_alias(cell("category"), CAT_ALIASES)
        pn = cell("part")
        if not category or not pn:
            warnings.append(f"{r_idx}행 건너뜀: 분류({cell('category')}) 또는 파트넘버({pn}) 누락")
            continue
        rated = _rated_value(category, cell("rated"))
        if rated is None or rated <= 0:
            warnings.append(f"{r_idx}행 건너뜀: 정격값 '{cell('rated')}'을(를) 읽을 수 없습니다 ({pn})")
            continue

        manufacturer = cell("manufacturer") or "사내표준"
        price, lead, icu = _number(cell("price")), _number(cell("lead")), _number(cell("icu"))
        if not price:
            warnings.append(f"{r_idx}행: 단가가 없어 0원으로 등록했습니다. BOM 합계에 이 부품 금액이 빠집니다 ({pn})")
        if category == "MCCB" and not icu:
            warnings.append(f"{r_idx}행: 차단용량(Icu)이 없어 단락 검토에서 '미확인'으로 표시됩니다 ({pn})")
        key = hashlib.sha256(f"{manufacturer}|{pn}".encode()).hexdigest()[:16]
        try:
            item = CustomCatalogItem(
                id=f"CUST-{category}-{key}",
                category=category,  # type: ignore[arg-type]
                manufacturer=manufacturer,
                part_number=pn,
                rated_value=rated,
                icu_ka=icu if category == "MCCB" else None,
                spec=cell("spec") or f"{manufacturer} {category} {rated:g}",
                unit_price_krw=int(round(price or 0)),
                lead_time_days=int(round(lead or 0)),
            )
        except ValidationError:
            warnings.append(f"{r_idx}행 건너뜀: 허용 범위를 벗어난 값이 있습니다 ({pn})")
            continue
        if item.id in items:
            warnings.append(f"{r_idx}행: 같은 부품({pn})이 두 번 나와 마지막 행을 사용합니다.")
        items[item.id] = item

    return list(items.values()), warnings


# ---------------------------------------------------------------------------
# RFP PDF & Text Extractor
# ---------------------------------------------------------------------------

def _decode_pdf_literal(raw: bytes) -> str:
    """Decode PDF string literal bytes handling basic escapes and UTF-16BE BOM."""
    out = bytearray()
    i = 0
    n = len(raw)
    while i < n:
        b = raw[i]
        if b == 92 and i + 1 < n:  # backslash
            nxt = raw[i + 1]
            if nxt in (ord("n"), ord("r"), ord("t")):
                out.append(ord(" "))
                i += 2
                continue
            if nxt in (ord("("), ord(")"), 92):
                out.append(nxt)
                i += 2
                continue
            i += 2
            continue
        out.append(b)
        i += 1
    if out.startswith(b"\xfe\xff"):
        return out[2:].decode("utf-16-be", errors="ignore")
    try:
        return out.decode("utf-8")
    except UnicodeDecodeError:
        return out.decode("cp949", errors="ignore")


def _extract_with_pypdf(data: bytes) -> Optional[str]:
    """Text from a PDF including embedded CID fonts, which nearly every Korean PDF uses."""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ImportFileError("암호가 걸린 PDF입니다. 암호를 해제한 뒤 올려 주세요.")
        parts: list[str] = []
        for page in reader.pages[:MAX_PDF_PAGES]:
            parts.append(page.extract_text() or "")
            if sum(map(len, parts)) > MAX_TEXT_CHARS:
                break
        return "\n".join(parts)
    except ImportFileError:
        raise
    except Exception:  # damaged file: the simple reader below may still find plain text
        return None


def _extract_simple_pdf(data: bytes) -> str:
    """Fallback for uncompressed or deflated PDFs with plain string literals."""
    chunks: list[str] = []
    budget = MAX_UNZIPPED_BYTES
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.DOTALL):
        content = m.group(1)
        try:
            content = zlib.decompressobj().decompress(content, max(1, budget))
        except zlib.error:
            pass
        budget -= len(content)
        if budget <= 0:
            break
        if b"Tj" not in content and b"TJ" not in content:
            continue
        for lit in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", content):
            if txt := _decode_pdf_literal(lit.group(1)).strip():
                chunks.append(txt)
    return " ".join(chunks)


def extract_pdf_text(data: bytes) -> str:
    """Readable text of an RFP document (PDF, TXT or MD). Empty when a PDF holds only scanned images."""
    if data[:4] == b"PK\x03\x04" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise ImportFileError("워드·한글·엑셀 문서는 읽을 수 없습니다. PDF나 텍스트로 저장한 뒤 올려 주세요.")
    if data.lstrip()[:4] != b"%PDF":
        return _decode_text(data)[:MAX_TEXT_CHARS]
    text = _extract_with_pypdf(data)
    if not (text or "").strip():
        text = _extract_simple_pdf(data)
    # Keep line breaks: they separate the items of a specification
    lines = (re.sub(r"[^\S\n]+", " ", line).strip() for line in (text or "").splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT_CHARS]


# ---------------------------------------------------------------------------
# Downloadable CSV Templates
# ---------------------------------------------------------------------------

def export_load_template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["태그(Tag)", "부하명(Name)", "유형(Type)", "용량(kW)", "수량(Qty)", "전압(V)", "케이블길이(m)", "안전등급(PL)"])
    w.writerow(["CONV_01", "메인 컨베이어 인버터", "인버터", "1.5", "4", "380", "20", ""])
    w.writerow(["LIFT_01", "리프트 서보 축", "서보", "0.75", "2", "220", "15", ""])
    w.writerow(["PUMP_01", "순환 펌프 모터", "직입모터", "2.2", "1", "380", "18", ""])
    w.writerow(["HTR_01", "예열 히터 존", "히터", "3.0", "1", "380", "12", ""])
    w.writerow(["SOL_01", "공압 솔레노이드 그룹", "솔레노이드", "0", "12", "24", "10", ""])
    w.writerow(["SEN_01", "근접/광전 센서 그룹", "센서", "0", "16", "24", "12", ""])
    w.writerow(["SAFETY_01", "라인 비상정지 회로", "안전회로", "0", "2", "24", "10", "PLd"])
    return "\ufeff" + buf.getvalue()


def export_catalog_template_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["분류(Category)", "제조사(Manufacturer)", "파트넘버(PartNumber)", "정격값(A 또는 kW)", "규격(Spec)", "단가(KRW)", "납기(Days)", "차단용량 Icu(kA)"])
    w.writerow(["MCCB", "LS Electric", "ABS53c-CUST-30A", "30", "사내표준 MCCB 3P 50AF/30AT", "49000", "2", "25"])
    w.writerow(["MC", "LS Electric", "MC-18b-STD-24V", "18", "사내표준 전자접촉기 18A DC24V", "26500", "1", ""])
    w.writerow(["INVERTER", "LS Electric", "LSLV0015G100-STD", "1.5", "사내표준 인버터 3P 380V 1.5kW", "295000", "3", ""])
    w.writerow(["SERVO", "Mitsubishi Electric", "MR-J5-70G-STD", "0.75", "사내표준 서보 드라이브 750W", "590000", "5", ""])
    w.writerow(["SMPS", "MeanWell", "NDR-240-24-STD", "10", "사내표준 SMPS DC24V 10A", "61000", "2", ""])
    return "\ufeff" + buf.getvalue()
