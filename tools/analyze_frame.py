"""Pure-stdlib PNG alpha analyser.

Decodes a PNG (8-bit RGB/RGBA, non-interlaced) with zlib, then finds
connected components of opaque pixels inside given x-strips. Used to measure
the champion portrait outlines in the broadcast frame overlay.

Usage: python analyze_frame.py <image.png>
"""

import sys
import zlib
import struct
from collections import deque


def paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(path):
    with open(path, "rb") as fh:
        data = fh.read()

    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")

    pos = 8
    width = height = None
    bit_depth = color_type = interlace = None
    idat = bytearray()
    palette = None
    trns = None

    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        ctype = data[pos + 4:pos + 8]
        chunk = data[pos + 8:pos + 8 + length]
        pos += 12 + length

        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _comp, _filt, interlace = \
                struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            palette = chunk
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break

    if bit_depth != 8:
        raise ValueError(f"unsupported bit depth {bit_depth}")
    if interlace != 0:
        raise ValueError("interlaced PNG not supported")

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None:
        raise ValueError(f"unsupported color type {color_type}")

    raw = zlib.decompress(bytes(idat))
    stride = width * channels
    bpp = channels

    out = bytearray(stride * height)
    prev = bytearray(stride)
    src = 0
    dst = 0

    for _y in range(height):
        ft = raw[src]
        src += 1
        line = bytearray(raw[src:src + stride])
        src += stride

        if ft == 0:
            pass
        elif ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + paeth(a, prev[i], c)) & 0xFF
        else:
            raise ValueError(f"bad filter {ft}")

        out[dst:dst + stride] = line
        dst += stride
        prev = line

    return width, height, color_type, channels, palette, trns, out


def alpha_rows(width, height, color_type, channels, palette, trns, buf):
    """Return a list of width-length bytearrays holding the alpha channel."""
    rows = []
    stride = width * channels

    if color_type == 6:
        for y in range(height):
            base = y * stride
            row = bytearray(width)
            for x in range(width):
                row[x] = buf[base + x * 4 + 3]
            rows.append(row)
    elif color_type == 2:
        for y in range(height):
            rows.append(bytearray([255]) * width)
    elif color_type == 3:
        t = trns or b""
        for y in range(height):
            base = y * stride
            row = bytearray(width)
            for x in range(width):
                idx = buf[base + x]
                row[x] = t[idx] if idx < len(t) else 255
            rows.append(row)
    elif color_type == 4:
        for y in range(height):
            base = y * stride
            row = bytearray(width)
            for x in range(width):
                row[x] = buf[base + x * 2 + 1]
            rows.append(row)
    elif color_type == 0:
        for y in range(height):
            rows.append(bytearray([255]) * width)

    return rows


def components(alpha, width, height, x0, x1, thr=16, min_area=100):
    w = x1 - x0
    seen = [bytearray(w) for _ in range(height)]
    found = []

    for y in range(height):
        row = alpha[y]
        for x in range(x0, x1):
            xi = x - x0
            if row[x] <= thr or seen[y][xi]:
                continue

            dq = deque([(x, y)])
            seen[y][xi] = 1
            minx = maxx = x
            miny = maxy = y
            area = 0

            while dq:
                cx, cy = dq.popleft()
                area += 1
                if cx < minx:
                    minx = cx
                if cx > maxx:
                    maxx = cx
                if cy < miny:
                    miny = cy
                if cy > maxy:
                    maxy = cy
                for nx, ny in ((cx + 1, cy), (cx - 1, cy),
                               (cx, cy + 1), (cx, cy - 1)):
                    if x0 <= nx < x1 and 0 <= ny < height:
                        nxi = nx - x0
                        if alpha[ny][nx] > thr and not seen[ny][nxi]:
                            seen[ny][nxi] = 1
                            dq.append((nx, ny))

            if area >= min_area:
                found.append((area, minx, miny, maxx, maxy))

    return found


def main():
    path = sys.argv[1]
    width, height, color_type, channels, palette, trns, buf = decode_png(path)
    print(f"size        : {width} x {height}  (aspect {width / height:.4f})")
    print(f"color type  : {color_type}  channels {channels}")
    print(f"has alpha   : {color_type in (4, 6) or (color_type == 3 and trns)}")

    alpha = alpha_rows(width, height, color_type, channels, palette, trns, buf)

    opaque_rows = [y for y in range(height) if any(v > 16 for v in alpha[y])]
    if opaque_rows:
        print(f"opaque rows : {opaque_rows[0]} .. {opaque_rows[-1]}")
    opaque_cols = []
    for x in range(width):
        if any(alpha[y][x] > 16 for y in range(0, height, 4)):
            opaque_cols.append(x)
    if opaque_cols:
        print(f"opaque cols : {opaque_cols[0]} .. {opaque_cols[-1]}")

    for label, x0, x1 in (("LEFT", 0, 460), ("RIGHT", width - 460, width)):
        print(f"\n=== {label} strip  x in [{x0},{x1}) ===")
        comps = components(alpha, width, height, x0, x1)
        comps.sort(key=lambda c: (c[2], c[1]))
        print(f"{len(comps)} components (area, x0,y0, x1,y1, w,h)")
        for area, minx, miny, maxx, maxy in comps:
            w = maxx - minx + 1
            h = maxy - miny + 1
            cx = (minx + maxx) / 2
            cy = (miny + maxy) / 2
            print(f"  area={area:7d}  box=({minx:4d},{miny:4d})-({maxx:4d},{maxy:4d})"
                  f"  {w:4d}x{h:4d}  centre=({cx:7.1f},{cy:7.1f})"
                  f"  norm=({cx / width * 100:5.2f}%,{cy / height * 100:5.2f}%)")


if __name__ == "__main__":
    main()
