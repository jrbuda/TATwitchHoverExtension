# AGENTS.md

Brief for an agent working on this repo. Read this fully before changing anything — several
constraints here are load-bearing and were established by measurement or by getting them wrong
once already.

---

## What this is

A champion-hover overlay for an amateur League of Legends tournament group ("The Archives").
While a game is being cast, viewers hover the champion portraits on the twitch stream and a
card appears with that player's live stats, tournament record, ranked standing, champion pool
and recent games. **Viewers install nothing.**

The group already has the broadcast frame artwork, the producers and the OBS pipeline. This
repo is only the interactive viewer-facing layer.

## It is one part of a bigger system

LeagueCastAssist (LCA) publishes the live match to the relay, and the LCA Hub decides who may: whoever holds the
overlay claim of a Twitch channel. The rules between the projects are in [the integration contract](https://github.com/jrbuda/LeagueCastAssist/blob/main/docs/integration/CONTRACT.md).

- Code here follows the contract. A change to it is its own pull request in LeagueCastAssist, first.
- Every Twitch channel has its own feed. Nothing of one channel may ever show on another.
- The shared publishing token is the old way, kept only until go-live (`TA_RELAY_LEGACY_TOKEN`, see
  `relay/RELAY.md`).

## Current status

| Piece | State |
|---|---|
| Overlay UI (hotspots, hover card) | Built, verified against the artwork |
| Hotspot map | Portraits from the artwork; square hit areas fitted to the 1080p spectator HUD |
| Live data via `bridge.py` (caster's PC) | Built, tested end to end |
| Public relay `relay/relay.py` | Built, tested end to end |
| Player history (`stats/riot_stats.py`) | **Deployed**; warms per match, then streams ranked season in-match |
| Caster-facing `.exe` | Built, verified |
| Relay deployment | **Deployed** at `https://overlay.budaslounge.com` (192.168.1.9) |
| Twitch extension bundle | Built; console extension created, **pre-review** |

**Pointer events are verified.** The owner tested every hotspot on a live channel: all ten
champion slots (including red-3..red-5, which overlap Twitch's right-hand conflict column) and
both top team zones receive hover correctly, and the player controls still work. **Do not
re-open the red-3..red-5 question unless the hotspot map or HUD assumptions change.**

**The viewer-disclosure question is resolved.** Twitch's Extensions Manager Access tab states
that test disclosures "will disappear once the extension is released" — so viewers do not opt
in to an approved/released overlay, including Invite Only. The channel owner still activates
it once; that is not viewer opt-in. Viewers cannot disable a released overlay (only minimise
it). Do not re-open this question.

## Read these next, in this order

1. [README.md](README.md) — how it fits together, how to run it
2. [relay/RELAY.md](relay/RELAY.md) — deployment, TLS, tokens
3. [TESTING.md](TESTING.md) — the manual test plan, in priority order
4. [PLAN.md](PLAN.md) — product reasoning and the risk register
5. [DATA_CONTRACT.md](DATA_CONTRACT.md) — the champion payload shape

---

## Architecture: three processes

```
League spectator client                       (Riot's, on the caster's PC)
   https://127.0.0.1:2999/liveclientdata/allgamedata
        │  self-signed cert, no CORS headers
        ▼
   bridge.py            caster's PC          serves the overlay + normalises live data
        │
        ├──────────────► http://127.0.0.1:8770/overlay.html   (OBS Browser Source)
        │
        │  POST /api/publish  every 5s, Bearer token
        ▼
   relay/relay.py       public server, 24/7  in-memory roster, ETag, stale detection
        │
        ├──────────────► stats/riot_stats.py  (loopback, /stats)  Riot API, warmed per match
        │
        ▼
   https://<host>/api/state                   (CORS)
        │
        ▼
   app/overlay.html     viewer's browser     Twitch extension, draws the hover layer
```

**Why the relay exists:** a viewer's browser cannot reach the caster's PC — it is behind NAT.
The relay is the only piece viewers talk to directly.

**Why the bridge exists:** Riot's endpoint has a self-signed certificate **and** sends no CORS
headers, so a browser cannot read it. An OBS Browser Source *is* a browser.

### Critical: who can actually hover

| How it runs | Who can hover | Why |
|---|---|---|
| OBS Browser Source | **only the caster** | It is composited into the video. Viewers see a picture. |
| Twitch extension | **viewers** | A real interactive layer in the Twitch player. |

The OBS path is for verification and for a caster's second-screen reference. **It is not how
the audience gets the feature.** Do not confuse these; it is the easiest mistake to make here.

---

## Repo layout

```
bridge.py               reads the live game, serves the overlay, publishes to the relay
Start Overlay.bat       runs bridge.py for Python users
relay/
  relay.py              the public relay
  RELAY.md              deployment: TLS, systemd/NSSM, tokens
stats/
  riot_stats.py         per-match Riot cache; ranked, champion W/L, recent form
  README.md             endpoints, warm model, environment
app/                    the overlay (plain static files, no build step)
  overlay.html          entry point for BOTH OBS and Twitch
  index.html            dev harness — never shipped
  js/config.js          the one file to edit when deploying
  js/hotspots.js        GENERATED — never hand-edit
  js/sources.js         champion-data adapters (ddragon | stub | group)
  js/live.js            polls the bridge/relay for the roster
  js/stats.js           polls /stats/player for cached Riot history
  js/cards.js           tab layouts: tournament, summary, pool, SoloQ dashboard, history
  js/ui.js              hotspot layer, hover card, status banner
  js/main.js            query params and bootstrap
  js/twitch.js          Twitch.ext binding + local shim
  css/overlay.css
out/
  hotspots.json         measured hotspot map (source of truth)
  hotspot-verify.png    proof the map lands on the artwork
refs/
  TA-InGame-Frames.png  the group's broadcast artwork (2560x1440)
  crops/                zoomed crops used during measurement
docs/
  LEAGUECASTASSIST-INTEGRATION.md   spec for an adjacent project — not part of this one
tools/                  measurement, generation, build, serve, test scripts
dist/                   built exe and extension zip (gitignored)
```

---

## Domain knowledge you cannot rediscover from the code

### The artwork

`refs/TA-InGame-Frames.png` is **2560 x 1440**, exactly 16:9, transparent centre. It is the
group's own broadcast frame, overlaid on the game.

- The **blue rings on the left** and **red rings on the right** are where champion portraits
  go. Five per side. **Everything else in the artwork is styling.**
- Each portrait ring is **35 px diameter at 1440p = 26.25 px at 1080p**. That is far too small
  to hover, which is why hit areas are **padded and separate** from the artwork.
- Producers deliver **1080p**. All coordinates are stored as fractions, so 1080p and 1440p
  captures both land identically — but **any crop that is not exactly 16:9 will shift the
  rings off the portraits**.

### The hotspot map

Positions were measured by alpha connected-component analysis, then **verified by drawing them
back over the artwork** (`out/hotspot-verify.png` — green rings must sit on the blue/red ones).

Pipeline, only if the artwork changes:

```bash
python tools/analyze_frame.py refs/TA-InGame-Frames.png
python tools/annotate_hotspots.py refs/TA-InGame-Frames.png out/hotspot-verify.png out/hotspots.json
python tools/gen_hotspots_js.py
```

**Never hand-edit `app/js/hotspots.js`.** It is generated. Changing it by hand silently
desynchronises it from `out/hotspots.json` and from the artwork.

**`portrait` and `hit` are measured from different things.** `portrait` is the ring in the
artwork. `hit` is the interactive surface, and it is fitted to the **game's spectator HUD**
(`out/hud-capture-notes.md`): a square per slot covering the champion info block (name, items,
portrait, HP/mana), flush to the screen edge, 93x93 px @1080p with ~9.5 px gaps. A Local Test
showed the artwork-derived rectangles sat ~12 px high and 21 px too wide, so hovers near the
bars missed. If you re-run the artwork pipeline, it overwrites `hit` with artwork rectangles —
re-fit them from a capture afterwards. The HUD moves with the game's HUD Scale setting; the
artwork does not.

**1440p does not need a separate map.** Coordinates are fractions of a 16:9 frame; a 1440p
game captured and streamed at 1080p lands identically. The variable is the game's **HUD
Scale**, not resolution. A non-default HUD scale (or a non-16:9 crop) moves the panels and
needs a calibration profile.

The top team-logo zones are part of the same map: left `280..430, y 0..70` and right
`1503..1655, y 0..70` at 1080p. They are hover targets for the resolved blue/red team card,
not champion slots. Do not confuse them with `blue-1`/`red-1`, which start at y 135.

### Slot ordering — the most likely bug

`blue-1..5` and `red-1..5` are **visual**: top to bottom down each side rail. The spectator HUD
draws players in role order (top, jungle, mid, bottom, support). `bridge.py` sorts by
`POSITION_ORDER` to match.

If that ordering is ever wrong, every card appears beside the wrong player **while still
looking completely plausible**. There will be no error. Treat any change to player ordering as
high-risk and verify it against a real game.

### Champion names

Riot's live client reports champion *display* names: `Kai'Sa`, `Wukong`, `Nunu & Willump`.
Data Dragon is keyed by id: `Kaisa`, `MonkeyKing`, `Nunu`.

`app/js/sources.js` reconciles them by normalising both sides to lowercase letters+digits and
matching on that. **Do not replace this with a hardcoded alias table** — it would go stale on
the next champion release. `bridge.py` deliberately passes the raw `championName` through so
the mapping stays in one place.

---

## Hard constraints

These each broke something once. Do not "simplify" them away.

1. **`overlay.html` is loaded directly**, by OBS and by the Twitch player. Not inside an
   iframe (except the dev harness). Anything depending on being framed breaks production.

2. **It must work from `file://`.** Therefore: classic `<script src>` tags, **not ES modules**,
   and **no `fetch()` of local JSON**. Both are blocked on `file://`. (Fetching remote HTTPS
   is fine.)

3. **Twitch CSP forbids inline scripts and inline event handlers.** No `onclick=` attributes,
   no `<script>` blocks with content. Attach listeners in JS.

4. **The card opts into pointer events because it owns data tabs.** It still sits below
   Twitch's player controls, so it cannot cover them; but clicks inside the card rectangle no
   longer reach the video surface (click-to-pause is lost there). Keep the rectangle as small
   as practical and never let it reach the player-control strip.

5. **Only the hotspots and the card opt back in** to pointer events. Everything else in the
   overlay is `pointer-events: none`.

6. **OBS does not forward mouse events** unless the source is in "Interact" mode. A hover test
   that "doesn't work" is almost always this.

7. **Twitch requires HTTPS** for extension assets (Testing Base URI) and for the data endpoint.

8. **The extension secret must never ship in the `.exe`.** Sending Twitch PubSub messages
   requires a JWT signed with the extension secret; putting it in a distributed binary would
   let anyone broadcast as the extension. If PubSub is ever added, it belongs in the relay.

9. **Never commit `relay/relay-token.txt`.** It is the only credential in the system; anyone
   holding it can publish fake match state.

10. **Do not ship the group's artwork.** `tools/build_extension.py` excludes `index.html` and
    `assets/`. The frame belongs to the group, not to Twitch's CDN.

---

## Commands

Run from the repo root.

```bash
# --- run locally ---
python bridge.py                     # live data + serves overlay on :8770
python tools/serve.py                # static only, no live data
python relay/relay.py --port 8080    # the public relay

# --- build ---
.\tools\build_exe.ps1                # dist\TheArchivesOverlay.exe  (casters get this)
.\tools\build_exe.ps1 -OneDir        # folder build, if antivirus objects to the exe
# bakes the relay origin into the zip's config.js; source config stays same-origin
python tools\build_extension.py      # dist\the-archives-overlay.zip (Twitch)
python tools\build_extension.py --data-url https://other-host.example

# --- test ---
node tools/test_sources.js           # adapters, payload shape, hotspot overlap
node --check app/js/*.js             # syntax
```

### The headless render trick

Chrome can screenshot the overlay, which is how UI changes were verified without a live game:

```powershell
& "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" --headless=new --no-sandbox `
  --user-data-dir="$env:TEMP\ta-$([guid]::NewGuid())" --window-size=1280,720 `
  --virtual-time-budget=16000 --screenshot="out\check.png" `
  "http://127.0.0.1:8770/overlay.html?debug=1&slot=blue-2"
```

- `?debug=1` shows every hit area and halo
- `?slot=blue-2` pins a card open without hovering
- `?frame=<url>` draws the artwork behind the hotspots, for alignment checks
- **Use a fresh `--user-data-dir` each run.** A reused profile served stale CSS/JS and produced
  two false bug reports.

Two things this environment does that a normal machine does not: the sandbox blocks
PyInstaller's temp extraction (test the exe with `TEMP` pointed at the repo), and if you test
the harness, note that an `<iframe>` needs `background: transparent` or it paints white.

---

## Testing without a live game

`bridge.py` polls `127.0.0.1:2999`. With no game running it returns
`{"connected": false, ...}`. The relay keeps the last connected roster and serves it with
`lastMatch: true`; the overlay shows a gold "Waiting on the game to start — showing the last
match" banner and labels the card **Last match**. With no last roster it shows a compact
"Waiting on the game to start…" card instead of a loading spinner. That is intended behaviour,
not a bug. Nobody should ever be shown stale data without being told.

To exercise the full path without League, run the relay and publish by hand:

```bash
python relay/relay.py --port 8080 --token dev
curl -X POST "http://127.0.0.1:8080/api/publish?channel=default" \
     -H "Authorization: Bearer dev" -H "Content-Type: application/json" \
     --data-binary "@fixture.json"
```

---

## Conventions

- **No third-party runtime dependencies.** Python is stdlib only; the frontend is vanilla JS
  with no bundler and no build step. This is deliberate: the caster runs a single `.exe`, and
  the extension is a zip of static files.
- Python: type hints on public functions, ~100 column lines, ruff-clean.
- Keep the caster-facing surface minimal. The audience is volunteer casters, not developers.
- Comments should explain *why*, especially where a constraint looks arbitrary. Several of them
  are load-bearing.

**Riot key provenance (ops note, not UI).** The deployed stats service currently uses
ModBot's Riot application key, copied to `/etc/the-archives/riot.env`. Swap it to the overlay's
own key once that application is approved. Do not surface this in the extension UI; it is not
something viewers or producers need to know.

---

## Open work, in priority order

1. **Create the Twitch extension** (owner-only, needs 2FA):
   `dev.twitch.tv/console/extensions` → Create → **Video – Fullscreen** → viewer path and
   fullscreen path `overlay.html` → identity link **No** → chat **No**.
2. **Run Local/Hosted Test against `https://overlay.budaslounge.com/`** on the live review
   channel with a real game, the bridge publishing and stats warmed. Pointer events and the
   viewer-disclosure question are settled; do not re-test them.
3. Verify hotspot alignment against a real game at 1080p and 1440p — this validates the
   assumption that all producers use a consistent HUD scale.
4. Then, and only then, consider: resolved ability tooltips (the group's other project has
   reusable placeholder-resolution logic), PubSub push instead of polling, player items on the
   card.

## Do not

- Do not hand-edit `app/js/hotspots.js`.
- Do not introduce a bundler, a framework, or an npm dependency.
- Do not add inline `<script>` or `onclick=` — Twitch CSP blocks both.
- Do not make the card interactive without keeping it clear of the player controls (constraint 4).
- Do not re-add champion abilities to the card. They were intentionally removed from v1 and
  are not part of the approved design.
- Do not ship the extension secret, the relay token, or the group's artwork.
- Do not "fix" the no-live-data fallback by hiding the banner. The banner is the point.
