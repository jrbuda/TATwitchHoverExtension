# Champion Hover for Twitch — POC Plan

## POC status

**Built and verified locally.** See [README.md](README.md) to run it.

| Phase | State |
|---|---|
| P0 — hotspots, adapters, UI, browser preview | **done** |
| P1 — group website adapter | **code written**, blocked on their CORS + endpoint |
| P2 — Twitch dev console, Local Test | **not started** |
| P3 — Hosted Test → Review → Release | **not started** |

Relay deployment and TLS are **done** (`https://overlay.budaslounge.com`), so P2 is now only
the Twitch-console work plus the two channel questions.

Verified: hotspot positions (drawn back over the artwork, `out/hotspot-verify.png`), overlay
transparency, live Data Dragon fetch (173 champions, patch 16.20.1, `ACAO: *`), hit areas
non-overlapping, all five abilities + stats rendering, and the extension zip building.

Not verified, and only verifiable on a real channel: **overlay viewer opt-in** and **whether hit
regions below the player controls receive mouse events**.

## Goal

Viewers hover champion portraits on the broadcast and get champion info, pulled from our
group's own website. Viewers install nothing.

## What the extension adds over the in-game HUD

A capture of the running stream confirms the spectator HUD already displays KDA, CS, items,
levels, summoner spells and gold for all ten players, and the bottom "THE ARCHIVES"
scoreboard repeats much of it. The extension's value is therefore the information that is
*not* already on screen: champion abilities and tooltips, player rank and champion mastery,
recent form, head-to-head context. The POC should be judged on that, not on restating what
the broadcast already shows.

## Scope

**In:** champion data, the hover rail UI, a standalone browser preview, and a Twitch
video-component extension bundle.

**Out (deliberately deferred):** player stats, live in-game data, Riot API keys, the 24/7
spectate server, the producer web panel.

## Why this shape

1. **Champion data is static** → no API key, no secrets, no Extension Backend Service (EBS).
2. **Twitch's extension CSP is an allowlist, not `https:`** → `connect-src` may only reach
   domains listed under "Allowlist for URL Fetching Domains" in the developer console, and
   `img-src` only domains listed under "Allowlist for Image Domains". So a browser can call
   our endpoint directly (no proxy), but the relay origin and Data Dragon must be declared on
   submission. CORS is still required on the endpoint.
