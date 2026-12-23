"""Zero-dependency importers for Excel (.xlsx), CSV, and RFP PDF/TXT files."""

from __future__ import annotations

import csv
import io
import math
import re
import uuid
import zipfile
import zlib
import xml.etree.ElementTree as ET
from typing import Any

from backend.config import env
from backend.i18n import is_ko, tr
from backend.models import MAX_COPILOT_PROMPT_CHARS, MAX_LOAD_QUANTITY, CustomCatalogItem, LoadUnit


# ---------------------------------------------------------------------------
# Generic Excel (.xlsx) & CSV Tabular Reader
# ---------------------------------------------------------------------------

def _int_setting(name: str, default: int, minimum: int = 1) -> int:
    raw = env(name)
    try:
        return max(minimum, int(raw)) if raw not in (None, "") else default
    except ValueError:
        return default


# Upload safety limits. Real load schedules / catalogs are a few hundred rows; these
# bounds stop crafted files (zip bombs, million-row sheets, huge column refs) from
# exhausting memory or CPU. Override with PANELCRAFT_IMPORT_MAX_ROWS / PANELCRAFT_PDF_MAX_PAGES.
DEFAULT_IMPORT_MAX_ROWS = 5000
IMPORT_MAX_COLS = 64
XLSX_MAX_ENTRIES = 2000
XLSX_MAX_MEMBER_BYTES = 64 * 1024 * 1024       # one uncompressed XML part
XLSX_MAX_TOTAL_BYTES = 256 * 1024 * 1024       # whole uncompressed workbook (declared)
XLSX_MAX_SHARED_STRINGS = 500_000
DEFAULT_PDF_MAX_PAGES = 200
PDF_MAX_STREAMS = 20_000
PDF_MAX_STREAM_INFLATE = 16 * 1024 * 1024      # one decompressed content stream
PDF_MAX_TOTAL_INFLATE = 128 * 1024 * 1024      # all decompressed streams
MAX_EXTRACTED_TEXT_CHARS = MAX_COPILOT_PROMPT_CHARS  # extracted RFP text becomes the copilot prompt

TABULAR_EXTENSIONS = (".xlsx", ".xlsm", ".csv")
DOCUMENT_EXTENSIONS = (".pdf", ".txt", ".md")


def import_max_rows() -> int:
    return _int_setting("IMPORT_MAX_ROWS", DEFAULT_IMPORT_MAX_ROWS)


def pdf_max_pages() -> int:
    return _int_setting("PDF_MAX_PAGES", DEFAULT_PDF_MAX_PAGES)


def _too_many_rows(limit: int) -> ValueError:
    return ValueError(tr(
        f"행이 너무 많습니다 (최대 {limit:,}행). 파일을 나누어 가져오세요.",
        f"Too many rows (max {limit:,}). Split the file and import it in parts.",
    ))


def _extension(filename: str) -> str:
    name = (filename or "").strip().lower()
    dot = name.rfind(".")
    return name[dot:] if dot != -1 else ""


def validate_tabular_upload(filename: str, data: bytes) -> None:
    """Reject files that are not a .xlsx/.xlsm workbook or a text .csv (ValueError, localized)."""
    ext = _extension(filename)
    if ext == ".xls":
        raise ValueError(tr(
            "구형 Excel(.xls) 형식은 지원하지 않습니다. .xlsx 또는 .csv로 저장한 뒤 다시 올려 주세요.",
            "Legacy Excel (.xls) files are not supported. Save as .xlsx or .csv and upload again.",
        ))
    if ext not in TABULAR_EXTENSIONS:
        raise ValueError(tr(
            f"지원하지 않는 파일 형식입니다 ('{ext or '확장자 없음'}'). .xlsx 또는 .csv 파일을 올려 주세요.",
            f"Unsupported file type ('{ext or 'no extension'}'). Upload a .xlsx or .csv file.",
        ))
    if not data:
        raise ValueError(tr("빈 파일입니다.", "The uploaded file is empty."))
    if ext in (".xlsx", ".xlsm"):
        if not data.startswith(b"PK"):
            raise ValueError(tr(
                "올바른 .xlsx 파일이 아닙니다 (Excel 통합 문서 형식이 아님).",
                "Not a valid .xlsx file (not an Excel workbook).",
            ))
    elif b"\x00" in data[:8192] and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise ValueError(tr(
            "CSV 파일이 텍스트 형식이 아닙니다. Excel에서 'CSV UTF-8'로 저장해 주세요.",
            "The CSV file is not plain text. Save it from Excel as 'CSV UTF-8'.",
        ))


