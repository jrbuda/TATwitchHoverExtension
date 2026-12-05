# The Archives tournament API

Observed 2026-12-01 against `https://thearchiveslol.com`. There is no
published documentation; this is the contract we verified from live responses.
The website dev gave permission to explore the API.

**Browsable reference:** <https://overlay.budaslounge.com/api-docs/>.
Live "Try it out" is disabled because the tournament API currently rejects
browser CORS from the docs origin; the schemas and examples are still usable.

Observed during exploration:

- 33 tournaments, 7 active divisions.
- Tournament 64 (Atakhan) ran from 2026-10-17 to 2026-12-01 in the games
  feed: about 6.5 weeks including the current stage.
- 58 players appear on more than one team across the active divisions, so a
  player can genuinely have multiple current teams.
- `player/profile` aggregates across tournaments. One player had 58 games
  across two teams from April through November. It is **not** a per-split view.

The API is public and JSON-only. We have not seen an auth requirement. It
should still be called **server-side** by `stats/riot_stats.py`, never by the
Twitch extension: no new CSP allowlist, no CORS dependency, and the API's
availability cannot break the viewer card.

## Response envelope

Success:

```json
{ "ok": true, "data": ... }
```

Failure:

```json
{ "ok": false, "error": "Route not found: ..." }
```

Observed 404s use the same JSON envelope. Missing tournament/player routes
return 404 with `"No teams found"` / `"Player not found"`.

## IDs

| Thing | Format | Notes |
|---|---|---|
| Tournament | integer | `tournament_id`, e.g. `64` |
| Player | **Encrypted Archives player id** | Not a Riot puuid. Riot Account-V1 returns `400 Exception decrypting ...` for it. |
| Match | Riot match id | `NA1_5684915053`; the numeric series `id` from `/matches` is **not** accepted by `/api/match/{id}` |

## Endpoints

### Riot ID to encrypted player id

`POST /api/pre-registration-check/lookup`

This is the tokenless bridge between the live Riot identity and the encrypted
id used by rosters, stats and profiles:

```json
{ "entries": ["Owl#Hootz"] }
```

```json
{
  "ok": true,
  "data": {
    "players": [
      {
        "puuid": "hw0h7HZl33wh-...",
        "gameName": "Owl",
        "tagLine": "Hootz",
        "peakTier": "DIAMOND",
        "peakElo": 3654,
        "peakPending": false,
        "level": 940,
        "gamesPlayed": 299
      }
    ]
  }
}
```

It accepts the same Riot ID / op.gg style entries as the pre-registration UI.
It can take a couple of seconds per entry; batch all ten and cache. A bad entry
returns an object with an `error` field.

The stats service uses this only for live players whose current Riot ID is not
directly present in the cached rosters. When the name matches, the fast
Riot-ID roster join is used; when it does not (name change), the lookup maps
the current name to the stable encrypted id and the join continues.

### List tournaments

`GET /api/tournaments`

Returns all tournaments, newest first. The `active` field is `1` or `0`;
the query string `?active=1` is **ignored** (it still returns all 33).

```json
{
  "tournament_id": 64,
  "name": "autumn_split_2026_atakhan_division",
  "challonge_link": "https://challonge.com/...",
  "active": 1,
  "current_stage": 2,
  "tournament_games_db_name": "autumn_split_2026_atakhan_division_18610245_games",
  "team_count": "10"
}
```

### Tournament rosters

`GET /api/tournament/{id}/rosters`

```json
{
  "tournamentId": 64,
  "rosters": {
    "Team Name": [
      { "puuid": "...", "gameName": "outsider", "tagLine": "16204", "profileIconId": 7221 }
    ]
  },
  "mains": { "Team Name": ["puuid", "..."] },
  "roles": { "Team Name": { "puuid": "TOP", "...": "JUNGLE" } }
}
```

`mains` are five encrypted player ids per team; `roles` maps that id to `TOP`, `JUNGLE`,
`MIDDLE`, `BOTTOM` or `UTILITY`.

### Tournament matches

