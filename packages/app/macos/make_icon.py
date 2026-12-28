#!/usr/bin/env python3
"""Generate the default BloodUO .icns icon without any third-party packages.

The icon is a deterministic dark rounded tile with a red blood-drop emblem. It is
generated at packaging time so the repository does not carry a large binary asset.
"""

import argparse
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path


def clamp(v):
    return 0 if v < 0 else 255 if v > 255 else int(v)


def inside_rounded_rect(x, y, left, top, right, bottom, radius):
    if x < left or x > right or y < top or y > bottom:
        return False
    if radius <= 0:
        return True
    cx = left + radius if x < left + radius else right - radius if x > right - radius else x
    cy = top + radius if y < top + radius else bottom - radius if y > bottom - radius else y
    dx = x - cx
    dy = y - cy
    return dx * dx + dy * dy <= radius * radius


def render(size):
    pixels = bytearray(size * size * 4)
    # Normalized icon geometry in [0, 1).
    for py in range(size):
        y = (py + 0.5) / size
        for px in range(size):
            x = (px + 0.5) / size
            r = g = b = a = 0
            # Rounded dark slate tile.
            if inside_rounded_rect(x, y, 0.06, 0.06, 0.94, 0.94, 0.20):
                shade = 1.0 - 0.35 * (y - 0.06) / 0.88
                r = clamp(28 * shade)
                g = clamp(33 * shade)
                b = clamp(44 * shade)
                a = 255
                # Subtle rim.
                if not inside_rounded_rect(x, y, 0.095, 0.095, 0.905, 0.905, 0.17):
                    r = clamp(r + 34)
                    g = clamp(g + 34)
                    b = clamp(b + 40)
            # Blood drop: circle body plus pointed top triangle.
            dx = x - 0.50
            dy = y - 0.58
            in_body = dx * dx + (dy / 0.86) ** 2 <= 0.22 * 0.22
            # Taper toward the top point at (0.5, 0.19).
            in_tip = False
            if 0.19 <= y <= 0.58:
                t = (y - 0.19) / (0.58 - 0.19)
                half = 0.015 + t * 0.17
                in_tip = abs(x - 0.50) <= half
            if in_body or in_tip:
                highlight = max(0.0, 1.0 - ((x - 0.43) ** 2 + (y - 0.58) ** 2) / 0.06)
                r = clamp(196 + 45 * highlight)
                g = clamp(24 + 38 * highlight)
                b = clamp(38 + 38 * highlight)
                a = 255
            # Small inner glint.
            gx = x - 0.42
            gy = y - 0.52
            if gx * gx + gy * gy <= 0.035 * 0.035:
                r = clamp(r + 55)
                g = clamp(g + 55)
                b = clamp(b + 55)
            i = (py * size + px) * 4
            pixels[i] = r
            pixels[i + 1] = g
            pixels[i + 2] = b
            pixels[i + 3] = a
    return bytes(pixels)


def write_png(path, size):
    raw = render(size)
    stride = size * 4
    scanlines = bytearray()
    for y in range(size):
        scanlines.append(0)
        scanlines.extend(raw[y * stride : (y + 1) * stride])

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", header)
    png += chunk(b"IDAT", zlib.compress(bytes(scanlines), 9))
    png += chunk(b"IEND", b"")
    Path(path).write_bytes(png)


ICONSET = [
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, help="output .icns path")
    parser.add_argument("--iconset-dir", help="optional directory to keep PNG iconset in")
    args = parser.parse_args()
    out = Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    iconutil = shutil.which("iconutil")
    if not iconutil:
        print("error: iconutil is required to build an .icns on macOS", file=sys.stderr)
        return 1
    if args.iconset_dir:
        iconset = Path(args.iconset_dir).resolve()
        iconset.mkdir(parents=True, exist_ok=True)
        temp = None
    else:
        temp = tempfile.TemporaryDirectory(prefix="blooduo-icon-")
        iconset = Path(temp.name) / "AppIcon.iconset"
        iconset.mkdir(parents=True, exist_ok=True)
    for name, size in ICONSET:
        write_png(iconset / name, size)
    result = subprocess.run(
        [iconutil, "-c", "icns", str(iconset), "-o", str(out)],
        check=False,
    )
    if temp is not None:
        temp.cleanup()
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
