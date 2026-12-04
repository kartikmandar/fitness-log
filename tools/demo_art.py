"""Drawing primitives shared by the Fitness Log exercise clips."""

import math
from functools import cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


WIDTH, HEIGHT, SCALE = 640, 410, 2
BG = "#F5F8F3"
INK = "#18382E"
SHIRT = "#3A795F"
PANTS = "#28454E"
FAR = "#799396"
SKIN = "#C88D69"
SHOE = "#243B3C"
SUPPORT = "#A6B7A7"
ACCENT = "#1D6A53"
BAND = "#B95725"
MAT = "#C9DCCD"

FONT_DIR = Path("/System/Library/Fonts/Supplemental")


@cache
def font(size, bold=False):
    family = ("Arial Bold.ttf", "DejaVuSans-Bold.ttf") if bold else ("Arial.ttf", "DejaVuSans.ttf")
    for candidate in (str(FONT_DIR / family[0]), family[1]):
        try:
            return ImageFont.truetype(candidate, size * SCALE)
        except OSError:
            pass
    return ImageFont.load_default(size=size * SCALE)


TITLE_FONT = font(27, bold=True)
LABEL_FONT = font(16, bold=True)


def scaled(p):
    return tuple(round(value * SCALE) for value in p)


def ellipse(draw, center, rx, ry, fill, outline=None, width=1):
    x, y = center
    draw.ellipse(scaled((x - rx, y - ry, x + rx, y + ry)),
                 fill=fill, outline=outline, width=round(width * SCALE))


def line(draw, points, color, width):
    draw.line([scaled(p) for p in points], fill=color, width=round(width * SCALE), joint="curve")
    for p in points:
        ellipse(draw, p, width / 2, width / 2, color)


def polygon(draw, points, fill):
    draw.polygon([scaled(p) for p in points], fill=fill)


def label(draw, xy, text):
    draw.text(scaled(xy), text, fill=ACCENT, font=LABEL_FONT)


def arrow(draw, start, end, color=ACCENT, width=3):
    angle = math.atan2(end[1] - start[1], end[0] - start[0])
    line(draw, (start, end), color, width)
    for spread in (-0.55, 0.55):
        tip = (end[0] - 10 * math.cos(angle + spread), end[1] - 10 * math.sin(angle + spread))
        line(draw, (end, tip), color, width)


def lerp(a, b, t):
    return a + (b - a) * t


def point(a, b, t):
    return tuple(lerp(x, y, t) for x, y in zip(a, b))


def head(draw, center, facing=1):
    x, y = center
    ellipse(draw, (x, y), 16, 20, SKIN)
    ellipse(draw, (x - 3 * facing, y - 10), 16, 12, INK)
    if facing:
        ellipse(draw, (x + facing * 15, y + 3), 4, 4, SKIN)
        ellipse(draw, (x + facing * 9, y - 1), 1.6, 1.6, INK)
    else:
        for offset in (-6, 6):
            ellipse(draw, (x + offset, y), 1.5, 1.5, INK)


def fitted_text(draw, xy, text, color, size, maximum_width):
    while size > 15 and draw.textlength(text, font=font(size, bold=True)) > maximum_width * SCALE:
        size -= 1
    draw.text(scaled(xy), text, fill=color, font=font(size, bold=True))


def frame(title, cue, stage=None):
    image = Image.new("RGB", (WIDTH * SCALE, HEIGHT * SCALE), BG)
    draw = ImageDraw.Draw(image)
    if stage:
        fitted_text(draw, (24, 23), title, INK, 27, 473)
        draw.rounded_rectangle(scaled((503, 17, 618, 55)), radius=8 * SCALE, fill="#DBEDDF")
        stage_font = font(15, bold=True)
        stage_width = draw.textlength(stage, font=stage_font) / SCALE
        draw.text(scaled((560.5 - stage_width / 2, 26)), stage, fill=INK, font=stage_font)
    else:
        draw.text(scaled((24, 23)), title, fill=INK, font=TITLE_FONT)
    line(draw, ((25, 68), (615, 68)), "#D9E5D9", 1)
    line(draw, ((70, 322), (570, 322)), SUPPORT, 2)
    draw.rounded_rectangle(scaled((22, 345, 618, 391)), radius=10 * SCALE, fill="#E4EFE4")
    fitted_text(draw, (38, 355), cue, INK, 21, 564)
    return image, draw
