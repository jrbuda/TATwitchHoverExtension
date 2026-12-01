"""Verify champion-portrait hotspot positions by drawing them back onto the frame,
and emit hotspots.json for the extension to consume.

Circle centres below were measured from refs/TA-InGame-Frames.png via
tools/analyze_frame.py + tools/measure_slot.py, then confirmed visually with
tools/crop_png.py. They are defined in the 2560x1440 design space and exported as
normalised fractions, which stay correct at any player size because the frame is 16:9.

Usage: python annotate_hotspots.py <in.png> <out.png> [json-out]
"""

import json
import sys

import analyze_frame as af
from crop_png import write_png

FRAME_W, FRAME_H = 2560, 1440
OUT_W, OUT_H = 1920, 1080          # producers' delivery resolution

PORTRAIT_DIAMETER = 35.0           # measured outer ring diameter
CIRCLE_X_LEFT = 98.0               # ring centre, left (blue) rail
CIRCLE_X_RIGHT = FRAME_W - 98.0    # mirrored, right (red) rail
CIRCLE_Y = [216.75, 354.75, 491.75, 628.75, 765.75]   # vertical pitch 137.5

HIT_HALF_HEIGHT = 50.0             # pitch is 137.5, so +-50 keeps targets disjoint
HIT_WIDTH = 150.0                  # anchored to the screen edge

GREEN = (0, 255, 80)
YELLOW = (255, 210, 0)
BG = (60, 60, 60)


def build_slots():
    slots = []
    for i, cy in enumerate(CIRCLE_Y):
        for team, cx in (("blue", CIRCLE_X_LEFT), ("red", CIRCLE_X_RIGHT)):
            slots.append({
                "id": f"{team}-{i + 1}",
                "team": team,
                "index": i + 1,
                "portrait": {
                    "cx": cx / FRAME_W,
                    "cy": cy / FRAME_H,
                    "diameter": PORTRAIT_DIAMETER / FRAME_W,
                    "px2560x1440": [round(cx, 2), round(cy, 2), PORTRAIT_DIAMETER],
                    "px1920x1080": [round(cx * OUT_W / FRAME_W, 2),
                                    round(cy * OUT_H / FRAME_H, 2),
                                    round(PORTRAIT_DIAMETER * OUT_W / FRAME_W, 2)],
                },
                "hit": {
                    "x": 0.0 if team == "blue" else 1.0 - HIT_WIDTH / FRAME_W,
                    "y": (cy - HIT_HALF_HEIGHT) / FRAME_H,
                    "w": HIT_WIDTH / FRAME_W,
                    "h": (HIT_HALF_HEIGHT * 2) / FRAME_H,
                },
            })
    return slots


def main():
    src, dst = sys.argv[1], sys.argv[2]
    json_out = sys.argv[3] if len(sys.argv) > 3 else None

    w, h, ct, ch, pal, trns, buf = af.decode_png(src)
    if (w, h) != (FRAME_W, FRAME_H):
        raise SystemExit(f"expected {FRAME_W}x{FRAME_H}, got {w}x{h}")

    rgb = bytearray(w * h * 3)
    for i in range(w * h):
        a = buf[i * 4 + 3]
        for c in range(3):
            v = buf[i * 4 + c]
            rgb[i * 3 + c] = (v * a + BG[c] * (255 - a)) // 255

    def px(x, y, col):
        if 0 <= x < w and 0 <= y < h:
            o = (y * w + x) * 3
            rgb[o], rgb[o + 1], rgb[o + 2] = col

    def ring(cx, cy, r, col, thickness=2):
        r_out = r + thickness
        for y in range(int(cy - r_out), int(cy + r_out) + 1):
            for x in range(int(cx - r_out), int(cx + r_out) + 1):
                d = ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5
                if r <= d <= r_out:
                    px(x, y, col)

    def rect_outline(x0, y0, x1, y1, col, thickness=2):
        for t in range(thickness):
            for x in range(int(x0), int(x1) + 1):
                px(x, int(y0) + t, col)
                px(x, int(y1) - t, col)
            for y in range(int(y0), int(y1) + 1):
                px(int(x0) + t, y, col)
                px(int(x1) - t, y, col)

    slots = build_slots()

    for s in slots:
        cx = s["portrait"]["cx"] * FRAME_W
        cy = s["portrait"]["cy"] * FRAME_H
        r = s["portrait"]["diameter"] * FRAME_W / 2
        ring(cx, cy, r, GREEN, 3)

        hx = s["hit"]["x"] * FRAME_W
        hy = s["hit"]["y"] * FRAME_H
        hw = s["hit"]["w"] * FRAME_W
        hh = s["hit"]["h"] * FRAME_H
        rect_outline(hx, hy, hx + hw, hy + hh, YELLOW, 3)

    write_png(dst, w, h, rgb)
    print(f"wrote {dst}  {w} x {h}")
    print(f"  green  = measured portrait ring (d={PORTRAIT_DIAMETER}px @2560x1440 "
          f"= {PORTRAIT_DIAMETER * OUT_W / FRAME_W:.1f}px @1920x1080)")
    print(f"  yellow = proposed hover target")

    if json_out:
        doc = {
            "designCanvas": [FRAME_W, FRAME_H],
            "deliveryCanvas": [OUT_W, OUT_H],
            "note": "Coordinates are fractions of the video area. The 16:9 canvas means "
                    "these hold at any player size.",
            "portraitDiameterAt1080p": round(PORTRAIT_DIAMETER * OUT_W / FRAME_W, 2),
            "slots": slots,
        }
        with open(json_out, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
        print(f"wrote {json_out}  ({len(slots)} slots)")


if __name__ == "__main__":
    main()
