# Match stats service

Runs beside the relay on `192.168.1.9` and turns the live roster into
per-player Riot stats, **once per match**.

```
LeagueCastAssist ----> relay (roster)
                          ^
                          |  poll /api/state every 5 s
                     riot_stats.py  --warm--> Riot API (10 players)
                          |
                     cache (memory)
                          ^
                          |  GET /stats/player?riotId=...
                     overlay card (hover)
```

## Why warm instead of on hover

Ten players need account lookup, ranked entries, mastery and a sample of
recent matches — roughly 200-250 Riot calls. At a 500:10s app limit that is
fine once per match and unacceptable per hover. The watcher detects a new
roster (or a game-time reset) and warms everything in the background. Hovers
then read memory; if the warm is still running the endpoint returns `202` and
the card shows a loading state and retries.

## Season fill (ranked solo only)

After the initial warm, each player gets an in-memory season loader:

- match IDs: newest ranked-solo list, 100 per page
- the stop point is the **calendar year**: walk newest-first until a game's
  `gameCreation` falls before Jan 1 of the current UTC year. The oldest game in
  the set is the boundary, so a player whose first ranked game was Jan 8 starts
  there automatically. No date to maintain.
- details: one call per match, through a shared 420-calls/10s limiter
- only aggregates are kept (totals, per-champion map, current-champion line,
  last 10 form, last 10 champion games, monthly totals); full match JSON is
  discarded per game
- nothing is written to disk, and a new match clears the snapshot and aborts
  the old loaders

The player payload grows a `season` object while that runs:

```jsonc
"season": {
  "loading": true, "loaded": 246, "total": null,
  "games": 238, "wins": 127, "losses": 111, "winRate": 0.534,
  "recent": { ... }, "champion": { ... }, "championGames": [ ... ],
  "champRecent": { ... }, "champForm": ["W","L", ...],
  "champions": [ ... ], "months": [ ... ], "form": ["W","L", ...],
  "streak": { "type": "W", "count": 3, "bestWin": 9, "worstLoss": 6 },
  "avgMinutes": 30.2, "seasonStart": "2026-01-08"
}
```

Each `championGames` row also carries `totalDamage` (raw damage to champions)
alongside `damagePerMin`; the History tab shows the total.

The overlay polls `/stats/player` every 2.5 s while `loading` is true and
renders `Season loading · N games` in the card footer (the total is unknown
until the year boundary is reached). Typical players finish in one to three
minutes; the theoretical worst case (ten players with ~2,300 ranked games
each) is ~9 minutes at the safe rate.

## Tournament stats

`tournament.py` calls the public API at `thearchiveslol.com` server-side and
attaches a `tournament` object to each warmed player. The API contract is in
[docs/TOURNAMENT-API.md](../docs/TOURNAMENT-API.md).

- On warm, fetch the active tournaments and their rosters (cached 5 minutes).
- For each side, count the `(tournament, team)` pairs across its five puuids
  and take the majority (at least 3/5). This is required because 58 players
  appear on multiple teams across active divisions.
- Fetch that tournament's `/stats` and `/standings` once; attach the player row,
  team row, standing and tournament display name.
- `player/profile` is **not** used for the card: it aggregates across
  tournaments (one observed player had 58 games across two teams).
- The API's `puuid` is an **encrypted Archives id**, not a Riot puuid. The
  resolver matches current Riot IDs to rosters first; for a changed name it
  calls the tokenless `/api/pre-registration-check/lookup` and continues with
  the encrypted id.
- Failure/timeout omits `tournament`; Riot card data is unaffected.
- No API key. The API is public, but it is still a new data processor; the
  privacy notice lists `thearchiveslol.com`.
- Team icons are proxied through `/stats/icon` and resized with the server's
  `ffmpeg` to 128×128, then cached; some source icons are 2–3 MB.

The payload addition:

```jsonc
"tournament": {
  "id": 64, "name": "Autumn Split 2026 — Atakhan",
  "split": "autumn", "division": "Atakhan",
  "start": "2026-10-17",
  "team": "UAESA Amber", "role": "JUNGLE",
  "games": 13, "wins": 7, "losses": 6, "winPct": 54,
  "kda": 3.18, "csPerMin": 7.1, "killParticipation": 42,
  "dmgPerMin": 548,
  "teamStats": { "wins": 7, "losses": 6, "standing": { "seed": 4 } }
}
```

