"""Per-match player stats for the hover overlay.

Why this is a separate process:

  The relay is deliberately dumb: it accepts and serves the roster. Riot calls
  are slow, rate-limited and cached per match, so they live here. This service
  watches the relay's roster on every channel, and when a new match appears it
  warms that channel's cache for all ten players once. Hover requests then read
  memory and never wait on Riot.

  Public surface (proxied by Apache under https://<relay-host>/stats/):
    GET /stats/health
    GET /stats/match?channel=<name>
    GET /stats/player?channel=<name>&riotId=Name%23TAG
    GET /stats/teams?channel=<name>
  The Twitch extension sends broadcaster=<Twitch id> instead of channel.

Environment:
    RIOT_API_KEY       required, server-side only
    RIOT_PLATFORM      default na1
    RIOT_REGION        default americas
    RELAY_URL          default http://127.0.0.1:38040
    TA_HUB_CHANNELS_URL  default http://127.0.0.1:38060/hub/channels
    TA_BROADCASTERS    Twitch broadcaster ids and their channels: <id>:<channel>,...
                       (the same value as the relay's)
    TA_EXTRA_TOURNAMENTS  older tournaments to keep looking at, by id: <id>,<id>
    STATS_HOST         default 127.0.0.1
    STATS_PORT         default 38041
    MATCH_SAMPLE       default 20 recent Summoner's Rift games per player
"""

from __future__ import annotations

import hashlib
import http.server
import json
import os
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import tournament

RIOT_API_KEY = os.environ.get("RIOT_API_KEY", "").strip()
PLATFORM = os.environ.get("RIOT_PLATFORM", "na1")
REGION = os.environ.get("RIOT_REGION", "americas")
RELAY_URL = os.environ.get("RELAY_URL", "http://127.0.0.1:38040").rstrip("/")
HUB_CHANNELS_URL = os.environ.get(
    "TA_HUB_CHANNELS_URL", "http://127.0.0.1:38060/hub/channels"
)
CHANNELS_EVERY = 300.0
CHANNELS_RETRY = 10.0  # until the first good answer: without a list nothing is served
HOST = os.environ.get("STATS_HOST", "127.0.0.1")
PORT = int(os.environ.get("STATS_PORT", "38041"))
MATCH_SAMPLE = int(os.environ.get("MATCH_SAMPLE", "20"))
SEASON_MAX_GAMES = int(os.environ.get("SEASON_MAX_GAMES", "3000"))
# Riot app limits observed: 500 / 10 s and 30,000 / 600 s. The key is shared
# with ModBot, so stay below the ceiling: 420 / 10 s = 25,200 / 600 s, leaving
# headroom for the bot. A normal match empties in under a minute; ten extreme
# 2,300-game players would take ~9 minutes.
RATE_CALLS = int(os.environ.get("RIOT_RATE_CALLS", "420"))
RATE_WINDOW = float(os.environ.get("RIOT_RATE_WINDOW", "10"))

PLATFORM_BASE = f"https://{PLATFORM}.api.riotgames.com"
REGION_BASE = f"https://{REGION}.api.riotgames.com"

# Summoner's Rift queues only. Remakes are filtered separately.
SR_QUEUES = {400, 420, 430, 440}

HTTP_TIMEOUT = 15
MATCH_WORKERS = 6
ATTACH_TRIES = 5
TEAMS_TTL = 10.0
PLAYER_WORKERS = 3


class RateLimiter:
    """Sliding-window limiter shared by every Riot call in this process."""

    def __init__(self, calls: int, window: float) -> None:
        self.calls = calls
        self.window = window
        self._times: deque[float] = deque()
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.time()
                while self._times and self._times[0] <= now - self.window:
                    self._times.popleft()
                if len(self._times) < self.calls:
                    self._times.append(now)
                    return
                wait = self._times[0] + self.window - now
            time.sleep(max(0.01, wait))


LIMITER = RateLimiter(RATE_CALLS, RATE_WINDOW)

class Live:
    """One channel's match and everything warmed for it. Channels share nothing but the
    rate limiter and the champion names."""

    def __init__(self, channel: str) -> None:
        self.channel = channel
        self.lock = threading.Lock()
        # Kept small on purpose: one match snapshot, replaced atomically.
        self.store: dict = {
            "match": None,          # fingerprint
            "players": {},          # riotId -> stats dict
            "warming": False,
            "retried": False,       # one retry pass after a failed lookup
            "lastWarm": 0.0,
            "warmAt": 0.0,          # when the roster warm itself finished
            "attaches": 0,          # further tries for a side without a tournament team
            "attachedAt": 0.0,
            "updated": 0.0,
            "error": None,
            "gameTime": None,
            "roster": [],
        }
        self.match_cache: dict = {}
        self.pending_sig: str | None = None
        self.pending_count = 0
        # The team cards everybody on this channel gets; one thread at a time makes them.
        self.teams_lock = threading.Lock()
        self.teams: tuple | None = None  # (made at, roster, cards)