`GET /api/tournament/{id}/matches`

```json
{
  "tournamentId": 64,
  "total": "32",
  "limit": 100,
  "offset": 0,
  "matches": [
    {
      "id": 28,
      "team1": "UAESA Amber",
      "team2": "Wilfrid Laurier University",
      "seriesType": "normal",
      "scheduledTime": "November 22 08:00 PM ET",
      "draftLink": "https://drafter.lol/draft/...",
      "score": "2-0",
      "t1Wins": 2,
      "t2Wins": 0,
      "winner": "UAESA Amber",
      "games": [
        {
          "matchId": "NA1_5684915053",
          "duration": 1530,
          "gameDate": "2026-11-23T01:26:14.735Z",
          "t1Won": true,
          "blueSideTeam": "UAESA Amber",
          "draftLink": "...",
          "replayUrl": null,
          "replayViewUrl": null
        }
      ],
      "riotMatchIds": ["NA1_5684915053", "NA1_5684951775"],
      "isStreamed": false,
      "streamLink": null
    }
  ]
}
```

This is the series schedule/results layer. For player stats, use the profile
or match endpoints rather than the series `id`.

### Standings

`GET /api/tournament/{id}/standings`

```json
{
  "tournamentId": 64,
  "table": "autumn_split_2026_atakhan_division_18610245_games",
  "standings": [
    {
      "team": "AEON Javengers",
      "seed": 5,
      "wins": 10,
      "losses": 4,
      "seriesWins": 5,
      "seriesLosses": 1,
      "gamesPlayed": 6,
      "winPct": 71,
      "points": 15,
      "diff": 6
    }
  ]
}
```

### Team and player stats

`GET /api/tournament/{id}/stats`

Top level: `tournamentId`, `stats` (one row per team), `playersByTeam`.

Team row fields: `team`, `games`, `wins`, `winPct`, `avgKills`,
`avgDeaths`, `avgAssists`, `avgDragons`, `avgBarons`, `avgDurationMin`.

Player row fields:

```text
puuid gameName tagLine team games wins losses winPct
avgKills avgDeaths avgAssists kda avgCS avgVision avgGold
avgDamage avgDamageTaken avgWardsPlaced avgTurretDamage avgGameDuration
csPerMin dmgPerMin killParticipation firstBloodPct
profileIconId mainRole roleCounts
```

This endpoint already gives a full per-player aggregate for every team; it may
be cheaper than one profile call per player if the card only needs totals.

### Tournament meta stats

`GET /api/tournament/{id}/meta-stats`

```json
{
  "tournamentId": 64,
  "totalGames": 63,
  "stats": [
    { "id": "total_games", "label": "Games Played", "value": 63,
      "display": "63", "icon": "...", "category": "overview" }
  ]
}
```

22 rows in categories `overview`, `combat`, `objectives`, `champions` and
`players`. Some display fields are blank or placeholder-like (`top_picks`);
treat it as an overview feed, not a guaranteed contract.

### Ban stats

`GET /api/tournament/{id}/ban-stats`

```json
{ "tournamentId": 64, "totalGamesWithDrafts": 0, "banStats": [] }
```

This was empty for tournaments 64, 63 and 62. The `draftLink` fields exist, but
the ban feed is not populated yet. Do not make a card depend on it.

### Player profile - the useful one for the hover card

`GET /api/player/{puuid}/profile`

The path parameter is the **encrypted Archives id**, not a Riot puuid.

