# What I need you to test

Three tests. **A** checks the overlay in OBS, **B** the alignment with the game, **C** the extension on
Twitch.

Do them in order — B is wasted effort if A fails.

---

## Test A — OBS smoke test

**Question:** does the overlay render over a live broadcast and respond to hover?

### Setup

Start the local server (keeps OBS from caching stale JS):

```powershell
cd E:\code_stuff\TAStreamOverlay
python tools\serve.py
```

It prints the URLs. Leave it running.

In OBS:

1. Add a **Browser Source** to the scene you use for casting.
2. URL: `http://127.0.0.1:8770/app/overlay.html?source=ddragon&match=mock`
3. Width `1920`, Height `1080`, position `0, 0`.
4. Leave **Custom CSS** at its default (it already forces a transparent background).
5. **Click "Interact" on the source before hovering.** OBS does not forward mouse events
   otherwise — this is the usual reason a hover test looks broken.

### Do this

Hover each of the ten champion portraits.

### Expected

A dark card appears beside the portrait with the champion's name, title, role tags and the
Tournament/Champion/All/SoloQ/History tabs. With a live bridge it also shows the player's
KDA/CS/level; with `match=mock` and no live player it shows "No live player data for this
slot" — that is expected. It should match the champion actually in that slot.

### Send me

- A screenshot of the whole OBS window with a card open.
- If a card shows an error instead, the exact text. Red text means a data fetch failed.

`match=mock` keeps the demo roster while `serve.py` is the static server (it has no
`/api/state`). If you are running `bridge.py` against a real game, omit it.

> **If the cards are all correct**, jump to B.
> **If a card says "Loading…" forever or shows an error**, open the same URL in Chrome
> (`http://127.0.0.1:8770/app/overlay.html?source=ddragon`), press F12, and send me the
> Console tab. That isolates page errors from OBS issues.

---

## Test B — alignment against a real game

**Question:** do the hotspots actually land on the portraits at your production settings?

**Passed on 25 December 2026** with a replay at 2560x1440, borderless, replay HUD scale 1.0, patch 16.24:
every slot covers its panel, and the order matches the HUD. Repeat it for a producer with another HUD scale.

This is the measurement that matters. Everything is built on coordinates derived from your
frame artwork, and the artwork is only correct if the game client puts its portraits where the
artwork expects.

### Setup

1. Keep the server running.
2. Add a second Browser Source **above** your frame artwork:
   URL `http://127.0.0.1:8770/app/overlay.html?debug=1`
   Width `1920`, Height `1080`, position `0, 0`.
3. Start spectating a live custom game.
4. Use **Interact** if you need to, though debug mode needs no hovering.

### What you will see

With `?debug=1` every hit area is outlined in dashed green, and every portrait ring gets a
gold circle drawn exactly where the overlay thinks the portrait is. Nothing needs hovering.

### Expected

Each gold circle sits **concentric with the champion portrait**, not offset.

### Send me

**A full-frame PNG at native resolution — not a browser grab.** Screenshot the OBS program
output (`File → Screenshot Output`, or right-click the Program view), or just send the file.

Two captures, if you can:

1. A producer on a **1440p** game view.
2. A producer on a **1080p** game view.

That pair tells me whether HUD scale is genuinely consistent across your producers, which is
the largest operational risk in the whole plan.

### What the result means

- **Circles centred** → the geometry is right, producers are consistent, and we move on.
- **Circles off by a few pixels** → harmless; I nudge the hotspot map.
- **Circles badly off, or off in one capture and fine in the other** → this is the important
  finding. It means portrait position moves with HUD scale or capture resolution and we need a
  documented producer checklist before anything else. Worth knowing now rather than on stream
  night.

---

## Test C — Twitch Local Test

Local Test is done: pointer events work on every hotspot, and released overlays need no viewer opt-in. What is
left is the Hosted Test list in [docs/TWITCH-PRESUBMIT.md](docs/TWITCH-PRESUBMIT.md#hosted-test). The console
fields are in [TWITCH-LAUNCH.md](TWITCH-LAUNCH.md).

---

## Reporting back

For anything that fails, the most useful things are:

- The exact URL you loaded, query string included.
- The text of any on-screen error.
- Browser console output (F12) if you can get it.
- Native-resolution screenshots rather than photos of a monitor.

If something looks wrong, don't try to fix it — just send it. I would rather have the raw
failure than a workaround that hides the cause.