_DD_LOCK = threading.Lock()
_DD_CACHE: dict = {"at": 0.0, "by_name": {}, "by_key": {}}


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

def _get_json(url: str, retries: int = 1):
    """Return parsed JSON, or None on 404. Raises on other failures."""
    headers = {"User-Agent": "TA-stats/1.0"}
    if url.startswith((PLATFORM_BASE + "/", REGION_BASE + "/")):
        headers["X-Riot-Token"] = RIOT_API_KEY  # for Riot's API only
    req = urllib.request.Request(url, headers=headers)
    for attempt in range(retries + 1):
        LIMITER.acquire()
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code == 429 and attempt < retries:
                wait = float(exc.headers.get("Retry-After") or 2)
                time.sleep(min(wait, 10))
                continue
            raise
        except Exception:
            if attempt < retries:
                time.sleep(1)
                continue
            raise
    return None


def _norm(name: str) -> str:
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


def _riot_id_parts(riot_id: str) -> tuple[str, str]:
    if "#" not in riot_id:
        return riot_id, ""
    game_name, tag = riot_id.rsplit("#", 1)
    return game_name, tag


# --------------------------------------------------------------------------- #
# Data Dragon: display name -> numeric champion key, and back
# --------------------------------------------------------------------------- #

def champion_maps() -> tuple[dict, dict]:
    with _DD_LOCK:
        if _DD_CACHE["by_name"] and time.time() - _DD_CACHE["at"] < 12 * 3600:
            return _DD_CACHE["by_name"], _DD_CACHE["by_key"]

        versions = _get_json("https://ddragon.leagueoflegends.com/api/versions.json")
        version = versions[0]
        data = _get_json(
            f"https://ddragon.leagueoflegends.com/cdn/{version}/data/en_US/champion.json"
        )["data"]

        by_name = {}
        by_key = {}
        for champ in data.values():
            entry = {"id": champ["id"], "name": champ["name"], "key": int(champ["key"])}
            by_name[_norm(champ["name"])] = entry
            by_key[entry["key"]] = entry

        _DD_CACHE.update({"at": time.time(), "by_name": by_name, "by_key": by_key})
        return by_name, by_key


# --------------------------------------------------------------------------- #
# Riot data
# --------------------------------------------------------------------------- #

def _ranked_summary(entries: list) -> dict:
    out = {"solo": None, "flex": None}
    for entry in entries or []:
        queue = entry.get("queueType")
        if queue not in ("RANKED_SOLO_5x5", "RANKED_FLEX_SR"):
            continue
        games = (entry.get("wins") or 0) + (entry.get("losses") or 0)
        summary = {
            "queue": queue,
            "tier": entry.get("tier"),
            "rank": entry.get("rank"),
            "lp": entry.get("leaguePoints"),
            "wins": entry.get("wins"),
            "losses": entry.get("losses"),
            "games": games,
            "winRate": round((entry.get("wins") or 0) / games, 3) if games else None,
            "hotStreak": bool(entry.get("hotStreak")),
        }
        out["solo" if queue == "RANKED_SOLO_5x5" else "flex"] = summary
    return out


def _match_summary(match: dict, puuid: str) -> dict | None:
    info = match.get("info") or {}
    if info.get("gameDuration", 0) < 300:
        return None
    if info.get("queueId") not in SR_QUEUES:
        return None

    me = None
    participants = info.get("participants") or []
    for p in participants:
        if p.get("puuid") == puuid:
            me = p
            break
    if not me:
        return None

    team_kills = sum(
        p.get("kills", 0) for p in participants if p.get("teamId") == me.get("teamId")
    )
    duration_min = max(info.get("gameDuration", 0) / 60.0, 1.0)
    cs = (me.get("totalMinionsKilled") or 0) + (me.get("neutralMinionsKilled") or 0)

    return {
        "matchId": match.get("metadata", {}).get("matchId"),
        "championId": me.get("championId"),
        "championName": me.get("championName"),
        "win": bool(me.get("win")),
        "kills": me.get("kills", 0),
        "deaths": me.get("deaths", 0),
        "assists": me.get("assists", 0),
        "cs": cs,
        "csPerMin": round(cs / duration_min, 2),
        "goldPerMin": round((me.get("goldEarned") or 0) / duration_min, 1),
        "damagePerMin": round((me.get("totalDamageDealtToChampions") or 0) / duration_min, 1),
        "totalDamage": me.get("totalDamageDealtToChampions") or 0,
        "visionScore": me.get("visionScore", 0),
        "killParticipation": round(
            (me.get("kills", 0) + me.get("assists", 0)) / team_kills
            if team_kills
            else 0.0,
            3,
        ),
        "queueId": info.get("queueId"),
        "durationSec": info.get("gameDuration", 0),
        "playedAt": info.get("gameCreation", 0),
    }


