"""Per-match player stats for the hover overlay.

Why this is a separate process:

  The relay is deliberately dumb: it accepts and serves the roster. Riot calls
  are slow, rate-limited and cached per match, so they live here. This service
  watches the relay's roster, and when a new match appears it warms a cache for
  all ten players once. Hover requests then read memory and never wait on Riot.

  Public surface (proxied by Apache under https://<relay-host>/stats/):
    GET /stats/health
    GET /stats/match
    GET /stats/player?riotId=Name%23TAG

Environment:
    RIOT_API_KEY       required, server-side only
    RIOT_PLATFORM      default na1
    RIOT_REGION        default americas
    RELAY_STATE_URL    default http://127.0.0.1:38040/api/state?channel=default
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
RELAY_STATE_URL = os.environ.get(
    "RELAY_STATE_URL", "http://127.0.0.1:38040/api/state?channel=default"
)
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

# Kept small on purpose: one match snapshot, replaced atomically.
LOCK = threading.Lock()
STORE: dict = {
    "match": None,          # fingerprint
    "players": {},          # riotId -> stats dict
    "warming": False,
    "retried": False,       # one retry pass after a failed lookup
    "lastWarm": 0.0,
    "warmAt": 0.0,          # when the roster warm itself finished
    "updated": 0.0,
    "error": None,
    "gameTime": None,
    "roster": [],
}

_DD_LOCK = threading.Lock()
_DD_CACHE: dict = {"at": 0.0, "by_name": {}, "by_key": {}}
_MATCH_CACHE: dict = {}
_MATCH_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #

def _get_json(url: str, retries: int = 1):
    """Return parsed JSON, or None on 404. Raises on other failures."""
    req = urllib.request.Request(
        url,
        headers={"X-Riot-Token": RIOT_API_KEY, "User-Agent": "TA-stats/1.0"},
    )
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


def _fetch_match(match_id: str, puuid: str) -> dict | None:
    cache_key = f"{match_id}:{puuid}"
    with _MATCH_LOCK:
        if cache_key in _MATCH_CACHE:
            return _MATCH_CACHE[cache_key]
    try:
        match = _get_json(f"{REGION_BASE}/lol/match/v5/matches/{match_id}")
    except Exception as exc:  # noqa: BLE001 - one bad match must not kill the warm
        log(f"! match {match_id} failed: {type(exc).__name__}")
        return None
    summary = _match_summary(match, puuid) if match else None
    with _MATCH_LOCK:
        _MATCH_CACHE[cache_key] = summary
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


def _player_stats(riot_id: str, champion_id: int | None) -> dict:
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
        rows = [r for r in pool.map(lambda mid: _fetch_match(mid, puuid), match_ids) if r]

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


def _publish_season(riot_id: str, signature: str, season: dict) -> bool:
    with LOCK:
        if STORE["match"] != signature:
            return False
        player = STORE["players"].get(riot_id)
        if not player:
            return False
        player["season"] = season
        STORE["updated"] = time.time()
    return True


def _load_season(riot_id: str, puuid: str, champion_id: int | None,
                 signature: str, ranked_games: int) -> None:
    started = time.time()
    agg = SeasonAgg(champion_id)
    if ranked_games <= 0:
        _publish_season(riot_id, signature, agg.summary(False, 0, 0))
        return

    try:
        ids = _ranked_ids(puuid, SEASON_MAX_GAMES)
    except Exception as exc:  # noqa: BLE001
        log(f"! season ids {riot_id}: {type(exc).__name__}")
        _publish_season(riot_id, signature, {
            "loading": False, "loaded": 0, "total": 0,
            "error": type(exc).__name__,
        })
        return

    try:
        _, by_key = champion_maps()
    except Exception:
        by_key = {}

    year = datetime.now(timezone.utc).year
    _publish_season(riot_id, signature, agg.summary(True, 0, None))

    loaded = 0
    try:
        for index, match_id in enumerate(ids):
            with LOCK:
                if STORE["match"] != signature:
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
                    riot_id, signature, agg.summary(True, loaded, None)
                ):
                    return
    except Exception as exc:  # noqa: BLE001
        log(f"! season {riot_id} failed: {type(exc).__name__}")
        _publish_season(riot_id, signature, {
            "loading": False, "loaded": loaded, "total": loaded,
            "games": agg.games, "wins": agg.wins,
            "losses": agg.games - agg.wins, "error": type(exc).__name__,
        })
        return

    _publish_season(riot_id, signature, agg.summary(False, loaded, loaded))
    log(f"season {riot_id}: {agg.games} ranked games in {time.time() - started:.1f}s")


# --------------------------------------------------------------------------- #
# Match watcher: warm once per match
# --------------------------------------------------------------------------- #

def log(message: str) -> None:
    sys.stderr.write(f"  {message}\n")
    sys.stderr.flush()


def _relay_state() -> dict | None:
    try:
        req = urllib.request.Request(RELAY_STATE_URL, headers={"User-Agent": "TA-stats/1.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _signature(players: list) -> str:
    key = sorted(f"{p.get('displayName')}|{p.get('championName')}" for p in players)
    return hashlib.sha1("\n".join(key).encode("utf-8")).hexdigest()[:16]


def _warm(roster: list, signature: str, retry: bool = False) -> None:
    try:
        by_name, by_key = champion_maps()
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            STORE["warming"] = False
            STORE["error"] = f"ddragon: {type(exc).__name__}"
        log(f"! ddragon failed: {type(exc).__name__}")
        return

    champ_names = {
        key: value.get("name")
        for key, value in by_name.items()
        if value.get("name")
    }
    for entry in by_key.values():
        if entry.get("id") and entry.get("name"):
            champ_names[entry["id"].lower()] = entry["name"]

    def one(player: dict) -> tuple[str, dict]:
        riot_id = player["displayName"]
        champ = by_name.get(_norm(player.get("championName") or "")) or {}
        try:
            return riot_id, _player_stats(riot_id, champ.get("key"))
        except Exception as exc:  # noqa: BLE001
            log(f"! {riot_id} failed: {type(exc).__name__}: {exc}")
            return riot_id, {"riotId": riot_id, "error": type(exc).__name__}

    started = time.time()
    with LOCK:
        STORE["lastWarm"] = started
    with _MATCH_LOCK:
        _MATCH_CACHE.clear()
    try:
        with ThreadPoolExecutor(max_workers=PLAYER_WORKERS) as pool:
            results = list(pool.map(one, roster))
    except Exception as exc:  # noqa: BLE001
        with LOCK:
            STORE["warming"] = False
            STORE["error"] = f"warm: {type(exc).__name__}"
        log(f"! warm failed: {exc}")
        return

    with LOCK:
        existing = dict(STORE["players"]) if retry else {}
    existing.update(dict(results))
    try:
        tournament.attach(existing, roster, champ_names)
    except Exception as exc:  # noqa: BLE001
        log(f"! tournament stats skipped: {type(exc).__name__}")
    with LOCK:
        STORE.update(
            {
                "match": signature,
                "players": existing,
                "warming": False,
                "retried": retry or STORE["retried"],
                "warmAt": time.time(),
                "updated": time.time(),
                "error": None,
                "roster": roster if not retry else STORE["roster"],
            }
        )
    for riot_id, entry in existing.items():
        if (entry.get("puuid") and not entry.get("error")
                and entry.get("season") is None and entry.get("rankedGames")):
            threading.Thread(
                target=_load_season,
                args=(
                    riot_id, entry["puuid"], entry.get("championId"),
                    signature, entry.get("rankedGames", 0),
                ),
                daemon=True,
            ).start()
    log(
        f"{'retried' if retry else 'warmed'} {len(results)} players "
        f"in {time.time() - started:.1f}s"
    )


def watcher() -> None:
    pending_sig = None
    pending_count = 0
    while True:
        try:
            state = _relay_state()
            if state and state.get("connected"):
                players = (state.get("blue") or []) + (state.get("red") or [])
                if len(players) == 10:
                    signature = _signature(players)
                    game_time = state.get("gameTimeSeconds") or 0
                    with LOCK:
                        same = STORE["match"] == signature
                        reset = (
                            STORE["gameTime"] is not None
                            and game_time < (STORE["gameTime"] - 30)
                        )
                        warming = STORE["warming"]
                        STORE["gameTime"] = game_time
                    if (not same or reset) and not warming:
                        # Debounce: the first polls of a game can briefly
                        # disagree (a name or champion not yet populated), and
                        # re-warming ten players on a transient wastes calls.
                        if pending_sig == signature:
                            pending_count += 1
                        else:
                            pending_sig = signature
                            pending_count = 1
                        if pending_count >= 2 and (time.time() - STORE["lastWarm"] > 20):
                            pending_count = 0
                            with LOCK:
                                STORE["warming"] = True
                                STORE["retried"] = False
                                STORE["error"] = None
                            if reset:
                                with _MATCH_LOCK:
                                    _MATCH_CACHE.clear()
                            log(f"new match {signature}; warming")
                            threading.Thread(
                                target=_warm, args=(players, signature), daemon=True
                            ).start()
                    elif same and not warming and not STORE["retried"]:
                        # One automatic retry, 60 s after the first attempt, for
                        # any player whose account lookup failed.
                        failed = [
                            p for p in players
                            if (STORE["players"].get(p["displayName"]) or {}).get("error")
                        ]
                        if failed and (time.time() - STORE["warmAt"]) >= 60:
                            with LOCK:
                                STORE["warming"] = True
                            log(f"retrying {len(failed)} unresolved players")
                            threading.Thread(
                                target=_warm, args=(failed, signature, True), daemon=True
                            ).start()
                    else:
                        pending_sig = signature
                        pending_count = 0
            # Deliberately keep the last gameTime when the relay goes
            # disconnected: the next game starts near zero, which trips the
            # reset check above even if the same ten players and champions
            # happen to line up again.
        except Exception as exc:  # noqa: BLE001
            log(f"! watcher: {type(exc).__name__}: {exc}")
        time.sleep(5)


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

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        query = urllib.parse.parse_qs(parsed.query)

        if path == "/stats/health":
            with LOCK:
                return self._send(
                    200,
                    {
                        "ok": True,
                        "match": STORE["match"],
                        "warming": STORE["warming"],
                        "players": len(STORE["players"]),
                        "seasonsLoading": sum(
                            1 for p in STORE["players"].values()
                            if (p.get("season") or {}).get("loading")
                        ),
                        "updated": STORE["updated"],
                        "error": STORE["error"],
                    },
                )

        if path == "/stats/match":
            with LOCK:
                return self._send(
                    200,
                    {
                        "match": STORE["match"],
                        "warming": STORE["warming"],
                        "updated": STORE["updated"],
                        "players": list(STORE["players"].values()),
                    },
                )

        if path == "/stats/player":
            riot_id = (query.get("riotId") or [""])[0]
            if not riot_id:
                return self._send(400, {"error": "riotId required"})
            with LOCK:
                player = STORE["players"].get(riot_id)
                warming = STORE["warming"]
                has_match = bool(STORE["match"])
            if player:
                return self._send(200, player)
            if warming or has_match:
                return self._send(202, {"status": "loading", "riotId": riot_id})
            return self._send(404, {"error": "no match"})

        if path == "/stats/teams":
            with LOCK:
                roster = list(STORE["roster"] or [])
                players = dict(STORE["players"])
                warming = STORE["warming"]
            if not roster or not players:
                return self._send(202, {"status": "loading", "teams": {}})
            try:
                teams = tournament.team_payloads(roster, players)
            except Exception:  # noqa: BLE001
                teams = {}
            if not teams and warming:
                return self._send(202, {"status": "loading", "teams": {}})
            return self._send(200, {"ok": True, "teams": teams})

        if path == "/stats/icon":
            team = (query.get("team") or [""])[0]
            data = tournament.icon(team) if team else None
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
                data = {"team1": team1, "team2": team2, "series": []}
            return self._send(200, {"ok": True, **data})

        if path == "/stats/h2h-match":
            match_id = (query.get("matchId") or [""])[0]
            tid = (query.get("tid") or [""])[0]
            team1 = (query.get("team1") or [""])[0]
            team2 = (query.get("team2") or [""])[0]
            date = (query.get("date") or [None])[0]
            score = (query.get("score") or [None])[0]
            if not match_id or not tid or not team1 or not team2:
                return self._send(400, {"error": "matchId, tid, team1 and team2 required"})
            try:
                data = tournament.match_detail(
                    match_id, tid, team1, team2, date, score
                )
            except Exception:  # noqa: BLE001
                data = None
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


def main() -> None:
    if not RIOT_API_KEY:
        raise SystemExit("RIOT_API_KEY is not set")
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
