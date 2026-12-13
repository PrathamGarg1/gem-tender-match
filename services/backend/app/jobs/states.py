"""Durable tender-read states and their public mapping."""

from __future__ import annotations

from enum import StrEnum

from app.api.models import TenderReadStatus


class ReadState(StrEnum):
    QUEUED = "QUEUED"
    FETCH_MAIN_PDF = "FETCH_MAIN_PDF"
    DISCOVER_LINKS = "DISCOVER_LINKS"
    FETCH_ATTACHMENTS = "FETCH_ATTACHMENTS"
    EXTRACT_NATIVE_TEXT = "EXTRACT_NATIVE_TEXT"
    OCR_TEXTLESS_PAGES = "OCR_TEXTLESS_PAGES"
    PARSE_LABELLED_RULES = "PARSE_LABELLED_RULES"
    MODEL_READ = "MODEL_READ"
    VALIDATE_EVIDENCE = "VALIDATE_EVIDENCE"
    SAVE_RESULT = "SAVE_RESULT"
    READY = "READY"
    RETRYING = "RETRYING"
    OCR_INCOMPLETE = "OCR_INCOMPLETE"
    MODEL_INCOMPLETE = "MODEL_INCOMPLETE"
    FAILED = "FAILED"


TERMINAL_STATES = {
    ReadState.READY,
    ReadState.OCR_INCOMPLETE,
    ReadState.MODEL_INCOMPLETE,
    ReadState.FAILED,
}
# Terminal states whose structured result can be ranked (with visible warnings).
RANKABLE_STATES = {ReadState.READY, ReadState.OCR_INCOMPLETE, ReadState.MODEL_INCOMPLETE}

_PUBLIC = {
    ReadState.QUEUED: TenderReadStatus.queued,
    ReadState.FETCH_MAIN_PDF: TenderReadStatus.fetching_pdf,
    ReadState.DISCOVER_LINKS: TenderReadStatus.fetching_pdf,
    ReadState.FETCH_ATTACHMENTS: TenderReadStatus.reading_attachments,
    ReadState.EXTRACT_NATIVE_TEXT: TenderReadStatus.reading_attachments,
    ReadState.OCR_TEXTLESS_PAGES: TenderReadStatus.ocr,
    ReadState.PARSE_LABELLED_RULES: TenderReadStatus.analysing,
    ReadState.MODEL_READ: TenderReadStatus.analysing,
    ReadState.VALIDATE_EVIDENCE: TenderReadStatus.analysing,
    ReadState.SAVE_RESULT: TenderReadStatus.analysing,
    ReadState.READY: TenderReadStatus.ready,
    ReadState.RETRYING: TenderReadStatus.retrying,
    ReadState.OCR_INCOMPLETE: TenderReadStatus.incomplete,
    ReadState.MODEL_INCOMPLETE: TenderReadStatus.incomplete,
    ReadState.FAILED: TenderReadStatus.failed,
}


def public_status(state: str | None) -> TenderReadStatus:
    if state is None:
        return TenderReadStatus.not_read
    try:
        return _PUBLIC[ReadState(state)]
    except ValueError:
        return TenderReadStatus.not_read