def _fetch_match(live: Live, match_id: str, puuid: str) -> dict | None:
    cache_key = f"{match_id}:{puuid}"
    with live.lock:
        if cache_key in live.match_cache:
            return live.match_cache[cache_key]
    try:
        match = _get_json(f"{REGION_BASE}/lol/match/v5/matches/{match_id}")
    except Exception as exc:  # noqa: BLE001 - one bad match must not kill the warm
        log(f"! {live.channel}: match {match_id} failed: {type(exc).__name__}")
        return None
    summary = _match_summary(match, puuid) if match else None
    with live.lock:
        live.match_cache[cache_key] = summary
    return summary


def _aggregate(rows: list) -> dict:
    games = len(rows)
    if not games:
        return {"games": 0, "wins": 0, "losses": 0, "winRate": None}
    wins = sum(1 for r in rows if r["win"])
    kills = sum(r["kills"] for r in rows)
    deaths = sum(r["deaths"] for r in rows)
    assists = sum(r["assists"] for r in rows)
    return {
        "games": games,
        "wins": wins,
        "losses": games - wins,
        "winRate": round(wins / games, 3),
        "kda": round((kills + assists) / max(deaths, 1), 2),
        "kills": round(kills / games, 1),
        "deaths": round(deaths / games, 1),
        "assists": round(assists / games, 1),
        "csPerMin": round(sum(r["csPerMin"] for r in rows) / games, 2),
        "goldPerMin": round(sum(r["goldPerMin"] for r in rows) / games, 1),
        "damagePerMin": round(sum(r["damagePerMin"] for r in rows) / games, 1),
        "killParticipation": round(sum(r["killParticipation"] for r in rows) / games, 3),
    }


def _player_stats(live: Live, riot_id: str, champion_id: int | None) -> dict:
    game_name, tag = _riot_id_parts(riot_id)
    account = _get_json(
        f"{REGION_BASE}/riot/account/v1/accounts/by-riot-id/"
        f"{urllib.parse.quote(game_name)}/{urllib.parse.quote(tag)}"
    )
    if not account:
        return {"riotId": riot_id, "error": "account not found"}
    puuid = account["puuid"]

    try:
        entries = _get_json(f"{PLATFORM_BASE}/lol/league/v4/entries/by-puuid/{puuid}") or []
    except Exception:
        entries = []

    mastery = None
    if champion_id:
        try:
            m = _get_json(
                f"{PLATFORM_BASE}/lol/champion-mastery/v4/champion-masteries/"
                f"by-puuid/{puuid}/by-champion/{champion_id}"
            )
            if m:
                mastery = {
                    "level": m.get("championLevel"),
                    "points": m.get("championPoints"),
                    "lastPlayTime": m.get("lastPlayTime"),
                }
        except Exception:
            pass

    try:
        match_ids = _get_json(
            f"{REGION_BASE}/lol/match/v5/matches/by-puuid/{puuid}/ids"
            f"?start=0&count={MATCH_SAMPLE}"
        ) or []
    except Exception:
        match_ids = []

    with ThreadPoolExecutor(max_workers=MATCH_WORKERS) as pool:
        rows = [r for r in pool.map(
            lambda mid: _fetch_match(live, mid, puuid), match_ids) if r]

    rows.sort(key=lambda r: r.get("playedAt") or 0, reverse=True)
    _, by_key = champion_maps()
    for row in rows:
        champ = by_key.get(row["championId"]) or {}
        row["championName"] = champ.get("name") or row.get("championName")

    recent = rows[:10]
    on_champion = [r for r in rows if r["championId"] == champion_id] if champion_id else []

    ranked_rows = [r for r in rows if r["queueId"] == 420]
    ranked_recent = ranked_rows[:10]
    ranked_champion = (
        [r for r in ranked_rows if r["championId"] == champion_id] if champion_id else []
    )

    ranked = _ranked_summary(entries)
    solo = ranked.get("solo") or {}
    ranked_games = (solo.get("wins") or 0) + (solo.get("losses") or 0)

    return {
        "riotId": riot_id,
        "puuid": puuid,
        "championId": champion_id,
        "ranked": ranked,
        "rankedGames": ranked_games,
        "mastery": mastery,
        "recent": _aggregate(recent),
        "recentGames": recent,
        "recentForm": [("W" if r["win"] else "L") for r in recent],
        "champion": _aggregate(on_champion),
        "championGames": on_champion,
        "rankedRecent": _aggregate(ranked_recent),
        "rankedChampion": _aggregate(ranked_champion),
        "rankedChampionGames": ranked_champion,
        "rankedForm": [("W" if r["win"] else "L") for r in ranked_recent],
        "rankedSample": len(ranked_rows),
        "sample": len(rows),
        "updated": time.time(),
    }


# --------------------------------------------------------------------------- #
# Season loader: fills ranked history for the current match only
# --------------------------------------------------------------------------- #

