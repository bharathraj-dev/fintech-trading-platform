#!/usr/bin/env python3
"""Generate the store and launcher artwork for the Northstar mobile client.

The artwork is drawn from primitives rather than checked in as opaque binaries, so the
brand can change in one place and every required size is regenerated:

    python3 scripts/generate-assets.py

Outputs:
    assets/icon.png            1024x1024  iOS marketing icon (no alpha)
    assets/adaptive-icon.png   1024x1024  Android adaptive foreground (alpha)
    assets/splash.png          1080x1920  Expo splash image
    store/icon-512.png          512x512   Play Store listing icon
    store/feature-graphic.png  1024x500   Play Store feature graphic
"""

from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageFont

BG_TOP = (7, 11, 20)
BG_BOTTOM = (14, 21, 36)
ACCENT = (77, 163, 255)
ACCENT_DIM = (31, 74, 125)
TEXT = (234, 240, 250)
MUTED = (138, 154, 181)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "assets")
STORE = os.path.join(ROOT, "store")

FONT_CANDIDATES = {
    "bold": [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Helvetica Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    "regular": [
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/System/Library/Fonts/Supplemental/Helvetica.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}


def font(weight: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in FONT_CANDIDATES[weight]:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def gradient(width: int, height: int, top=BG_TOP, bottom=BG_BOTTOM) -> Image.Image:
    image = Image.new("RGB", (width, height), top)
    draw = ImageDraw.Draw(image)
    for y in range(height):
        t = y / max(1, height - 1)
        color = tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (width, y)], fill=color)
    return image


def star(draw: ImageDraw.ImageDraw, cx: float, cy: float, outer: float, inner: float, fill):
    """A four-point compass star: long cardinal points, tight diagonals."""
    points = [
        (cx, cy - outer),
        (cx + inner, cy - inner),
        (cx + outer, cy),
        (cx + inner, cy + inner),
        (cx, cy + outer),
        (cx - inner, cy + inner),
        (cx - outer, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(points, fill=fill)


def mark(draw: ImageDraw.ImageDraw, cx: float, cy: float, radius: float, ring=True):
    if ring:
        draw.ellipse(
            [cx - radius, cy - radius, cx + radius, cy + radius],
            outline=ACCENT,
            width=max(2, round(radius * 0.045)),
        )
    star(draw, cx, cy, radius * 0.74, radius * 0.17, ACCENT)
    draw.ellipse(
        [cx - radius * 0.09, cy - radius * 0.09, cx + radius * 0.09, cy + radius * 0.09],
        fill=BG_TOP,
    )
    draw.ellipse(
        [cx - radius * 0.05, cy - radius * 0.05, cx + radius * 0.05, cy + radius * 0.05],
        fill=TEXT,
    )


def centered(draw: ImageDraw.ImageDraw, cy: float, text: str, fnt, fill, width: int, tracking=0.0):
    if tracking:
        total = sum(draw.textlength(char, font=fnt) + tracking for char in text) - tracking
        x = (width - total) / 2
        for char in text:
            draw.text((x, cy), char, font=fnt, fill=fill)
            x += draw.textlength(char, font=fnt) + tracking
        return
    w = draw.textlength(text, font=fnt)
    draw.text(((width - w) / 2, cy), text, font=fnt, fill=fill)


def write_icon() -> None:
    size = 1024
    image = gradient(size, size)
    draw = ImageDraw.Draw(image)
    mark(draw, size / 2, size / 2, size * 0.30)
    image.save(os.path.join(ASSETS, "icon.png"))

    # Adaptive foreground: same mark, but the artwork stays inside the 66% safe zone
    # Android crops the outer third of an adaptive icon.
    adaptive = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    adaptive_draw = ImageDraw.Draw(adaptive)
    mark(adaptive_draw, size / 2, size / 2, size * 0.21)
    adaptive.save(os.path.join(ASSETS, "adaptive-icon.png"))

    image.resize((512, 512), Image.LANCZOS).save(os.path.join(STORE, "icon-512.png"))


def write_splash() -> None:
    width, height = 1080, 1920
    image = gradient(width, height)
    draw = ImageDraw.Draw(image)
    cy = height * 0.44
    mark(draw, width / 2, cy, width * 0.17)
    centered(draw, cy + width * 0.26, "NORTHSTAR", font("bold", 84), TEXT, width, tracking=14)
    centered(
        draw,
        cy + width * 0.26 + 112,
        "SIMULATED MONEY · PAPER TRADING",
        font("regular", 30),
        MUTED,
        width,
        tracking=6,
    )
    image.save(os.path.join(ASSETS, "splash.png"))


def candles(draw: ImageDraw.ImageDraw, x: float, base_y: float, height: float, width: float) -> None:
    """A small upward candlestick motif used on the feature graphic."""
    bars = [
        (0.00, 0.22, 0.30),
        (0.18, 0.34, 0.26),
        (0.36, 0.16, 0.42),
        (0.54, 0.44, 0.34),
        (0.72, 0.30, 0.46),
    ]
    slot = width / len(bars)
    body = slot * 0.44
    for index, (offset, bottom, top) in enumerate(bars):
        cx = x + slot * (index + 0.5)
        up = index % 2 == 0
        color = (61, 214, 140) if up else (255, 107, 107)
        body_top = base_y - height * (bottom + top)
        body_bottom = base_y - height * bottom
        wick_top = body_top - height * 0.06
        wick_bottom = body_bottom + height * 0.06
        draw.line([(cx, wick_top), (cx, wick_bottom)], fill=color, width=3)
        draw.rectangle(
            [cx - body / 2, body_top, cx + body / 2, body_bottom],
            fill=color,
        )


def write_feature_graphic() -> None:
    width, height = 1024, 500
    image = gradient(width, height)
    draw = ImageDraw.Draw(image)

    # Faint grid so the dark artwork does not read as an empty frame in the listing.
    for x in range(0, width, 64):
        draw.line([(x, 0), (x, height)], fill=(12, 19, 32), width=1)
    for y in range(0, height, 64):
        draw.line([(0, y), (width, y)], fill=(12, 19, 32), width=1)

    mark(draw, 176, height / 2, 108)
    candles(draw, 650, height - 66, 130, 320)

    draw.text((320, 150), "NORTHSTAR", font=font("bold", 66), fill=TEXT)
    draw.text(
        (322, 226),
        "Paper trading simulator",
        font=font("regular", 30),
        fill=ACCENT,
    )
    draw.text(
        (322, 278),
        "Simulated money only. No deposits or withdrawals.",
        font=font("regular", 20),
        fill=MUTED,
    )
    image.save(os.path.join(STORE, "feature-graphic.png"))


def main() -> None:
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(STORE, exist_ok=True)
    write_icon()
    write_splash()
    write_feature_graphic()
    for path in (
        "assets/icon.png",
        "assets/adaptive-icon.png",
        "assets/splash.png",
        "store/icon-512.png",
        "store/feature-graphic.png",
    ):
        full = os.path.join(ROOT, path)
        with Image.open(full) as generated:
            print(f"{path}: {generated.size[0]}x{generated.size[1]} {generated.mode}")


if __name__ == "__main__":
    main()