The card's **Tournament** tab is the default. Hovering a team logo zone shows the team
card, from `/stats/teams`.

## Environment

| Variable | Default | Notes |
|---|---|---|
| `RIOT_API_KEY` | — | required; server-side only |
| `RIOT_PLATFORM` | `na1` | summoner/league/mastery calls |
| `RIOT_REGION` | `americas` | account + match-v5 calls |
| `RELAY_URL` | `http://127.0.0.1:38040` | roster source, read for every channel |
| `TA_HUB_CHANNELS_URL` | `http://127.0.0.1:38060/hub/channels` | which channels there are |
| `TA_BROADCASTERS` | empty | `<twitch id>:<channel>,...`, the same value as the relay's |
| `TA_EXTRA_TOURNAMENTS` | empty | tournament ids, `59,61`: keeps an older tournament's teams known while a match from it plays for Twitch's review |
| `STATS_HOST` / `STATS_PORT` | `127.0.0.1` / `38041` | loopback behind Apache |
| `MATCH_SAMPLE` | `20` | recent SR games per player |
| `SEASON_MAX_GAMES` | `3000` | per-player cap |
| `RIOT_RATE_CALLS` | `420` | per `RIOT_RATE_WINDOW` seconds; leaves headroom for ModBot on the shared key |
| `RIOT_RATE_WINDOW` | `10` | sliding window length |

The observed app limits are **500 / 10 s** and **30,000 / 600 s**, and the key
is shared with ModBot. 420 / 10 s ≈ 25,200 / 600 s leaves room for the bot.
Season filling is bandwidth-heavy: a 150-game player is roughly 45–75 MB of
match JSON; ten of them is a few hundred MB per match. That is the trade for
not persisting anything.

## What it returns

`GET /stats/player?channel=<name>&riotId=Name%23TAG` (the extension sends `broadcaster=<id>` instead):

```jsonc
{
  "riotId": "...", "puuid": "...",
  "ranked": {
    "solo": { "tier": "EMERALD", "rank": "III", "lp": 76, "wins": 287, "losses": 268, "winRate": 0.517 },
    "flex": null
  },
  "mastery": { "level": 27, "points": 263805 },
  "recent": { "games": 10, "wins": 5, "kda": 3.1, "csPerMin": 6.4, "killParticipation": 0.62 },
  "recentGames": [ /* last 10 match rows */ ],
  "recentForm": ["W","L","W","W","L"],
  "champion": { "games": 4, "wins": 3, "winRate": 0.75, "kda": 3.8 },
  "rankedRecent": { "games": 10, "wins": 6 },
  "rankedChampion": { "games": 4, "wins": 2 },
  "rankedChampionGames": [ /* ranked-solo rows for the current champion */ ],
  "rankedForm": ["W","L","W","W","L"],
  "rankedSample": 10,
  "sample": 20
}
```

`ranked*` are the initial 20-match sample filtered to queue `420`, used as a
fallback before the season fill has data. Once `season` exists, Champion uses
its current-champion numbers, All uses `season.champions`, and SoloQ uses the
season totals and monthly series.

**Season coverage:** the rank line's win/loss is the League entry, which Riot
resets per ranked split, so it is labelled `Split`. The fill is calendar-year
ranked (`Season`), which is why the two numbers can differ. There is no Riot
endpoint that publishes the annual season start; deriving the year boundary
from `gameCreation` is the reliable substitute.

`GET /stats/match` returns the whole snapshot; `GET /stats/teams` returns the
resolved blue/red team cards; `GET /stats/icon?team=...` proxies a team logo;
`GET /stats/health` shows warm state and `seasonsLoading`.

If any player fails to resolve (for example a very recent Riot ID change), the
service retries those players once, 60 seconds after the first warm. There is
no further retry for that match.

## Deployment

`/opt/the-archives/stats/riot_stats.py`, unit `ta-stats.service`, key in
`/etc/the-archives/riot.env` (root:www-data, 0640). Apache proxies
`/stats/` on the relay vhost, so the extension keeps one origin and no CSP
change is needed.

The key belongs to ModBot's Riot application; it is read server-side and never
shipped to the browser. Rotate it in `riot.env` and restart the service.