class SeasonAgg:
    """Accumulates ranked-solo season stats without retaining every match."""

    def __init__(self, champion_id: int | None) -> None:
        self.champion_id = champion_id
        self.games = 0
        self.wins = 0
        self.kills = 0
        self.deaths = 0
        self.assists = 0
        self.cs = 0
        self.minutes = 0.0
        self.damage = 0.0
        self.kp = 0.0
        self.recent: list = []
        self.form: list = []
        self.streak_type: str | None = None
        self.streak_count = 0
        self.best_win_streak = 0
        self.worst_loss_streak = 0
        self.champ_games = 0
        self.champ_wins = 0
        self.champ_kills = 0
        self.champ_deaths = 0
        self.champ_assists = 0
        self.champ_cs = 0
        self.champ_minutes = 0.0
        self.champ_damage = 0.0
        self.champ_kp = 0.0
        self.champ_rows: list = []
        self.champ_recent: list = []
        self.champ_form: list = []
        self.champions: dict = {}
        self.months: dict = {}
        self.season_start: int | None = None
        self.season_end: int | None = None

    def add(self, row: dict, name: str | None = None) -> None:
        self.games += 1
        self.wins += 1 if row["win"] else 0
        self.kills += row["kills"]
        self.deaths += row["deaths"]
        self.assists += row["assists"]
        self.cs += row["cs"]
        self.minutes += row["durationSec"] / 60.0
        self.damage += row["damagePerMin"]
        self.kp += row["killParticipation"]
        if len(self.recent) < 10:
            self.recent.append(row)
            self.form.append("W" if row["win"] else "L")

        result = "W" if row["win"] else "L"
        if result == self.streak_type:
            self.streak_count += 1
        else:
            self.streak_type = result
            self.streak_count = 1
        if result == "W":
            self.best_win_streak = max(self.best_win_streak, self.streak_count)
        else:
            self.worst_loss_streak = max(self.worst_loss_streak, self.streak_count)

        played = row.get("playedAt") or 0
        if played:
            if self.season_start is None or played < self.season_start:
                self.season_start = played
            if self.season_end is None or played > self.season_end:
                self.season_end = played
            month = datetime.fromtimestamp(
                played / 1000.0, tz=timezone.utc
            ).strftime("%Y-%m")
            m = self.months.setdefault(month, {"month": month, "games": 0, "wins": 0})
            m["games"] += 1
            m["wins"] += 1 if row["win"] else 0

        cid = row["championId"]
        c = self.champions.setdefault(cid, {
            "championId": cid, "name": name or row.get("championName") or str(cid),
            "games": 0, "wins": 0, "kills": 0, "deaths": 0, "assists": 0,
            "cs": 0, "minutes": 0.0, "damage": 0.0, "kp": 0.0,
        })
        c["games"] += 1
        c["wins"] += 1 if row["win"] else 0
        c["kills"] += row["kills"]
        c["deaths"] += row["deaths"]
        c["assists"] += row["assists"]
        c["cs"] += row["cs"]
        c["minutes"] += row["durationSec"] / 60.0
        c["damage"] += row["damagePerMin"]
        c["kp"] += row["killParticipation"]
        if name:
            c["name"] = name

        if self.champion_id and row["championId"] == self.champion_id:
            self.champ_games += 1
            self.champ_wins += 1 if row["win"] else 0
            self.champ_kills += row["kills"]
            self.champ_deaths += row["deaths"]
            self.champ_assists += row["assists"]
            self.champ_cs += row["cs"]
            self.champ_minutes += row["durationSec"] / 60.0
            self.champ_damage += row["damagePerMin"]
            self.champ_kp += row["killParticipation"]
            if len(self.champ_rows) < 10:
                self.champ_rows.append(row)
            if len(self.champ_recent) < 10:
                self.champ_recent.append(row)
                self.champ_form.append("W" if row["win"] else "L")

    @staticmethod
    def _line(games, wins, kills, deaths, assists, cs, minutes, damage, kp) -> dict:
        if not games:
            return {"games": 0, "wins": 0, "losses": 0, "winRate": None}
        return {
            "games": games,
            "wins": wins,
            "losses": games - wins,
            "winRate": round(wins / games, 3),
            "kda": round((kills + assists) / max(deaths, 1), 2),
            "csPerMin": round(cs / minutes, 2) if minutes else None,
            "damagePerMin": round(damage / games, 1),
            "killParticipation": round(kp / games, 3),
        }

    def summary(self, loading: bool, loaded: int, total: int | None) -> dict:
        champ_list = []
        for c in self.champions.values():
            if not c["games"]:
                continue
            champ_list.append({
                "championId": c["championId"],
                "name": c.get("name") or str(c["championId"]),
                "games": c["games"],
                "wins": c["wins"],
                "losses": c["games"] - c["wins"],
                "winRate": round(c["wins"] / c["games"], 3),
                "kda": round((c["kills"] + c["assists"]) / max(c["deaths"], 1), 2),
                "csPerMin": round(c["cs"] / c["minutes"], 2) if c["minutes"] else None,
                "damagePerMin": round(c["damage"] / c["games"], 1),
                "killParticipation": round(c["kp"] / c["games"], 3),
            })
        champ_list.sort(key=lambda x: (-x["games"], -x["wins"]))

        months = sorted(self.months.values(), key=lambda m: m["month"])
        season_start = (
            datetime.fromtimestamp(self.season_start / 1000.0, tz=timezone.utc)
            .strftime("%Y-%m-%d") if self.season_start else None
        )
        season_end = (
            datetime.fromtimestamp(self.season_end / 1000.0, tz=timezone.utc)
            .strftime("%Y-%m-%d") if self.season_end else None
        )

        return {
            "loading": loading,
            "loaded": loaded,
            "total": total,
            "games": self.games,
            "wins": self.wins,
            "losses": self.games - self.wins,
            "winRate": round(self.wins / self.games, 3) if self.games else None,
            "kda": round((self.kills + self.assists) / max(self.deaths, 1), 2),
            "csPerMin": round(self.cs / self.minutes, 2) if self.minutes else None,
            "damagePerMin": round(self.damage / self.games, 1) if self.games else None,
            "killParticipation": round(self.kp / self.games, 3) if self.games else None,
            "recent": _aggregate(self.recent),
            "champRecent": _aggregate(self.champ_recent),
            "champion": self._line(
                self.champ_games, self.champ_wins, self.champ_kills,
                self.champ_deaths, self.champ_assists, self.champ_cs,
                self.champ_minutes, self.champ_damage, self.champ_kp,
            ),
            "championGames": self.champ_rows,
            "form": self.form,
            "champForm": self.champ_form,
            "champions": champ_list,
            "months": months,
            "seasonStart": season_start,
            "seasonEnd": season_end,
            "streak": {
                "type": self.streak_type,
                "count": self.streak_count,
                "bestWin": self.best_win_streak,
                "worstLoss": self.worst_loss_streak,
            },
            "avgMinutes": round(self.minutes / self.games, 1) if self.games else None,
        }


