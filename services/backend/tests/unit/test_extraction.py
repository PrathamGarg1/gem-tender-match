from __future__ import annotations

import shutil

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
