"""TenderReader against the fake GeM server: main PDF, RA fallback, attachments, OCR, cache."""

from __future__ import annotations

import asyncio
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


async def test_optional_challenge_keeps_main_and_respects_host_pause(
    container: Any, gem_state: FakeGemState
) -> None:
    links = [
        add(gem_state, "/upload/blocked", b"<html>Checking your browser</html>", content_type="text/html"),
        add(gem_state, "/upload/other", b"Additional delivery conditions"),
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    ref = TenderRef(BID, "9000001", None)
    # Use one download slot so the second file is queued when the first trips the breaker.
    container.reader._attachment_slots = asyncio.Semaphore(1)
    result = await container.reader.read(ref, REV, Stages())
    assert result.main.lines and result.source_incomplete and not result.used_cache
    assert result.attachments_read == 0 and result.attachments_expected == 2
    assert [d.error_code for d in result.sources[1:]] == ["bot_page", "circuit_open"]
    assert gem_state.request_log == [("GET", "/showbidDocument/9000001"), ("GET", "/upload/blocked")]
    gem_state.request_log.clear()
    # A fresh mandatory PDF must still back off, even for another job.
    with pytest.raises(ReadError) as exc:
        await container.reader.read(TenderRef(BID, "9000002", None), "other", Stages())
    assert exc.value.code == "circuit_open" and exc.value.retryable
    assert not gem_state.request_log


async def test_main_only_reuse_reports_cache_hit_without_download(
    container: Any, gem_state: FakeGemState
) -> None:
    add(gem_state, "/showbidDocument/9000001", main_pdf([]))
    ref = TenderRef(BID, "9000001", None)
    first = await container.reader.read(ref, REV, Stages())
    gem_state.request_log.clear()
    second = await container.reader.read(ref, REV, Stages())
    assert not first.used_cache and second.used_cache
    assert second.sources == first.sources and not gem_state.request_log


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


async def test_photo_fragments_remain_partial_on_cache_hit(
    container: Any, gem_state: FakeGemState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.documents.ocr import OcrLine, PageOcr

    photo = PdfPage(scanned_lines=["Office chair installation and delivery conditions"])
    add(gem_state, "/showbidDocument/9000001", main_pdf([], [photo]))

    async def recover(_data: bytes, pages: list[int]) -> list[PageOcr]:
        assert pages == [3]
        return [PageOcr(3, [OcrLine("Delivery within 30 days", 84)], readable=True, partial=True)]

    monkeypatch.setattr(container.reader, "_ocr", recover)
    ref = TenderRef(BID, "9000001", None)
    original = await container.reader.read(ref, REV, Stages())
    gem_state.request_log.clear()
    cached = await container.reader.read(ref, REV, Stages())
    assert not gem_state.request_log and cached.used_cache
    for bundle in (original, cached):
        assert bundle.ocr_incomplete and bundle.main.status == "ocr_incomplete"
        assert bundle.main.ocr_incomplete
        lines = [line for line in bundle.main.lines if line.ocr]
        assert [(line.page, line.text, line.ocr_confidence) for line in lines] == [
            (3, "Delivery within 30 days", 84)
        ]


async def test_old_partial_is_reparsed_once_after_expiry_even_with_an_unchanged_etag(
    container: Any, gem_state: FakeGemState, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.documents.ocr import OcrLine, PageOcr

    ref = TenderRef(BID, "9000001", None)
    path = "/showbidDocument/9000001"
    add(gem_state, path, main_pdf([], [PdfPage(scanned_lines=["Buyer terms"])]), headers={"ETag": '"m1"'})
    calls = 0

    async def retry(_data: bytes, pages: list[int]) -> list[PageOcr]:
        nonlocal calls
        calls += 1
        if calls == 1:
            return [PageOcr(3, error_code="ocr_unreadable")]
        return [PageOcr(3, [OcrLine("On-site installation included", 89)], readable=True, partial=True)]

    monkeypatch.setattr(container.reader, "_ocr", retry)
    initial = await container.reader.read(ref, REV, Stages())
    file_id = initial.main.file_id
    # Simulate an entry created before the improved OCR. Its original text must
    # remain usable for the existing TTL without triggering another download.
    old_key = text_key(BID, REV, file_id)
    raw = container.objects.get_bytes(text_key(BID, REV, file_id, partial_ocr=True))
    assert raw is not None
    container.objects.put_bytes(old_key, raw, "application/gzip")
    with container.db.write() as conn:
        conn.execute("UPDATE tender_files SET s3_text_key = ? WHERE file_id = ?", (old_key, file_id))
    gem_state.request_log.clear()
    fresh = await container.reader.read(ref, REV, Stages())
    assert fresh.used_cache and fresh.ocr_incomplete and not gem_state.request_log and calls == 1

    for expected in ([("GET", path)], [("GET", path), ("304", path)]):
        with container.db.write() as conn:
            conn.execute("UPDATE tender_files SET checked_at = '2020-01-01T00:00:00Z'")
        gem_state.request_log.clear()
        result = await container.reader.read(ref, REV, Stages())
        assert gem_state.request_log == expected
        assert calls == 2 and result.ocr_incomplete
        assert result.main.lines[-1].text == "On-site installation included"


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


async def test_retry_after_first_attachment_failure_recovers_every_link(
    container: Any, gem_state: FakeGemState
) -> None:
    links = [
        add(gem_state, "/upload/offline.txt", b"busy", status=503),
        add(gem_state, "/upload/terms.txt", b"Installation required within 15 days"),
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    ref = TenderRef(BID, "9000001", None)
    with pytest.raises(ReadError) as failure:
        await container.reader.read(ref, REV, Stages())
    assert failure.value.retryable
    with container.db.read() as conn:
        rows = conn.execute("SELECT status FROM tender_files ORDER BY position").fetchall()
    # The successful sibling is durable even if the first link fails.
    assert [r[0] for r in rows] == ["extracted", "pending", "extracted"]
    gem_state.request_log.clear()
    add(gem_state, "/upload/offline.txt", b"Annual maintenance for two years")
    recovered = await container.reader.read(ref, REV, Stages())
    assert recovered.attachments_read == recovered.attachments_expected == 2
    assert [s.source_url for s in recovered.sources[1:]] == links
    assert ("GET", "/upload/terms.txt") not in gem_state.request_log
    assert ("GET", "/showbidDocument/9000001") not in gem_state.request_log


async def test_changed_manifest_drops_removed_links_and_reorders_survivors(
    container: Any, gem_state: FakeGemState
) -> None:
    one = add(gem_state, "/upload/a.txt", b"Old attachment")
    two = add(gem_state, "/upload/b.txt", b"Initial terms", headers={"ETag": '"initial"'})
    three = add(gem_state, "/upload/c.txt", b"Extra terms")
    main = "/showbidDocument/9000001"
    add(gem_state, main, main_pdf([one, two, three]), headers={"ETag": '"m1"'})
    ref = TenderRef(BID, "9000001", None)
    await container.reader.read(ref, REV, Stages())
    with container.db.write() as conn:
        conn.execute("UPDATE tender_files SET checked_at='2020-01-01T00:00:00Z'")
    add(gem_state, main, main_pdf([three, two, FAKE_BASE + main]), headers={"ETag": '"m2"'})
    add(gem_state, "/upload/b.txt", b"Revised terms", headers={"ETag": '"changed"'})
    gem_state.request_log.clear()
    updated = await container.reader.read(ref, REV, Stages())
    assert gem_state.request_log.count(("GET", main)) == 1
    assert gem_state.request_log.count(("GET", "/upload/b.txt")) == 1
    assert ("GET", "/upload/a.txt") not in gem_state.request_log
    assert updated.sources[-1].lines[0].text == "Revised terms"
    gem_state.request_log.clear()
    cached = await container.reader.read(ref, REV, Stages())
    assert not gem_state.request_log
    assert [(s.position, s.source_url) for s in cached.sources[1:]] == [(1, three), (2, two)]


async def test_old_or_damaged_manifest_is_rediscovered(container: Any, gem_state: FakeGemState) -> None:
    url = add(gem_state, "/upload/terms.txt", b"Missing from the old cache")
    main = "/showbidDocument/9000001"
    add(gem_state, main, main_pdf([url]), headers={"ETag": '"unchanged"'})
    ref = TenderRef(BID, "9000001", None)
    await container.reader.read(ref, REV, Stages())
    with container.db.write() as conn:
        conn.execute("DELETE FROM tender_files WHERE role='attachment'")
        conn.execute("UPDATE tender_files SET manifest_count=NULL")
    gem_state.request_log.clear()
    new = await container.reader.read(ref, REV, Stages())
    assert new.attachments_read == 1
    assert gem_state.request_log == [("GET", main), ("GET", "/upload/terms.txt")]


async def test_attachments_overlap_but_keep_source_order(
    container: Any, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    links = [
        add(gem_state, f"/upload/line-{i}.txt", f"Required installation site {i}".encode()) for i in range(4)
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    reader = container.reader
    original = reader._fetch_attachment
    second_finished = asyncio.Event()
    progress: list[int] = []

    async def out_of_order(bid: str, revision: str, pos: int, *args: Any) -> Any:
        if pos == 1:
            await asyncio.wait_for(second_finished.wait(), timeout=3)
        result = await original(bid, revision, pos, *args)
        progress.append(pos)
        if pos == 2:
            second_finished.set()
        return result

    monkeypatch.setattr(reader, "_fetch_attachment", out_of_order)
    ref = TenderRef(BID, "9000001", None)
    bundle = await reader.read(ref, REV, Stages())
    assert progress[:2] == [2, 1]
    assert [file.source_url for file in bundle.sources[1:]] == links
    cached = await reader.read(ref, REV, Stages())
    assert bundle.sources == cached.sources and cached.used_cache
    assert len(progress) == 4


async def test_slow_optional_download_preserves_others_and_main_timeout_retries(
    container: Any, gem_state: FakeGemState, monkeypatch: Any
) -> None:
    links = [
        add(gem_state, "/upload/slow.txt", b"Delayed clause"),
        add(gem_state, "/upload/fast.txt", b"Fast clause"),
    ]
    add(gem_state, "/showbidDocument/9000001", main_pdf(links))
    container.settings.gem_document_timeout_s = 0.25
    fetch = container.gem.fetch

    async def delayed(url: str, **kwargs: Any) -> Any:
        if url.endswith(("slow.txt", "9000002")):
            await asyncio.Event().wait()
        return await fetch(url, **kwargs)

    monkeypatch.setattr(container.gem, "fetch", delayed)
    ref = TenderRef(BID, "9000001", None)
    partial = await container.reader.read(ref, REV, Stages())
    assert partial.source_incomplete and partial.attachments_read == 1
    assert partial.sources[1].error_code == "document_timeout"
    assert partial.sources[2].lines[0].text == "Fast clause"
    with pytest.raises(ReadError) as exc:
        await container.reader.fetch_main_pdf(TenderRef(BID, "9000002", None))
    assert exc.value.retryable and exc.value.code == "document_timeout"
    monkeypatch.setattr(container.gem, "fetch", fetch)
    retry = await container.reader.read(ref, REV, Stages())
    assert retry.attachments_read == 2 and not retry.source_incomplete
