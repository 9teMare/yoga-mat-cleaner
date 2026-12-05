"""Generate PWA icons (pure Python, no deps).  python3 scripts/gen_icons.py  -> public/icons/*.png

Design: teal gradient tile, white rolled yoga mat + water drop. Full-bleed so it also works as a maskable icon.
"""

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "public" / "icons"
WHITE = (255, 255, 255)
# one colour scheme per installable app, so they are easy to tell apart on a home screen
THEMES = {
    "cn": ((52, 205, 190), (16, 160, 150)),       # teal  - 中文客户端 (and the legacy icon-*.png)
    "oversea": ((99, 102, 241), (67, 56, 202)),  # indigo - overseas client
    "admin": ((55, 65, 81), (17, 24, 39)),       # slate  - admin
}
TOP, BOTTOM = THEMES["cn"]


def lerp(a, b, t):
    return tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def in_round_rect(x, y, x0, y0, x1, y1, r):
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx = min(max(x, x0 + r), x1 - r)
    cy = min(max(y, y0 + r), y1 - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def in_drop(x, y, cx, cy, r):
    if (x - cx) ** 2 + (y - cy) ** 2 <= r * r:
        return True
    # triangle above the circle, apex at (cx, cy - 2.1r), tangent-ish base
    top = cy - 2.1 * r
    base = cy - 0.45 * r
    if top <= y <= base:
        half = (y - top) / (base - top) * r * 0.9
        return abs(x - cx) <= half
    return False


def shade(u, v, maskable):
    """Return RGB at normalized coords (0..1)."""
    s = 0.86 if maskable else 1.0  # keep artwork in maskable safe zone
    x = (u - 0.5) / s + 0.5
    y = (v - 0.5) / s + 0.5
    bg = lerp(TOP, BOTTOM, v)
    # roll (outer white circle with teal spiral) — drawn on top of the flat part
    d = math.hypot(x - 0.34, y - 0.56)
    if d <= 0.16:
        if d <= 0.05:
            return bg
        if 0.085 <= d <= 0.105:
            return lerp(bg, WHITE, 0.45)
        return WHITE
    # mat body: flat strip leaving the roll tangentially at its bottom
    if in_round_rect(x, y, 0.34, 0.655, 0.82, 0.72, 0.03):
        return WHITE
    # water drop
    if in_drop(x, y, 0.66, 0.40, 0.075):
        return WHITE
    return bg


def render(size, maskable=False, ss=3):
    rows = []
    for py in range(size):
        row = bytearray([0])
        for px in range(size):
            acc = [0, 0, 0]
            for sy in range(ss):
                for sx in range(ss):
                    c = shade((px + (sx + 0.5) / ss) / size, (py + (sy + 0.5) / ss) / size, maskable)
                    acc[0] += c[0]; acc[1] += c[1]; acc[2] += c[2]
            n = ss * ss
            row += bytes((acc[0] // n, acc[1] // n, acc[2] // n))
        rows.append(bytes(row))
    return b"".join(rows)


def write_png(path, size, raw):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def main():
    global TOP, BOTTOM
    OUT.mkdir(parents=True, exist_ok=True)
    sizes = [("icon-192.png", 192, False), ("icon-512.png", 512, False), ("maskable-512.png", 512, True), ("apple-touch-icon.png", 180, True)]
    for theme, (top, bottom) in THEMES.items():
        TOP, BOTTOM = top, bottom
        for name, size, maskable in sizes:
            raw = render(size, maskable)
            write_png(OUT / f"{theme}-{name}", size, raw)
            if theme == "cn":
                write_png(OUT / name, size, raw)  # legacy names keep working
        print("wrote", theme)


if __name__ == "__main__":
    main()