def validate_document_upload(filename: str, data: bytes) -> None:
    """Reject anything but a PDF or a plain-text/markdown RFP (ValueError, localized)."""
    ext = _extension(filename)
    if ext not in DOCUMENT_EXTENSIONS:
        raise ValueError(tr(
            f"지원하지 않는 파일 형식입니다 ('{ext or '확장자 없음'}'). PDF, TXT 또는 MD 파일을 올려 주세요.",
            f"Unsupported file type ('{ext or 'no extension'}'). Upload a PDF, TXT or MD file.",
        ))
    if not data:
        raise ValueError(tr("빈 파일입니다.", "The uploaded file is empty."))
    is_pdf = data[:1024].lstrip().startswith(b"%PDF")
    if ext == ".pdf" and not is_pdf:
        raise ValueError(tr("올바른 PDF 파일이 아닙니다.", "Not a valid PDF file."))
    if ext != ".pdf" and (is_pdf or b"\x00" in data[:8192]):
        raise ValueError(tr(
            "텍스트 파일이 아닙니다. PDF는 .pdf 확장자로 올려 주세요.",
            "Not a plain-text file. Upload PDFs with a .pdf extension.",
        ))


def _col_letters_to_index(col_ref: str) -> int:
    letters = "".join(ch for ch in col_ref if ch.isalpha()).upper()
    idx = 0
    for ch in letters[:4]:  # Excel's last column is XFD; longer refs are bogus
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def read_xlsx_rows(data: bytes, max_rows: int | None = None) -> list[list[str]]:
    """Parse first worksheet of an .xlsx file using Python standard library only.

    Raises ValueError for files that are not a readable .xlsx workbook, are too large
    once decompressed, or have more than ``max_rows`` non-empty rows.
    """
    limit = max_rows if max_rows is not None else import_max_rows()
    try:
        return _read_xlsx_rows(data, limit)
    except _XlsxLimit as exc:
        raise ValueError(str(exc)) from exc
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ET.ParseError, KeyError, ValueError, EOFError, zlib.error, NotImplementedError, RuntimeError) as exc:
        # RuntimeError/NotImplementedError: encrypted members or unsupported compression.
        raise ValueError(tr(
            f"읽을 수 없는 .xlsx 통합 문서입니다: {exc}",
            f"Unreadable .xlsx workbook: {exc}",
        )) from exc


class _XlsxLimit(Exception):
    """A safety limit was hit (message is user-facing)."""


_XML_FORBIDDEN = (b"<!DOCTYPE", b"<!ENTITY")


def _iter_xml(zf: zipfile.ZipFile, name: str, events: tuple[str, ...] = ("end",)):
    """Stream-parse one archive member, refusing DTDs/entities (XML bombs)."""
    info = zf.getinfo(name)
    if info.file_size > XLSX_MAX_MEMBER_BYTES:
        raise _XlsxLimit(tr(
            f"통합 문서의 시트가 너무 큽니다 (압축 해제 시 {XLSX_MAX_MEMBER_BYTES // (1024 * 1024)} MB 초과).",
            f"Workbook part too large (over {XLSX_MAX_MEMBER_BYTES // (1024 * 1024)} MB uncompressed).",
        ))
    parser = ET.XMLPullParser(events=events)
    tail = b""
    # ZipExtFile never yields more than the declared file_size, so the check above bounds memory.
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(256 * 1024)
            if not chunk:
                break
            window = tail + chunk
            if any(tok in window for tok in _XML_FORBIDDEN):
                raise _XlsxLimit(tr(
                    "보안상 DTD/엔티티가 포함된 통합 문서는 열 수 없습니다.",
                    "Workbooks containing DTD/entity declarations are not accepted.",
                ))
            tail = chunk[-16:]
            parser.feed(chunk)
            yield from parser.read_events()
    parser.close()
    yield from parser.read_events()


