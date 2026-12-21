#!/usr/bin/env python3
"""Generate the bundled NullVoid wallpapers (original artwork, procedural).

Dark, low-distraction compositions for long sessions. Rendered in float,
then triangular-dithered to 8-bit so smooth gradients don't band on OLED.
Usage: make-wallpapers.py OUT_DIR [WIDTH HEIGHT]
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 5120, 2160
BASE = np.array([0x0e, 0x12, 0x18], np.float32) / 255
CYAN = np.array([0x5c, 0xd0, 0xe6], np.float32) / 255
MINT = np.array([0x6f, 0xdc, 0xb0], np.float32) / 255
VIOLET = np.array([0xa9, 0x9c, 0xf5], np.float32) / 255
SLATE = np.array([0x2a, 0x33, 0x41], np.float32) / 255


def grid(w, h):
    y, x = np.mgrid[0:h, 0:w].astype(np.float32)
    return x / w, y / h


def finish(img, path, seed):
    rng = np.random.default_rng(seed)
    noise = (rng.random(img.shape, np.float32) - rng.random(img.shape, np.float32)) / 255.0
    out = np.clip(img + noise, 0, 1)
    Image.fromarray((out * 255 + 0.5).astype(np.uint8)).save(path, quality=93, subsampling=0, optimize=True)
    print("wrote", path)


def smooth_noise(w, h, scale, seed, octaves=4):
    rng = np.random.default_rng(seed)
    acc = np.zeros((h, w), np.float32)
    amp, total = 1.0, 0.0
    for o in range(octaves):
        gw, gh = max(2, int(w / scale * 2 ** o)), max(2, int(h / scale * 2 ** o))
        g = rng.random((gh + 1, gw + 1)).astype(np.float32)
        layer = np.asarray(Image.fromarray(g).resize((w, h), Image.BICUBIC), np.float32)
        acc += layer * amp
        total += amp
        amp *= 0.5
    return acc / total


def vignette(x, y, strength=0.55):
    d = np.sqrt(((x - 0.5) * 1.3) ** 2 + (y - 0.5) ** 2)
    return 1 - strength * np.clip(d - 0.15, 0, 1) ** 1.6


def horizon(w, h):
    x, y = grid(w, h)
    sky = BASE * (0.75 + 0.5 * y[..., None])
    hy = 0.63
    d = np.abs(y - hy)
    line = np.exp(-(d * h / 1.6) ** 2)[..., None] * 0.9
    glow = np.exp(-(d * 9) ** 2)[..., None] * 0.22
    fade = np.exp(-((x - 0.5) * 1.9) ** 2)[..., None]
    img = sky + (line + glow) * fade * CYAN
    below = y > hy
    depth = np.where(below, (y - hy) / (1 - hy), 0)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(below, 1 / np.maximum(depth, 1e-3), 0)
        u = (x - 0.5) * z
    gx = np.abs(((u * 6) % 1) - 0.5)
    gz = np.abs(((z * 1.2) % 1) - 0.5)
    lines = (np.exp(-(gx * 60 / np.maximum(z, 1)) ** 2) + np.exp(-(gz * 40) ** 2)) * np.where(below, 1, 0)
    lines *= np.clip(depth * 1.4, 0, 1) * np.exp(-((x - 0.5) * 1.4) ** 2)
    img += lines[..., None] * 0.08 * CYAN
    return img * vignette(x, y)[..., None]


def contour(w, h):
    x, y = grid(w, h)
    n = smooth_noise(w, h, 900, 7, 4)
    bands = np.abs(((n * 28) % 1) - 0.5)
    lines = np.exp(-(bands * 9) ** 2)
    glow = np.exp(-(((x - 0.82) / 0.35) ** 2 + ((y - 0.22) / 0.45) ** 2))
    img = BASE * (0.9 + 0.2 * (1 - y))[..., None]
    img += lines[..., None] * (0.05 * SLATE * 3 + 0.05 * glow[..., None] * MINT)
    img += glow[..., None] * 0.05 * CYAN
    return img * vignette(x, y, 0.45)[..., None]


def aurora(w, h):
    x, y = grid(w, h)
    n = smooth_noise(w, h, 1400, 11, 3)
    c1 = 0.40 + 0.10 * np.sin(x * 5.2 + n * 3)
    dy = y - c1
    # asymmetric: sharp lower edge, long soft rays upward
    band1 = np.where(dy > 0, np.exp(-(dy / 0.035) ** 2), np.exp(-(dy / 0.16) ** 2))
    band2 = np.exp(-((y - 0.55 - 0.08 * np.sin(x * 3.1 + 1.7 + n * 2)) / 0.14) ** 2)
    curtain = 0.82 + 0.18 * np.sin(x * 23 + n * 9) ** 2
    img = BASE * (0.8 + 0.3 * y)[..., None]
    img += (band1 * curtain)[..., None] * 0.20 * MINT
    img += band2[..., None] * 0.13 * VIOLET
    img += (band1 * band2)[..., None] * 0.10 * CYAN
    return img * vignette(x, y, 0.6)[..., None]


def monolith(w, h):
    x, y = grid(w, h)
    ar = w / h
    px, py = (x - 0.5) * ar, y - 0.5
    r = np.sqrt(px ** 2 + py ** 2)
    ang = np.arctan2(py, px)
    ring = np.exp(-((r - 0.36) * h / 2.2) ** 2)
    arc = ((ang > -2.6) & (ang < 0.9)).astype(np.float32)
    ticks = (np.abs(((ang / (2 * np.pi) * 72) % 1) - 0.5) < 0.06) * np.exp(-((r - 0.40) * h / 6) ** 2)
    halo = np.exp(-((r - 0.36) / 0.06) ** 2)
    img = BASE * (0.85 + 0.25 * (1 - r))[..., None]
    img += (ring * arc)[..., None] * 0.75 * CYAN
    img += (ring * (1 - arc))[..., None] * 0.10 * SLATE * 3
    img += ticks[..., None] * 0.18 * CYAN
    img += halo[..., None] * 0.035 * CYAN
    return img * vignette(x, y, 0.5)[..., None]


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "wallpapers")
    w, h = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (W, H)
    out.mkdir(parents=True, exist_ok=True)
    for i, (name, fn) in enumerate([("01-horizon", horizon), ("02-contour", contour),
                                    ("03-aurora", aurora), ("04-monolith", monolith)]):
        finish(fn(w, h).astype(np.float32), out / f"nullvoid-{name}.jpg", seed=100 + i)


if __name__ == "__main__":
    main()
