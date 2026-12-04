#!/usr/bin/env python3
"""Rebuild the PWA PNGs from the original Fitness Log icon.

Run uv run --no-project --with 'pillow==12.0.0' --python 3.12
python tools/render_install_icons.py from the project directory.
"""

from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1] / "app"
RECT = "{http://www.w3.org/2000/svg}rect"
SAMPLES = 4
ICONS = (
    ("icon-192.png", 192, False),
    ("icon-512.png", 512, False),
    ("icon-maskable-512.png", 512, True),
)


def render(size, source_size, artwork, *, maskable):
    scaled_size = size * SAMPLES
    scale = scaled_size / source_size
    if maskable:
        # A maskable icon needs a full-bleed background under the platform's mask.
        image = Image.new("RGB", (scaled_size, scaled_size), artwork[0]["fill"])
        artwork = artwork[1:]
    else:
        image = Image.new("RGBA", (scaled_size, scaled_size))
    draw = ImageDraw.Draw(image)
    for rectangle in artwork:
        x = float(rectangle.get("x", 0))
        y = float(rectangle.get("y", 0))
        width = float(rectangle["width"])
        height = float(rectangle["height"])
        radius = float(rectangle.get("rx", 0))
        bounds = (
            round(x * scale), round(y * scale),
            round((x + width) * scale) - 1, round((y + height) * scale) - 1,
        )
        draw.rounded_rectangle(bounds, radius=round(radius * scale), fill=rectangle["fill"])
    return image.resize((size, size), Image.Resampling.LANCZOS)


def main():
    source = ElementTree.parse(ROOT / "icon.svg").getroot()
    x, y, width, height = (float(value) for value in source.attrib["viewBox"].split())
    if (x, y) != (0, 0) or width != height or not len(source) or any(part.tag != RECT for part in source):
        raise ValueError("The install icon source must be a square of rounded rectangles.")
    artwork = [part.attrib for part in source]
    for name, size, maskable in ICONS:
        render(size, width, artwork, maskable=maskable).save(ROOT / name, compress_level=9)


if __name__ == "__main__":
    main()
