"""Generate interim text-wordmark app assets for apps/mobile/assets.

No official OnBusiness artwork has been supplied, so these are plain text
wordmarks, not a logo. Replace the PNGs with the official brand assets before
store submission (see docs/store-submission.md).

Run with the backend environment, which already has Pillow:
    uv --directory services/backend run python ../../scripts/local/generate_mobile_assets.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "apps" / "mobile" / "assets"
FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/Library/Fonts/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]
PRIMARY = (27, 74, 143, 255)
PAPER = (247, 246, 242, 255)
DARK = (18, 20, 23, 255)
WHITE = (255, 255, 255, 255)
LIGHT_PRIMARY = (141, 180, 240, 255)
CLEAR = (0, 0, 0, 0)


def font(size: int) -> ImageFont.FreeTypeFont:
    for candidate in FONT_CANDIDATES:
        if Path(candidate).exists():
            return ImageFont.truetype(candidate, size)
    sys.exit("No bold TrueType font found; install DejaVu Sans.")


def fit_font(draw: ImageDraw.ImageDraw, text: str, max_width: int, start: int) -> ImageFont.FreeTypeFont:
    size = start
    while size > 8:
        f = font(size)
        left, _, right, _ = draw.textbbox((0, 0), text, font=f)
        if right - left <= max_width:
            return f
        size -= 4
    return font(size)


def wordmark(
    size: int,
    bg: tuple[int, int, int, int],
    fg: tuple[int, int, int, int],
    width_ratio: float,
    sub: str | None,
) -> Image.Image:
    img = Image.new("RGBA", (size, size), bg)
    draw = ImageDraw.Draw(img)
    main = fit_font(draw, "OnBusiness", int(size * width_ratio), size // 4)
    lines: list[tuple[str, ImageFont.FreeTypeFont]] = [("OnBusiness", main)]
    if sub:
        lines.append((sub, fit_font(draw, sub, int(size * width_ratio * 0.8), size // 8)))
    heights = []
    for text, f in lines:
        _, top, _, bottom = draw.textbbox((0, 0), text, font=f)
        heights.append(bottom - top)
    gap = size // 30
    y = (size - (sum(heights) + gap * (len(lines) - 1))) // 2
    for (text, f), h in zip(lines, heights, strict=True):
        left, top, right, _ = draw.textbbox((0, 0), text, font=f)
        draw.text(((size - (right - left)) // 2 - left, y - top), text, font=f, fill=fg)
        y += h + gap
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    wordmark(1024, PRIMARY, WHITE, 0.78, "Tender Match").convert("RGB").save(OUT / "icon.png")
    wordmark(1024, CLEAR, WHITE, 0.52, "Tender Match").save(OUT / "adaptive-icon.png")
    wordmark(1024, CLEAR, WHITE, 0.52, None).save(OUT / "adaptive-icon-monochrome.png")
    wordmark(96, CLEAR, WHITE, 0.9, None).save(OUT / "notification-icon.png")
    wordmark(1024, CLEAR, PRIMARY, 0.8, "Tender Match").save(OUT / "splash.png")
    wordmark(1024, CLEAR, LIGHT_PRIMARY, 0.8, "Tender Match").save(OUT / "splash-dark.png")
    wordmark(48, PAPER, PRIMARY, 0.9, None).save(OUT / "favicon.png")
    print(f"wrote assets to {OUT}")


if __name__ == "__main__":
    main()
