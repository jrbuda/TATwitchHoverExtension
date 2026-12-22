# What I need you to test

Three tests, in order of value. **A** takes five minutes and tells us whether the idea works
at all. **B** answers the one question that could invalidate the geometry. **C** is the Twitch
work and is a real chunk of setup.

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

**Resolved:** Twitch's Extensions Manager Access tab states that test disclosures "will
disappear once the extension is released." No viewer opt-in remains after release, including
Invite Only. No separate channel test is needed for this.

**Pointer events are done.** The owner tested every hotspot on a live channel, including
red-3..red-5 and both top team zones; all work and the player controls still work. Do not
re-test this unless the hotspot map or HUD assumptions change.

### Effort warning

This needs a Twitch developer account, an extension created in the dev console, and the assets
served over **HTTPS** — a Local Test version still requires a Testing Base URI. So it means
either a tunnel (cloudflared/ngrok) or a self-signed cert. Budget an hour, and it is worth
doing together rather than solo.

### What the docs already answer (checked 2026-11-30, pointer events verified 2026-12-10)

- **No viewer opt-in for a released overlay.** The channel owner activates the extension, and
  Twitch Help says extensions in the video player "can be minimized but not disabled by a
  viewer". The Extensions Manager Access tab states test disclosures disappear once the
  extension is released.
- **Player controls sit on top.** Verified on a real channel: the overlay renders below the
  controls, and all hotspots, including red-3..red-5, receive hover.

### Console fields that are not optional (policy)

- **Allowlist for URL Fetching Domains**: `https://overlay.budaslounge.com` **and**
  `https://ddragon.leagueoflegends.com` (the overlay fetches patch and champion JSON from it).
- **Allowlist for Image Domains**: `https://ddragon.leagueoflegends.com` (portraits, ability
  icons). Without it every image falls back to initials and slot letters.
- If the resolved-tooltip work lands before submission, also add
  `https://raw.communitydragon.org` and `https://cdn.communitydragon.org` to **both** lists.
  The allowlists freeze when the version is submitted for review.
- List every fetched URL in the submission notes (policy 2.12).
- The Extension Helper is already the first script in `overlay.html`, as policy 2.9 requires.

### Prerequisite

A Twitch account with **2FA enabled** — the dev console will not let you create an extension
without it. Ideally the account that owns your group's channel.

**The HTTPS half is already done.** The relay is live at `https://overlay.budaslounge.com`,
and the zip in `dist/the-archives-overlay.zip` already points its data URL there. Use
`https://overlay.budaslounge.com/` as the **Testing Base URI**. You only need a tunnel if you
want to test local, un-deployed code.

### Sketch

1. `dev.twitch.tv/console/extensions` → **Create Extension**.
2. Type: **Video – Fullscreen**.
3. Upload `dist/the-archives-overlay.zip` (rebuild with `python tools/build_extension.py`).
4. Viewer path and fullscreen path: `overlay.html`.
5. Testing Base URI: `https://overlay.budaslounge.com/`.
6. Extensions Manager on your channel → add the extension → **Activate**.
7. Open your own channel and hover the portraits.

### Before you spend the hour

Pointer events are already verified. This test is now only about the pre-release disclosure and
whether it survives an Invite Only release.

### Send me

Whether a normal viewer sees a disclosure before the overlay works, what it looks like, and
whether it is still shown after approval/release on the Invite Only build. Pointer events and
player controls are already verified.

---

## Reporting back

For anything that fails, the most useful things are:

- The exact URL you loaded, query string included.
- The text of any on-screen error.
- Browser console output (F12) if you can get it.
- Native-resolution screenshots rather than photos of a monitor.

If something looks wrong, don't try to fix it — just send it. I would rather have the raw
failure than a workaround that hides the cause.
