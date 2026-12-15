"""Extracted-document data model shared by extractors, OCR, rules and AI evidence."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

FileType = Literal["pdf", "docx", "xlsx", "csv", "tsv", "text"]


@dataclass
class SourceLine:
    text: str
    page: int | None = None
    row: int | None = None
    sheet: str | None = None
    cell: str | None = None
    ocr: bool = False
    ocr_confidence: float | None = None


@dataclass
class ExtractedFile:
    file_type: str
    lines: list[SourceLine] = field(default_factory=list)
    unit_count: int = 0
    native_units: int = 0
    ocr_units: int = 0
    ocr_failed_units: int = 0
    textless_pages: list[int] = field(default_factory=list)
    error_code: str | None = None
    # Structured BoQ-like rows from spreadsheets: header -> value per row.
    table_rows: list[dict[str, Any]] = field(default_factory=list)
    has_partial_ocr: bool = False

    @property
    def ocr_incomplete(self) -> bool:
        return self.ocr_failed_units > 0 or self.has_partial_ocr


@dataclass
class SourceDocument:
    """One readable source (main PDF or an attachment) with numbered lines."""

    file_id: str
    role: Literal["main", "attachment"]
    position: int
    source_url: str
    file_name: str | None
    file_type: str | None
    status: str
    lines: list[SourceLine]
    table_rows: list[dict[str, Any]] = field(default_factory=list)
    ocr_incomplete: bool = False
    error_code: str | None = None

    def records(self) -> list[dict[str, Any]]:
        out = []
        for n, line in enumerate(self.lines, start=1):
            record = asdict(line)
            record.update(
                file_id=self.file_id,
                source_url=self.source_url,
                file_type=self.file_type,
                file_name=self.file_name,
                line_no=n,
            )
            out.append(record)
        return out

    @classmethod
    def lines_from_records(cls, records: list[dict[str, Any]]) -> list[SourceLine]:
        keys = {"text", "page", "row", "sheet", "cell", "ocr", "ocr_confidence"}
        return [SourceLine(**{k: v for k, v in r.items() if k in keys}) for r in records if "text" in r]
