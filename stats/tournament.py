"""The Archives tournament API provider.

This runs inside the stats service, not in the viewer. The public tournament
API is undocumented; the contract we verified is in docs/TOURNAMENT-API.md.

Why we resolve a tournament from the players instead of using player/profile:
the profile endpoint aggregates a player across tournaments (a sub can appear
on teams in multiple divisions), so it is not a per-split view. The tournament
`/stats` and `/standings` endpoints are scoped to one tournament/team.
"""

from __future__ import annotations

import json
import os
import threading
import time
import re
import shutil
import subprocess
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

BASE = "https://thearchiveslol.com"
TIMEOUT = 3.0
TTL = 300.0
FFMPEG = shutil.which("ffmpeg")

RETRY = 20.0        # how long an answer with missing parts is used
MISS_TTL = 600.0    # how long a player or logo the site does not know is not asked again
H2H_TTL = 600.0
PAIRS_KEPT = 50

# Tournaments that are looked at even when newer ones have pushed them out of the list: an old
# match that plays in a loop for Twitch's review still needs its teams. Ids, with commas.
EXTRA = frozenset(int(i) for i in os.environ.get("TA_EXTRA_TOURNAMENTS", "").split(",")
                  if i.strip().isdigit())

# Viewers' requests must never multiply into requests to the website: one thread asks, the
# others wait for its answer. Taken in this order.
_H2H_LOCK = threading.Lock()
_ROSTER_LOCK = threading.Lock()
_SNAPSHOT_LOCK = threading.Lock()

_CACHE: dict = {
    "tournaments_at": 0.0,
    "tournaments": [],
    "rosters_at": 0.0,
    "memberships": {},
    "season_at": 0.0,
    "season": {},
    "team_rosters": {},
    "memberships_puuid": {},
    "rid_map": {},
    "rid_map_at": 0.0,
    "profiles": {},
    "all_tournaments": [],
    "h2h": {},
    "icons": {},
    "matches": {},
    "snapshots": {},
    "rosters_raw": {},     # tournament -> its last good roster answer
    "rid_miss": {},        # Riot ID -> when the site did not know it
    "icon_miss": {},
    "pairs": {},           # the teams that played each other lately -> when
    "all_tournaments_at": 0.0,
    "details": {},         # match -> its detail; a finished game does not change
}


