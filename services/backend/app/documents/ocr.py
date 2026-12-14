"""Tesseract OCR for textless PDF pages. Tesseract eng+hin is the only OCR; no vision model.

Runs inside a bounded process pool. Each call renders one page at 300 DPI,
auto-rotates from orientation detection, deskews, converts to grayscale,
improves contrast, lightly denoises and runs Tesseract with confidence data.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFilter, ImageOps

MIN_USEFUL_CHARS = 10
MIN_MEAN_CONFIDENCE = 40.0
_USEFUL = re.compile(r"[0-9A-Za-z\u0900-\u097F]")


@dataclass
class OcrLine:
    text: str
    confidence: float


@dataclass
class PageOcr:
    page: int
    lines: list[OcrLine] = field(default_factory=list)
    mean_confidence: float = 0.0
    rotation: int = 0
    skew_degrees: float = 0.0
    readable: bool = False
    error_code: str | None = None


def render_page(pdf_path: str, page_number: int, dpi: int) -> Image.Image:
    import pymupdf as fitz

    with fitz.open(pdf_path) as doc:
        page = doc.load_page(page_number - 1)
        pixmap = page.get_pixmap(dpi=dpi, alpha=False)
        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def detect_rotation(image: Image.Image) -> int:
    """Degrees (0/90/180/270) to rotate clockwise so text is upright, from Tesseract OSD."""
    import pytesseract

    try:
        osd = pytesseract.image_to_osd(image, config="--psm 0 -c min_characters_to_try=5")
    except pytesseract.TesseractError:
        return 0
    match = re.search(r"Rotate:\s+(\d+)", osd)
    confidence = re.search(r"Orientation confidence:\s+([\d.]+)", osd)
    if not match or (confidence and float(confidence.group(1)) < 1.0):
        return 0
    return int(match.group(1)) % 360


def estimate_skew(gray: Image.Image, max_angle: float = 5.0, step: float = 0.5) -> float:
    """Projection-profile deskew: the angle whose row sums have maximum variance."""
    small = gray.copy()
    small.thumbnail((1000, 1000))
    binary = np.asarray(small.point(lambda v: 255 if v < 128 else 0), dtype=np.uint8)
    if binary.mean() < 0.5:
        return 0.0
    base = Image.fromarray(binary)
    best_angle, best_score = 0.0, -1.0
    angle = -max_angle
    while angle <= max_angle + 1e-9:
        rotated = np.asarray(
            base.rotate(angle, resample=Image.Resampling.NEAREST, fillcolor=0), dtype=np.float32
        )
        score = float(np.var(rotated.sum(axis=1)))
        if score > best_score:
            best_angle, best_score = angle, score
        angle += step
    return round(best_angle, 2)


def preprocess(image: Image.Image) -> tuple[Image.Image, int, float]:
    rotation = detect_rotation(image)
    if rotation:
        image = image.rotate(-rotation, expand=True, fillcolor="white")
    gray = ImageOps.grayscale(image)
    skew = estimate_skew(gray)
    if abs(skew) >= 0.25:
        gray = gray.rotate(skew, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)
    gray = ImageOps.autocontrast(gray, cutoff=1)
    gray = gray.filter(ImageFilter.MedianFilter(size=3))
    return gray, rotation, skew


def ocr_image(image: Image.Image, languages: str) -> tuple[list[OcrLine], float]:
    import pytesseract

    data = pytesseract.image_to_data(
        image, lang=languages, config="--psm 3", output_type=pytesseract.Output.DICT
    )
    groups: dict[tuple[int, int, int], list[tuple[str, float]]] = {}
    order: list[tuple[int, int, int]] = []
    for i, word in enumerate(data["text"]):
        word = (word or "").strip()
        conf = float(data["conf"][i])
        if not word or conf < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append((word, conf))
    lines = [
        OcrLine(
            text=" ".join(w for w, _ in groups[k]),
            confidence=round(sum(c for _, c in groups[k]) / len(groups[k]), 1),
        )
        for k in order
    ]
    all_conf = [c for k in order for _, c in groups[k]]
    mean = round(sum(all_conf) / len(all_conf), 1) if all_conf else 0.0
    return lines, mean


def ocr_pdf_page(pdf_path: str, page_number: int, dpi: int, languages: str) -> PageOcr:
    """Process-pool entry point. Never raises: failures are reported on the result."""
    result = PageOcr(page=page_number)
    try:
        image = render_page(pdf_path, page_number, dpi)
        processed, result.rotation, result.skew_degrees = preprocess(image)
        result.lines, result.mean_confidence = ocr_image(processed, languages)
        # OSD can decline short rotated headers even when enough text remains for OCR.
        # Retry only low-confidence nonblank scans. Avoid accepting stray marks as words.
        if not result.rotation and result.mean_confidence < 55 and any(processed.histogram()[:128]):
            for turn in (90, 270, 180):
                lines, confidence = ocr_image(processed.rotate(-turn, expand=True), languages)
                if (
                    confidence > result.mean_confidence
                    and sum(len(_USEFUL.findall(line.text)) for line in lines) >= MIN_USEFUL_CHARS
                ):
                    result.lines, result.mean_confidence, result.rotation = lines, confidence, turn
                    if confidence >= 85:
                        break
    except Exception as exc:
        result.error_code = f"ocr_error:{type(exc).__name__}"
        return result
    useful = sum(len(_USEFUL.findall(line.text)) for line in result.lines)
    result.readable = useful >= MIN_USEFUL_CHARS and result.mean_confidence >= MIN_MEAN_CONFIDENCE
    if not result.readable:
        result.error_code = "ocr_unreadable"
    return result
