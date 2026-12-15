from __future__ import annotations

import math
import shutil
from pathlib import Path

import pytest
from fakes.documents import PdfPage, PdfSpec, build_csv, build_docx, build_pdf, build_xlsx, scanned_image

from app.documents.detect import ZipLimits
from app.documents.extract import extract_delimited, extract_docx, extract_pdf, extract_text, extract_xlsx

LIMITS = ZipLimits()
needs_tesseract = pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract not installed")


def test_pdf_native_text_per_page_and_textless_detection() -> None:
    pdf = build_pdf(
        PdfSpec(
            pages=[
                PdfPage(lines=["EMD Amount 50000", "Delivery within 30 days if required"]),
                PdfPage(blank=True),
                PdfPage(scanned_lines=["Scanned specification page"]),
                PdfPage(lines=["कुल मात्रा/Total Quantity", "2 Nos", "Consignee: Executive Engineer, Pune"]),
            ]
        )
    )
    result = extract_pdf(pdf, max_pages=1000, min_text_chars=40)
    assert result.unit_count == 4
    assert result.textless_pages == [2, 3]
    texts = [(line.page, line.text) for line in result.lines]
    assert (1, "EMD Amount 50000") in texts
    assert (1, "Delivery within 30 days if required") in texts
    assert any("Total Quantity" in t for _, t in texts)


def test_pdf_page_limit() -> None:
    pdf = build_pdf(PdfSpec(pages=[PdfPage(lines=["x" * 50])] * 3))
    with pytest.raises(Exception) as info:
        extract_pdf(pdf, max_pages=2, min_text_chars=40)
    assert getattr(info.value, "code", "") == "pdf_too_many_pages"


def _end_sheet(last: PdfPage) -> bytes:
    first = PdfPage(lines=["Office furniture with on-site delivery and installation"], footer="1 / 2")
    return build_pdf(PdfSpec(pages=[first, last]))


@pytest.mark.parametrize("last", [PdfPage(blank=True), PdfPage(footer="2 / 2"), PdfPage(footer="2/2")])
def test_native_pdf_blank_end_sheet_does_not_start_ocr(last: PdfPage) -> None:
    result = extract_pdf(_end_sheet(last), max_pages=10, min_text_chars=40)
    assert result.unit_count == 2 and result.native_units == 1
    assert not result.textless_pages
    assert {line.page for line in result.lines} == {1}


@pytest.mark.parametrize(
    "last",
    [
        PdfPage(lines=["Delivery 5 days"]),
        PdfPage(lines=["2 / 2"]),
        PdfPage(footer="2 / 3"),
        PdfPage(scanned_lines=["Price schedule"], footer="2 / 2"),
        PdfPage(links=["https://example.org/annex.pdf"], footer="2 / 2"),
    ],
)
def test_short_or_scanned_final_conditions_still_get_ocr(last: PdfPage) -> None:
    assert extract_pdf(_end_sheet(last), max_pages=10, min_text_chars=40).textless_pages == [2]


def test_inspect_paint_on_a_numbered_last_sheet() -> None:
    import pymupdf as fitz

    with fitz.open(stream=_end_sheet(PdfPage(footer="2 / 2")), filetype="pdf") as doc:
        last = doc[-1]
        last.draw_rect((30, 72, 560, 73), color=None, fill=(0.2, 0.2, 0.2))
        assert not extract_pdf(doc.tobytes(), max_pages=10, min_text_chars=40).textless_pages
        last.draw_rect((50, 400, 150, 425), color=None, fill=(0, 0, 0))
        assert extract_pdf(doc.tobytes(), max_pages=10, min_text_chars=40).textless_pages == [2]


def test_annotation_prevents_blank_classification() -> None:
    import pymupdf as fitz

    with fitz.open(stream=_end_sheet(PdfPage(blank=True)), filetype="pdf") as doc:
        last = doc[-1]
        last.add_text_annot((72, 72), "See the delivery addendum")
        assert extract_pdf(doc.tobytes(), max_pages=10, min_text_chars=40).textless_pages == [2]


def test_single_blank_and_mixed_scan_are_not_accepted_as_complete() -> None:
    for pages in ([PdfPage(blank=True)], [PdfPage(scanned_lines=["Terms"]), PdfPage(blank=True)]):
        result = extract_pdf(build_pdf(PdfSpec(pages=pages)), max_pages=10, min_text_chars=40)
        assert result.textless_pages == list(range(1, len(pages) + 1))


@pytest.mark.parametrize("background", [0, 112, 255])
def test_uniform_page_does_not_retry_as_a_photo(background: int) -> None:
    from PIL import Image

    from app.documents.ocr import _recover_shadowed_photo

    assert _recover_shadowed_photo(Image.new("L", (200, 100), background), "eng", 1) is None


