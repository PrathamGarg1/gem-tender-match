#!/usr/bin/env python3
"""Build the seller app's icon family. Requires Pillow, defusedxml and librsvg's rsvg-convert."""

from __future__ import annotations

import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET

from defusedxml.ElementTree import parse
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "apps/mobile/assets"
BRAND = ROOT / "docs/product/brand"
STUDIO = ROOT / "docs/product/studio/art"
SVG = "http://www.w3.org/2000/svg"
MASTER = BRAND / "parakeet.svg"
GREEN = "#1D9E55"
RESAMPLE = Image.Resampling.LANCZOS

ET.register_namespace("", SVG)
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")


def render(layer: str | None = None, *, themed: bool = False, adaptive: bool = True) -> Image.Image:
    converter = shutil.which("rsvg-convert", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin")
    if not converter:
        raise RuntimeError("Install librsvg to generate the app icons")
    root = parse(MASTER).getroot()
    for item in root.findall(f"{{{SVG}}}g"):
        if layer and item.get("id") != layer:
            root.remove(item)
        elif layer == "mascot" and adaptive:
            # The eye and the bill stay inside the 66 dp safe circle on a
            # 108 dp adaptive canvas. The plumage bleeds to the lower edge.
            base = item.get("transform", "")
            item.set(
                "transform",
                f"translate(512 512) scale(.64) translate(-512 -512) {base}",
            )
    if themed:
        # Android applies its own colours. Preserve the switch, pupil and smile
        # as negative space in a single-channel silhouette.
        for part in root.iter():
            if "fill" in part.attrib:
                part.set("fill", "black" if part.get("data-tone") == "cut" else "white")
    png = subprocess.run(  # noqa: S603 - fixed arguments and trusted installation directories above
        [str(Path(converter).resolve()), "--width", "3072", "--format", "png"],
        input=ET.tostring(root),
        capture_output=True,
        check=True,
    ).stdout
    art = Image.open(BytesIO(png)).convert("RGBA")
    if themed:
        mask = Image.new("L", art.size)
        mask.paste(art.getchannel("R"), mask=art.getchannel("A"))
        mono = Image.new("RGB", (1024, 1024), "white")
        mono.putalpha(mask.resize(mono.size, RESAMPLE))
        return mono
    return art.resize((1024, 1024), RESAMPLE)


def switch(size: int, width: int, *, colour: bool = False) -> Image.Image:
    """A right-hand knob. The Android badge cuts out the knob for the OS tint."""
    side = size * 6
    width *= 6
    height = width // 2
    x = (side - width) // 2
    y = (side - height) // 2
    mask = Image.new("L", (side, side))
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((x, y, x + width - 1, y + height - 1), height // 2, 255)
    r = round(height * (0.395 if colour else 0.36))
    cx = x + width - height // 2
    cy = side // 2
    spot = (cx - r, cy - r, cx + r - 1, cy + r - 1)
    if colour:
        art = Image.new("RGB", mask.size, GREEN)
        ImageDraw.Draw(art).ellipse(spot, "white")
        art = art.resize((size, size), RESAMPLE)
    else:
        draw.ellipse(spot, 0)
        art = Image.new("RGB", (size, size), "white")
    art.putalpha(mask.resize((size, size), RESAMPLE))
    return art


def tile(art: Image.Image, size: int, radius: float = 0.24) -> Image.Image:
    frame = Image.new("L", (size * 4, size * 4))
    ImageDraw.Draw(frame).rounded_rectangle((0, 0, size * 4 - 1, size * 4 - 1), radius * size * 4, 255)
    icon = art.resize((size, size), RESAMPLE)
    icon.putalpha(frame.resize((size, size), RESAMPLE))
    return icon


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    icon = render().convert("RGB")
    icon.save(OUT / "icon.png", optimize=True)
    icon.resize((512, 512), RESAMPLE).convert("RGBA").save(BRAND / "play-icon.png", optimize=True)
    render("mascot", adaptive=False).save(BRAND / "parakeet-transparent.png", optimize=True)
    render("mascot").save(OUT / "adaptive-icon.png", optimize=True)
    render("background").convert("RGB").save(OUT / "adaptive-background.png", optimize=True)
    render("mascot", themed=True).save(OUT / "adaptive-icon-monochrome.png", optimize=True)
    badge = switch(96, 88)
    badge.save(OUT / "notification-icon.png", optimize=True)
    tile(icon, 256).save(OUT / "notification-large.png", optimize=True)
    tile(icon, 48).save(OUT / "favicon.png", optimize=True)
    switch(512, 474, colour=True).save(BRAND / "toggle.png", optimize=True)
    for filename, rim in (("splash.png", "#10382c"), ("splash-dark.png", "#c1f6c5")):
        splash = Image.new("RGBA", (1024, 1024))
        splash.alpha_composite(tile(Image.new("RGB", (8, 8), rim), 526), dest=(249, 249))
        splash.alpha_composite(tile(icon, 512), dest=(256, 256))
        splash.save(OUT / filename, optimize=True)
    # The optional standalone demo may be absent from a release checkout.
    if not STUDIO.is_dir():
        return
    for source, destination in (
        ("notification-icon.png", "switch-badge.png"),
        ("notification-large.png", "mascot.png"),
        ("favicon.png", "favicon.png"),
    ):
        (STUDIO / destination).write_bytes((OUT / source).read_bytes())


if __name__ == "__main__":
    main()
