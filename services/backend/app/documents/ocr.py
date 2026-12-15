"""Tesseract OCR for textless PDF pages. Tesseract eng+hin is the only OCR; no vision model.

Runs inside a bounded process pool. Each call renders one page at up to 300 DPI,
auto-rotates from orientation detection, deskews, converts to grayscale,
improves contrast, lightly denoises and runs Tesseract with confidence data.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image, ImageFilter, ImageOps

MIN_USEFUL_CHARS = 10
MIN_MEAN_CONFIDENCE = 40.0
_USEFUL = re.compile(r"[0-9A-Za-z\u0900-\u097F]")
_MAX_RENDER_PIXELS = 12_000_000
_MAX_RENDER_EDGE = 8192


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
    partial: bool = False


def _render_dpi(width: float, height: float, dpi: int) -> int:
    """Fit the PDF page (points) inside the raster budget before allocating it."""
    if not all(math.isfinite(side) and side > 0 for side in (width, height)):
        raise ValueError("invalid PDF page size")
    # A short strip or a large drawing can consume far more RAM than the PDF
    # byte count suggests. Leave enough room for the other OCR workers.
    limit = min(
        dpi,
        int(72 * _MAX_RENDER_EDGE / max(width, height)),
        int(72 * math.sqrt(_MAX_RENDER_PIXELS / (width * height))),
    )
    while limit > 0 and math.ceil(width * limit / 72) * math.ceil(height * limit / 72) > _MAX_RENDER_PIXELS:
        limit -= 1
    if limit < 1:
        raise ValueError("PDF page exceeds OCR render budget")
    return limit


def render_page(pdf_path: str, page_number: int, dpi: int) -> Image.Image:
    import pymupdf as fitz

    with fitz.open(pdf_path) as doc:
        page = doc.load_page(page_number - 1)
        effective = _render_dpi(page.rect.width, page.rect.height, dpi)
        pixmap = page.get_pixmap(dpi=effective, alpha=False)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        image.info["dpi"] = (effective, effective)
        return image


def detect_rotation(image: Image.Image) -> int:
    """Degrees (0/90/180/270) to rotate clockwise so text is upright, from Tesseract OSD."""
    import pytesseract

    try:
        osd = pytesseract.image_to_osd(image, config="--psm 0 -c min_characters_to_try=5", timeout=15)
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
        image, lang=languages, config="--psm 3", output_type=pytesseract.Output.DICT, timeout=45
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


def _recover_shadowed_photo(image: Image.Image, languages: str, page: int) -> PageOcr | None:
    """One bounded retry for dim camera scans. Only retain confident lines as partial evidence."""
    gray = ImageOps.grayscale(image)
    gray.thumbnail((2160, 2160), Image.Resampling.LANCZOS)
    histogram = gray.histogram()
    shades = [level for level, count in enumerate(histogram) if count]
    if not shades or sum(histogram[:220]) < 0.7 * sum(histogram) or shades[-1] - shades[0] < 30:
        return None

    # Estimate the brightness of the paper locally. Global autocontrast can
    # leave most of a table too dark for Tesseract to recognize any words.
    small = (max(1, gray.width // 20), max(1, gray.height // 20))
    background = gray.resize(small, Image.Resampling.BOX).filter(ImageFilter.GaussianBlur(1.5))
    background = background.resize(gray.size, Image.Resampling.BILINEAR)
    pixels = np.asarray(gray, dtype=np.float32)
    pixels *= 248
    pixels /= np.asarray(background, dtype=np.float32) + 1
    corrected = Image.fromarray(np.minimum(pixels, 255, out=pixels).astype(np.uint8))
    rotation = detect_rotation(corrected)
    if rotation:
        corrected = corrected.rotate(-rotation, expand=True, fillcolor=255)
    lines, confidence = ocr_image(corrected, languages)
    reliable = [line for line in lines if line.confidence >= 75 and len(_USEFUL.findall(line.text)) >= 5]
    if confidence < 60 or len(reliable) < 3 or sum(len(_USEFUL.findall(line.text)) for line in reliable) < 50:
        return None
    return PageOcr(
        page=page, lines=reliable, mean_confidence=confidence, rotation=rotation, readable=True, partial=True
    )


def ocr_pdf_page(pdf_path: str, page_number: int, dpi: int, languages: str) -> PageOcr:
    """Process-pool entry point. Never raises: failures are reported on the result."""
    result = PageOcr(page=page_number)
    try:
        image = render_page(pdf_path, page_number, dpi)
        result.partial = image.info.get("dpi", (dpi, dpi))[0] < dpi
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
        useful = sum(len(_USEFUL.findall(line.text)) for line in result.lines)
        result.readable = useful >= MIN_USEFUL_CHARS and result.mean_confidence >= MIN_MEAN_CONFIDENCE
        if not result.readable:
            recovered = _recover_shadowed_photo(image, languages, page_number)
            if recovered is not None:
                return recovered
            result.error_code = "ocr_unreadable"
    except Exception as exc:
        if isinstance(exc, RuntimeError) and str(exc) == "Tesseract process timeout":
            result.error_code = "ocr_timeout"
        else:
            result.error_code = f"ocr_error:{type(exc).__name__}"
        return result
    return result
