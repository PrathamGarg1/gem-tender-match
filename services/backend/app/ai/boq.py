"""Deterministic BoQ rows from structured CSV/TSV/XLSX/DOCX tables, parsed before any model call."""

from __future__ import annotations

import math
import re
from decimal import Decimal
from typing import Any

from app.ai.evidence import EvidenceSet

MAX_BOQ_ROWS = 2000

_ITEM = re.compile(
    r"^(?:item (?:name|title|description)|description|product name|particulars|name of (?:the )?item|"
    r"material description|specification)\b|^(?:items?|product|material)$",
    re.IGNORECASE,
)
_QTY = re.compile(
    r"^(?:(?:item|total|req(?:uired)?)\s+)?(?:qty|quantity|quantities|no\.? of units)\b", re.IGNORECASE
)
_UNIT = re.compile(r"^(units?|uom|unit of measure(?:ment)?)$", re.IGNORECASE)
_DAYS = re.compile(r"^delivery\s+(?:period\s*)?(?:\(\s*)?(?:in\s+)?(?:number\s+of\s+)?days\b", re.IGNORECASE)


def _heading(text: str) -> str:
    return re.sub(r"[\s_]+", " ", text).strip(" :")


def _column(keys: list[str], pattern: re.Pattern[str]) -> str | None:
    for key in keys:
        if pattern.match(_heading(key)):
            return key
    return None


def _quantity(value: Any) -> float | None:
    if value is None:
        return None
    match = re.fullmatch(r"\s*(\d[\d,]*(?:\.\d+)?)\s*([A-Za-z.]*)\s*", str(value))
    if not match:
        return None
    try:
        parsed = float(match.group(1).replace(",", ""))
        return parsed if math.isfinite(parsed) else None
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
            names = [key for key in keys if _ITEM.match(_heading(key))]
            # A GeM export starts with Item Number, Item Title, Item Description,
            # Item Quantity. Never use the serial number or quantity as the product.
            names.sort(key=lambda key: _heading(key).lower() not in ("item title", "item name"))
            qty_col = _column(keys, _QTY)
            if not names or qty_col is None:
                continue
            name = next((str(record[k]).strip() for k in names if str(record.get(k) or "").strip()), "")
            quantity = _quantity(record.get(qty_col))
            if not name or quantity is None or re.fullmatch(r"(?:grand\s+)?total", name, re.IGNORECASE):
                continue
            unit_col = _column(keys, _UNIT)
            unit = str(record.get(unit_col) or "").strip() or None if unit_col else None
            if unit is None:
                tail = re.fullmatch(r"\s*[\d,.]+\s*([A-Za-z.]+)\s*", str(record.get(qty_col)))
                unit = tail.group(1) if tail else None
            row_no = record.get("_row")
            sheet = record.get("_sheet")
            evidence_id = line_for.get((sheet, row_no)) if isinstance(row_no, int) else None
            if not evidence_id and sheet == "csv" and isinstance(row_no, int):
                evidence_id = line_for.get((None, row_no))
            day_col = _column(keys, _DAYS)
            days = str(record.get(day_col) or "").strip() if day_col else ""
            duration = re.fullmatch(r"([0-9]{1,5})(?:\s+days?)?", days, re.IGNORECASE)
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
                    **({"delivery_days": int(duration[1])} if duration else {}),
                }
            )
    return rows_out, truncated


