"""Write a small RGBA PNG with a known alpha channel, to act as a control when
testing how a browser handles transparency.

Fully transparent except a green disc of radius 60 centred at (100,100).

Usage: python tools/make_test_png.py <out.png>
"""

import sys
import zlib
import struct

W = H = 200
CX = CY = 100
R = 60


def chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def main():
    path = sys.argv[1]
    buf = bytearray(W * H * 4)

    for y in range(H):
        for x in range(W):
            i = (y * W + x) * 4
            d = ((x - CX) ** 2 + (y - CY) ** 2) ** 0.5
            if d <= R:
                buf[i], buf[i + 1], buf[i + 2], buf[i + 3] = 0, 255, 120, 255
            # else leave fully transparent (0,0,0,0)

    raw = bytearray()
    for y in range(H):
        raw.append(0)  # filter: None
        raw += buf[y * W * 4:(y + 1) * W * 4]

    data = b"\x89PNG\r\n\x1a\n"
    data += chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
    data += chunk(b"IDAT", zlib.compress(bytes(raw), 6))
    data += chunk(b"IEND", b"")

    with open(path, "wb") as fh:
        fh.write(data)

    opaque = sum(1 for i in range(3, len(buf), 4) if buf[i] > 0)
    print(f"wrote {path}  {W}x{H}  {opaque} opaque px, {W * H - opaque} transparent px")


if __name__ == "__main__":
    main()