def _ranked_ids(puuid: str, want: int) -> list:
    ids: list = []
    start = 0
    while len(ids) < want:
        batch = _get_json(
            f"{REGION_BASE}/lol/match/v5/matches/by-puuid/{puuid}/ids"
            f"?queue=420&start={start}&count=100"
        ) or []
        ids.extend(batch)
        if len(batch) < 100:
            break
        start += 100
    return ids[:want]


def _publish_season(live: Live, riot_id: str, signature: str, season: dict) -> bool:
    with live.lock:
        if live.store["match"] != signature:
            return False
        player = live.store["players"].get(riot_id)
        if not player:
            return False
        player["season"] = season
        live.store["updated"] = time.time()
    return True


def _load_season(live: Live, riot_id: str, puuid: str, champion_id: int | None,
                 signature: str, ranked_games: int) -> None:
    started = time.time()
    agg = SeasonAgg(champion_id)
    if ranked_games <= 0:
        _publish_season(live, riot_id, signature, agg.summary(False, 0, 0))
        return

    try:
        ids = _ranked_ids(puuid, SEASON_MAX_GAMES)
    except Exception as exc:  # noqa: BLE001
        log(f"! {live.channel}: season ids {riot_id}: {type(exc).__name__}")
        _publish_season(live, riot_id, signature, {
            "loading": False, "loaded": 0, "total": 0,
            "error": type(exc).__name__,
        })
        return

    try:
        _, by_key = champion_maps()
    except Exception:
        by_key = {}

    year = datetime.now(timezone.utc).year
    _publish_season(live, riot_id, signature, agg.summary(True, 0, None))

    loaded = 0
    try:
        for index, match_id in enumerate(ids):
            with live.lock:
                if live.store["match"] != signature:
                    return
            try:
                match = _get_json(f"{REGION_BASE}/lol/match/v5/matches/{match_id}")
            except Exception:  # noqa: BLE001
                match = None
            if match:
                row = _match_summary(match, puuid)
                if row:
                    played = row.get("playedAt") or 0
                    if played and datetime.fromtimestamp(
                        played / 1000.0, tz=timezone.utc
                    ).year < year:
                        break
                    champ = by_key.get(row["championId"]) or {}
                    agg.add(row, champ.get("name"))
            loaded = index + 1
            if index % 5 == 0:
                if not _publish_season(
                    live, riot_id, signature, agg.summary(True, loaded, None)
                ):
                    return
    except Exception as exc:  # noqa: BLE001
        log(f"! {live.channel}: season {riot_id} failed: {type(exc).__name__}")
        _publish_season(live, riot_id, signature, {
            "loading": False, "loaded": loaded, "total": loaded,
            "games": agg.games, "wins": agg.wins,
            "losses": agg.games - agg.wins, "error": type(exc).__name__,
        })
        return

    _publish_season(live, riot_id, signature, agg.summary(False, loaded, loaded))
    log(f"{live.channel}: season {riot_id}: {agg.games} ranked games "
        f"in {time.time() - started:.1f}s")


# --------------------------------------------------------------------------- #
# Match watcher: warm once per match
# --------------------------------------------------------------------------- #

def log(message: str) -> None:
    sys.stderr.write(f"  {message}\n")
    sys.stderr.flush()