```json
{
  "player": {
    "puuid": "...", "gameName": "...", "tagLine": "...", "team": "...",
    "profileIconId": 7221, "games": 2, "wins": 2, "losses": 0,
    "winPct": 100, "avgKills": 2, "avgDeaths": 1, "avgAssists": 4.5,
    "kda": 6.5, "avgDamage": 9292, "avgCS": 186, "csPerMin": 8.4,
    "avgGameDuration": 22.2, "avgDamageTaken": 12504,
    "avgTurretDamage": 9059, "avgGold": 9174, "avgVision": 19,
    "avgWardsPlaced": 7, "firstBloodPct": 50,
    "killParticipation": 29, "damagePerGold": 101.3
  },
  "champions": [
    { "champion": "Shen", "games": 1, "wins": 1, "losses": 0,
      "winPct": 100, "kda": 9, "avgKills": 1, "avgDeaths": 1,
      "avgAssists": 8, "avgDamage": 4740, "csPerMin": 7.9 }
  ],
  "matches": [
    { "matchId": "NA1_5675605697", "gameDate": "...", "champion": "Jayce",
      "role": "TOP", "win": true, "hasReplay": false, "kills": 3,
      "deaths": 1, "assists": 1, "damage": 13843, "cs": 154,
      "csPerMin": 9.2, "duration": 1006, "opponent": "Cuddle Party" }
  ],
  "roles": { "TOP": 2 },
  "activeRole": null,
  "currentTeams": [
    { "name": "Maroon Clubhouse", "division": "Atakhan",
      "split": "autumn", "current": true }
  ]
}
```

This is useful for a career view, but it is **not** the current split:
`currentTeams` can contain several teams and the aggregate spans tournaments.
For the hover card, use the tournament-scoped `/stats` and `/standings` data
instead, resolved from the players on each side.

### Player smurfs

`GET /api/player/{puuid}/smurfs`

```json
{ "smurfs": [] }
```

Not needed for the card.

### Team icons

The website serves a standardized 512×512 PNG at:

```text
https://thearchiveslol.com/icons/<Team_Name_With_Underscores>.png
```

The slug is the team name with every run of non-alphanumeric characters
replaced by `_`, e.g. `AEON_Javengers`, `Hjalte_s_Multicultural_Group_Of_Friends`.
All sampled teams returned 200 with a real PNG.

Do not load these directly in the extension: that would expose the viewer's IP
to the tournament host and add another image allowlist. Proxy through our
stats service:

```text
GET /stats/icon?team=AEON%20Javengers
```

The proxy caches the bytes for an hour. The extension's Image Domains allowlist
must include `https://overlay.budaslounge.com` (it already needs that host for
URL fetching).

### Match detail

`GET /api/match/{riotMatchId}`

Returns `{ raw, parsed }`:

- `raw` is Riot's Match-V5 payload (`info`, `metadata`).
- `parsed` is the website's view: `matchId`, `gameDuration`, `gameDate`,
  `patch`, `blueTeam`, `redTeam`, `winner`.
- Each parsed team has `win`, `kills`, `deaths`, `assists`, `towers`,
  `dragons`, `barons`, and five `players` with `summonerName`, `champion`,
  `kills`, `deaths`, `assists`, `kda`, `cs`, `visionScore`, `role`,
  `items`, `goldEarned`, `damageDealt`.

Useful if we later want a tournament match page or gold graph. It is heavy
(~80 KB for one game) and not needed for the hover card.

### Gold timeline

`GET /api/match/{riotMatchId}/gold-timeline`

```json
{
  "matchId": "NA1_5684915053",
  "points": [
    { "minute": 0, "blueGold": 2500, "redGold": 2500, "diff": 0 }
  ]
}
```

One point per minute. Good for a later tournament match view.

### Season config

`GET /api/seasons/config?year=2026`

```json
{
  "year": 2026,
  "splits": {
    "winter": [
      {
        "id": 1, "year": 2026, "split": "winter",
        "division_label": "Upper Division", "division_slug": "upper",
        "tournament_id": 31,
        "display_name": "Winter Split 2026 - Upper Division",
        "start_date": null, "end_date": null, "status": "completed",
        "sort_order": 1, "tournament_name": "...", "challonge_link": "..."
      }
    ]
  }
}
```

2025 returns `{"year": 2025, "splits": {}}`; only use years with data.

### Split start

There is no usable `start_date`/`end_date` in the season config: they are null
for the active autumn split. Derive the start from the **earliest played
`gameDate`** across the tournament's `/matches` feed, ignoring series that only
have a `scheduledTime`:

```text
tournament 64 first played game: 2026-10-17T00:16:14.577Z
tournament 64 last played game:  2026-12-01T02:45:11.929Z
```

That is about 6.5 weeks, and it includes last night's game. Six December 5
series are still scheduled/unplayed, so no split end can be inferred yet.

Playoffs:

- If playoffs stay under tournament 64, nothing special is needed; the start
  remains the first regular-season game and `/stats` is tournament-scoped.
- If the website creates a separate playoff tournament, group rows in
  `seasons/config` by `(year, split, division_label)` and take the earliest
  played game across every `tournament_id` in that group. `stats/tournament.py`
  does this in `split_start()`.
- If the website does not add the playoff tournament to the same season group,
  the fallback is the current tournament's first game; ask the dev to keep the
  season/config grouping accurate.

## Routes that do not exist

These were tried and returned 404 (do not build on them):

```text
/api/tournament/{id}/teams
/api/tournament/{id}/players
/api/tournament/{id}/drafts
/api/tournament/{id}/games
/api/player/{puuid}/matches
/api/player/{puuid}/champions
/api/player/{puuid}/stats
/api/match/{id}/stats
/api/match/{id}/timeline
/api/match/{id}/events
/api/seasons
/api/health
```

## Recommended integration

Do this server-side in `stats/riot_stats.py`, behind the existing relay:

1. On warm, fetch `/api/tournaments`, keep `active == 1`, then fetch each active
   tournament's rosters. Cache for ~5 minutes. Build both a fast
   `Riot-ID -> [(tid, team, role, encrypted id)]` map and an
   `encrypted id -> [...]` map.
2. For each side, count the `(tid, team)` pairs across its five players and take
   the pair with the most players. Require at least 3/5 so a mixed or broken
   roster does not produce a confident wrong team. Tie-break on the newer
   tournament id. If a current Riot ID is not in the roster (name change), call
   `POST /api/pre-registration-check/lookup` for the missing IDs and continue
   with the encrypted ids.
3. Fetch that tournament's `/stats` and `/standings` once. Find the team row,
   the standing row, and the player row by puuid. Add a `tournament` object to
   `/stats/player` from the **tournament-scoped** rows:

```json
"tournament": {
  "team": "Maroon Clubhouse",
  "division": "Atakhan",
  "split": "autumn",
  "role": "TOP",
  "games": 2, "wins": 2, "losses": 0, "winPct": 100,
  "kda": 6.5, "csPerMin": 8.4, "killParticipation": 29,
  "avgDamage": 9292, "avgGold": 9174, "avgVision": 19,
   "teamStats": { "wins": 7, "losses": 6, "avgDragons": 2.4 }
}
```

4. On failure/timeout, omit `tournament`; the Riot card still renders.
5. Add a **Tournament** tab to the card:
   - team, division/split, role
   - tournament games / W-L / win%
   - KDA, CS/min, KP, DMG/min
   - team record and standing seed/points
   - a clear "No tournament profile" state for unlisted players.
6. Do not add the API domain to the extension CSP. The viewer only talks to
   our `/stats` endpoint.
7. Add `thearchiveslol.com` to the privacy notice as a data source before
   release. The API is public tournament data, but it is still a new processor.

### Team logo hotspots

The new top/bottom frame has gold team-logo zones at 2560x1440:

```text
left  x 387..556,  y 1..80    -> 1920x1080: x 290..417,  y 1..60
right x 2017..2188, y 1..81   -> 1920x1080: x 1513..1641, y 1..60
```

Those are good hover targets. Resolve the side's team with the same majority
rule, then show a team card with the standings row, team stats and roster.
There is no team-logo asset in the API, so the card is text-only until the
website exposes branding. The gold zones are the hit areas, not new artwork.

## Open questions for the website dev

- Is there a stable player id separate from puuid, or is puuid the contract?
- What are the rate limits / expected caching on the API?
- Will `ban-stats` be populated, or should it stay out of scope?
- Are `currentTeams` and `roles` stable for a player who changes teams?
- Is there a route for team logos or tournament branding, or should the card
  stay text-only?
