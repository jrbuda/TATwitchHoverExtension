# Broadcast Overlay Integration — Implementation Spec

**Handoff document.** Written by the author of the Twitch overlay POC
(`E:\code_stuff\TAStreamOverlay`) for whoever picks this up in this repo.

**Status:** proposed, not started. Read `DESIGN.md` first — section
[Relation to DESIGN.md](#relation-to-designmd) proposes a change to one of its tenets, which
is a product decision, not an implementation detail.

---

## Objective

Let LeagueCastAssist publish its `MatchState` over a local HTTP endpoint, so the viewer-facing
Twitch overlay can render live match data instead of a hardcoded roster.

LeagueCastAssist becomes the single source of truth for *which champion is in which slot* and
for *resolved champion ability data*. The overlay becomes a second, viewer-facing view of the
same state.

## Why this repo

The overlay POC currently fakes champion assignment with a hardcoded list of ten champions. It
also pulls ability text from Data Dragon as raw markup.

This repo already has, and does better, everything the overlay needs:

| Need | Existing component |
|---|---|
| Which champion is in which slot | `LiveClient`, `LcuClient`, `MatchStateReducer` |
| Deterministic slot ordering | `match_state.player_sort_key` |
| Resolved ability text and scaling | `data/ability_math.py`, `data/tooltip_formatter.py` |
| Validated champion data | `StaticDataService`, `tools/validate_static_data.py` |
| Items, KDA, CS, wards, runes | `models.PlayerState` |

`MatchState` is a pydantic model, so the JSON boundary is close to free.

## Non-goals

- No change to how LeagueCastAssist acquires data. The publisher is a pure consumer of
  `MatchState`; it must add **zero** new Riot API calls.
- No viewer-facing UI in this repo. The overlay stays a separate deliverable.
- No authentication, accounts, or per-viewer state.
- No public exposure of the endpoint in this change (see [Constraints](#constraints)).

---

## The contract

Two endpoints. Both read-only, both `GET`, both JSON.

### `GET /state`

The roster: who is in which slot, and live per-player numbers. Small, polled frequently.

```jsonc
{
  "schemaVersion": 1,
  "phase": "InProgress",              // passthrough of MatchState.phase
  "status": "In game",
  "gameTimeSeconds": 367.2,           // null when no game
  "patch": "16.20.1",                 // from StaticDataService version, may be null
  "blue": [ /* 5 x PlayerSlot, in display order */ ],
  "red":  [ /* 5 x PlayerSlot, in display order */ ]
}
```

```jsonc
// PlayerSlot
{
  "slot": "blue-1",          // convenience/debug only; the overlay assigns by array index
  "stableKey": "…",          // PlayerState.stable_key
  "displayName": "MrHyde",
  "championAlias": "Ahri",   // Data-Dragon-style alias, NOT the integer id
  "championId": 103,         // int id, kept for debugging
  "position": "MIDDLE",
  "level": 6,
  "kills": 0, "deaths": 0, "assists": 1,
  "creepScore": 26,
  "wardScore": 3.0,
  "itemValue": 1200
}
```

**Array order is the contract.** Emit `blue` and `red` in `player_sort_key` order. The overlay
maps index `0..4` onto its five measured left/right hotspots. Getting this order wrong is the
single most likely integration bug: every card would sit next to the wrong player while still
looking plausible. Please add a test that pins it.

### `GET /champions/{alias}`

Champion detail, keyed by alias. Fetched once per champion and cached by the overlay, so it is
not on the hot path.

```jsonc
{
  "id": "Ahri",                    // == alias
  "key": "103",
  "name": "Ahri",
  "title": "the Nine-Tailed Fox",
  "roles": ["Mage", "Assassin"],
  "portrait": "https://…",         // absolute, browser-reachable
  "patch": "16.20.1",
  "abilities": [
    {
      "slot": "Passive",           // "Passive" | "Q" | "W" | "E" | "R"  <- see note
      "name": "Essence Theft",
      "icon": "https://…",
      "tooltipHtml": "<span>…</span>",
      "statLines": ["60 / 95 / 130 Magic Damage"],
      "cooldown": null,
      "cost": null,
      "range": null
    }
  ],
  "stats": {
    "hp": 590, "hpPerLevel": 104, "armor": 21,
    "attackDamage": 53, "moveSpeed": 330, "attackSpeed": 0.668
  }
}
```

`404` with a JSON body for an unknown alias.

### Three field-level gotchas

1. **Slot naming differs.** `models.AbilitySlot` is `"P" | "Q" | "W" | "E" | "R"`. The overlay
   expects `"Passive" | "Q" | "W" | "E" | "R"`. Map `P → Passive` in the publisher. Do not
   change `AbilitySlot` — that would ripple through the UI and tests.

2. **Icons must be browser-reachable absolute URLs.** `AssetResolver` can return local cached
   paths, which are meaningless to a viewer's browser. For v1 emit CommunityDragon URLs
   (`https://raw.communitydragon.org/...`) regardless of the local-asset setting. Serving
   cached assets from the publisher is a reasonable follow-up for offline reliability, but it
   is not needed to prove the integration.

3. **Use `alias`, not `name`.** `ChampionData.alias` and `ChampionSummaryData.alias` already
   match Data Dragon ids (`Ahri`, `MonkeyKing`). The overlay's cache keys and lookups are built
   on those, and `name` is display text.

---

## Constraints

**Security.** This adds a listening socket to a read-only local tool. Per `SECURITY.md`:

- Bind `127.0.0.1` only. Never `0.0.0.0`.
- **Off by default.** Opt in from Settings ("Publish match data for the broadcast overlay").
- The payload must never include lockfile contents, the LCU password, tokens, or absolute local
  filesystem paths.
- No new outbound calls.

**Dependencies.** None. Use stdlib `http.server`, `json`, and pydantic's existing
`model_dump(mode="json")`. Do not add Flask/FastAPI/aiohttp for this.

**Threading.** Use `ThreadingHTTPServer` and run it on a daemon thread. It must never block the
Qt event loop, and it must not touch Qt objects from the HTTP thread.

**CORS.** The overlay runs in a Twitch extension iframe, so responses need
`Access-Control-Allow-Origin: *` (the data is already public on stream) plus handling for
`OPTIONS`. Twitch's extension CSP is an allowlist — the endpoint's origin must be declared
under "Allowlist for URL Fetching Domains" in the extension's developer console. Note this
means **any local process can read the endpoint while it is enabled** — acceptable for public
match data, and another reason it stays opt-in.

---

## Suggested implementation

```
src/league_cast_assist/publish/
  __init__.py
  snapshot.py     # MatchState -> the two payload shapes
  server.py       # stdlib ThreadingHTTPServer + a lock-protected snapshot holder
```

Sketch of the seam — a holder the controller writes and the server reads:

```python
# publish/snapshot.py
class SnapshotStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state_payload: dict | None = None
        self._match: MatchState | None = None

    def update(self, state: MatchState) -> None:
        with self._lock:
            self._match = state
            self._state_payload = build_state_payload(state)
```

Then have `AppController` call `store.update(state)` wherever it already produces a new
`MatchState` — the existing poll loop in `data/controller.py` — rather than adding a timer.

`build_state_payload` is the only real logic: read `MatchState.blue_team.players` /
`red_team.players`, **sort with `player_sort_key`**, and project each `PlayerState` into a
`PlayerSlot`.

---

## Relation to DESIGN.md

`DESIGN.md` line 11 currently reads:

> Native desktop UI; no OBS/browser overlay requirement.

This work deliberately contradicts it. That is fine, but it should be an explicit edit to the
design doc in the same PR — not silent drift — so the tenet reflects the product. Suggested
replacement:

> Native desktop UI is the primary caster surface. A viewer-facing browser overlay may consume
> published match state, but must remain a separate deliverable and must not be required for
> caster functionality.

Note the second clause matters: the caster tool must keep working fully with publishing
disabled, and must not become dependent on the overlay.

---

## Acceptance criteria

- [ ] Publishing is off by default and can be toggled in Settings; toggling takes effect
      without restarting.
- [ ] `GET /state` returns HTTP 200 with the documented shape and `Access-Control-Allow-Origin`.
- [ ] `blue` and `red` each contain exactly 5 entries in `player_sort_key` order.
- [ ] `GET /champions/{alias}` returns the documented champion shape, with `P` mapped to
      `Passive` and absolute icon URLs.
- [ ] `GET /champions/{unknown}` returns 404 with a JSON body.
- [ ] With no game in progress, `GET /state` still returns 200 with empty team arrays and a
      sensible `phase` — the overlay must never be handed a 500.
- [ ] All icon and portrait URLs are absolute. No local filesystem paths appear in any response.
- [ ] The endpoint is not reachable from another machine.
- [ ] `ruff check .` and `python -m pytest` pass.

## Tests to add

Create `tests/test_publish.py`:

1. `player_sort_key` ordering is preserved into `blue`/`red` arrays (construct a deliberately
   shuffled `MatchState` and assert the output order).
2. `P` maps to `Passive`, and `Q/W/E/R` pass through.
3. Unknown alias yields 404.
4. CORS header present on `GET` and on `OPTIONS`.
5. No local paths: assert no value in the payload matches a Windows drive-letter pattern.
6. Empty/`Disconnected` `MatchState` serialises without raising.

---

## Open questions for the implementer

1. **Does `player_sort_key` guarantee a stable 5-per-side order** when `position` is missing
   (early in a game, or in a spectated custom game)? If it can return fewer than 5, decide
   whether to pad and what the overlay should do with an unknown slot.
2. **Asset serving.** CommunityDragon URLs are simplest; serving from the local cache is more
   reliable during a broadcast. Recommend CommunityDragon for v1, with a note.
3. **`tooltipHtml` compatibility.** `TooltipFormatter.to_rich_text` emits **Qt** rich text.
   Browsers render a similar but not identical subset. Please confirm a representative sample
   renders acceptably in a browser before wiring it through, and if it does not, note where the
   divergence is — that may warrant a small web-safe variant rather than changing the Qt path.
4. **Payload size.** Ten champions with full tooltips is on the order of 100 KB. The split into
   `/state` + `/champions/{alias}` exists to keep that off the poll path; confirm the overlay's
   per-champion cache is sufficient and no extra endpoint is needed.

---

## Verification the overlay author will run

Once this lands:

```bash
# overlay side, once the endpoint exists
overlay.html?match=castassist&matchApi=http://127.0.0.1:8777
```

Then hover each of the ten portraits in OBS and confirm the champion shown matches the player
in that slot. This is the test that catches ordering bugs, and it needs a real game — the
`File > Debug > Simulate Champion Setup` workflow is a good first pass because it can fabricate
a known assignment without a live custom game.