def _fetch(path: str) -> dict:
    url = BASE + path
    req = urllib.request.Request(url, headers={"User-Agent": "TA-overlay/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        payload = json.loads(resp.read())
    if not payload.get("ok"):
        raise ValueError(payload.get("error") or "tournament API error")
    return payload.get("data") or {}


def _tournaments() -> list:
    now = time.time()
    if _CACHE["tournaments"] and now - _CACHE["tournaments_at"] < TTL:
        return _CACHE["tournaments"]
    data = _fetch("/api/tournaments")
    active = [t for t in data if str(t.get("active")) == "1"]
    # Keep the list useful even during a quiet period.
    shown = active or data[:8]
    _CACHE["tournaments"] = shown + [
        t for t in data if t not in shown and int(t.get("tournament_id") or 0) in EXTRA]
    _CACHE["tournaments_at"] = now
    return _CACHE["tournaments"]


def _season_map() -> dict:
    now = time.time()
    if _CACHE["season"] and now - _CACHE["season_at"] < TTL:
        return _CACHE["season"]
    year = datetime.now(timezone.utc).year
    data = _fetch(f"/api/seasons/config?year={year}")
    result = {}
    for split, rows in (data.get("splits") or {}).items():
        for row in rows or []:
            tid = row.get("tournament_id")
            if tid is None:
                continue
            result[int(tid)] = {
                "split": split,
                "division": row.get("division_label") or row.get("division_slug"),
                "display": row.get("display_name") or row.get("tournament_name"),
                "sort": row.get("sort_order") or 0,
            }
    _CACHE["season"] = result
    _CACHE["season_at"] = now
    return result


def _memberships() -> dict:
    with _ROSTER_LOCK:
        return _read_memberships()


def _read_memberships() -> dict:
    now = time.time()
    if _CACHE["rosters_at"] and now - _CACHE["rosters_at"] < TTL:
        return _CACHE["memberships"]
    try:
        tournaments = _tournaments()
    except Exception:  # noqa: BLE001 - what we have is better than nothing
        _CACHE["rosters_at"] = now - TTL + RETRY
        return _CACHE["memberships"]
    result: dict[str, list] = {}
    by_puuid: dict[str, list] = {}
    # Swapped in below when complete: another channel may be reading the old one.
    team_rosters: dict = {}
    failed: list = []

    def fetch_one(t: dict):
        tid = int(t["tournament_id"])
        try:
            data = _fetch(f"/api/tournament/{tid}/rosters")
        except Exception:  # noqa: BLE001
            failed.append(tid)
            return tid, _CACHE["rosters_raw"].get(tid) or {}
        _CACHE["rosters_raw"][tid] = data
        return tid, data

    with ThreadPoolExecutor(max_workers=min(7, max(1, len(tournaments)))) as pool:
        rosters = list(pool.map(fetch_one, tournaments))

    for tid, data in rosters:
        for team, players in (data.get("rosters") or {}).items():
            roles = (data.get("roles") or {}).get(team) or {}
            mains = set((data.get("mains") or {}).get(team) or [])
            team_rosters[(tid, team)] = [
                {
                    "puuid": p.get("puuid"),
                    "gameName": p.get("gameName"),
                    "tagLine": p.get("tagLine"),
                    "role": roles.get(p.get("puuid")),
                    "main": p.get("puuid") in mains,
                }
                for p in (players or [])
            ]
            for player in players or []:
                rid = _rid_key(player.get("gameName"), player.get("tagLine"))
                if not rid:
                    continue
                result.setdefault(rid, []).append({
                    "tid": tid,
                    "team": team,
                    "role": roles.get(player.get("puuid")),
                    "puuid": player.get("puuid"),
                })
                if player.get("puuid"):
                    by_puuid.setdefault(player["puuid"], []).append({
                        "tid": tid,
                        "team": team,
                        "role": roles.get(player.get("puuid")),
                        "puuid": player.get("puuid"),
                    })
    _CACHE["team_rosters"] = team_rosters
    _CACHE["memberships"] = result
    _CACHE["memberships_puuid"] = by_puuid
    _CACHE["rosters_at"] = now - TTL + RETRY if failed else now
    return result


def _snapshot(tid: int) -> dict:
    with _SNAPSHOT_LOCK:
        return _read_snapshot(tid)


def _read_snapshot(tid: int) -> dict:
    now = time.time()
    cached = _CACHE["snapshots"].get(tid)
    if cached and now - cached["at"] < TTL:
        return cached

    def fetch(part: str):
        try:
            return _fetch(f"/api/tournament/{tid}/{part}")
        except Exception:  # noqa: BLE001
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        stats, standings = list(pool.map(fetch, ("stats", "standings")))
    whole = stats is not None and standings is not None
    before = cached or {}
    snap = {"at": now if whole else now - TTL + RETRY,
            "stats": before.get("stats", {}) if stats is None else stats,
            "standings": before.get("standings", {}) if standings is None else standings}
    _CACHE["snapshots"][tid] = snap
    return snap


def _rid_key(game_name, tag_line) -> str:
    if not game_name or not tag_line:
        return ""
    return f"{game_name}#{tag_line}".strip().lower()


def _player_rid(player: dict) -> str:
    return str(player.get("displayName") or "").strip().lower()


def _role_key(value: str | None) -> str:
    return {
        "BOTTOM": "ADC", "BOT": "ADC", "UTILITY": "SUPPORT",
        "SUPPORT": "SUPPORT", "MIDDLE": "MID", "MID": "MID",
    }.get(str(value or "").upper(), str(value or "").upper())


def _resolve_side(rids: list, memberships: dict) -> tuple[int, str] | None:
    counts: dict[tuple[int, str], int] = {}
    for rid in rids:
        for item in memberships.get(rid, []):
            key = (item["tid"], item["team"])
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    best = max(counts.values())
    if best < 3:
        return None
    # Newest tournament wins a tie; the ids are chronological in this API.
    tied = [k for k, v in counts.items() if v == best]
    return max(tied, key=lambda k: k[0])


def _team_row(snapshot: dict, team: str) -> dict:
    for row in (snapshot.get("stats") or {}).get("stats") or []:
        if row.get("team") == team:
            return row
    return {}


def _standing_row(snapshot: dict, team: str) -> dict:
    for row in (snapshot.get("standings") or {}).get("standings") or []:
        if row.get("team") == team:
            return row
    return {}


def _player_row(snapshot: dict, team: str, rid: str) -> dict:
    players = (snapshot.get("stats") or {}).get("playersByTeam") or {}
    for row in players.get(team) or []:
        if _rid_key(row.get("gameName"), row.get("tagLine")) == rid:
            return row
    return {}


def _player_row_puuid(snapshot: dict, team: str, puuid: str) -> dict:
    players = (snapshot.get("stats") or {}).get("playersByTeam") or {}
    for row in players.get(team) or []:
        if row.get("puuid") == puuid:
            return row
    return {}


def _lookup_rids(rids: list) -> dict:
    """Map current Riot IDs to the site's encrypted player ids.

    The endpoint is public and tokenless, but it resolves each entry through
    Riot and can take a couple of seconds per entry. Only call it for players
    whose Riot ID did not match a roster directly.
    """
    wanted = [r for r in rids if r]
    if not wanted:
        return {}
    now = time.time()
    cached = (dict(_CACHE["rid_map"])
              if now - _CACHE["rid_map_at"] < 3600 else {})
    misses = {r: at for r, at in _CACHE["rid_miss"].items() if now - at < MISS_TTL}
    _CACHE["rid_miss"] = misses
    missing = [r for r in wanted if r not in cached and r not in misses]
    if not missing:
        return {r: cached[r] for r in wanted if r in cached}
    body = json.dumps({"entries": missing}).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE}/api/pre-registration-check/lookup",
        data=body,
        headers={
            "Content-Type": "application/json",
            "User-Agent": "TA-overlay/1.0",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = json.loads(resp.read())
    except Exception:  # noqa: BLE001
        # The site is not well: ask again in a minute, not on every hover.
        _CACHE["rid_miss"] = {**misses, **{r: now - MISS_TTL + 60 for r in missing}}
        return {r: cached[r] for r in wanted if r in cached}
    for player in (payload.get("data") or {}).get("players") or []:
        if player.get("error"):
            continue
        rid = _rid_key(player.get("gameName"), player.get("tagLine"))
        if rid and player.get("puuid"):
            cached[rid] = player["puuid"]
    _CACHE["rid_miss"] = {**misses, **{r: now for r in missing if r not in cached}}
    if any(r in cached for r in missing):
        _CACHE["rid_map"] = cached
        _CACHE["rid_map_at"] = now
    return {r: cached[r] for r in wanted if r in cached}


def _side_resolution(rids: list, memberships: dict,
                     memberships_puuid: dict) -> tuple[tuple[int, str] | None, dict]:
    """Resolve a side directly, then use the encrypted-id mapping only if needed."""
    pair = _resolve_side(rids, memberships)
    missing = [r for r in rids if not memberships.get(r)]
    mapping = _lookup_rids(missing) if missing else {}
    if not pair:
        mapping = _lookup_rids(rids)
        encrypted = [mapping[r] for r in rids if r in mapping]
        pair = _resolve_side(encrypted, memberships_puuid)
    return pair, mapping


def _pair(team1: str, team2: str) -> str:
    return "|".join(sorted([team1, team2]))


def _remember_pair(teams: list) -> None:
    """These two played each other on a channel, so viewers may ask about them."""
    if len(teams) == 2 and teams[0] != teams[1]:
        pairs = {**_CACHE["pairs"], _pair(*teams): time.time()}
        _CACHE["pairs"] = dict(sorted(pairs.items(), key=lambda p: -p[1])[:PAIRS_KEPT])


def knows_team(team: str) -> bool:
    if not _CACHE["rosters_at"]:
        _memberships()
    return any(name == team for _, name in _CACHE["team_rosters"])


def h2h(team1: str, team2: str) -> dict | None:
    """Series history between two teams, across every tournament. None for two teams that
    did not just play on a channel: one answer costs a request per tournament, so not for
    any names a visitor makes up."""
    key = _pair(team1, team2)
    if key not in _CACHE["pairs"]:
        return None
    with _H2H_LOCK:
        cached = _CACHE["h2h"].get(key)
        if cached and time.time() < cached["until"]:
            return cached["data"]
        data, whole = _read_h2h(team1, team2)
        if not whole and cached:
            data = cached["data"]
        kept = {k: v for k, v in _CACHE["h2h"].items() if k in _CACHE["pairs"]}
        _CACHE["h2h"] = {**kept, key: {
            "until": time.time() + (H2H_TTL if whole else RETRY), "data": data}}
        return data


def _read_h2h(team1: str, team2: str) -> tuple[dict, bool]:
    """The history, and whether every tournament answered."""
    failed: list = []
    if time.time() - _CACHE["all_tournaments_at"] > 3600:
        try:
            _CACHE["all_tournaments"] = _fetch("/api/tournaments")
            _CACHE["all_tournaments_at"] = time.time()
        except Exception:  # noqa: BLE001
            if not _CACHE["all_tournaments"]:
                return {"team1": team1, "team2": team2, "series": []}, False

    def series_for(t: dict):
        tid = int(t["tournament_id"])
        try:
            data = _fetch(f"/api/tournament/{tid}/matches")
        except Exception:  # noqa: BLE001
            failed.append(tid)
            return []
        found = []
        for s in data.get("matches") or []:
            if {s.get("team1"), s.get("team2")} != {team1, team2}:
                continue
            played = [
                g for g in (s.get("games") or []) if g.get("matchId")
            ]
            if not played:
                continue
            dates = [g.get("gameDate") for g in played if g.get("gameDate")]
            info = _tournament_info(tid)
            found.append({
                "id": s.get("id"),
                "tournamentId": tid,
                "tournamentName": info.get("name"),
                "split": info.get("split"),
                "division": info.get("division"),
                "date": (max(dates) if dates else s.get("scheduledTime")),
                "score": s.get("score"),
                "winner": s.get("winner"),
                "t1Wins": s.get("t1Wins"),
                "t2Wins": s.get("t2Wins"),
                "team1": s.get("team1"),
                "team2": s.get("team2"),
                "games": [
                    {
                        "matchId": g.get("matchId"),
                        "gameDate": g.get("gameDate"),
                        "duration": g.get("duration"),
                        "t1Won": g.get("t1Won"),
                    }
                    for g in played
                ],
            })
        return found

    with ThreadPoolExecutor(max_workers=6) as pool:
        all_series = [
            item
            for group in pool.map(series_for, _CACHE["all_tournaments"])
            for item in group
        ]
    all_series.sort(key=lambda s: str(s.get("date") or ""), reverse=True)
    latest = None
    if all_series:
        latest = _latest_match(all_series[0])
    games = []
    for s in all_series:
        for g in s.get("games") or []:
            games.append({
                "matchId": g.get("matchId"),
                "date": g.get("gameDate"),
                "duration": g.get("duration"),
                "t1Won": g.get("t1Won"),
                "seriesId": s.get("id"),
                "seriesScore": s.get("score"),
                "seriesWinner": s.get("winner"),
                "tournamentId": s.get("tournamentId"),
                "tournamentName": s.get("tournamentName"),
                "team1": s.get("team1"),
                "team2": s.get("team2"),
            })
    games.sort(key=lambda g: str(g.get("date") or ""), reverse=True)
    result = {"team1": team1, "team2": team2, "series": all_series,
              "games": games, "latest": latest}
    return result, not failed


def _latest_match(series: dict) -> dict | None:
    games = [g for g in series.get("games") or [] if g.get("matchId")]
    if not games:
        return None
    game = max(games, key=lambda g: str(g.get("gameDate") or ""))
    try:
        detail = _fetch(f"/api/match/{game['matchId']}")
        gold = _fetch(f"/api/match/{game['matchId']}/gold-timeline")
    except Exception:  # noqa: BLE001
        return None
    parsed = detail.get("parsed") or {}
    blue_name = _team_name_for_players(
        (parsed.get("blueTeam") or {}).get("players") or [],
        series.get("tournamentId"),
        series.get("team1"), series.get("team2"),
    ) or game.get("blueSideTeam") or series.get("team1")
    red_name = (series.get("team2")
                if blue_name == series.get("team1") else series.get("team1"))
    teams = {}
    for key, name in (("blueTeam", blue_name), ("redTeam", red_name)):
        team = parsed.get(key) or {}
        players = []
        for p in team.get("players") or []:
            kills = p.get("kills") or 0
            assists = p.get("assists") or 0
            team_kills = team.get("kills") or 0
            players.append({
                "name": p.get("summonerName"),
                "champion": p.get("champion"),
                "kills": kills,
                "deaths": p.get("deaths") or 0,
                "assists": assists,
                "cs": p.get("cs") or 0,
                "damage": p.get("damageDealt") or 0,
                "kp": round(100 * (kills + assists) / team_kills) if team_kills else 0,
            })
        teams[key] = {
            "name": name,
            "win": bool(team.get("win")),
            "kills": team.get("kills") or 0,
            "deaths": team.get("deaths") or 0,
            "assists": team.get("assists") or 0,
            "towers": team.get("towers") or 0,
            "dragons": team.get("dragons") or 0,
            "barons": team.get("barons") or 0,
            "gold": sum((p.get("goldEarned") or 0) for p in team.get("players") or []),
            "players": players,
        }
    t1_won = game.get("t1Won")
    game_winner = (series.get("team1") if t1_won else series.get("team2")) \
        if t1_won is not None else series.get("winner")
    if not game_winner:
        game_winner = (blue_name if (parsed.get("blueTeam") or {}).get("win")
                       else red_name)
    return {
        "matchId": game["matchId"],
        "date": game.get("gameDate"),
        "seriesScore": series.get("score"),
        "winner": game_winner,
        "blue": teams.get("blueTeam"),
        "red": teams.get("redTeam"),
        "gold": (gold.get("points") or []),
    }


def match_detail(match_id: str, team1: str, team2: str) -> dict | None:
    """One game of the history of two teams that just played."""
    history = h2h(team1, team2) or {}
    game = next((g for g in history.get("games") or [] if g["matchId"] == match_id), None)
    if not game:
        return None
    with _H2H_LOCK:
        if match_id in _CACHE["details"]:
            return _CACHE["details"][match_id]
        detail = _latest_match({
            "tournamentId": game["tournamentId"],
            "team1": game["team1"],
            "team2": game["team2"],
            "score": game["seriesScore"],
            "winner": None,
            "games": [{"matchId": match_id, "gameDate": game["date"], "t1Won": None}],
        })
        if detail:
            newest = list(_CACHE["details"].items())[-199:]
            _CACHE["details"] = {**dict(newest), match_id: detail}
        return detail


def _team_name_for_players(players: list, tid, team1, team2) -> str | None:
    """The website's blueSideTeam field has been wrong; use roster names."""
    if not tid or not team1 or not team2:
        return None
    if not _CACHE["team_rosters"]:
        _memberships()
    rosters = _CACHE["team_rosters"]
    counts = {team1: 0, team2: 0}
    for p in players:
        name = str(p.get("summonerName") or "").strip().lower()
        if not name:
            continue
        for team in (team1, team2):
            for row in rosters.get((tid, team), []):
                if str(row.get("gameName") or "").strip().lower() == name:
                    counts[team] += 1
                    break
    best = max(counts.values())
    if best == 0:
        return None
    winners = [team for team, count in counts.items() if count == best]
    return winners[0] if len(winners) == 1 else None


def _profile(puuid: str) -> dict:
    if not puuid:
        return {}
    cached = _CACHE["profiles"].get(puuid)
    if cached and time.time() - cached["at"] < TTL:
        return cached["data"]
    try:
        data = _fetch(f"/api/player/{urllib.parse.quote(puuid)}/profile")
    except Exception:  # noqa: BLE001
        return {}
    _CACHE["profiles"][puuid] = {"at": time.time(), "data": data}
    return data


def _opponents(snapshot: dict) -> set:
    names = set()
    for row in (snapshot.get("stats") or {}).get("stats") or []:
        if row.get("team"):
            names.add(row["team"])
    for row in (snapshot.get("standings") or {}).get("standings") or []:
        if row.get("team"):
            names.add(row["team"])
    return names


def _champion_stats(profile: dict, start: str | None, opponents: set,
                    champ_names: dict | None = None) -> list:
    """Per-champion tournament-split split from profile recent matches."""
    agg: dict[str, dict] = {}
    for match in profile.get("matches") or []:
        played = match.get("gameDate") or ""
        if start and played[:10] < start:
            continue
        if opponents and match.get("opponent") not in opponents:
            continue
        raw_champ = match.get("champion")
        if not raw_champ:
            continue
        champ = (champ_names or {}).get(str(raw_champ).lower(), raw_champ)
        row = agg.setdefault(champ, {
            "champion": champ, "games": 0, "wins": 0,
            "kills": 0, "deaths": 0, "assists": 0,
            "cs": 0, "damage": 0, "minutes": 0.0,
        })
        row["games"] += 1
        row["wins"] += 1 if match.get("win") else 0
        row["kills"] += match.get("kills") or 0
        row["deaths"] += match.get("deaths") or 0
        row["assists"] += match.get("assists") or 0
        row["cs"] += match.get("cs") or 0
        row["damage"] += match.get("damage") or 0
        row["minutes"] += (match.get("duration") or 0) / 60.0
    out = []
    for row in agg.values():
        minutes = row["minutes"] or 0
        games = row["games"]
        out.append({
            "champion": row["champion"],
            "games": games,
            "wins": row["wins"],
            "losses": games - row["wins"],
            "winPct": round(100 * row["wins"] / games) if games else 0,
            "kda": round((row["kills"] + row["assists"]) / max(1, row["deaths"]), 2),
            "avgKills": round(row["kills"] / games, 1) if games else 0,
            "avgDeaths": round(row["deaths"] / games, 1) if games else 0,
            "avgAssists": round(row["assists"] / games, 1) if games else 0,
            "csPerMin": round(row["cs"] / minutes, 1) if minutes else 0,
            "dmgPerMin": round(row["damage"] / minutes) if minutes else 0,
        })
    out.sort(key=lambda r: (-r["games"], r["champion"]))
    return out


def _roster(snapshot: dict, team: str) -> list:
    # stats/standings do not carry the roster; callers can use the membership
    # data. Kept as a small helper for a future team card.
    return []


def _tournament_info(tid: int) -> dict:
    meta = _season_map().get(tid) or {}
    name = meta.get("display")
    if not name:
        for t in _tournaments():
            if int(t.get("tournament_id", -1)) == tid:
                name = (t.get("name") or "").replace("_", " ").title()
                break
    return {
        "id": tid,
        "name": name or f"Tournament {tid}",
        "split": meta.get("split"),
        "division": meta.get("division"),
        "start": split_start(tid),
    }


def _tournament_start(tid: int) -> str | None:
    """Earliest *played* game in a tournament; scheduled-only dates are ignored."""
    now = time.time()
    cached = _CACHE["matches"].get(tid)
    if cached and now - cached["at"] < TTL:
        return cached["start"]
    try:
        data = _fetch(f"/api/tournament/{tid}/matches")
    except Exception:  # noqa: BLE001
        return None
    dates = []
    for series in data.get("matches") or []:
        for game in series.get("games") or []:
            played = game.get("gameDate")
            if played:
                dates.append(played)
    start = min(dates)[:10] if dates else None
    _CACHE["matches"][tid] = {"at": now, "start": start}
    return start


def split_start(tid: int) -> str | None:
    """Earliest game across every tournament in the same season split.

    If playoffs remain tournament 64 this is a no-op group of one. If the
    website creates a separate playoff tournament row in seasons/config, the
    grouping picks it up automatically.
    """
    meta = _season_map().get(tid) or {}
    key = (meta.get("split"), meta.get("division"))
    if not key[0] or not key[1]:
        return _tournament_start(tid)
    ids = [
        other for other, row in _season_map().items()
        if (row.get("split"), row.get("division")) == key
    ]
    starts = [_tournament_start(other) for other in ids]
    starts = [s for s in starts if s]
    return min(starts) if starts else _tournament_start(tid)


def _slug(team: str) -> str:
    # One "_" per character, ends included: "BLIGHT: Ascendant" is
    # BLIGHT__Ascendant.png on the tournament host.
    return re.sub(r"[^A-Za-z0-9]", "_", team)


def icon(team: str) -> tuple[bytes, str] | None:
    """Proxy a team icon through the stats host.

    Viewers should never hit the tournament website directly; this keeps the
    extension's image requests on our origin and the privacy notice honest.
    """
    slug = _slug(team)
    if not slug:
        return None
    cached = _CACHE["icons"].get(slug)
    if cached and time.time() - cached["at"] < 3600:
        return cached["bytes"], cached["type"]
    if time.time() - _CACHE["icon_miss"].get(slug, 0) < MISS_TTL:
        return None
    url = f"{BASE}/icons/{slug}.png"
    req = urllib.request.Request(url, headers={"User-Agent": "TA-overlay/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type") or "image/png"
    except Exception:  # noqa: BLE001
        body = b""
    if not body.startswith(b"\x89PNG"):
        _CACHE["icon_miss"][slug] = time.time()
        return None
    if FFMPEG:
        try:
            resized = subprocess.run(
                [
                    FFMPEG, "-hide_banner", "-loglevel", "error",
                    "-i", "pipe:0", "-vf", "scale=128:128",
                    "-f", "image2pipe", "-vcodec", "png", "pipe:1",
                ],
                input=body, capture_output=True, timeout=5,
            )
            if resized.returncode == 0 and resized.stdout.startswith(b"\x89PNG"):
                body = resized.stdout
        except Exception:  # noqa: BLE001
            pass
    _CACHE["icons"][slug] = {"at": time.time(), "bytes": body, "type": ctype}
    return body, ctype


def team_payloads(roster: list, existing: dict) -> dict:
    """Return blue/red team cards for the current roster."""
    if not roster or not existing:
        return {}
    try:
        memberships = _memberships()
    except Exception:  # noqa: BLE001
        return {}

    by_side: dict[str, list[str]] = {"blue": [], "red": []}
    for player in roster:
        slot = str(player.get("slot") or "")
        side = slot.split("-", 1)[0]
        if side not in by_side:
            continue
        rid = _player_rid(player)
        if rid and existing.get(player.get("displayName")):
            by_side[side].append(rid)

    out: dict = {}
    for side, rids in by_side.items():
        pair, mapping = _side_resolution(
            rids, memberships, _CACHE["memberships_puuid"]
        )
        if not pair:
            continue
        tid, team = pair
        snap = _snapshot(tid)
        roster_rows = _CACHE["team_rosters"].get((tid, team), [])

        live_roles = {
            _player_rid(p): _role_key(p.get("position"))
            for p in roster
            if str(p.get("slot") or "").startswith(side + "-")
        }
        active_ids: set[str] = set()
        active_roles: dict[str, str] = {}
        for rid in rids:
            item = next(
                (x for x in memberships.get(rid, []) if x["team"] == team),
                None,
            )
            enc = (item or {}).get("puuid") or mapping.get(rid)
            if enc:
                active_ids.add(enc)
                active_roles[enc] = live_roles.get(rid, "")

        full = []
        for p in roster_rows:
            main = bool(p.get("main"))
            active = p.get("puuid") in active_ids
            role = _role_key(p.get("role"))
            active_role = active_roles.get(p.get("puuid"), "")
            replacing = None
            if active and not main:
                for mate in roster_rows:
                    if mate.get("main") and _role_key(mate.get("role")) == active_role:
                        replacing = mate.get("gameName")
                        break
            full.append({
                **p,
                "main": main,
                "active": active,
                "role": role,
                "activeRole": active_role,
                "replacing": replacing,
            })
        full.sort(key=lambda p: (not p["main"], p.get("role") or "", p.get("gameName") or ""))

        out[side] = {
            "team": team,
            "tournament": _tournament_info(tid),
            "stats": _team_row(snap, team),
            "standing": _standing_row(snap, team),
            "roster": full,
            "logo": f"/stats/icon?team={urllib.parse.quote(team)}",
            "players": len(rids),
        }
    _remember_pair([card["team"] for card in out.values()])
    return out


def attach(existing: dict, roster: list, champ_names: dict | None = None) -> None:
    """Attach a `tournament` block to player payloads, in place.

    `roster` is the live bridge list; slots carry blue-/red- prefixes. The
    player payloads are keyed by Riot ID. Any failure is silent: tournament
    stats are an enhancement, not a dependency.
    """
    if not existing or not roster:
        return
    try:
        memberships = _memberships()
        memberships_puuid = _CACHE["memberships_puuid"]
    except Exception:  # noqa: BLE001
        return

    by_slot_side: dict[str, list[str]] = {"blue": [], "red": []}
    for player in roster:
        slot = str(player.get("slot") or "")
        side = slot.split("-", 1)[0]
        if side not in by_slot_side:
            continue
        rid = _player_rid(player)
        if rid and existing.get(player.get("displayName")):
            by_slot_side[side].append(rid)

    resolved: dict[int, tuple[int, str]] = {}
    mappings: dict[int, dict] = {}
    for side, rids in by_slot_side.items():
        if not rids:
            continue
        pair, mapping = _side_resolution(rids, memberships, memberships_puuid)
        if pair:
            resolved[side] = pair
            mappings[side] = mapping

    _remember_pair([team for _, team in resolved.values()])

    snapshots: dict[int, dict] = {}
    for side, (tid, team) in resolved.items():
        if tid not in snapshots:
            snapshots[tid] = _snapshot(tid)
        snap = snapshots[tid]
        team_row = _team_row(snap, team)
        standing = _standing_row(snap, team)
        info = _tournament_info(tid)
        opponents = _opponents(snap)
        for player in roster:
            if not str(player.get("slot") or "").startswith(side + "-"):
                continue
            rid = _player_rid(player)
            entry = existing.get(player.get("displayName"))
            if not rid or not entry:
                continue
            row = _player_row(snap, team, rid)
            item = next(
                (x for x in memberships.get(rid, []) if x["team"] == team),
                None,
            )
            enc = (item or {}).get("puuid") or (mappings.get(side) or {}).get(rid)
            if not item and enc:
                item = next(
                    (x for x in memberships_puuid.get(enc, [])
                     if x["team"] == team),
                    None,
                )
            if not row and enc:
                row = _player_row_puuid(snap, team, enc)
            if not row:
                continue
            profile = _profile(enc) if enc else {}
            champions = _champion_stats(
                profile, info.get("start"), opponents, champ_names
            )
            entry["tournament"] = {
                **info,
                "team": team,
                "role": row.get("mainRole") or (item or {}).get("role"),
                "games": row.get("games") or 0,
                "wins": row.get("wins") or 0,
                "losses": row.get("losses") or 0,
                "winPct": row.get("winPct"),
                "kda": row.get("kda"),
                "avgKills": row.get("avgKills"),
                "avgDeaths": row.get("avgDeaths"),
                "avgAssists": row.get("avgAssists"),
                "csPerMin": row.get("csPerMin"),
                "killParticipation": row.get("killParticipation"),
                "avgDamage": row.get("avgDamage"),
                "dmgPerMin": row.get("dmgPerMin"),
                "avgGold": row.get("avgGold"),
                "avgVision": row.get("avgVision"),
                "firstBloodPct": row.get("firstBloodPct"),
                "champions": champions,
                "teamStats": {
                    **team_row,
                    "standing": standing,
                },
            }