def _read_xlsx_rows(data: bytes, max_rows: int) -> list[list[str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        infos = zf.infolist()
        if len(infos) > XLSX_MAX_ENTRIES or sum(i.file_size for i in infos) > XLSX_MAX_TOTAL_BYTES:
            raise _XlsxLimit(tr(
                "통합 문서가 너무 큽니다 (압축 해제 크기 또는 항목 수 초과).",
                "Workbook too large (uncompressed size or number of parts exceeds the limit).",
            ))
        names = {i.filename for i in infos}

        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            for _ev, el in _iter_xml(zf, "xl/sharedStrings.xml"):
                if el.tag.endswith("}si"):
                    shared_strings.append("".join(t.text or "" for t in el.iter() if t.tag.endswith("}t")))
                    el.clear()
                    if len(shared_strings) > XLSX_MAX_SHARED_STRINGS:
                        raise _XlsxLimit(tr("공유 문자열이 너무 많습니다.", "Too many shared strings in the workbook."))

        sheet_candidates = sorted(
            n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
        )
        if not sheet_candidates:
            return []

        rows: list[list[str]] = []
        parents: list[ET.Element] = []
        for ev, el in _iter_xml(zf, sheet_candidates[0], events=("start", "end")):
            if ev == "start":
                parents.append(el)
                continue
            parents.pop()
            if not el.tag.endswith("}row"):
                continue
            row_map: dict[int, str] = {}
            max_col = -1
            next_col = 0
            for c_el in el:
                if not c_el.tag.endswith("}c"):
                    continue
                ref = c_el.attrib.get("r", "")
                col_idx = _col_letters_to_index(ref) if ref else next_col
                next_col = col_idx + 1
                if col_idx >= IMPORT_MAX_COLS:
                    continue  # columns far to the right are never mapped to a field
                max_col = max(max_col, col_idx)
                cell_type = c_el.attrib.get("t", "")

                val = ""
                if cell_type == "inlineStr":
                    val = "".join(t.text or "" for t in c_el.iter() if t.tag.endswith("}t"))
                else:
                    v_el = next((ch for ch in c_el if ch.tag.endswith("}v")), None)
                    if v_el is not None and v_el.text is not None:
                        if cell_type == "s":
                            try:
                                s_idx = int(v_el.text)
                            except ValueError:
                                s_idx = -1
                            val = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else ""
                        else:
                            val = v_el.text
                row_map[col_idx] = val.strip()
            # Drop the processed row so memory stays flat on long sheets.
            el.clear()
            if parents:
                parents[-1].remove(el)

            if max_col >= 0:
                row_vals = [row_map.get(i, "") for i in range(max_col + 1)]
                if any(cell != "" for cell in row_vals):
                    rows.append(row_vals)
                    if len(rows) > max_rows:
                        raise _XlsxLimit(str(_too_many_rows(max_rows)))
        return rows


def read_tabular_rows(filename: str, data: bytes, max_rows: int | None = None) -> list[list[str]]:
    """Read rows from .xlsx or .csv (UTF-8 / UTF-8-BOM / CP949)."""
    limit = max_rows if max_rows is not None else import_max_rows()
    lower = filename.lower()
    if lower.endswith((".xlsx", ".xlsm")) or data[:2] == b"PK":
        return read_xlsx_rows(data, max_rows=limit)

    text: str | None = None
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            text = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = data.decode("utf-8", errors="replace")

    rows: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text)):
            if not any(c.strip() for c in row):
                continue
            rows.append([cell.strip() for cell in row[:IMPORT_MAX_COLS]])
            if len(rows) > limit:
                raise _too_many_rows(limit)
    except csv.Error as exc:
        raise ValueError(tr(f"CSV 파일을 읽을 수 없습니다: {exc}", f"Unreadable CSV file: {exc}")) from exc
    return rows


# ---------------------------------------------------------------------------
# Load Schedule Importer (Excel / CSV -> list[LoadUnit])
# ---------------------------------------------------------------------------

LOAD_TYPE_ALIASES: dict[str, str] = {
    "motor_inv": "motor_inv",
    "inv": "motor_inv",
    "inverter": "motor_inv",
    "vfd": "motor_inv",
    "인버터": "motor_inv",
    "인버터모터": "motor_inv",
    "motor_dol": "motor_dol",
    "dol": "motor_dol",
    "dolmotor": "motor_dol",
    "motor": "motor_dol",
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
    "safetycircuit": "safety_circuit",
    "안전": "safety_circuit",
    "안전회로": "safety_circuit",
    "비상정지": "safety_circuit",
}