def test_ocr_raster_budget_preserves_normal_pages_and_bounds_large_drawings() -> None:
    from app.documents.ocr import _render_dpi

    assert _render_dpi(595, 842, 300) == 300
    assert _render_dpi(612, 1008, 300) == 300
    assert _render_dpi(831.3, 831.3, 300) == 300
    # An edge of 831.37 points rounds up to 3465 pixels at 300 DPI.
    for width, height in [(4200, 6000), (100, 14400), (831.37, 831.37)]:
        dpi = _render_dpi(width, height, 300)
        pixels = (math.ceil(width * dpi / 72), math.ceil(height * dpi / 72))
        assert 0 < dpi < 300 and max(pixels) <= 8192
        assert math.prod(pixels) <= 12_000_000
    for invalid in (0, -1, float("inf"), float("nan"), 1_000_000):
        with pytest.raises(ValueError):
            _render_dpi(invalid, 1000, 300)


def test_oversized_page_stays_partial_even_with_confident_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import pymupdf as fitz

    from app.documents import ocr

    path = tmp_path / "drawing.pdf"
    with fitz.open() as doc:
        doc.new_page(width=6000, height=72)
        doc.save(path)
    raster = ocr.render_page(str(path), 1, 300)
    assert raster.width <= 8192 and raster.info["dpi"][0] < 300
    monkeypatch.setattr(ocr, "preprocess", lambda image: (image, 0, 0))
    monkeypatch.setattr(ocr, "ocr_image", lambda *_: ([ocr.OcrLine("Schedule of quantities", 97)], 97))
    result = ocr.ocr_pdf_page(str(path), 1, 300, "eng+hin")
    assert result.readable and result.partial and not result.error_code


@pytest.mark.parametrize("stage", ["orientation", "recognition"])
def test_ocr_timeout_does_not_retry_a_stalled_page(monkeypatch: pytest.MonkeyPatch, stage: str) -> None:
    import pytesseract
    from PIL import Image

    from app.documents import ocr

    calls: list[object] = []

    def stall(*args: object, **kwargs: object) -> str:
        calls.append(kwargs.get("timeout"))
        if stage == "recognition" and len(calls) == 1:
            return "Rotate: 0"
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(ocr, "render_page", lambda *_: Image.new("L", (100, 100), 120))
    monkeypatch.setattr(pytesseract, "image_to_osd", stall)
    monkeypatch.setattr(pytesseract, "image_to_data", stall)
    result = ocr.ocr_pdf_page("sample.pdf", 3, 300, "eng+hin")
    assert calls == ([15] if stage == "orientation" else [15, 45])
    assert not result.readable and result.error_code == "ocr_timeout"


@pytest.mark.parametrize(("score", "accepted"), [(59, False), (73, True)])
def test_photo_fallback_keeps_only_confident_lines_as_partial(
    monkeypatch: pytest.MonkeyPatch, score: float, accepted: bool
) -> None:
    from PIL import Image

    from app.documents import ocr

    image = Image.new("L", (320, 200), 146)
    image.paste(25, (10, 30, 70, 45))
    lines = [
        ocr.OcrLine("Installation is included", 93),
        ocr.OcrLine("Delivery within 30 days", 83),
        ocr.OcrLine("Minimum warranty is one year", 76),
        ocr.OcrLine("Uncertain price", 45),
        ocr.OcrLine("12", 91),
    ]
    monkeypatch.setattr(ocr, "detect_rotation", lambda _image: 270)
    monkeypatch.setattr(ocr, "ocr_image", lambda _image, _language: (lines, score))
    recovered = ocr._recover_shadowed_photo(image, "eng+hin", 5)
    if not accepted:
        assert recovered is None
        return
    assert recovered and recovered.readable and recovered.partial
    assert recovered.page == 5 and recovered.rotation == 270
    assert recovered.lines == lines[:3]


def test_failed_first_pass_on_a_dark_photo_uses_one_partial_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    from PIL import Image

    from app.documents import ocr

    image = Image.new("L", (3000, 1200), 150)
    image.paste(20, (20, 20, 150, 90))
    lines = [ocr.OcrLine(f"Quantity of office chairs for location {i}", 88) for i in range(3)]
    calls = []

    def read(frame: Image.Image, languages: str) -> tuple[list[ocr.OcrLine], float]:
        calls.append((frame.size, languages))
        return ([], 0.0) if len(calls) == 1 else (lines, 80.0)

    monkeypatch.setattr(ocr, "render_page", lambda *_: image)
    monkeypatch.setattr(ocr, "preprocess", lambda *_: (image, 90, 0.0))
    monkeypatch.setattr(ocr, "detect_rotation", lambda _: 0)
    monkeypatch.setattr(ocr, "ocr_image", read)
    result = ocr.ocr_pdf_page("sample.pdf", 2, 300, "eng+hin")
    assert result.readable and result.partial and result.lines == lines
    assert calls == [((3000, 1200), "eng+hin"), ((2160, 864), "eng+hin")]


