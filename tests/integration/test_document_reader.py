"""TenderReader against the fake GeM server: main PDF, RA fallback, attachments, OCR, cache."""

from __future__ import annotations

import shutil
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
from fakes.documents import (
    PdfPage,
    PdfSpec,
    build_csv,
    build_docx,
    build_pdf,
    build_xlsx,
    gem_bid_document_lines,
)
from fakes.fake_gem import FakeDocument, FakeGemState, make_doc
from fixtures_common import FAKE_BASE, fake_gem_overrides, make_gem_http
from support import HashingEmbedder
from support import test_settings as make_settings

from app.container import build_container
from app.documents.reader import ReadError, TenderRef, text_key
from app.jobs.states import ReadState
from app.storage.objects import decode_jsonl_gz

BID = "GEM/2026/B/7000001"
REV = "rev1"
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")


@pytest.fixture
async def container(tmp_path: Path, gem_state: FakeGemState) -> AsyncIterator[Any]:
    settings = make_settings(tmp_path, **fake_gem_overrides(ocr_workers=1))
    c = build_container(settings, embedder=HashingEmbedder(), gem=make_gem_http(settings, gem_state))
    c.db.migrate()
    yield c
    c.reader.close()
    await c.gem.aclose()
    c.db.close()


class Stages:
    def __init__(self) -> None:
        self.seen: list[ReadState] = []

    async def __call__(self, state: ReadState) -> None:
        if not self.seen or self.seen[-1] != state:
            self.seen.append(state)


def main_pdf(links: list[str], extra_pages: list[PdfPage] | None = None) -> bytes:
    footer = "Page footer GeM Bid Document"
    pages = [
        PdfPage(lines=gem_bid_document_lines(BID), links=links[:2], footer=footer),
        PdfPage(lines=["Buyer added terms and conditions apply to this bid"], links=links[2:], footer=footer),
    ]
    return build_pdf(PdfSpec(pages=pages + (extra_pages or [])))


def add(state: FakeGemState, path: str, body: bytes, **kwargs: Any) -> str:
    state.documents[path] = FakeDocument(body=body, **kwargs)
    return f"{FAKE_BASE}{path}"


async def test_reads_main_pdf_and_every_attachment_type(container: Any, gem_state: FakeGemState) -> None:
    links = [
        add(
            gem_state,
            "/upload/spec.docx",
            build_docx(["Specification", "Capacity 500 LPH"], table=[["Item", "Qty"], ["Membrane", "4"]]),
            headers={"Content-Disposition": 'attachment; filename="Tech Spec.docx"'},
        ),
        add(
            gem_state, "/upload/boq.xlsx", build_xlsx({"BoQ": [["Item", "Qty", "Unit"], ["Pump", 3, "Nos"]]})
        ),
        add(gem_state, "/upload/list.csv", build_csv([["Location", "Qty"], ["Pune", "2"]])),
        add(gem_state, "/upload/redirected", b"", redirect_to="/upload/notes.txt"),
    ]
    add(gem_state, "/upload/notes.txt", "Delivery at consignee site\nआपूर्ति 30 दिन".encode())
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    stages = Stages()

    bundle = await container.reader.read(TenderRef(BID, "9000001", None), REV, stages)

    assert stages.seen[:4] == [
        ReadState.FETCH_MAIN_PDF,
        ReadState.EXTRACT_NATIVE_TEXT,
        ReadState.DISCOVER_LINKS,
        ReadState.FETCH_ATTACHMENTS,
    ]
    assert bundle.main_pdf_url == f"{FAKE_BASE}/showbidDocument/9000001"
    assert bundle.attachments_expected == 4 and bundle.attachments_read == 4
    assert not bundle.source_incomplete and bundle.warnings == []
    types = [s.file_type for s in bundle.sources]
    assert types == ["pdf", "docx", "xlsx", "csv", "text"]
    assert bundle.sources[1].file_name == "Tech Spec.docx"
    main_text = [line.text for line in bundle.main.lines]
    assert any("EMD" in t for t in main_text)
    assert bundle.sources[2].table_rows == [
        {"_sheet": "BoQ", "_row": 2, "Item": "Pump", "Qty": "3", "Unit": "Nos"}
    ]
    assert "Membrane | 4" in [line.text for line in bundle.sources[1].lines]

    # Attachment requests carried the main PDF as Referer and were fetched in order.
    gets = [p for m, p in gem_state.request_log if m == "GET"]
    assert gets[0] == "/showbidDocument/9000001"
    assert gets[1:] == [
        "/upload/spec.docx",
        "/upload/boq.xlsx",
        "/upload/list.csv",
        "/upload/redirected",
        "/upload/notes.txt",
    ]

    # Extracted text is stored as JSONL keyed by tender revision and file; raw bytes are not.
    key = text_key(BID, REV, bundle.sources[1].file_id)
    records = decode_jsonl_gz(container.objects.get_bytes(key))
    assert records[0]["text"] == "Specification"
    with container.db.read() as conn:
        rows = conn.execute(
            "SELECT role, position, status, file_type FROM tender_files WHERE bid_number = ? ORDER BY position",
            (BID,),
        ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("main", 0, "extracted", "pdf"),
        ("attachment", 1, "extracted", "docx"),
        ("attachment", 2, "extracted", "xlsx"),
        ("attachment", 3, "extracted", "csv"),
        ("attachment", 4, "extracted", "text"),
    ]
    stored = list(Path(container.settings.local_object_store_dir).rglob("*"))
    assert not any(p.suffix in (".pdf", ".docx", ".xlsx", ".csv") for p in stored)

    # A second read within the reuse window makes no GeM requests and returns the same evidence.
    before = len(gem_state.request_log)
    again = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert len(gem_state.request_log) == before
    assert [s.lines for s in again.sources] == [s.lines for s in bundle.sources]
    assert again.sources[2].table_rows == bundle.sources[2].table_rows


