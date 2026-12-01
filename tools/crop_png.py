"""Crop a region of the frame PNG, upscale it, composite over grey, and write a PNG.

Pure stdlib (reuses analyze_frame for decoding) so it works without Pillow.

Usage: python crop_png.py <in.png> <out.png> <x0> <y0> <x1> <y1> [scale] [bg]
"""

import sys
import zlib
import struct
from collections import Counter

import analyze_frame as af


def write_png(path, width, height, rgb):
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n")
        fh.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        fh.write(chunk(b"IDAT", zlib.compress(bytes(raw), 6)))
        fh.write(chunk(b"IEND", b""))


def main():
    src, dst = sys.argv[1], sys.argv[2]
    x0, y0, x1, y1 = (int(v) for v in sys.argv[3:7])
    scale = int(sys.argv[7]) if len(sys.argv) > 7 else 3
    bg = int(sys.argv[8]) if len(sys.argv) > 8 else 90

    w, h, ct, ch, pal, trns, buf = af.decode_png(src)
    if ct not in (2, 6):
        raise SystemExit(f"expected RGB or RGBA input, got colour type {ct}")

    cw, chh = x1 - x0, y1 - y0
    out = bytearray(cw * scale * chh * scale * 3)

    hist = Counter()

    for yy in range(chh):
        sy = y0 + yy
        for xx in range(cw):
            sx = x0 + xx
            i = (sy * w + sx) * ch
            r, g, b = buf[i], buf[i + 1], buf[i + 2]
            a = buf[i + 3] if ch == 4 else 255
            if a > 16:
                hist[(r // 32 * 32, g // 32 * 32, b // 32 * 32)] += 1
            fr = (r * a + bg * (255 - a)) // 255
            fg = (g * a + bg * (255 - a)) // 255
            fb = (b * a + bg * (255 - a)) // 255
            for dy in range(scale):
                oy = yy * scale + dy
                base = (oy * cw * scale + xx * scale) * 3
                for dx in range(scale):
                    out[base + dx * 3] = fr
                    out[base + dx * 3 + 1] = fg
                    out[base + dx * 3 + 2] = fb

    write_png(dst, cw * scale, chh * scale, out)
    print(f"wrote {dst}  {cw * scale} x {chh * scale}")

    print("\ntop colours (quantised to /32), opaque pixels only:")
    for (r, g, b), n in hist.most_common(12):
        print(f"  rgb({r:3d},{g:3d},{b:3d})  {n:7d}")


if __name__ == "__main__":
    main()