def quantity_conflict(
    evidence: EvidenceSet, rows: list[dict[str, Any]], requirements: list[dict[str, Any]], truncated: bool
) -> dict[str, Any] | None:
    """Compare one complete, single-unit GeM BoQ against the printed total.

    A partial table, multiple schedules or mixed units cannot establish a disagreement.
    Preserve both totals with their sources instead of silently changing either one.
    """
    if truncated or not rows:
        return None
    total = next((r for r in requirements if r["key"] == "total_quantity" and r["status"] == "found"), None)
    if total is None or not isinstance(total["normalized"], int | float):
        return None
    tables = [s for s in evidence.sources if s.table_rows]
    if len(tables) != 1 or tables[0].error_code or len(tables[0].table_rows) != len(rows):
        return None
    columns = {_heading(k).lower() for k in tables[0].table_rows[0]}
    if not {"item number", "item title", "item quantity", "unit of measure"} <= columns:
        return None
    units = {str(r.get("unit") or "").lower() for r in rows}
    if len(units) != 1 or "" in units or any(not r["evidence_ids"] for r in rows):
        return None
    paper = Decimal(str(total["normalized"]))
    computed = sum((Decimal(str(r["quantity"])) for r in rows), Decimal(0))
    if computed == paper:
        return None
    return {
        "field": "Total quantity",
        "values": [f"{paper:,f} in the bid document", f"{computed.normalize():,f} across the BoQ rows"],
        "evidence_ids": [*total["evidence_ids"], *(i for r in rows for i in r["evidence_ids"])],
    }


def complete_counts(rows: list[dict[str, Any]], total: Any) -> list[int]:
    """Only compare positive counts in pieces. Weights and partial schedules are ambiguous."""
    if not rows or not isinstance(total, int | float) or total <= 0:
        return []
    quantities: list[int] = []
    for row in rows:
        value = row.get("quantity")
        unit = str(row.get("unit") or "").lower().strip().rstrip(".")
        if unit not in {"", "no", "nos", "piece", "pieces", "pcs", "pc", "unit", "units"}:
            return []
        if (
            not isinstance(value, int | float)
            or not math.isfinite(value)
            or value <= 0
            or value != int(value)
        ):
            return []
        quantities.append(int(value))
    return sorted(quantities) if sum(quantities) == total else []


def separate_breakdowns(result: dict[str, Any]) -> dict[str, Any]:
    """Keep the printed breakdown separate from a schedule covering the same order.

    Reconcile at read time so older cached results also benefit without another model call.
    """
    ai = result.get("ai", {})
    rows = result.get("boq", [])
    if not rows or not ai.get("items") or ai.get("boq_truncated"):
        return result
    total = next(
        (r for r in result.get("rules", []) if r["key"] == "total_quantity" and r["status"] == "found"),
        None,
    )
    if not total:
        return result
    count = total.get("normalized")
    schedule = complete_counts(rows, count)
    if not schedule:
        return result
    # A model may cite the previous spreadsheet row. Prefer the actual parsed
    # cells for every line already represented by the complete schedule.
    covered = {ref for row in rows for ref in row["evidence_ids"]}
    independent = [item for item in ai["items"] if not set(item["evidence_ids"]) <= covered]
    result = {**result, "ai": {**ai, "items": independent}}
    files = {e["evidence_id"]: e.get("file_id") for e in result.get("evidence", [])}
    origins = {files.get(i) for i in total["evidence_ids"]}
    if len(origins) != 1 or None in origins:
        return result
    primary = [item for item in independent if {files.get(i) for i in item["evidence_ids"]} == origins]
    printed = complete_counts(primary, count)
    if not printed:
        return result
    clean = {**result, "ai": {**ai, "items": primary}}
    meta = result.get("meta", {})
    conflicts = meta.get("conflicts", [])
    if printed == schedule or any(c["field"] == "Item breakdown" for c in conflicts):
        return clean
    difference = {
        "field": "Item breakdown",
        "values": [
            f"{len(primary)} lines in the bid document",
            f"{len(rows)} lines in the bill of quantities",
        ]
        if len(primary) != len(rows)
        else [
            "Quantities per item in the bid document",
            "Different quantities per item in the bill of quantities",
        ],
        "evidence_ids": list(dict.fromkeys(i for r in [*primary, *rows] for i in r["evidence_ids"])),
    }
    return {**clean, "meta": {**meta, "conflicts": [*conflicts, difference]}}
