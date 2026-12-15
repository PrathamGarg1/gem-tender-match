"""Native text extraction for PDF, DOCX, XLSX, CSV/TSV and plain text.

Whitespace is normalized inside a line only. Numbers, units, conditional words,
Hindi text and table structure are preserved.
"""

from __future__ import annotations

import csv
import io
import re
from typing import Any

from app.documents.detect import ZipLimits, check_zip, decode_text
from app.documents.model import ExtractedFile, SourceLine

_WS = re.compile(r"[ \t\u00a0\u2000-\u200b]+")
_USEFUL = re.compile(r"[0-9A-Za-z\u0900-\u097F]")
MAX_TABLE_ROWS = 200_000


def clean_line(text: str) -> str:
    return _WS.sub(" ", text.replace("\x00", "")).strip()


def useful_chars(text: str) -> int:
    return len(_USEFUL.findall(text))


class ExtractionError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _empty_end_page(page: Any, text: str, total: int) -> bool:
    """Recognize a trailing blank sheet or the end of a paginated GeM table.

    Sparse text alone is never enough. A photo, annotation, form, link or other
    painted content may be the only place a buyer supplied an important term.
    """
    footer = bool(text.strip())
    if footer and re.fullmatch(rf"{total}\s*/\s*{total}", text.strip()) is None:
        return False
    if page.rotation or page.first_annot or page.first_widget or page.get_links():
        return False
    # The last table border can spill onto the next page as thin filled strips.
    # Require the page number at the bottom and no other visible marks.
    height = page.rect.height
    seen_footer = False
    for kind, (left, top, right, bottom) in page.get_bboxlog():
        if kind == "fill-text" and left == right and top == bottom:
            continue  # Whitespace with an empty paint box.
        if footer and kind == "fill-text" and top > height * 0.9:
            seen_footer = True
            continue
        if (
            footer
            and kind == "fill-path"
            and bottom < height * 0.12
            and min(right - left, bottom - top) <= 1.5
        ):
            continue
        return False
    return seen_footer == footer


def extract_pdf(data: bytes, *, max_pages: int, min_text_chars: int) -> ExtractedFile:
    import pymupdf as fitz

    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ExtractionError("pdf_unreadable") from exc
    try:
        if doc.needs_pass:
            raise ExtractionError("pdf_encrypted")
        if doc.page_count > max_pages:
            raise ExtractionError("pdf_too_many_pages")
        result = ExtractedFile(file_type="pdf", unit_count=doc.page_count)
        for index in range(doc.page_count):
            page = doc.load_page(index)
            text = page.get_text("text", sort=True)
            if useful_chars(text) < min_text_chars:
                # Never exempt a whole file, an interior page or a mixed scan.
                if (
                    index > 0
                    and index == doc.page_count - 1
                    and result.native_units == index
                    and _empty_end_page(page, text, doc.page_count)
                ):
                    continue
                result.textless_pages.append(index + 1)
                continue
            result.native_units += 1
            for raw in text.splitlines():
                line = clean_line(raw)
                if line:
                    result.lines.append(SourceLine(text=line, page=index + 1))
        return result
    finally:
        doc.close()


def extract_docx(data: bytes, limits: ZipLimits) -> ExtractedFile:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    check_zip(data, limits)
    try:
        document = docx.Document(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError("docx_unreadable") from exc
    result = ExtractedFile(file_type="docx", unit_count=1, native_units=1)
    table_no = 0
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            line = clean_line(Paragraph(child, document).text)
            if line:
                result.lines.append(SourceLine(text=line))
        elif tag == "tbl":
            table_no += 1
            table = Table(child, document)
            header: list[str] | None = None
            for r, row in enumerate(table.rows, start=1):
                cells = [clean_line(c.text) for c in row.cells]
                deduped: list[str] = []
                for cell in cells:  # merged cells repeat; keep order without repeats
                    if not deduped or deduped[-1] != cell:
                        deduped.append(cell)
                if not any(deduped):
                    continue
                result.lines.append(SourceLine(text=" | ".join(deduped), row=r, sheet=f"table {table_no}"))
                if header is None and sum(1 for c in cells if c) >= 2:
                    header = cells
                elif header is not None:
                    result.table_rows.append(_row_dict(header, cells, f"table {table_no}", r))
    return result


def _row_dict(header: list[str], cells: list[Any], sheet: str, row: int) -> dict[str, Any]:
    record: dict[str, Any] = {"_sheet": sheet, "_row": row}
    for key, value in zip(header, cells, strict=False):
        if key:
            record[key] = value
    return record


def _col_letter(index: int) -> str:
    letters = ""
    index += 1
    while index:
        index, rem = divmod(index - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return clean_line(str(value))


def extract_xlsx(data: bytes, limits: ZipLimits) -> ExtractedFile:
    from openpyxl import load_workbook

    check_zip(data, limits)
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ExtractionError("xlsx_unreadable") from exc
    result = ExtractedFile(file_type="xlsx")
    try:
        for sheet in workbook.worksheets:
            header: list[str] | None = None
            non_empty = False
            for r, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                if r > MAX_TABLE_ROWS:
                    result.error_code = "xlsx_rows_truncated"
                    break
                cells = [_cell_text(v) for v in row]
                filled = [(i, c) for i, c in enumerate(cells) if c]
                if not filled:
                    continue
                non_empty = True
                first_col = filled[0][0]
                text = " | ".join(c for _, c in filled)
                result.lines.append(
                    SourceLine(text=text, sheet=sheet.title, row=r, cell=f"{_col_letter(first_col)}{r}")
                )
                if header is None and len(filled) >= 2:
                    header = cells
                elif header is not None:
                    result.table_rows.append(_row_dict(header, cells, sheet.title, r))
            if non_empty:
                result.unit_count += 1
                result.native_units += 1
    finally:
        workbook.close()
    return result


def extract_delimited(data: bytes, file_type: str) -> ExtractedFile:
    text = decode_text(data)
    if text is None:
        raise ExtractionError("text_undecodable")
    sample = text[:16384]
    if file_type == "tsv":
        delimiter = "\t"
    else:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;|\t").delimiter
        except csv.Error:
            delimiter = ","
    result = ExtractedFile(file_type=file_type, unit_count=1, native_units=1)
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    header: list[str] | None = None
    for r, row in enumerate(reader, start=1):
        if r > MAX_TABLE_ROWS:
            result.error_code = "csv_rows_truncated"
            break
        cells = [clean_line(c) for c in row]
        if not any(cells):
            continue
        result.lines.append(SourceLine(text=" | ".join(c for c in cells if c), row=r))
        if header is None and sum(1 for c in cells if c) >= 2:
            header = cells
        elif header is not None:
            result.table_rows.append(_row_dict(header, cells, "csv", r))
    return result


def extract_text(data: bytes) -> ExtractedFile:
    text = decode_text(data)
    if text is None:
        raise ExtractionError("text_undecodable")
    result = ExtractedFile(file_type="text", unit_count=1, native_units=1)
    for r, raw in enumerate(text.splitlines(), start=1):
        line = clean_line(raw)
        if line:
            result.lines.append(SourceLine(text=line, row=r))
    return result