def _find_col(headers: list[str], candidates: list[str]) -> int:
    norm = [h.lower().replace(" ", "").replace("_", "") for h in headers]
    for cand in candidates:
        c = cand.lower().replace(" ", "").replace("_", "")
        for i, h in enumerate(norm):
            if c in h:
                return i
    return -1


def _to_float(val: str, default: float) -> float:
    cleaned = re.sub(r"[^0-9.\-]", "", val or "")
    try:
        num = float(cleaned) if cleaned else default
    except ValueError:
        return default
    # A very long digit string parses as inf, which later breaks int()/JSON persistence.
    return num if math.isfinite(num) else default


def _to_int(val: str, default: int) -> int:
    return int(round(_to_float(val, float(default))))


def parse_loads_file(filename: str, data: bytes) -> tuple[list[LoadUnit], int, list[str]]:
    """Parse an Excel/CSV load schedule into SSOT LoadUnit records."""
    rows = read_tabular_rows(filename, data)
    if len(rows) < 2:
        return [], 0, [tr("헤더와 데이터 행이 최소 2줄 이상 필요합니다.", "At least a header row and one data row are required.")]

    headers = rows[0]
    i_tag = _find_col(headers, ["tag", "태그", "기기태그", "unit"])
    i_name = _find_col(headers, ["name", "부하명", "유닛명", "명칭", "설명"])
    i_type = _find_col(headers, ["type", "loadtype", "유형", "구분", "종류"])
    i_kw = _find_col(headers, ["kw", "power", "용량"])
    i_qty = _find_col(headers, ["qty", "quantity", "수량", "대수", "점수"])
    i_volt = _find_col(headers, ["volt", "전압"])
    i_cable = _find_col(headers, ["cable", "length", "케이블", "거리"])
    i_saf = _find_col(headers, ["safety", "pl", "안전등급"])

    units: list[LoadUnit] = []
    skipped = 0
    warnings: list[str] = []

    for r_idx, row in enumerate(rows[1:], start=2):
        def cell(idx: int) -> str:
            return row[idx].strip() if 0 <= idx < len(row) else ""

        raw_type = cell(i_type).lower().replace(" ", "")
        mapped_type = LOAD_TYPE_ALIASES.get(raw_type)
        if not mapped_type:
            # Fuzzy fallback on Korean keywords
            for k, v in LOAD_TYPE_ALIASES.items():
                if k in raw_type or k in cell(i_name).lower():
                    mapped_type = v
                    break
        if not mapped_type:
            skipped += 1
            warnings.append(tr(
                f"{r_idx}행 건너뜀: 인식할 수 없는 부하 유형 '{cell(i_type)}'",
                f"Row {r_idx} skipped: unrecognized load type '{cell(i_type)}'",
            ))
            continue

        tag = cell(i_tag) or f"UNIT_{r_idx - 1:02d}"
        name = cell(i_name) or tag
        qty = min(MAX_LOAD_QUANTITY, max(1, _to_int(cell(i_qty), 1)))
        kw = max(0.0, _to_float(cell(i_kw), 0.0 if mapped_type in ("solenoid_group", "sensor_group", "safety_circuit") else 1.5))
        cable = max(1.0, _to_float(cell(i_cable), 15.0))

        if mapped_type in ("solenoid_group", "sensor_group", "safety_circuit"):
            volt, phases = 24, 0
        elif mapped_type == "servo":
            volt = _to_int(cell(i_volt), 220)
            phases = 3 if kw >= 1.5 else 1
        else:
            volt = _to_int(cell(i_volt), 380)
            phases = 1 if volt == 220 and kw < 1.5 else 3

        saf_raw = cell(i_saf).upper()
        safety_level = None
        if mapped_type == "safety_circuit":
            safety_level = "PLe" if "PLE" in saf_raw else ("PLc" if "PLC" in saf_raw else "PLd")

        units.append(
            LoadUnit(
                id=f"imp_{uuid.uuid4().hex[:6]}",
                tag=tag,
                name=name,
                load_type=mapped_type,  # type: ignore[arg-type]
                power_kw=kw,
                quantity=qty,
                voltage=volt,
                phases=phases,
                cable_length_m=cable,
                power_factor=1.0 if mapped_type == "heater" else 0.85,
                efficiency=1.0 if mapped_type == "heater" else 0.88,
                safety_level=safety_level,  # type: ignore[arg-type]
            )
        )

    return units, skipped, warnings