def _relay_state(channel: str) -> dict | None:
    url = f"{RELAY_URL}/api/state?channel={urllib.parse.quote(channel, safe='')}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "TA-stats/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _side(player: dict) -> str:
    return str(player.get("slot") or "").split("-", 1)[0]


def _signature(players: list) -> str:
    # With the side: teams that swap sides are a new match for the team cards.
    key = sorted(
        f"{_side(p)}|{p.get('displayName')}|{p.get('championName')}" for p in players
    )
    return hashlib.sha1("\n".join(key).encode("utf-8")).hexdigest()[:16]


def _champ_names() -> dict:
    by_name, by_key = champion_maps()
    names = {key: value.get("name") for key, value in by_name.items() if value.get("name")}
    for entry in by_key.values():
        if entry.get("id") and entry.get("name"):
            names[entry["id"].lower()] = entry["name"]
    return names


def _without_team(roster: list, players: dict) -> bool:
    """Whether nobody on one of the sides has tournament numbers."""
    return any(
        not any((players.get(p["displayName"]) or {}).get("tournament")
                for p in roster if _side(p) == side)
        for side in ("blue", "red")
    )


def _attach_again(live: Live, roster: list, signature: str) -> None:
    """The website may have been away for a moment when the match was read."""
    with live.lock:
        players = {name: dict(entry) for name, entry in live.store["players"].items()}
    try:
        tournament.attach(players, roster, _champ_names())
    except Exception as exc:  # noqa: BLE001
        log(f"! {live.channel}: tournament stats skipped: {type(exc).__name__}")
        return
    with live.lock:
        if live.store["match"] != signature:
            return
        for name, entry in players.items():
            if entry.get("tournament") and name in live.store["players"]:
                live.store["players"][name]["tournament"] = entry["tournament"]


def _warm(live: Live, roster: list, signature: str, retry: bool = False) -> None:
    try:
        by_name, _ = champion_maps()
        champ_names = _champ_names()
    except Exception as exc:  # noqa: BLE001
        with live.lock:
            live.store["warming"] = False
            live.store["error"] = f"ddragon: {type(exc).__name__}"
        log(f"! {live.channel}: ddragon failed: {type(exc).__name__}")
        return

    def one(player: dict) -> tuple[str, dict]:
        riot_id = player["displayName"]
        champ = by_name.get(_norm(player.get("championName") or "")) or {}
        try:
            stats = _player_stats(live, riot_id, champ.get("key"))
        except Exception as exc:  # noqa: BLE001
            log(f"! {live.channel}: {riot_id} failed: {type(exc).__name__}: {exc}")
            stats = {"riotId": riot_id, "error": type(exc).__name__}
        # The roster's own spelling, so the overlay can tell which game this is for.
        return riot_id, {**stats, "playing": player.get("championName")}

    started = time.time()
    with live.lock:
        live.store["lastWarm"] = started
        live.match_cache = {}
    try:
        with ThreadPoolExecutor(max_workers=PLAYER_WORKERS) as pool:
            results = list(pool.map(one, roster))
    except Exception as exc:  # noqa: BLE001
        with live.lock:
            live.store["warming"] = False
            live.store["error"] = f"warm: {type(exc).__name__}"
        log(f"! {live.channel}: warm failed: {exc}")
        return

    with live.lock:
        existing = dict(live.store["players"]) if retry else {}
    existing.update(dict(results))
    try:
        tournament.attach(existing, roster, champ_names)
    except Exception as exc:  # noqa: BLE001
        log(f"! {live.channel}: tournament stats skipped: {type(exc).__name__}")
    with live.lock:
        live.store.update(
            {
                "match": signature,
                "players": existing,
                "warming": False,
                "retried": retry or live.store["retried"],
                "warmAt": time.time(),
                "attachedAt": time.time(),
                "attaches": live.store["attaches"] if retry else 0,
                "updated": time.time(),
                "error": None,
                "roster": roster if not retry else live.store["roster"],
            }
        )
    for riot_id, entry in existing.items():
        if (entry.get("puuid") and not entry.get("error")
                and entry.get("season") is None and entry.get("rankedGames")):
            threading.Thread(
                target=_load_season,
                args=(
                    live, riot_id, entry["puuid"], entry.get("championId"),
                    signature, entry.get("rankedGames", 0),
                ),
                daemon=True,
            ).start()
    log(
        f"{live.channel}: {'retried' if retry else 'warmed'} {len(results)} players "
        f"in {time.time() - started:.1f}s"
    )


