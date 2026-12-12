"""Generate LANLink application icon (run once at build time)."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parents[1] / "assets"
SIZE = 512


def rounded_gradient(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    grad = Image.new("RGBA", (size, size))
    px = grad.load()
    top = (10, 17, 26)
    bottom = (16, 33, 48)
    for y in range(size):
        t = y / (size - 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        for x in range(size):
            px[x, y] = (r, g, b, 255)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle(
        [int(size * 0.012), int(size * 0.012), int(size * 0.988), int(size * 0.988)],
        radius=int(size * 0.215),
        outline=(45, 212, 191, 90),
        width=max(2, size // 170),
    )
    return img


def wifi_icon(size: int) -> Image.Image:
    img = rounded_gradient(size)
    d = ImageDraw.Draw(img)
    cx, cy = size * 0.5, size * 0.66
    scale = size / 512.0
    colors = [(94, 234, 212), (45, 212, 191), (59, 130, 246)]
    radii = [74, 139, 204]
    width = int(30 * scale)
    for color, r in zip(colors, radii):
        bbox = [cx - r * scale, cy - r * scale, cx + r * scale, cy + r * scale]
        start, end = 225, 315
        d.arc(bbox, start=start, end=end, fill=color + (255,), width=width)
        # rounded caps (the arc stroke is inset by half its width)
        rc = r * scale - width / 2
        for ang in (start, end):
            a = math.radians(ang)
            ex, ey = cx + rc * math.cos(a), cy + rc * math.sin(a)
            rr = width / 2
            d.ellipse([ex - rr, ey - rr, ex + rr, ey + rr], fill=color + (255,))
    dot = int(17 * scale)
    d.ellipse([cx - dot, cy + 26 * scale - dot, cx + dot, cy + 26 * scale + dot], fill=(94, 234, 212, 255))
    return img


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = wifi_icon(SIZE)
    base.save(OUT / "logo.png")
    sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    base.save(OUT / "icon.ico", sizes=sizes)
    print("generated", OUT / "icon.ico")


if __name__ == "__main__":
    main()
