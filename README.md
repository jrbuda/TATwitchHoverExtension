# The Archives — champion hover overlay

Viewers hover the champion portraits on the broadcast and get champion and player info.
Nothing to install for them.

**Status: working POC, deployed server-side.** Real champion and player data flows from the
caster's bridge to a public relay at **`https://overlay.budaslounge.com`**, and the overlay
renders it correctly from any origin. The remaining step is Twitch-side: the extension has not
been created in the developer console, so it is not yet visible to a real audience.

---

## Who can actually hover it

This matters, so it is first.

| How it runs | Who can hover | Why |
|---|---|---|
| **OBS Browser Source** | **Nobody but you** | It is composited into the video. Viewers see a picture, not a web page. |
| **Twitch extension** | **Viewers** | It is a real interactive layer in the Twitch player. |
| Browser tab (your own screen) | You | Useful as a caster reference while casting. |

So the OBS path is how we **verify and develop** this, and how a caster can keep a live
reference on a second screen. It is **not** how the audience gets the feature. That only
happens through the Twitch extension, which is built and ready to test but has not been
submitted.

---

## Run it

### The easy path (casters)

Hand a caster two files: **`TheArchivesOverlay.exe`** and
**[SETUP-FOR-CASTERS.md](SETUP-FOR-CASTERS.md)**.

They double-click the exe, their browser opens a status page showing the exact OBS URL, and
they add it once as a Browser Source. Done.

No Python, no config, no command line. See [SETUP-FOR-CASTERS.md](SETUP-FOR-CASTERS.md) for
the version they read.

If the exe is unavailable, `Start Overlay.bat` does the same thing and only needs Python 3.11+.

### For development

```bash
python tools/serve.py            # static only, no live data
python bridge.py --no-open       # bridge + static, with live data
python -m http.server 8770       # or just static, served from the repo root
```

Then open `app/index.html?debug=1` — the harness shows the artwork, the hotspots, and a card.

---

## How the live data works

Riot exposes the running game at `https://127.0.0.1:2999/liveclientdata/allgamedata`, but a
browser cannot read it: the certificate is self-signed **and** the endpoint sends no CORS
headers. An OBS Browser Source *is* a browser, so it cannot either.

`bridge.py` solves that. It reads the local endpoint with certificate verification off,
normalises the payload, and re-serves it as plain JSON on `http://127.0.0.1:8770/api/state`
with CORS enabled. It is read-only — it never touches the game, the lobby, or your account.

For the Twitch extension there is a second hop, because **viewers' browsers cannot reach the
caster's machine** (it is behind NAT). `relay/relay.py` runs on a public server and bridges
that gap:

```
League spectator client
   https://127.0.0.1:2999   (self-signed cert, no CORS)
        │
        ▼
   bridge.py                 polls every 2s, normalises, orders
        │
        ├─────────────► http://127.0.0.1:8770/api/state   (OBS / local)
        │
        │  POST every 5s, Bearer token
        ▼
   relay.py  (public, 24/7)  in-memory, ETag, stale detection
        │
        ▼
   https://your-host/api/state   (CORS)
        │
        ▼
   overlay.html              resolves champion names -> Data Dragon ids
```

See **[relay/RELAY.md](relay/RELAY.md)** for deployment: TLS, systemd/NSSM, tokens, and how
to point the caster and the extension at it.

The bridge reports which champion is in which slot **in spectator HUD order** (top, jungle,
mid, bottom, support), which is the order the hotspots expect. Getting that wrong is the
single most likely integration bug — every card would sit beside the wrong player while still
looking plausible.

Champion names arrive as the client reports them (`Kai'Sa`, `Wukong`, `Nunu & Willump`) and are
matched to Data Dragon ids by normalising both sides to letters and digits. No hand-maintained
alias table to go stale when Riot ships a champion.

### Player history

Each card shows the player's ranked standing, their ranked history on the champion they are
currently playing, their SoloQ champion pool and a detailed recent-match list. Those come from
the Riot API via `stats/riot_stats.py`, not from the browser:

```
relay roster change -> riot_stats warms all 10 players once -> memory cache
                                                                    |
                                       hover -> GET /stats/player?riotId=... (cached)
```

Ten players need roughly 200-250 Riot calls, so it happens once when a match appears, not per
hover. The endpoint returns `202` while warming and the card shows a loading state. The Riot key
lives in `/etc/the-archives/riot.env` on the relay host and never reaches the browser.
Endpoints and the data shape are in [stats/README.md](stats/README.md).

The card is interactive, with five tabs:

- **Tournament** (default) — the player's current tournament/team, tournament record and
  tournament-scoped stats. Resolved from the five players on each side, because players can
  sub on teams in multiple divisions.
- **Champion** — the season SoloQ record for the champion in this match, plus that
  champion's last 10 games.
- **All** — the SoloQ champion pool, top 10 by games, with W-L and win%.
- **SoloQ** — current rank, split record, annual season totals, streaks and average game length.
- **History** — the last 10 games on this champion with KDA, CS, CS/min, KP, **total damage**
  and duration.

The same tournament resolver powers the two **team logo hotspots** at the top gold zones.
Hovering either shows the team card (logo, seed/record, team stats and starting roster).
Team logos are proxied through `/stats/icon` so viewers never contact the tournament host.

The rank line's W/L is the League entry (a split), while the season figures are calendar-year
ranked. There is no design selector; the tabs are the layout.

