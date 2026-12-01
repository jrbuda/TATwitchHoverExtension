"""ASCII-dump a region of the frame's alpha channel to resolve the glyph shape."""

import sys
import analyze_frame as af

path = sys.argv[1]
x0, y0, x1, y1 = (int(v) for v in sys.argv[2:6])
ystep = int(sys.argv[6]) if len(sys.argv) > 6 else 2

w, h, ct, ch, pal, trns, buf = af.decode_png(path)
alpha = af.alpha_rows(w, h, ct, ch, pal, trns, buf)

print(f"region x[{x0},{x1}) y[{y0},{y1})  step={ystep}  ('#'=opaque)")

header = "     " + "".join(str((x // 10) % 10) if x % 10 == 0 else " "
                           for x in range(x0, x1))
print(header)

for y in range(y0, y1, ystep):
    line = "".join("#" if alpha[y][x] > 16 else "." for x in range(x0, x1))
    print(f"{y:4d} {line}")

print("\nper-column opaque count (top 40 columns by count):")
counts = []
for x in range(x0, x1):
    c = sum(1 for y in range(y0, y1) if alpha[y][x] > 16)
    counts.append((c, x))
counts.sort(reverse=True)
for c, x in counts[:40]:
    print(f"  x={x:4d}  count={c}")
