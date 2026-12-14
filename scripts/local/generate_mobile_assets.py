"""Draw the OnBusiness layered document symbol used by the app and dashboard.

Run with the locked Pillow version in the backend environment.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "apps" / "mobile" / "assets"
PRIMARY = "#1B55CC"
LIGHT = "#8DB4F0"
WHITE = "#FFFFFF"


def symbol(
    size: int, width: float, ink: str = WHITE, background: str | None = None, rounded: bool = False
) -> Image.Image:
    # The 20-unit mark mirrors the administrator dashboard SVG. Supersampling
    # keeps the round joins clear in the small notification and browser icons.
    side = size * 3
    unit = side * width / 20
    offset = (side - 20 * unit) / 2
    image = Image.new("RGBA", (side, side))
    draw = ImageDraw.Draw(image)
    if background:
        draw.rounded_rectangle(
            (0, 0, side - 1, side - 1), radius=round(side * 0.26) if rounded else 0, fill=background
        )
    stroke = round(unit * 2.25)
    radius = stroke / 2
    for points in (
        [(0, 5), (10, 0), (20, 5), (10, 10), (0, 5)],
        [(0, 10), (10, 15), (20, 10)],
        [(0, 15), (10, 20), (20, 15)],
    ):
        xy = [(round(offset + x * unit), round(offset + y * unit)) for x, y in points]
        draw.line(xy, fill=ink, width=stroke, joint="curve")
        for x, y in xy:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=ink)
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    symbol(1024, 0.58, background=PRIMARY).convert("RGB").save(OUT / "icon.png")
    # Stay within the Android adaptive icon mask and preserve an alpha-only version.
    for filename in ("adaptive-icon.png", "adaptive-icon-monochrome.png"):
        symbol(1024, 0.46).save(OUT / filename)
    symbol(96, 0.77).save(OUT / "notification-icon.png")
    for filename, background, ink in (("splash.png", PRIMARY, WHITE), ("splash-dark.png", LIGHT, "#102A50")):
        splash = Image.new("RGBA", (1024, 1024))
        splash.alpha_composite(symbol(480, 0.58, ink, background, True), dest=(272, 272))
        splash.save(OUT / filename)
    favicon = symbol(48, 0.58, background=PRIMARY, rounded=True)
    favicon.save(OUT / "favicon.png")
    admin = ROOT / "apps" / "admin" / "public" / "assets"
    admin.mkdir(parents=True, exist_ok=True)
    favicon.save(admin / "favicon-v1.png")


if __name__ == "__main__":
    main()