# ---------------------------------------------------------------------------
# Company Custom Component Catalog Importer (Excel / CSV)
# ---------------------------------------------------------------------------

CAT_ALIASES: dict[str, str] = {
    "mccb": "MCCB",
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
}


def parse_catalog_file(filename: str, data: bytes) -> tuple[list[CustomCatalogItem], list[str]]:
    """Parse an Excel/CSV company parts database into CustomCatalogItem list."""
    rows = read_tabular_rows(filename, data)
    if len(rows) < 2:
        return [], [tr("헤더와 부품 데이터 행이 최소 2줄 이상 필요합니다.", "At least a header row and one part data row are required.")]

    headers = rows[0]
    i_cat = _find_col(headers, ["category", "분류", "카테고리", "품목"])
    i_mfr = _find_col(headers, ["manufacturer", "vendor", "제조사", "메이커"])
    i_pn = _find_col(headers, ["partnumber", "partno", "pn", "파트넘버", "형명", "모델명"])
    i_rate = _find_col(headers, ["rated", "정격", "용량", "전류", "kw", "amp"])
    i_spec = _find_col(headers, ["spec", "규격", "사양", "설명"])
    i_price = _find_col(headers, ["price", "단가", "가격", "krw"])
    i_lead = _find_col(headers, ["lead", "납기"])

    items: list[CustomCatalogItem] = []
    warnings: list[str] = []

    for r_idx, row in enumerate(rows[1:], start=2):
        def cell(idx: int) -> str:
            return row[idx].strip() if 0 <= idx < len(row) else ""

        raw_cat = cell(i_cat).lower().replace(" ", "")
        cat = CAT_ALIASES.get(raw_cat)
        if not cat:
            for k, v in CAT_ALIASES.items():
                if k in raw_cat:
                    cat = v
                    break
        pn = cell(i_pn)
        if not cat or not pn:
            warnings.append(tr(
                f"{r_idx}행 건너뜀: 분류({cell(i_cat)}) 또는 파트넘버({pn}) 누락",
                f"Row {r_idx} skipped: missing category ({cell(i_cat)}) or part number ({pn})",
            ))
            continue

        rated = _to_float(cell(i_rate), 0.0)
        if rated <= 0:
            warnings.append(tr(
                f"{r_idx}행 건너뜀: 정격값(A 또는 kW)이 0 이하입니다 ({pn})",
                f"Row {r_idx} skipped: rating (A or kW) must be greater than 0 ({pn})",
            ))
            continue

        mfr = cell(i_mfr) or tr("사내표준", "Company Standard")
        spec = cell(i_spec) or f"{mfr} {cat} {rated}"
        price = max(0, _to_int(cell(i_price), 50000))
        lead = max(0, _to_int(cell(i_lead), 3))

        items.append(
            CustomCatalogItem(
                id=f"CUST-{cat}-{re.sub(r'[^A-Za-z0-9]', '', pn)[:16]}",
                category=cat,  # type: ignore[arg-type]
                manufacturer=mfr,
                part_number=pn,
                rated_value=rated,
                spec=spec,
                unit_price_krw=price,
                lead_time_days=lead,
            )
        )

    return items, warnings


# ---------------------------------------------------------------------------
# Pure-Python RFP PDF & Text Extractor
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


_PDF_PAGE_RE = re.compile(rb"/Type\s*/Page(?![A-Za-z])")