The season fill walks ranked match IDs 100 at a time and fetches details through a shared rate
limiter, stopping at the first game before Jan 1 of the current year — no hardcoded season date.
The card footer shows `Season loading · N games` while it runs. Only aggregates live in memory;
nothing is written to disk and a new match resets the snapshot. The tab can be forced for
screenshots with `?view=` (and per slot with `?views=`).

When no game is running, `/api/state` returns `connected: false`. The relay keeps the last
connected roster and marks it `lastMatch`; the overlay shows a gold "Waiting on the game to
start — showing the last match" banner and labels the card **Last match**. With no previous
roster it shows a compact "Waiting on the game to start…" card. A caster's publishes stopping
is handled the same way, so frozen data never looks live.

---

## Layout

```
TheArchivesOverlay.exe  <- the app handed to casters (built, not committed)
Start Overlay.bat       <- same thing for Python users
bridge.py               <- reads the live game, serves the overlay
SETUP-FOR-CASTERS.md    <- the guide a caster actually reads
app/
  overlay.html          <- the overlay: OBS source AND Twitch extension entry point
  index.html            <- dev harness, never shipped
  css/overlay.css
  js/hotspots.js        <- GENERATED from measurements, do not hand-edit
  js/twitch.js          <- Twitch.ext binding with a local shim
  js/sources.js         <- ddragon | stub | group champion-data adapters
  js/live.js            <- polls the bridge for the live roster
  js/ui.js              <- hotspot layer, hover card, status banner
  js/main.js            <- query-param config and bootstrap
dist/                   <- built exe and extension zip
docs/
  LEAGUECASTASSIST-INTEGRATION.md
out/hotspots.json       <- the hotspot map the JS is generated from
tools/                  <- measurement, generation, build, serve and test scripts
TESTING.md              <- the manual test plan
```

The public repository deliberately excludes the group's broadcast artwork
(`refs/`, `app/assets/`, `brand/`) and local screenshots (`out/*.png`). Place an
authorized copy of the frame at `refs/TA-InGame-Frames.png` (and `app/assets/`
for the dev harness/exe build) if you need it locally. The extension zip never
includes it.

---

## Query parameters

| Param | Default | Meaning |
|---|---|---|
| `match` | `live` | `live` (poll the bridge), `manual` (`?champs=`), `mock` (demo roster) |
| `source` | `ddragon` | `ddragon`, `stub` (offline), `group` (the group website) |
| `api` | — | Base URL for `source=group` |
| `bridge` | same origin | Where the bridge lives, if not the same host |
| `champs` | — | `Ahri,Jax,...` — blue 1-5 then red 1-5 |
| `debug` | — | `1` draws every hit area and halo |
| `slot` | — | e.g. `blue-2` — pins one card open for screenshots |
| `frame` | — | URL of the broadcast artwork, drawn behind the hotspots |

---

## Build

```powershell
.\tools\build_exe.ps1              # dist\TheArchivesOverlay.exe   (what casters get)
.\tools\build_exe.ps1 -OneDir      # dist\TheArchivesOverlay\      (if antivirus objects)
python tools\build_extension.py    # dist\the-archives-overlay.zip (Twitch)
```

Single-file unpacks to `%TEMP%` at launch, so it starts a second or two slower and some
antivirus products are suspicious of it. `-OneDir` avoids `%TEMP%` entirely and starts
instantly; give a caster that folder zipped if the single file is blocked.

The extension zip is served by Twitch's CDN, not by our relay, so its `js/config.js` needs an
absolute data URL. `build_extension.py` bakes that in while packaging and leaves the
checked-in `app/js/config.js` at `''` (same origin) for the OBS/bridge path. Override the
origin with `--data-url` or `TA_DATA_URL`.

---

## Regenerating the hotspot map

Only needed if the frame artwork changes:

```bash
python tools/analyze_frame.py refs/TA-InGame-Frames.png          # measure
python tools/annotate_hotspots.py refs/TA-InGame-Frames.png \
       out/hotspot-verify.png out/hotspots.json                   # verify + write JSON
python tools/gen_hotspots_js.py                                   # regenerates js/hotspots.js
```

`out/hotspot-verify.png` draws the derived hotspots back over the artwork — check the green
rings land on the blue and red ones before trusting any of it.

## Tests

```bash
node tools/test_sources.js     # adapters, normalised shapes, hotspot overlap
node --check app/js/*.js       # syntax
```

---

## Legal

The Archives Champion Hover was created under Riot Games' "Legal Jibber Jabber" policy using
assets owned by Riot Games. Riot Games does not endorse or sponsor this project.

The notice is shown on the extension's config page, in its Twitch listing description, and on
the relay status page. It is deliberately not repeated on every hover card.

---

## Known limitations

- **The audience still cannot see this.** It is not through Twitch review. See
  [Who can actually hover it](#who-can-actually-hover-it).
- **Hit regions are verified** on a real channel: all ten champion slots (including red-3..red-5)
  and both top team zones receive hover, and the player controls still work. **Do not re-test
  this** unless the hotspot map or HUD assumptions change.
- **Viewer disclosure is resolved:** test disclosures disappear once the extension is released,
  so no viewer opt-in remains.
- **The Twitch extension exists in the console** and is pre-review; the relay and its TLS are
  live.
- **The card is interactive** (data tabs), so clicks inside its rectangle
  no longer reach the video surface. It sits below Twitch's player controls and never covers
  them.
- **The portrait is only 26 px at 1080p**, which is why hit areas are padded and separate from
  the artwork.
- Portrait icons need network access to Riot's CDN; offline they degrade to initials.
