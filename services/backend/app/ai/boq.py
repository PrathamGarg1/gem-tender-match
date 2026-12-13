"""Deterministic BoQ rows from structured CSV/TSV/XLSX/DOCX tables, parsed before any model call."""

from __future__ import annotations

import re
from typing import Any

from app.ai.evidence import EvidenceSet

MAX_BOQ_ROWS = 2000

_ITEM = re.compile(
    r"^(item|items|item name|item description|description|product|product name|particulars|name of item|material|specification)\b",
    re.IGNORECASE,
)
_QTY = re.compile(
    r"^(qty|quantity|quantities|qty\.|no\.? of units|total quantity|req(?:uired)? qty)\b", re.IGNORECASE
)
_UNIT = re.compile(r"^(unit|units|uom|unit of measure(?:ment)?)\b", re.IGNORECASE)


def _column(keys: list[str], pattern: re.Pattern[str]) -> str | None:
    for key in keys:
        if pattern.match(key.strip()):
            return key
    return None


def _quantity(value: Any) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(r"\s*(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z.]*)\s*", str(value))
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def parse_boq(evidence: EvidenceSet) -> tuple[list[dict[str, Any]], bool]:
    """Return (TenderItem dicts with source='boq', truncated)."""
    rows_out: list[dict[str, Any]] = []
    truncated = False
    for index, source in enumerate(evidence.sources):
        if not source.table_rows:
            continue
        line_for: dict[tuple[str | None, int], str] = {}
        for line in evidence.for_source(index):
            if line.row is not None:
                line_for[(line.sheet, line.row)] = line.evidence_id
                line_for.setdefault((None, line.row), line.evidence_id)
        for record in source.table_rows:
            keys = [k for k in record if not k.startswith("_")]
            item_col = _column(keys, _ITEM)
            qty_col = _column(keys, _QTY)
            if item_col is None or qty_col is None:
                continue
            name = str(record.get(item_col) or "").strip()
            quantity = _quantity(record.get(qty_col))
            if not name or quantity is None:
                continue
            unit_col = _column(keys, _UNIT)
            unit = str(record.get(unit_col) or "").strip() or None if unit_col else None
            if unit is None:
                tail = re.fullmatch(r"\s*[\d,.]+\s*([A-Za-z.]+)\s*", str(record.get(qty_col)))
                unit = tail.group(1) if tail else None
            row_no = record.get("_row")
            sheet = record.get("_sheet")
            evidence_id = line_for.get((sheet, row_no)) or line_for.get((None, row_no)) if row_no else None
            if len(rows_out) >= MAX_BOQ_ROWS:
                truncated = True
                break
            rows_out.append(
                {
                    "name": name[:300],
                    "quantity": quantity,
                    "unit": unit,
                    "evidence_ids": [evidence_id] if evidence_id else [],
                    "source": "boq",
                }
            )
    return rows_out, truncated