3. **Local Test and Hosted Test extensions are visible only to allowlisted test accounts**
   ([Twitch lifecycle docs](https://dev.twitch.tv/docs/extensions/life-cycle/)) → a browser
   preview is the only way to show stakeholders before review.

## Architecture

```
  Website API   ──┐
                  ├──►  ChampionSource adapter  ──►  UI (rail + hover card)
  Data Dragon   ──┤                                      │
  Stub fixtures ──┘                                      ├──►  preview.html     (demo today)
                                                         └──►  extension bundle (needs review)
```

The adapter is the only thing that knows where data comes from. The UI never changes when
the source does.

## Deliverables

| # | Artifact | Purpose |
|---|---|---|
| 1 | `preview.html` | Runs in any browser with a `Twitch.ext` shim. Demoable immediately. |
| 2 | Extension bundle | Same UI, real `Twitch.ext` binding, zipped for CDN upload. |
| 3 | `ChampionSource` adapters | `stub` (fixtures), `ddragon` (real, works now), `groupApi` (ours, later). |
| 4 | `DATA_CONTRACT.md` | The exact JSON we want from the other dev, plus a fixture to match. |
| 5 | `hotspots.json` | The ten slot rectangles in normalised coordinates, generated from `tools/analyze_frame.py` so the map is reproducible if the frame is redesigned. |

## The data contract (our ask for the other dev)

```
GET {base}/champions         -> { patch, champions: ChampionSummary[] }
GET {base}/champions/{id}    -> Champion
```

```jsonc
// ChampionSummary
{ "id": "Ahri", "key": "103", "name": "Ahri", "title": "the Nine-Tailed Fox",
  "roles": ["Mage", "Assassin"], "portrait": "https://.../Ahri.png" }

// Champion
{ ...ChampionSummary,
  "abilities": [
    { "slot": "Passive", "name": "Essence Theft", "icon": "https://...",
      "description": "...", "cooldown": null, "cost": null },
    { "slot": "Q", "name": "Orb of Deception", "icon": "https://...",
      "description": "...", "cooldown": "7", "cost": "55" }
    // slot ∈ Passive | Q | W | E | R
  ],
  "stats": { "hp": 590, "hpPerLevel": 104, "armor": 21, "attackDamage": 53,
             "attackSpeed": 0.668, "moveSpeed": 330 },
  "tips": { "playingAs": ["..."], "playingAgainst": ["..."] } }
```

**Two concrete asks for the other dev:**

1. **CORS** — send `Access-Control-Allow-Origin: https://*.ext-twitch.tv` on those
   endpoints, or the extension cannot fetch them.
2. Keep the field names/shape above, or tell us their shape and we write the adapter to it.
   A working fixture ships with the POC so they can diff against it.

## Confirmed geometry: the champion portrait slots

Confirmed by the group: the **blue and red rings on the left and right edges are where the
champion portraits go**; every other frame element is styling. Measured from
`refs/TA-InGame-Frames.png` via `tools/analyze_frame.py`, `tools/measure_slot.py` and
`tools/crop_png.py`, then verified by drawing the derived hotspots back over the frame
(`out/hotspot-verify.png`; zoomed left rail in `refs/crops/verify-left.png`).

Canvas is exactly **2560 x 1440 (16:9)**, RGBA, transparent centre. Producers deliver
**1920 x 1080**, so the frame scales by exactly 0.75.

Ten identical slots, five per team, mirrored left/right — each a 116 x 112 px glyph of ring
plus stem plus bracket, containing a **35 px portrait ring**:

| Team | Slot | Portrait centre @2560x1440 | @1920x1080 | Ring Ø |
|---|---|---|---|---|
| Blue | 1 | (98, 216.75) | (73.5, 162.6) | 35 px / 26.25 px |
| Blue | 2 | (98, 354.75) | (73.5, 266.1) | ″ |
| Blue | 3 | (98, 491.75) | (73.5, 368.8) | ″ |
| Blue | 4 | (98, 628.75) | (73.5, 471.6) | ″ |
| Blue | 5 | (98, 765.75) | (73.5, 574.3) | ″ |
| Red | 1–5 | (2462, same y) | (1846.5, same y) | ″ |

- Vertical pitch **137.5 px = 9.55%** of height.
- Ring stroke ≈4 px; stem descends to y≈291; bracket at (97–117, 293–309).
- Rail spans y 199–859, i.e. **13.8% – 59.7%** of the frame.
- Slots are **clipped by the screen edge** — the outer edge of the box falls off-canvas.
- Other elements (styling only): top banner x 384–2193, y 0–85; bottom-left block
  y 1281–1439; bottom-right box x 2100–2559, y 1097–1439.
- Machine-readable map: `out/hotspots.json`.

## Revised design decision: overlay, not component

Facts above settle this. A Twitch **video-component** extension is confined to a fixed slot
and cannot occupy a 4.5%-wide, 46%-tall strip flush against the video edge. So aligned
hotspots are impossible as a component. The **Video – Fullscreen (overlay)** extension type
renders over the whole video area, which *can* place hit regions at these exact positions.

That reverses the earlier recommendation, in a good way:

- **(C) transparent hotspots aligned to the existing frame is now the primary design.**
  No duplicate rail, no change to the producer's OBS workflow, and the designer's file is
  effectively already the hotspot map.
- The 16:9 canvas matters: positions expressed as percentages are **resolution-independent**,
  so they hold at every viewer's player size. The mapping is exact, not approximate.
- **(A)** and **(B)** stay as fallbacks if the overlay type proves unworkable.

To verify before committing (see Risks): whether overlay extensions need viewer opt-in, and
that the overlay's iframe does not swallow clicks meant for the Twitch player controls.

### The 26 px problem

The portrait is only **26.25 px across at 1080p**, and roughly **13 px** if a viewer has the
player in a half-width window. Nobody reliably hovers a 26 px target. So hit areas are
generated **independently of the artwork**: an invisible padded region of
**112.5 x 75 px @1080p** (5.86% x 6.94% of the video, held as fractions so it scales at any
player size), flush against the screen edge, plus a visible highlight on hover so the viewer
can see what they are pointing at. That is why `hotspots.json` carries `portrait` and `hit`
as separate rectangles — the artwork and the interaction surface are deliberately different
sizes, and the hit areas stay disjoint because the rail pitch is 9.55%.

## Phases

- **P0 — builds today, zero external dependencies.** Adapters (`stub` + `ddragon`), rail +
  hover card UI, `preview.html`. Open in a browser and judge the interaction.
- **P1 — swap in `groupApi`.** Once the endpoint exists and CORS is set. One new adapter
  file, no UI change.
- **P2 — Twitch wiring.** Dev account with 2FA, extension created as a video component,
  assets uploaded, Local Test on our channel.
- **P3 — Hosted Test → Review → Release.** Testing Account Allowlist for the group, then
  submit. Release as **Invite Only** via the Streamer Allowlist so it never enters the
  public directory.

## Risks and open questions

1. **Overlay viewer opt-in** — whether viewers must enable overlay extensions, and how many
   do so by default. If opt-in is required, the hover feature reaches only the subset who
   enable it. Verify on a test channel in P2.
2. **Producer setup drift** — the portraits are drawn by the *game client*, not by the frame
   asset. Their pixel positions depend on the game's HUD Scale setting and the capture
   resolution, so a producer running a different HUD Scale, or a non-16:9 capture, will put
   the frame's rings visibly off the portraits. Needs a producer checklist (fixed HUD Scale,
   fixed capture aspect) and a native-resolution verification capture. **Currently the
   largest operational risk**, because the observer role bounces between producers.
3. **Pointer events** — Twitch renders the overlay **below** its player controls, so the
   original fear (our iframe eating a control click) is largely inverted: the risk is player
   UI covering a hotspot. Twitch's safe-zone diagram flags the top bar, bottom bar and a
   right-side column; our right hotspots (red-3..5, `x 94.1–100%`) overlap that column. Still
   confirm on a real channel, in theatre, normal and fullscreen layouts. Our own layering
   (`pointer-events: none` everywhere except hotspots and the card's own tabs) stays as
   defence in depth.
4. **Hover target size** — the drawn ring is too small to hover; see sizing note above.
5. **Review scheduling** — game-integrated extensions need a live review channel within
   9AM–5PM PT. Not a blocker for champion-only, but real once live data lands.
6. **Pre-release disclosures** — viewers must accept extension disclosures. Check how
   intrusive this looks in practice.
7. **Legal** — Riot's Legal Jibber Jabber policy requires a conspicuous notice: *"[Project]
   was created under Riot Games' "Legal Jibber Jabber" policy using assets owned by Riot Games.
   Riot Games does not endorse or sponsor this project."* The card no longer carries it (it was
   noise on every hover); it lives on the extension's config page, its Twitch listing and the
   relay status page instead.

## Explicitly not planned yet

Live player data, the spectate server, and the producer web panel. When we return to those,
the `allgamedata` question — whether it fully populates in the *spectator* client versus a
client actually in the game — is the go/no-go spike. It decides whether the relay runs on the
spectate box or on a participant's PC.

## Relevant platform facts

- Live Client Data API: `https://127.0.0.1:2999/liveclientdata/allgamedata` — self-signed
  cert, local-only, returns all 10 players including `riotId`.
- Data Dragon: `https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/champion.json`
  — free, no key, works today.
- Riot personal/dev keys are explicitly approved for "running tournaments"; production keys
  need a website, ToS, privacy policy, and domain verification (review up to 3 weeks).
- Vanguard does not break LCU/in-game API tooling, and spectator/replay services still work.
- Riot prohibits live cooldown tracking and exposing custom-game match history without RSO
  opt-in. Gold/items/KDA/CS are fine; ultimate timers are not.