def _decode_text_document(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore")


def _iter_pdf_streams(data: bytes):
    """Yield raw ``stream ... endstream`` bodies in a single linear scan.

    (The former ``stream\\r?\\n(.*?)\\r?\\nendstream`` regex rescanned to the end of the
    file for every unterminated "stream" keyword: quadratic on crafted input.)
    """
    pos = 0
    count = 0
    while True:
        i = data.find(b"stream", pos)
        if i == -1:
            return
        if data[max(0, i - 3):i] == b"end":
            pos = i + 6
            continue
        start = i + 6
        if data[start:start + 2] == b"\r\n":
            start += 2
        elif data[start:start + 1] == b"\n":
            start += 1
        else:
            pos = i + 6
            continue
        j = data.find(b"endstream", start)
        if j == -1:
            return
        stop = j
        if data[stop - 2:stop] == b"\r\n":
            stop -= 2
        elif data[stop - 1:stop] in (b"\n", b"\r"):
            stop -= 1
        count += 1
        if count > PDF_MAX_STREAMS:
            raise ValueError(tr("PDF 구조가 너무 복잡합니다 (스트림 수 초과).", "PDF too complex (too many streams)."))
        yield data[start:stop]
        pos = j + 9


def _bounded_inflate(raw: bytes, limit: int) -> bytes | None:
    """zlib-decompress at most ``limit`` bytes (decompression-bomb safe); None if not zlib."""
    d = zlib.decompressobj()
    try:
        out = d.decompress(raw, limit)
    except zlib.error:
        return None
    return out


def extract_pdf_text(data: bytes, max_pages: int | None = None) -> str:
    """Extract readable text from PDF streams (uncompressed & FlateDecode) without external libraries.

    Plain text / markdown is decoded as-is. Output is capped at ``MAX_EXTRACTED_TEXT_CHARS``;
    PDFs with more than ``max_pages`` pages raise ValueError (localized).
    """
    if not data.lstrip().startswith(b"%PDF"):
        return _decode_text_document(data)[:MAX_EXTRACTED_TEXT_CHARS]

    page_limit = max_pages if max_pages is not None else pdf_max_pages()
    pages = len(_PDF_PAGE_RE.findall(data))
    if pages > page_limit:
        raise ValueError(tr(
            f"PDF 페이지가 너무 많습니다 ({pages}쪽, 최대 {page_limit}쪽). 필요한 부분만 저장해 올려 주세요.",
            f"PDF has too many pages ({pages}, max {page_limit}). Upload only the relevant pages.",
        ))

    chunks: list[str] = []
    total_chars = 0
    inflate_budget = PDF_MAX_TOTAL_INFLATE

    # 1. Inspect every stream ... endstream block
    for stream_bytes in _iter_pdf_streams(data):
        if total_chars >= MAX_EXTRACTED_TEXT_CHARS:
            break
        candidates = [stream_bytes]
        if inflate_budget > 0:
            inflated = _bounded_inflate(stream_bytes, min(PDF_MAX_STREAM_INFLATE, inflate_budget))
            if inflated is not None:
                inflate_budget -= len(inflated)
                candidates.insert(0, inflated)

        for content in candidates:
            if b"Tj" not in content and b"TJ" not in content:
                continue
            # Extract parenthesized text tokens inside Tj / TJ operators
            for lit in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", content):
                txt = _decode_pdf_literal(lit.group(1)).strip()
                if txt:
                    chunks.append(txt)
                    total_chars += len(txt) + 1
                    if total_chars >= MAX_EXTRACTED_TEXT_CHARS:
                        break
            # Extract UTF-16BE hex strings <FEFF...>
            for hx in re.finditer(rb"<([0-9A-Fa-f]{4,})>", content):
                if total_chars >= MAX_EXTRACTED_TEXT_CHARS:
                    break
                try:
                    raw_hex = bytes.fromhex(hx.group(1).decode("ascii"))
                    if raw_hex.startswith(b"\xfe\xff"):
                        txt = raw_hex[2:].decode("utf-16-be", errors="ignore").strip()
                    else:
                        txt = raw_hex.decode("utf-8", errors="ignore").strip()
                    if txt and any(ch.isalnum() for ch in txt):
                        chunks.append(txt)
                        total_chars += len(txt) + 1
                except Exception:
                    continue
            break

    extracted = " ".join(chunks)
    extracted = re.sub(r"\s+", " ", extracted).strip()
    return extracted[:MAX_EXTRACTED_TEXT_CHARS]


# ---------------------------------------------------------------------------
# Downloadable CSV Templates
# ---------------------------------------------------------------------------

def export_load_template_csv() -> str:
    """Sample load schedule; headers/types stay parseable by parse_loads_file in both languages."""
    buf = io.StringIO()
    w = csv.writer(buf)
    if is_ko():
        w.writerow(["태그(Tag)", "부하명(Name)", "유형(Type)", "용량(kW)", "수량(Qty)", "전압(V)", "케이블길이(m)", "안전등급(PL)"])
        w.writerow(["CONV_01", "메인 컨베이어 인버터", "인버터", "1.5", "4", "380", "20", ""])
        w.writerow(["LIFT_01", "리프트 서보 축", "서보", "0.75", "2", "220", "15", ""])
        w.writerow(["PUMP_01", "순환 펌프 모터", "직입모터", "2.2", "1", "380", "18", ""])
        w.writerow(["HTR_01", "예열 히터 존", "히터", "3.0", "1", "380", "12", ""])
        w.writerow(["SOL_01", "공압 솔레노이드 그룹", "솔레노이드", "0", "12", "24", "10", ""])
        w.writerow(["SEN_01", "근접/광전 센서 그룹", "센서", "0", "16", "24", "12", ""])
        w.writerow(["SAFETY_01", "라인 비상정지 회로", "안전회로", "0", "2", "24", "10", "PLd"])
    else:
        w.writerow(["Tag", "Name", "Type", "Power (kW)", "Qty", "Voltage (V)", "Cable Length (m)", "Safety Level (PL)"])
        w.writerow(["CONV_01", "Main Conveyor Inverter", "Inverter", "1.5", "4", "380", "20", ""])
        w.writerow(["LIFT_01", "Lift Servo Axis", "Servo", "0.75", "2", "220", "15", ""])
        w.writerow(["PUMP_01", "Circulation Pump Motor", "DOL Motor", "2.2", "1", "380", "18", ""])
        w.writerow(["HTR_01", "Preheat Heater Zone", "Heater", "3.0", "1", "380", "12", ""])
        w.writerow(["SOL_01", "Pneumatic Solenoid Group", "Solenoid", "0", "12", "24", "10", ""])
        w.writerow(["SEN_01", "Proximity/Photoelectric Sensor Group", "Sensor", "0", "16", "24", "12", ""])
        w.writerow(["SAFETY_01", "Line E-Stop Circuit", "Safety Circuit", "0", "2", "24", "10", "PLd"])
    return "\ufeff" + buf.getvalue()


def export_catalog_template_csv() -> str:
    """Sample company catalog; headers stay parseable by parse_catalog_file in both languages."""
    buf = io.StringIO()
    w = csv.writer(buf)
    if is_ko():
        w.writerow(["분류(Category)", "제조사(Manufacturer)", "파트넘버(PartNumber)", "정격값(A 또는 kW)", "규격(Spec)", "단가(KRW)", "납기(Days)"])
        w.writerow(["MCCB", "LS Electric", "ABS50c-CUST-30A", "30", "사내표준 MCCB 3P 50AF/30AT", "49000", "2"])
        w.writerow(["MC", "LS Electric", "MC-18b-STD-24V", "18", "사내표준 전자접촉기 18A DC24V", "26500", "1"])
        w.writerow(["INVERTER", "LS Electric", "LSLV0015G100-STD", "1.5", "사내표준 인버터 3P 380V 1.5kW", "295000", "3"])
        w.writerow(["SERVO", "Mitsubishi Electric", "MR-J5-70G-STD", "0.75", "사내표준 서보 드라이브 750W", "590000", "5"])
        w.writerow(["SMPS", "MeanWell", "NDR-240-24-STD", "10", "사내표준 SMPS DC24V 10A", "61000", "2"])
    else:
        w.writerow(["Category", "Manufacturer", "PartNumber", "Rated (A or kW)", "Spec", "Unit Price (KRW)", "Lead Time (Days)"])
        w.writerow(["MCCB", "LS Electric", "ABS50c-CUST-30A", "30", "Company-standard MCCB 3P 50AF/30AT", "49000", "2"])
        w.writerow(["MC", "LS Electric", "MC-18b-STD-24V", "18", "Company-standard contactor 18A 24VDC", "26500", "1"])
        w.writerow(["INVERTER", "LS Electric", "LSLV0015G100-STD", "1.5", "Company-standard inverter 3P 380V 1.5kW", "295000", "3"])
        w.writerow(["SERVO", "Mitsubishi Electric", "MR-J5-70G-STD", "0.75", "Company-standard servo drive 750W", "590000", "5"])
        w.writerow(["SMPS", "MeanWell", "NDR-240-24-STD", "10", "Company-standard power supply 24VDC 10A", "61000", "2"])
    return "\ufeff" + buf.getvalue()