def test_docx_paragraphs_and_tables_in_document_order() -> None:
    data = build_docx(
        ["Technical specification", "Capacity: 500 LPH"],
        table=[["Item", "Quantity", "Unit"], ["RO membrane", "4", "Nos"], ["UV lamp", "2", "Nos"]],
    )
    result = extract_docx(data, LIMITS)
    texts = [line.text for line in result.lines]
    assert texts[:2] == ["Technical specification", "Capacity: 500 LPH"]
    assert "RO membrane | 4 | Nos" in texts
    assert texts[-1] == "End of specification"
    row = next(line for line in result.lines if line.text.startswith("RO membrane"))
    assert row.row == 2 and row.sheet == "table 1"
    assert result.table_rows[0]["Item"] == "RO membrane"


def test_xlsx_every_sheet_with_coordinates() -> None:
    data = build_xlsx(
        {
            "BoQ": [
                ["Item", "Qty", "Unit"],
                ["Pump 5 HP", 3, "Nos"],
                [None, None, None],
                ["Pipe", 120.5, "m"],
            ],
            "Empty": [],
            "Notes": [[None, "Delivery at Pune"]],
        }
    )
    result = extract_xlsx(data, LIMITS)
    assert result.unit_count == 2
    by_text = {line.text: line for line in result.lines}
    assert by_text["Pump 5 HP | 3 | Nos"].cell == "A2"
    assert by_text["Pump 5 HP | 3 | Nos"].sheet == "BoQ"
    assert by_text["Pipe | 120.5 | m"].row == 4
    assert by_text["Delivery at Pune"].cell == "B1"
    assert result.table_rows[0]["Qty"] == "3"


def test_csv_and_tsv_with_bom_and_row_numbers() -> None:
    csv_data = build_csv([["Item", "Qty"], ["Filter cartridge", "10"], ["", ""], ["Valve, brass", "4"]])
    result = extract_delimited(csv_data, "csv")
    assert [(line.row, line.text) for line in result.lines] == [
        (1, "Item | Qty"),
        (2, "Filter cartridge | 10"),
        (4, "Valve, brass | 4"),
    ]
    tsv = extract_delimited(build_csv([["a", "b"], ["1", "2"]], delimiter="\t", bom=False), "tsv")
    assert tsv.lines[1].text == "1 | 2"
    semi = extract_delimited(b"x;y\n1;2\n", "csv")
    assert semi.lines[1].text == "1 | 2"


def test_text_keeps_hindi_and_numbers() -> None:
    result = extract_text("आपूर्ति स्थान: दिल्ली\n  Qty   25   Nos  \n".encode())
    assert [line.text for line in result.lines] == ["आपूर्ति स्थान: दिल्ली", "Qty 25 Nos"]


@needs_tesseract
@pytest.mark.tesseract
def test_ocr_reads_scanned_and_rotated_pages_and_flags_unreadable(tmp_path) -> None:  # type: ignore[no-untyped-def]
    from app.documents.ocr import ocr_pdf_page

    lines = ["SPECIAL CONDITIONS OF CONTRACT", "Warranty period 24 months", "Installation at Nagpur site"]
    pdf = build_pdf(
        PdfSpec(
            pages=[
                PdfPage(scanned_lines=lines),
                PdfPage(scanned_lines=lines, rotate=90),
                PdfPage(blank=True),
            ]
        )
    )
    path = tmp_path / "scan.pdf"
    path.write_bytes(pdf)
    upright = ocr_pdf_page(str(path), 1, 300, "eng+hin")
    assert upright.readable
    text = " ".join(line.text for line in upright.lines)
    assert "Warranty period 24 months" in text
    assert upright.mean_confidence > 60

    rotated = ocr_pdf_page(str(path), 2, 300, "eng+hin")
    assert rotated.rotation in (90, 270)
    assert rotated.readable
    assert "Nagpur" in " ".join(line.text for line in rotated.lines)

    blank = ocr_pdf_page(str(path), 3, 300, "eng+hin")
    assert not blank.readable
    assert blank.error_code == "ocr_unreadable"


@needs_tesseract
@pytest.mark.tesseract
def test_deskew_estimates_small_skew() -> None:
    import io

    from PIL import Image

    from app.documents.ocr import estimate_skew

    image = Image.open(io.BytesIO(scanned_image(["A line of reasonably long text"] * 12, skew_degrees=3.0)))
    skew = estimate_skew(image.convert("L"))
    assert abs(abs(skew) - 3.0) <= 1.0