def _check(live: Live, state: dict | None) -> None:
    """One look at a channel's roster: starts a warm for a new match, or the one retry."""
    # Deliberately keep the last gameTime when the relay goes disconnected: the
    # next game starts near zero, which trips the reset check below even if the
    # same ten players and champions happen to line up again.
    if not state or not state.get("connected"):
        return
    players = (state.get("blue") or []) + (state.get("red") or [])
    if len(players) != 10:
        return

    store = live.store
    signature = _signature(players)
    game_time = state.get("gameTimeSeconds") or 0
    with live.lock:
        same = store["match"] == signature
        teamless = (same and not store["warming"] and store["attaches"] < ATTACH_TRIES
                    and time.time() - store["attachedAt"] >= 60
                    and _without_team(players, store["players"]))
        if teamless:
            store["attaches"] += 1
            store["attachedAt"] = time.time()
        reset = (
            store["gameTime"] is not None
            and game_time < (store["gameTime"] - 30)
        )
        warming = store["warming"]
        store["gameTime"] = game_time
    if teamless and not reset:
        threading.Thread(
            target=_attach_again, args=(live, players, signature), daemon=True
        ).start()
    if (not same or reset) and not warming:
        # Debounce: the first polls of a game can briefly disagree (a name or
        # champion not yet populated), and re-warming ten players on a
        # transient wastes calls.
        if live.pending_sig == signature:
            live.pending_count += 1
        else:
            live.pending_sig = signature
            live.pending_count = 1
        if live.pending_count >= 2 and (time.time() - store["lastWarm"] > 20):
            live.pending_count = 0
            with live.lock:
                store["warming"] = True
                store["retried"] = False
                store["error"] = None
            log(f"{live.channel}: new match {signature}; warming")
            threading.Thread(
                target=_warm, args=(live, players, signature), daemon=True
            ).start()
    elif same and not warming and not store["retried"]:
        # One automatic retry, 60 s after the first attempt, for any player
        # whose account lookup failed.
        failed = [
            p for p in players
            if (store["players"].get(p["displayName"]) or {}).get("error")
        ]
        if failed and (time.time() - store["warmAt"]) >= 60:
            with live.lock:
                store["warming"] = True
            log(f"{live.channel}: retrying {len(failed)} unresolved players")
            threading.Thread(
                target=_warm, args=(live, failed, signature, True), daemon=True
            ).start()
    else:
        live.pending_sig = signature
        live.pending_count = 0


# --------------------------------------------------------------------------- #
# Channels
# --------------------------------------------------------------------------- #

# The hub's channels. Replaced as a whole, never changed in place, so requests can read it
# without a lock.
CHANNELS: dict[str, Live] = {}
BROADCASTERS: dict[str, str] = {}  # Twitch broadcaster id -> channel


def _refresh_channels() -> bool:
    """Reads the hub's list. The last good one stays while the hub is unreachable."""
    global CHANNELS
    try:
        with urllib.request.urlopen(HUB_CHANNELS_URL, timeout=5) as resp:
            names = json.loads(resp.read().decode("utf-8"))["channels"]
        if not isinstance(names, list) or not names or not all(
            isinstance(name, str) and name for name in names
        ):
            raise ValueError("not a channel list")
    except Exception as exc:  # noqa: BLE001 - keep the list we have
        log(f"! hub channel list could not be read: {type(exc).__name__}")
        return False
    CHANNELS = {name: CHANNELS.get(name) or Live(name) for name in names}
    return True


def _parse_broadcasters(text: str) -> dict[str, str]:
    """`<id>:<channel>,<id>:<channel>`, as the relay reads it. A mistake stops the service."""
    found: dict[str, str] = {}
    for entry in filter(None, (part.strip() for part in text.split(","))):
        broadcaster, _, channel = (part.strip() for part in entry.partition(":"))
        if not (broadcaster.isascii() and broadcaster.isdigit() and channel):
            raise SystemExit(f"TA_BROADCASTERS: {entry!r} is not <broadcaster id>:<channel>")
        if broadcaster in found:
            raise SystemExit(f"TA_BROADCASTERS: {broadcaster} is there twice")
        found[broadcaster] = channel
    return found


def _watch(live: Live) -> None:
    """Follows one channel until the hub no longer lists it."""
    while CHANNELS.get(live.channel) is live:
        try:
            _check(live, _relay_state(live.channel))
        except Exception as exc:  # noqa: BLE001
            log(f"! {live.channel}: watcher: {type(exc).__name__}: {exc}")
        time.sleep(5)


