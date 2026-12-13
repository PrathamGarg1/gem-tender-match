"""The deployed-instance GeM probe against the fake GeM server: contract pass and drift failures."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes.documents import PdfPage, PdfSpec, build_pdf
from fakes.fake_gem import FakeDocument, FakeGemState, make_doc
from fixtures_common import FAKE_BASE, fake_gem_overrides, make_gem_http
from support import test_settings as make_settings

from app.gem.probe import probe


def state_with_tenders(count: int = 3) -> FakeGemState:
    state = FakeGemState()
    for n in range(1, count + 1):
        state.docs.append(make_doc(n, f"Tender {n}", "Water Purifier", as_arrays=n == 2))
    return state


async def run(tmp_path: Path, state: FakeGemState, *, fetch_pdf: bool):  # type: ignore[no-untyped-def]
    http = make_gem_http(make_settings(tmp_path, **fake_gem_overrides()), state)
    try:
        return await probe(http, fetch_pdf=fetch_pdf)
    finally:
        await http.aclose()


@pytest.mark.asyncio
async def test_probe_passes_on_the_documented_contract(tmp_path: Path) -> None:
    state = state_with_tenders()
    pdf = build_pdf(
        PdfSpec(
            pages=[
                PdfPage(
                    lines=["Bid Document"],
                    links=[f"{FAKE_BASE}/files/spec.pdf", "https://bidplus.gem.gov.in/gtc/pdfByDate/1"],
                )
            ]
        )
    )
    state.documents["/showbidDocument/9000001"] = FakeDocument(pdf, "application/pdf")

    result = await run(tmp_path, state, fetch_pdf=True)

    assert result.ok, result.problems
    assert result.num_found == 3
    assert result.docs_on_page == result.rows_normalized == result.rows_with_end_at == 3
    assert result.sample_bid_number == "GEM/2026/B/7000001"
    assert result.pdf_checked and result.pdf_attachment_links == 1
    assert result.pdf_standard_links_skipped == 1
    assert state.request_log == [
        ("GET", "/all-bids"),
        ("POST", "/all-bids-data"),
        ("GET", "/showbidDocument/9000001"),
    ]


@pytest.mark.asyncio
async def test_probe_reports_schema_drift(tmp_path: Path) -> None:
    state = state_with_tenders()
    state.malformed_list = True
    result = await run(tmp_path, state, fetch_pdf=False)
    assert not result.ok
    assert result.problems[0].startswith("list schema drift")


@pytest.mark.asyncio
async def test_probe_reports_bot_page_without_retrying(tmp_path: Path) -> None:
    state = state_with_tenders()
    state.bot_mode = True
    result = await run(tmp_path, state, fetch_pdf=True)
    assert not result.ok
    assert result.problems == ["list request failed: bot_page"]
    assert state.request_log == [("GET", "/all-bids"), ("POST", "/all-bids-data")]


@pytest.mark.asyncio
async def test_probe_flags_a_non_pdf_main_document(tmp_path: Path) -> None:
    state = state_with_tenders(1)
    state.documents["/showbidDocument/9000001"] = FakeDocument(b"not a pdf body", "application/octet-stream")
    result = await run(tmp_path, state, fetch_pdf=True)
    assert not result.ok
    assert "not a PDF" in result.problems[0]
