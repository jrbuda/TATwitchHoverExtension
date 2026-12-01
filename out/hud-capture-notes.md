# HUD capture notes — hit areas

The original hotspot map was measured from the frame artwork. That is correct for
the portrait rings, but it is **not** where the game client draws the spectator
HUD's champion info blocks. A Local Test on 2026-11-30 showed the hit areas
sitting about 12 px high and 21 px too wide at a 1080p player, so hovers near the
HP/mana bars missed.

## Capture

- Twitch player, Local Test, spectator game, window 1342 x 758 (16:9).
- Game capture 1920 x 1080, default spectator HUD scale.
- Raw capture was taken in-session and is not committed (it contains player handles).

## Measurements (fractions of the 16:9 video)

Five panels per rail. HP bar rows were detected by colour to pin the vertical
pitch; the panel block (player name through the mana bar) was read off a 5 px
grid overlay.

| Anchor | Value |
|---|---|
| HP bar centres (top to bottom) | 0.19129, 0.28628, 0.38127, 0.47625, 0.57058 |
| Vertical pitch | 0.0948 (102.4 px @1080p) |
| Panel block height incl. name | 65 px at 758 → **93 px @1080p** |
| Panel width | ~57 px at 1342 → **82 px @1080p** |
| Block top, slot 1 | 0.12537 (135.4 px @1080p) |

## Resulting hit map

A square target whose side is the block height (93 px @1080p), flush to the
screen edge, one per slot:

- `w = h = 93 px` in the 1920x1080 design canvas
- blue `x = 0`, red `x = 1827`
- `y = 135.4, 237.9, 340.5, 443.1, 545.0`
- gaps of ~9.5 px between targets, so no overlap

This makes the target cover the whole info block (name, items, portrait, bars)
while staying disjoint. The artwork rings are unchanged and are still used for
`out/hotspot-verify.png`; only `hit` differs.

## If the HUD scale changes

Re-measure from a native 1920x1080 spectator capture: the anchors above move
with the game's HUD Scale setting. The frame artwork does not move, which is why
`portrait` and `hit` are now measured from different things.
