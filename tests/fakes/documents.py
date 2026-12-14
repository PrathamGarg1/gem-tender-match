"""Programmatic tender document fixtures. Test-only; never used by application code."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass, field

import pymupdf as fitz
from PIL import Image, ImageDraw, ImageFont


@dataclass
class PdfPage:
    lines: Sequence[str] = ()
    links: Sequence[str] = ()
    scanned_lines: Sequence[str] = ()
    blank: bool = False
    rotate: int = 0
    footer: str | None = None


@dataclass
class PdfSpec:
    pages: list[PdfPage] = field(default_factory=list)


def _font(size: int) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def scanned_image(lines: Sequence[str], rotate: int = 0, skew_degrees: float = 0.0) -> bytes:
    """Render text as a 300 DPI-like grayscale image, optionally rotated, like a camera scan."""
    width, height = 2480, 3508
    image = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(image)
    font = _font(56)
    y = 200
    for line in lines:
        draw.text((180, y), line, fill=20, font=font)
        y += 110
    if skew_degrees:
        image = image.rotate(skew_degrees, expand=False, fillcolor=255)
    if rotate:
        image = image.rotate(rotate, expand=True, fillcolor=255)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def build_pdf(spec: PdfSpec) -> bytes:
    doc = fitz.open()
    for index, page_spec in enumerate(spec.pages):
        page = doc.new_page(width=595, height=842)
        y = 60.0
        for line in page_spec.lines:
            page.insert_text((50, y), line, fontsize=9)
            y += 13
        for n, url in enumerate(page_spec.links):
            rect = fitz.Rect(50, 700 + n * 14, 300, 712 + n * 14)
            page.insert_text((50, 710 + n * 14), f"Attachment {n + 1}", fontsize=9)
            page.insert_link({"kind": fitz.LINK_URI, "from": rect, "uri": url})
        if page_spec.scanned_lines:
            png = scanned_image(page_spec.scanned_lines, rotate=page_spec.rotate)
            page.insert_image(page.rect, stream=png)
        if page_spec.footer:
            page.insert_text((280, 830), page_spec.footer, fontsize=8)
        _ = index
    data: bytes = doc.tobytes()
    doc.close()
    return data


def build_docx(paragraphs: Sequence[str], table: Sequence[Sequence[str]] = ()) -> bytes:
    import docx

    document = docx.Document()
    for text in paragraphs:
        document.add_paragraph(text)
    if table:
        grid = document.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, value in enumerate(row):
                grid.cell(r, c).text = value
    document.add_paragraph("End of specification")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_xlsx(sheets: dict[str, Sequence[Sequence[object]]]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    first = True
    for name, rows in sheets.items():
        ws = wb.active if first else wb.create_sheet()
        assert ws is not None
        ws.title = name
        first = False
        for row in rows:
            ws.append(list(row))
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


def build_csv(rows: Sequence[Sequence[str]], delimiter: str = ",", bom: bool = True) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter)
    for row in rows:
        writer.writerow(row)
    text = buffer.getvalue()
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


def gem_bid_document_lines(
    bid_number: str,
    *,
    closing: str = "22-12-2026 15:00:00",
    opening: str = "22-12-2026 15:30:00",
    emd_required: bool = True,
    emd_amount: str = "50000",
    epbg_required: bool = True,
    epbg_percent: str = "5.00",
    epbg_months: str = "14",
    mse_relaxation: str = "Yes | Complete",
    startup_relaxation: str = "No",
    turnover: str = "25 Lakh (s)",
    experience: str = "3 Year (s)",
    quantity: str = "2",
    category: str = "Reverse Osmosis Plant (Q2)",
) -> list[str]:
    """Text lines shaped like a real bilingual GeM bid document (labels then values)."""
    return [
        "Bid Number/बोली क्रमांक (बिड संख्या): " + bid_number,
        "Dated/दिनांक : 01-12-2026",
        "Bid Document/ बिड दस्तावेज़",
        "Bid Details/बिड विवरण",
        "बिड बंद होने की तारीख/समय /Bid End Date/Time",
        closing,
        "बिड खुलने की तारीख/समय /Bid Opening Date/Time",
        opening,
        "बिड पेशकश वैधता (बंद होने की तारीख से)/Bid Offer Validity (From End Date)",
        "90 (Days)",
        "मंत्रालय/राज्य का नाम/Ministry/State Name",
        "Ministry Of Jal Shakti",
        "विभाग का नाम/Department Name",
        "Department Of Water Resources",
        "संगठन का नाम/Organisation Name",
        "Central Water Commission",
        "कुल मात्रा/Total Quantity",
        quantity,
        "वस्तु श्रेणी /Item Category",
        category,
        "अनुभव के वर्षों से एमएसई छूट/ MSE Relaxation for Years Of Experience and Turnover",
        mse_relaxation,
        "स्टार्टअप के लिए अनुभव के वर्षों से छूट/ Startup Relaxation for Years Of Experience and Turnover",
        startup_relaxation,
        "बिडर का न्यूनतम औसत वार्षिक टर्नओवर (3 वर्षों का)/Minimum Average Annual Turnover of the bidder (For 3 Years)",
        turnover,
        "समान/ समरूप सेवा के लिए अपेक्षित विगत अनुभव के वर्ष/ Years of Past Experience Required for same/similar product",
        experience,
        "Past Performance",
        "30 %",
        "विक्रेता से मांगे गए दस्तावेज़/Document required from seller",
        "Experience Criteria,Bidder Turnover,Certificate (Requested in ATC)",
        "मूल्यांकन पद्धति/Evaluation Method",
        "Total value wise evaluation",
        "2 / 4",
        "ईएमडी विवरण/EMD Detail",
        "आवश्यकता/Required",
        "Yes" if emd_required else "No",
        "सलाहकार बैंक/Advisory Bank",
        "State Bank of India",
        "ईएमडी राशि/EMD Amount",
        emd_amount,
        "ईपीबीजी विवरण /ePBG Detail",
        "आवश्यकता/Required",
        "Yes" if epbg_required else "No",
        "एडवाइजरी बैंक/Advisory Bank",
        "State Bank of India",
        "ईपीबीजी प्रतिशत (%)/ePBG Percentage(%)",
        epbg_percent,
        "ईपीबीजी की आवश्यक अवधि (माह) /Duration of ePBG required (Months).",
        epbg_months,
    ]