async def test_failed_attachments_are_explicit(container: Any, gem_state: FakeGemState) -> None:
    links = [
        add(gem_state, "/upload/image.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 100),
        add(
            gem_state, "/upload/login", b"<html><form>Login password</form></html>", content_type="text/html"
        ),
        f"{FAKE_BASE}/upload/missing.pdf",
        add(gem_state, "/upload/ok.txt", b"Warranty 2 years"),
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    bundle = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert bundle.attachments_expected == 4
    assert bundle.attachments_read == 1
    assert bundle.source_incomplete
    assert bundle.warnings == ["3 of 4 attachments could not be read."]
    codes = [(s.status, s.error_code) for s in bundle.sources[1:]]
    assert codes == [
        ("unsupported", "unsupported_format"),
        ("failed", "login_page"),
        ("failed", "http_404"),
        ("extracted", None),
    ]


async def test_per_tender_byte_budget(container: Any, gem_state: FakeGemState) -> None:
    container.settings.gem_max_tender_bytes = 60_000
    links = [
        add(gem_state, "/upload/a.txt", b"A" * 20_000 + b"\nend"),
        add(gem_state, "/upload/b.txt", b"B" * 50_000),
        add(gem_state, "/upload/c.txt", b"C" * 100),
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    bundle = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    statuses = [(s.status, s.error_code) for s in bundle.sources[1:]]
    assert statuses[0] == ("extracted", None)
    assert statuses[1] == ("failed", "file_too_large")
    assert bundle.source_incomplete


async def test_reverse_auction_uses_parent_then_lookup(container: Any, gem_state: FakeGemState) -> None:
    add(
        gem_state,
        "/showbidDocument/9000001",
        b"<html>Bid document not generated</html>",
        content_type="text/html",
    )
    add(gem_state, "/showbidDocument/8000001", main_pdf([]))
    bundle = await container.reader.read(TenderRef(BID, "9000001", "8000001"), REV, Stages())
    assert bundle.main_pdf_url.endswith("/showbidDocument/8000001")

    # Without a stored parent the reader looks the bid up exactly and uses b_id_parent.
    gem_state.docs.append(make_doc(2, "RA tender", "Pumps", b_id="9000002", parent="8000002"))
    add(gem_state, "/showbidDocument/9000002", b"")
    add(gem_state, "/showbidDocument/8000002", main_pdf([]))
    bundle = await container.reader.read(TenderRef("GEM/2026/B/7000002", "9000002", None), REV, Stages())
    assert bundle.main_pdf_url.endswith("/showbidDocument/8000002")
    assert ("POST", "/all-bids-data") in gem_state.request_log


async def test_missing_main_pdf_is_retryable_error(container: Any, gem_state: FakeGemState) -> None:
    with pytest.raises(ReadError) as info:
        await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert info.value.code == "main_pdf_unavailable" and info.value.retryable


async def test_pdf_content_type_without_magic_is_rejected(container: Any, gem_state: FakeGemState) -> None:
    add(gem_state, "/showbidDocument/9000001", b"not really a pdf", content_type="application/pdf")
    with pytest.raises(ReadError):
        await container.reader.read(TenderRef(BID, "9000001", "9000001"), REV, Stages())


async def test_bot_page_stops_reading(container: Any, gem_state: FakeGemState) -> None:
    gem_state.bot_mode = True
    with pytest.raises(ReadError) as info:
        await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert info.value.code == "bot_page" and info.value.retryable


async def test_unsafe_links_never_fetched(container: Any, gem_state: FakeGemState) -> None:
    links = [
        "https://evil.example.com/x.pdf",
        "https://169.254.169.254/latest/meta-data",
        f"{FAKE_BASE}/gtc/pdfByDate/1",
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    bundle = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert bundle.attachments_expected == 0
    assert [p for m, p in gem_state.request_log if m == "GET"] == ["/showbidDocument/9000001"]


@needs_tesseract
@pytest.mark.tesseract
async def test_scanned_pages_are_ocred_and_unreadable_flagged(
    container: Any, gem_state: FakeGemState
) -> None:
    scanned = PdfPage(
        scanned_lines=["SPECIAL CONDITIONS", "Warranty period 36 months", "Installation at Nagpur"]
    )
    rotated = PdfPage(scanned_lines=["Delivery within 45 days", "Consignee Executive Engineer"], rotate=90)
    add(gem_state, "/showbidDocument/9000001", main_pdf([], [scanned, rotated, PdfPage(blank=True)]))
    stages = Stages()
    bundle = await container.reader.read(TenderRef(BID, "9000001", None), REV, stages)
    assert ReadState.OCR_TEXTLESS_PAGES in stages.seen
    ocr_lines = [line for line in bundle.main.lines if line.ocr]
    text = " ".join(line.text for line in ocr_lines)
    assert "Warranty period 36 months" in text
    assert "Delivery within 45 days" in text
    assert {line.page for line in ocr_lines} == {3, 4}
    assert all(line.ocr_confidence and line.ocr_confidence >= 40 for line in ocr_lines)
    assert bundle.ocr_incomplete and bundle.main.status == "ocr_incomplete"
    assert "Some scanned pages could not be read by OCR." in bundle.warnings
    assert not list(container.settings.temp_dir.glob("ocr-*"))


async def test_stale_cache_is_revalidated_with_conditional_request(
    container: Any, gem_state: FakeGemState
) -> None:
    links = [add(gem_state, "/upload/spec.txt", b"Capacity 500 LPH", headers={"ETag": '"v1"'})]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links), headers={"ETag": '"m1"'})
    first = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    with container.db.write() as conn:
        conn.execute(
            "UPDATE tender_files SET checked_at = '2020-01-01T00:00:00Z', fetched_at = '2020-01-01T00:00:00Z'"
        )
    gem_state.request_log.clear()
    second = await container.reader.read(TenderRef(BID, "9000001", None), REV, Stages())
    assert [e for e in gem_state.request_log if e[0] == "304"] == [
        ("304", "/showbidDocument/9000001"),
        ("304", "/upload/spec.txt"),
    ]
    assert len(gem_state.request_log) == 4
    assert [s.lines for s in second.sources] == [s.lines for s in first.sources]