def watcher() -> None:
    """Keeps the channel list fresh, with one watcher thread per channel."""
    watched: set[Live] = set()
    while True:
        _refresh_channels()
        current = set(CHANNELS.values())
        for live in current - watched:
            threading.Thread(target=_watch, args=(live,), daemon=True).start()
        watched = current
        time.sleep(CHANNELS_EVERY if CHANNELS else CHANNELS_RETRY)


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def _live(self, query: dict) -> Live | None:
        """The channel a request names, by the relay's rule, or None once it is refused."""
        if "broadcaster" in query:
            live = CHANNELS.get(BROADCASTERS.get(query["broadcaster"][0], ""))
            detail = "There is no channel for that broadcaster."
        elif query.get("channel", [""])[0]:
            live = CHANNELS.get(query["channel"][0])
            detail = "There is no such channel."
        else:
            self._send(400, {"ok": False, "error": "invalid_request",
                             "detail": "The channel parameter is missing."})
            return None
        if live is None:
            self._send(404, {"ok": False, "error": "not_found", "detail": detail})
        return live

    @staticmethod
    def _teams(live: Live, roster: list, players: dict) -> dict | None:
        """The team cards, or None while another visitor's request is still making them."""
        made = live.teams
        if made and made[1] == roster and time.time() - made[0] < TEAMS_TTL:
            return made[2]
        if not live.teams_lock.acquire(blocking=False):
            return made[2] if made and made[1] == roster else None
        try:
            teams = tournament.team_payloads(roster, players)
        except Exception:  # noqa: BLE001
            teams = {}
        finally:
            live.teams_lock.release()
        live.teams = (time.time(), roster, teams)
        return teams

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)

        if path == "/stats/health":
            channels = {}
            for name, live in CHANNELS.items():
                with live.lock:
                    channels[name] = {
                        "match": live.store["match"],
                        "warming": live.store["warming"],
                        "players": len(live.store["players"]),
                        "seasonsLoading": sum(
                            1 for p in live.store["players"].values()
                            if (p.get("season") or {}).get("loading")
                        ),
                        "updated": live.store["updated"],
                        "error": live.store["error"],
                    }
            return self._send(200, {"ok": True, "channels": channels})

        if path in ("/stats/match", "/stats/player", "/stats/teams"):
            live = self._live(query)
            if live is None:
                return None

        if path == "/stats/match":
            with live.lock:
                payload = {
                    "match": live.store["match"],
                    "warming": live.store["warming"],
                    "updated": live.store["updated"],
                    "players": [dict(p) for p in live.store["players"].values()],
                }
            # Outside the lock: a slow visitor must not hold up the channel.
            return self._send(200, payload)

        if path == "/stats/player":
            riot_id = (query.get("riotId") or [""])[0]
            if not riot_id:
                return self._send(400, {"error": "riotId required"})
            with live.lock:
                player = dict(live.store["players"].get(riot_id) or {})
                warming = live.store["warming"]
                has_match = bool(live.store["match"])
            if player:
                return self._send(200, player)
            if warming or has_match:
                return self._send(202, {"status": "loading", "riotId": riot_id})
            return self._send(404, {"error": "no match"})

        if path == "/stats/teams":
            with live.lock:
                roster = list(live.store["roster"] or [])
                players = dict(live.store["players"])
                warming = live.store["warming"]
            if not roster or not players:
                return self._send(202, {"status": "loading", "teams": {}})
            teams = self._teams(live, roster, players)
            if teams is None or (not teams and warming):
                return self._send(202, {"status": "loading", "teams": {}})
            # Whose teams these are: until a new match is warm, still the last one's.
            sides = {side: sorted(p["displayName"] for p in roster if _side(p) == side)
                     for side in ("blue", "red")}
            return self._send(200, {"ok": True, "teams": teams, "roster": sides})

        if path == "/stats/icon":
            team = (query.get("team") or [""])[0]
            try:
                data = tournament.icon(team) if tournament.knows_team(team) else None
            except Exception:  # noqa: BLE001
                data = None
            if not data:
                return self._send(404, {"error": "icon not found"})
            body, ctype = data
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=3600")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return

        if path == "/stats/h2h":
            team1 = (query.get("team1") or [""])[0]
            team2 = (query.get("team2") or [""])[0]
            if not team1 or not team2:
                return self._send(400, {"error": "team1 and team2 required"})
            try:
                data = tournament.h2h(team1, team2)
            except Exception:  # noqa: BLE001
                data = None
            if data is None:  # the page asks again at the next hover
                return self._send(503, {"error": "not available for these teams now"})
            return self._send(200, {"ok": True, **data})

        if path == "/stats/h2h-match":
            match_id = (query.get("matchId") or [""])[0]
            tid = (query.get("tid") or [""])[0]
            team1 = (query.get("team1") or [""])[0]
            team2 = (query.get("team2") or [""])[0]
            if not match_id or not tid or not team1 or not team2:
                return self._send(400, {"error": "matchId, tid, team1 and team2 required"})
            try:
                data = tournament.match_detail(match_id, team1, team2)
            except Exception:  # noqa: BLE001
                data = None
            if data is None:
                return self._send(503, {"error": "not available now"})
            return self._send(200, {"ok": True, "match": data})

        return self._send(404, {"error": "not found"})

    def log_message(self, fmt: str, *args) -> None:
        if any(p in (fmt % args) for p in ("/stats/player", "/stats/health",
                                           "/stats/teams", "/stats/icon", "/stats/h2h",
                                           "/stats/h2h-match")):
            return
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256  # a whole audience opens its cards at once


def main() -> None:
    if not RIOT_API_KEY:
        raise SystemExit("RIOT_API_KEY is not set")
    BROADCASTERS.update(_parse_broadcasters(os.environ.get("TA_BROADCASTERS", "")))
    threading.Thread(target=watcher, name="watcher", daemon=True).start()
    httpd = Server((HOST, PORT), Handler)
    log(f"listening on http://{HOST}:{PORT}  platform={PLATFORM} region={REGION}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
