"""
backgrounds.py

Generates layered devotional backgrounds so the renderer never falls back to
a flat colour. Ported from the sibling English pipeline and adapted: no deity
watermark here (the captions carry the text), and a set of variants is written
rather than one per deity, because render_video.pick_background() chooses at
random per video.

    base gradient -> radial glow -> mandala motif -> vignette -> grain

Deterministic per variant index, so regenerating gives identical files.
Pure PIL — no numpy, no network.
"""

from __future__ import annotations

import hashlib
from math import cos, sin
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

WIDTH, HEIGHT = 1080, 1920

# Masks build small and upscale — a full-resolution per-pixel loop in Python
# takes seconds, and the upscale doubles as free smoothing.
MASK_SCALE = 8

# The Ken Burns zoom crops into the centre, so the glow must not blow out
# there — screen blending toward a cross-hue accent turns grey. Keep each
# accent in the same hue family as its base.
PALETTES = [
    ("#191940", "#4a3370", "#cfa8ff"),  # indigo -> violet, amethyst
    ("#2e1a10", "#8f5820", "#f5c96a"),  # maroon -> gold-brown, lamp flame
    ("#0d1c2b", "#22485c", "#6fdde6"),  # navy -> teal, moonlit water
    ("#2d1020", "#6e2049", "#f0aecb"),  # wine -> magenta, lotus pink
    ("#102026", "#356378", "#aee3d6"),  # charcoal -> steel, jade
    ("#1b0f33", "#5a2070", "#e0b5ff"),  # midnight -> royal violet, amethyst
]

FOCUS_X, FOCUS_Y = WIDTH // 2, int(HEIGHT * 0.42)


def _hex_to_rgb(h: str):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _gradient(top_hex: str, bottom_hex: str) -> Image.Image:
    top, bottom = _hex_to_rgb(top_hex), _hex_to_rgb(bottom_hex)
    strip = Image.new("RGB", (1, HEIGHT))
    px = strip.load()
    for y in range(HEIGHT):
        t = y / (HEIGHT - 1)
        px[0, y] = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
    return strip.resize((WIDTH, HEIGHT), Image.BILINEAR)


def _radial_mask(center, radius, falloff=2.2, steps=110, invert=False) -> Image.Image:
    mask = Image.new("L", (WIDTH // MASK_SCALE, HEIGHT // MASK_SCALE), 0)
    draw = ImageDraw.Draw(mask)
    cx, cy = center[0] / MASK_SCALE, center[1] / MASK_SCALE
    r_small = radius / MASK_SCALE
    for i in range(steps, 0, -1):
        frac = i / steps
        r = r_small * frac
        draw.ellipse([cx - r, cy - r, cx + r, cy + r],
                     fill=int(255 * (1 - frac) ** falloff))
    mask = mask.resize((WIDTH, HEIGHT), Image.BICUBIC)
    mask = mask.filter(ImageFilter.GaussianBlur(WIDTH // 60))
    return ImageChops.invert(mask) if invert else mask


def _glow(img: Image.Image, accent: str, strength: float = 0.40) -> Image.Image:
    mask = _radial_mask((FOCUS_X, FOCUS_Y), radius=WIDTH * 1.15)
    mask = mask.point(lambda v: int(v * strength))
    tint = Image.new("RGB", (WIDTH, HEIGHT), _hex_to_rgb(accent))
    return Image.composite(ImageChops.screen(img, tint), img, mask)


def _mandala(img: Image.Image, accent: str, seed: int, opacity: int = 46) -> Image.Image:
    petals = (8, 12, 16)[(seed >> 8) % 3]
    rotation = ((seed >> 16) % 360) * 3.14159 / 180.0

    layer = Image.new("L", (WIDTH, HEIGHT), 0)
    draw = ImageDraw.Draw(layer)
    cx, cy = FOCUS_X, FOCUS_Y

    for radius, w in ((WIDTH * 0.46, 3), (WIDTH * 0.34, 2), (WIDTH * 0.20, 2)):
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius],
                     outline=255, width=w)

    ring, petal_r = WIDTH * 0.40, WIDTH * 0.055
    for k in range(petals):
        a = rotation + k * (2 * 3.14159 / petals)
        px, py = cx + ring * cos(a), cy + ring * sin(a)
        draw.ellipse([px - petal_r, py - petal_r, px + petal_r, py + petal_r],
                     outline=255, width=3)

    draw.ellipse([cx - 16, cy - 16, cx + 16, cy + 16], fill=255)

    layer = layer.filter(ImageFilter.GaussianBlur(2))
    layer = layer.point(lambda v: int(v * opacity / 255))
    tint = Image.new("RGB", (WIDTH, HEIGHT), _hex_to_rgb(accent))
    return Image.composite(ImageChops.screen(img, tint), img, layer)


def _vignette(img: Image.Image, strength: float = 0.5) -> Image.Image:
    mask = _radial_mask((WIDTH // 2, HEIGHT // 2), radius=WIDTH * 1.30, invert=True)
    mask = mask.point(lambda v: int(v * strength))
    return Image.composite(Image.new("RGB", (WIDTH, HEIGHT), (0, 0, 0)), img, mask)


def _grain(img: Image.Image, sigma: float = 5.0, opacity: float = 0.30) -> Image.Image:
    noise = Image.effect_noise((WIDTH, HEIGHT), sigma).convert("L")
    noise = noise.point(lambda v: int(128 + (v - 128) * opacity))
    return ImageChops.overlay(img, noise.convert("RGB"))


def render_variant(index: int) -> Image.Image:
    top, bottom, accent = PALETTES[index % len(PALETTES)]
    seed = int(hashlib.md5(f"variant-{index}".encode()).hexdigest(), 16)
    img = _gradient(top, bottom)
    img = _glow(img, accent)
    img = _mandala(img, accent, seed)
    img = _vignette(img)
    return _grain(img)


def ensure_backgrounds(bg_dir: Path, count: int | None = None) -> int:
    """Write any missing variants into bg_dir. Returns how many were created,
    so a first run produces art instead of a flat colour."""
    count = count or len(PALETTES)
    bg_dir.mkdir(parents=True, exist_ok=True)
    created = 0
    for i in range(count):
        path = bg_dir / f"auto_{i + 1:02d}.jpg"
        if not path.exists():
            render_variant(i).save(path, quality=92)
            created += 1
    return created
