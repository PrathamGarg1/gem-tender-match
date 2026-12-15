"""Tender detail assembly from the catalog row plus the cached structured read."""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from app.ai.boq import separate_breakdowns
from app.api.models import (
    ConflictWarning,
    DeliveryPlace,
    EvidenceReference,
    LabelledRequirement,
    SpecialRequirement,
    TenderAttachment,
    TenderDetail,
    TenderItem,
    TenderReadFlags,
)
from app.db.database import parse_iso
from app.db.tenders import summary_from_row
from app.jobs.states import ReadState, public_status
from app.rules.labels import parse_delivery_days

if TYPE_CHECKING:
    from app.container import Container


def _loads(value: str | None, default: Any) -> Any:
    return json.loads(value) if value else default


def main_pdf_url(base_url: str, b_id: str | None) -> str | None:
    return f"{base_url}/showbidDocument/{b_id}" if b_id else None


def read_result(read: sqlite3.Row) -> dict[str, Any]:
    """The displayable result stored on a read row, falling back to the prior stale result."""
    if read["state"] in (ReadState.READY, ReadState.OCR_INCOMPLETE, ReadState.MODEL_INCOMPLETE):
        return {
            "rules": _loads(read["rules_json"], []),
            "ai": _loads(read["ai_json"], {}),
            "boq": _loads(read["boq_json"], []),
            "evidence": _loads(read["evidence_json"], []),
            "meta": _loads(read["warnings_json"], {}),
            "listing_revision": read["listing_revision"],
            "state": read["state"],
            "checked_at": read["checked_at"],
            "model_input_truncated": bool(read["model_input_truncated"]),
            "ocr_incomplete": bool(read["ocr_incomplete"]),
        }
    previous: dict[str, Any] = _loads(read["previous_result_json"], {})
    return previous


def _checked_rule(rule: dict[str, Any]) -> dict[str, Any]:
    """Discard old values that cannot be supported by the stored excerpts."""
    if rule["status"] != "found":
        return rule
    value = str(rule.get("value") or "")
    if rule["key"] == "delivery_days":
        days, _ = parse_delivery_days(value)
        if days is not None and days == rule.get("normalized"):
            return rule
    elif rule["key"] in {"mse_relaxation_experience", "startup_relaxation_experience"}:
        # Older reads can end before "Turnover". Do not infer a wider waiver
        # without the last source line, or use a truncated experience waiver.
        if not re.match(r"\s*and\b", value, re.IGNORECASE):
            return rule
    else:
        return rule
    return {**rule, "value": None, "normalized": None, "unit": None, "status": "absent", "evidence_ids": []}


def with_listing_checks(result: dict[str, Any], end_at: str | None) -> dict[str, Any]:
    """Reconcile rule values, item quantities and dates for fresh and cached documents."""
    if result.get("rules"):
        result = {**result, "rules": [_checked_rule(rule) for rule in result["rules"]]}
    result = separate_breakdowns(result)
    if not end_at or not result:
        return result
    rule = next(
        (r for r in result.get("rules", []) if r["key"] == "bid_end" and r["status"] == "found"), None
    )
    if not rule:
        return result
    raw = re.search(r"\b(\d{1,2}[-/]\d{1,2}[-/]\d{4})\s+(\d{1,2}:\d\d(?::\d\d)?)\b", str(rule["value"]))
    if not raw:
        return result
    ist = ZoneInfo("Asia/Kolkata")
    try:
        clock = raw[2] if raw[2].count(":") == 2 else raw[2] + ":00"
        printed = datetime.strptime(raw[1].replace("/", "-") + " " + clock, "%d-%m-%Y %H:%M:%S").replace(
            tzinfo=ist
        )
        listed = parse_iso(end_at).astimezone(ist)
    except ValueError:
        return result
    if printed == listed:
        return result
    meta = result.get("meta", {})
    difference = {
        "field": "Closing time",
        "values": [
            listed.strftime("%d %b %Y, %H:%M IST on GeM"),
            printed.strftime("%d %b %Y, %H:%M IST in the PDF"),
        ],
        "evidence_ids": rule["evidence_ids"],
    }
    return {**result, "meta": {**meta, "conflicts": [*meta.get("conflicts", []), difference]}}


def load_detail(container: Container, bid_number: str) -> TenderDetail | None:
    with container.db.read() as conn:
        tender = conn.execute("SELECT * FROM tenders WHERE bid_number = ?", (bid_number,)).fetchone()
        if tender is None:
            return None
        read = conn.execute("SELECT * FROM tender_reads WHERE bid_number = ?", (bid_number,)).fetchone()
        result: dict[str, Any] = read_result(read) if read is not None else {}
        revision = result.get("listing_revision") or (read["listing_revision"] if read else None)
        files = (
            conn.execute(
                "SELECT * FROM tender_files WHERE bid_number = ? AND listing_revision = ? "
                "ORDER BY role DESC, position",
                (bid_number, revision),
            ).fetchall()
            if revision
            else []
        )

    state = (
        read["state"] if read is not None and read["listing_revision"] == tender["listing_revision"] else None
    )
    if result.get("listing_revision") == tender["listing_revision"]:
        result = with_listing_checks(result, tender["end_at"])
    meta: dict[str, Any] = result.get("meta", {})
    ai: dict[str, Any] = result.get("ai", {})
    stale = bool(result) and result.get("listing_revision") != tender["listing_revision"]
    if (
        read is not None
        and read["state"]
        not in (
            ReadState.READY,
            ReadState.OCR_INCOMPLETE,
            ReadState.MODEL_INCOMPLETE,
        )
        and result
    ):
        stale = True
    # Internal diagnostics and missing-file counts stay in the read record.
    warnings: list[str] = []
    if stale:
        warnings.append(
            "These results are from an earlier read. Check the current bid document before applying."
        )
    checked_at = result.get("checked_at")
    return TenderDetail(
        summary=summary_from_row(tender, state),
        main_pdf_url=(None if stale else meta.get("main_pdf_url"))
        or main_pdf_url(container.settings.gem_bidplus_base_url, tender["b_id"]),
        read_status=public_status(state),
        checked_at=parse_iso(checked_at) if checked_at else None,
        items=[TenderItem(**i) for i in ai.get("items", [])],
        boq_rows=[TenderItem(**i) for i in result.get("boq", [])],
        places=[DeliveryPlace(**p) for p in ai.get("places", [])],
        requirements=[LabelledRequirement(**r) for r in result.get("rules", [])],
        special=[SpecialRequirement(**s) for s in ai.get("special", [])],
        evidence=[EvidenceReference(**e) for e in result.get("evidence", [])],
        attachments=[
            TenderAttachment(
                file_id=f["file_id"],
                role=f["role"],
                file_name=f["file_name"],
                file_type=f["file_type"],
                original_url=f["original_url"],
                page_count=f["page_or_sheet_count"],
                ocr_page_count=f["ocr_units"],
                ocr_failed_count=f["ocr_failed_units"],
                read_status=f["status"],
                error_code=f["error_code"],
            )
            for f in files
        ],
        flags=TenderReadFlags(
            ocr_incomplete=bool(result.get("ocr_incomplete")),
            source_incomplete=bool(meta.get("source_incomplete")),
            model_incomplete=result.get("state") == ReadState.MODEL_INCOMPLETE,
            model_input_truncated=bool(result.get("model_input_truncated")),
            items_truncated=bool(ai.get("items_truncated")),
            places_truncated=bool(ai.get("places_truncated")),
            stale=stale,
        ),
        conflicts=[ConflictWarning(**c) for c in meta.get("conflicts", [])],
        warnings=warnings,
    )
