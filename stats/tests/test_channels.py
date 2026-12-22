"""Every channel keeps its own match. The hub, the relay and Riot are faked by one local
server; nothing here calls the real Riot API."""

from __future__ import annotations

import http.server
import importlib.util
import json
import threading
import time
import types
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

import riot_stats
import tournament

A, B, C = "thearchiveslol", "thearchiveslol2", "thearchiveslol3"
IDS = {"101": A, "202": B, "303": "gone"}


def game(team: str, champion: str = "Ahri", seconds: float = 60) -> dict:
    players = [
        {"slot": f"{side}-{n}", "displayName": f"{team}{side}{n}#NA1", "championName": champion}
        for side in ("blue", "red") for n in range(1, 6)
    ]
    return {"connected": True, "gameTimeSeconds": seconds,
            "blue": players[:5], "red": players[5:]}


def names(team: str) -> set[str]:
    return {p["displayName"] for side in ("blue", "red") for p in game(team)[side]}


class World(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        world = self.server
        path = urllib.parse.unquote(self.path)
        if path == "/hub/channels":
            body = world.channels
        elif path.startswith("/api/state?channel="):
            body = world.relay.get(path.split("=", 1)[1])
        else:
            body = world.riot(path)
        self.send_response(200 if body is not None else 404)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())


def riot(world, path: str):
    """Riot's answers. A player's puuid is their name, so every path says whose it is."""
    with world.count:
        world.calls.append(path)
    for team, gate in world.gates.items():
        if f"/by-riot-id/{team}" in path or f"/matches/S-{team}" in path:
            assert gate.wait(10)
    if "/by-riot-id/" in path:
        name = path.split("/by-riot-id/")[1].split("/")[0]
        return None if name in world.unknown else {"puuid": name}
    if "/entries/by-puuid/" in path:
        return [{"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "I",
                 "leaguePoints": 1, "wins": world.ranked, "losses": 0}]
    if "queue=420" in path:
        return [f"S-{path.split('/by-puuid/')[1].split('/')[0]}"]
    if "/ids?" in path:
        return []
    return None


def serve(server):
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    return f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture
def world(monkeypatch):
    fake = http.server.ThreadingHTTPServer(("127.0.0.1", 0), World)
    fake.channels = {"channels": [A, B]}
    fake.relay, fake.gates, fake.calls, fake.unknown, fake.ranked = {}, {}, [], set(), 0
    fake.count = threading.Lock()
    fake.riot = lambda path: riot(fake, path)
    base = serve(fake)
    monkeypatch.setattr(riot_stats, "RELAY_URL", base)
    monkeypatch.setattr(riot_stats, "HUB_CHANNELS_URL", f"{base}/hub/channels")
    monkeypatch.setattr(riot_stats, "PLATFORM_BASE", base)
    monkeypatch.setattr(riot_stats, "REGION_BASE", base)
    monkeypatch.setattr(riot_stats, "CHANNELS", {})
    monkeypatch.setattr(riot_stats, "BROADCASTERS", IDS)
    monkeypatch.setattr(riot_stats, "LIMITER", riot_stats.RateLimiter(10000, 1))
    monkeypatch.setitem(riot_stats._DD_CACHE, "at", time.time())
    monkeypatch.setitem(riot_stats._DD_CACHE, "by_name",
                        {"ahri": {"id": "Ahri", "name": "Ahri", "key": 103}})
    monkeypatch.setattr(tournament, "attach", lambda *args: None)
    monkeypatch.setattr(tournament, "team_payloads", lambda roster, players: {
        "blue": {"of": sorted(players), "roster": [p["displayName"] for p in roster]}})
    service = riot_stats.Server(("127.0.0.1", 0), riot_stats.Handler)
    fake.stats = serve(service)
    yield fake
    for gate in fake.gates.values():
        gate.set()
    service.shutdown()
    fake.shutdown()
    service.server_close()
    fake.server_close()


def get(world, path: str) -> tuple[int, dict]:
    try:
        with urllib.request.urlopen(world.stats + path, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def look(times: int = 2) -> None:
    """What the watchers do every 5 s. A new match needs two looks."""
    for _ in range(times):
        for channel, live in riot_stats.CHANNELS.items():
            riot_stats._check(live, riot_stats._relay_state(channel))


def until(condition) -> None:
    deadline = time.time() + 10
    while not condition():
        assert time.time() < deadline, "timed out"
        time.sleep(0.005)


def players_of(world, channel: str) -> set[str]:
    return {p["riotId"] for p in get(world, f"/stats/match?channel={channel}")[1]["players"]}


def warm(world, **games) -> None:
    world.relay = {{"a": A, "b": B}[key]: state for key, state in games.items()}
    riot_stats._refresh_channels()
    look()
    until(lambda: all(riot_stats.CHANNELS[c].store["match"] for c in world.relay))


def test_two_games_warm_at_once_and_never_mix(world) -> None:
    world.gates = {"Red": threading.Event(), "Sun": threading.Event()}
    world.relay = {A: game("Red"), B: game("Sun")}
    riot_stats._refresh_channels()
    look()
    until(lambda: {p.split("/by-riot-id/")[1][:3] for p in world.calls} == {"Red", "Sun"})
    health = get(world, "/stats/health")[1]
    assert health["ok"] is True
    assert [health["channels"][c]["warming"] for c in (A, B)] == [True, True]

    world.gates["Sun"].set()  # the second game is ready first
    until(lambda: riot_stats.CHANNELS[B].store["match"])
    assert players_of(world, B) == names("Sun") and players_of(world, A) == set()
    assert get(world, f"/stats/teams?channel={A}")[0] == 202

    world.gates["Red"].set()
    until(lambda: riot_stats.CHANNELS[A].store["match"])
    for who, own, other in ((f"channel={A}", "Red", "Sun"), (f"channel={B}", "Sun", "Red"),
                            ("broadcaster=101", "Red", "Sun"), ("broadcaster=202", "Sun", "Red"),
                            (f"broadcaster=101&channel={B}", "Red", "Sun")):
        status, teams = get(world, f"/stats/teams?{who}")
        assert status == 200
        assert set(teams["teams"]["blue"]["of"]) == names(own)
        assert set(teams["teams"]["blue"]["roster"]) == names(own)
        assert get(world, f"/stats/player?{who}&riotId={own}blue1%23NA1")[0] == 200
        assert get(world, f"/stats/player?{who}&riotId={other}blue1%23NA1")[0] == 202


def test_the_same_player_on_two_channels_has_two_entries(world) -> None:
    warm(world, a=game("Red"), b=game("Red", champion="Lux"))
    a, b = (get(world, f"/stats/player?channel={c}&riotId=Redblue1%23NA1")[1] for c in (A, B))
    assert (a["championId"], b["championId"]) == (103, None)


def test_a_new_match_leaves_the_other_channel_alone(world) -> None:
    world.ranked = 1
    world.gates = {"Red": threading.Event(), "Sun": threading.Event()}
    world.gates["Red"].set()
    warm(world, a=game("Red"))
    world.relay[B] = game("Sun")  # and it stays in the middle of its warm-up
    look()
    sun = riot_stats.CHANNELS[B]
    until(lambda: any("/by-riot-id/Sun" in path for path in world.calls))
    sun.match_cache["kept"] = None

    riot_stats.CHANNELS[A].store["lastWarm"] = 0
    world.relay[A] = game("Sky")
    look()
    until(lambda: players_of(world, A) == names("Sky"))
    assert sun.store["warming"] is True and "kept" in sun.match_cache

    world.gates["Sun"].set()
    until(lambda: players_of(world, B) == names("Sun"))
    until(lambda: all(p.get("season", {}).get("loading") is False
                      for p in sun.store["players"].values()))
    assert players_of(world, A) == names("Sky")


def test_a_running_season_survives_the_other_channels_new_match(world) -> None:
    world.ranked = 1
    warm(world, a=game("Red"))
    world.gates = {"Sun": threading.Event()}
    # Sun's accounts answer; only its season games wait.
    world.riot = lambda path: ({"puuid": path.split("/by-riot-id/")[1].split("/")[0]}
                               if "/by-riot-id/Sun" in path else riot(world, path))
    world.relay[B] = game("Sun")
    look()
    sun = riot_stats.CHANNELS[B].store
    until(lambda: len(sun["players"]) == 10 and all(
        p.get("season", {}).get("loading") for p in sun["players"].values()))

    riot_stats.CHANNELS[A].store["lastWarm"] = 0
    world.relay[A] = game("Sky")
    look()
    until(lambda: players_of(world, A) == names("Sky"))
    assert get(world, "/stats/health")[1]["channels"][B]["seasonsLoading"] == 10
    world.gates["Sun"].set()
    until(lambda: all(p["season"]["loading"] is False and p["season"]["loaded"] == 1
                      for p in sun["players"].values()))


def test_an_answer_says_which_game_it_is_for(world) -> None:
    def seen() -> tuple:
        player = get(world, f"/stats/player?channel={A}&riotId=Redblue1%23NA1")[1]
        return player["playing"], get(world, f"/stats/teams?channel={A}")[1]["roster"]

    first = game("Red")
    sides = {side: sorted(p["displayName"] for p in first[side]) for side in ("blue", "red")}
    world.unknown = {"Redblue1"}  # a failed lookup says it too
    warm(world, a=first)
    assert seen() == ("Ahri", sides)

    world.gates = {"Red": threading.Event()}
    swapped = {**first, "blue": [{**p, "slot": f"blue-{n}"} for n, p in enumerate(first["red"])],
               "red": [{**p, "slot": f"red-{n}"} for n, p in enumerate(first["blue"])]}
    riot_stats.CHANNELS[A].store["lastWarm"] = 0
    world.relay[A] = swapped  # the same players and champions, on the other side
    look()
    assert riot_stats.CHANNELS[A].store["warming"] is True
    assert seen() == ("Ahri", sides)  # still the last game's
    world.gates["Red"].set()
    until(lambda: seen() == ("Ahri", {"blue": sides["red"], "red": sides["blue"]}))


def test_a_retry_touches_only_its_own_channel(world) -> None:
    world.unknown = {"Redblue1"}
    warm(world, a=game("Red"), b=game("Sun"))
    sun = dict(riot_stats.CHANNELS[B].store)
    world.unknown = set()
    world.calls.clear()
    riot_stats.CHANNELS[A].store["warmAt"] = 0
    look(1)
    until(lambda: riot_stats.CHANNELS[A].store["retried"])
    assert players_of(world, A) == names("Red")
    assert get(world, f"/stats/player?channel={A}&riotId=Redblue1%23NA1")[1]["puuid"]
    assert {p for p in world.calls if "/by-riot-id/" in p} == {
        "/riot/account/v1/accounts/by-riot-id/Redblue1/NA1"}
    assert {**riot_stats.CHANNELS[B].store} == sun


@pytest.mark.parametrize("answer", [
    None, {"connected": False, "blue": [], "red": []},
    {**game("Red"), "connected": False, "stale": True, "lastMatch": True}, {"connected": True},
], ids=["gone", "waiting", "last-match", "nameless"])
def test_one_channel_going_offline_changes_nothing(world, answer) -> None:
    warm(world, a=game("Red"), b=game("Sun"))
    if answer is None:
        del world.relay[A]
    else:
        world.relay[A] = answer
    riot_stats.CHANNELS[B].store["lastWarm"] = 0
    world.relay[B] = game("Sky")
    look()
    until(lambda: players_of(world, B) == names("Sky"))
    assert players_of(world, A) == names("Red")  # the last match stays


@pytest.mark.parametrize("route", ["match", "player", "teams"])
def test_who_is_asking_must_be_known(world, route) -> None:
    riot_stats._refresh_channels()
    for query, status, error in (
        ("", 400, "invalid_request"), ("channel=", 400, "invalid_request"),
        ("channel=default", 404, "not_found"), ("channel=TheArchivesLoL", 404, "not_found"),
        ("broadcaster=999", 404, "not_found"), ("broadcaster=", 404, "not_found"),
        ("broadcaster=303", 404, "not_found"),
        (f"broadcaster=999&channel={A}", 404, "not_found"),
    ):
        got, body = get(world, f"/stats/{route}?{query}&riotId=x%23y")
        assert (got, body["ok"], body["error"]) == (status, False, error), query
        assert body["detail"]


def test_the_channel_list_follows_the_hub_and_survives_it(world) -> None:
    assert get(world, "/stats/health") == (200, {"ok": True, "channels": {}})
    warm(world, a=game("Red"))
    for broken in (None, {}, {"channels": []}, {"channels": [1]}, {"channels": A}, []):
        world.channels = broken
        assert riot_stats._refresh_channels() is False
        assert players_of(world, A) == names("Red")
    world.channels = {"channels": [A, C]}
    assert riot_stats._refresh_channels() is True
    assert players_of(world, A) == names("Red")  # kept, not started again
    assert get(world, f"/stats/match?channel={C}")[0] == 200
    assert get(world, f"/stats/match?channel={B}")[0] == 404


def fast_clock(monkeypatch):
    clock = types.SimpleNamespace(ahead=0.0, stop=False)

    def sleep(seconds: float) -> None:
        if clock.stop:
            raise SystemExit
        time.sleep(min(seconds, 0.01))

    clock.time = lambda: time.time() + clock.ahead
    clock.sleep = sleep
    monkeypatch.setattr(riot_stats, "time", clock)
    return clock


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_the_watchers_run_by_themselves(world, monkeypatch) -> None:
    clock = fast_clock(monkeypatch)
    world.relay = {A: game("Red"), B: game("Sun")}
    thread = threading.Thread(target=riot_stats.watcher, daemon=True)
    thread.start()
    try:
        until(lambda: riot_stats.CHANNELS and players_of(world, A) == names("Red")
              and players_of(world, B) == names("Sun"))
        world.channels = {"channels": [A, C]}
        world.relay[C] = game("Sky")
        until(lambda: C in riot_stats.CHANNELS and players_of(world, C) == names("Sky"))
        assert players_of(world, A) == names("Red")
    finally:
        clock.stop = True
        thread.join(5)


def test_all_channels_share_one_rate_limit(world, monkeypatch) -> None:
    clock = fast_clock(monkeypatch)
    limit = 12
    monkeypatch.setattr(riot_stats, "LIMITER", riot_stats.RateLimiter(limit, 60))
    world.relay = {A: game("Red"), B: game("Sun")}
    riot_stats._refresh_channels()
    look()
    windows = 0
    while not all(live.store["match"] for live in riot_stats.CHANNELS.values()):
        windows += 1
        until(lambda: len(world.calls) >= windows * limit
              or all(live.store["match"] for live in riot_stats.CHANNELS.values()))
        time.sleep(0.05)  # room for a call too many
        assert len(world.calls) <= windows * limit
        clock.ahead += 61
    assert windows > 2


def test_the_team_list_is_never_seen_half_built(monkeypatch) -> None:
    complete = {(1, "Red"): ["old"]}
    cache = {**tournament._CACHE, "team_rosters": complete, "memberships": {}, "rosters_at": 0}
    monkeypatch.setattr(tournament, "_CACHE", cache)
    monkeypatch.setattr(tournament, "_tournaments", lambda: [{"tournament_id": 1}])
    seen = []

    def fetch(path: str) -> dict:
        seen.append(cache["team_rosters"])
        return {"rosters": {"Red": [{"puuid": "p", "gameName": "Bo", "tagLine": "NA1"}]}}

    monkeypatch.setattr(tournament, "_fetch", fetch)
    tournament._memberships()
    assert seen == [complete]
    assert cache["team_rosters"][(1, "Red")][0]["puuid"] == "p"


@pytest.mark.parametrize("text", ["abc:x", "1", "1:", ":x", "1:x,1:y"])
def test_a_mistake_in_the_broadcaster_map_stops_the_service(text) -> None:
    with pytest.raises(SystemExit):
        riot_stats._parse_broadcasters(text)
    assert riot_stats._parse_broadcasters(f" 101:{A} , 202:{B},") == {"101": A, "202": B}


def test_the_health_check_still_accepts_it(world) -> None:
    path = Path(__file__).resolve().parents[2] / "tools" / "healthcheck.py"
    spec = importlib.util.spec_from_file_location("healthcheck", path)
    healthcheck = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(healthcheck)
    warm(world, a=game("Red"))
    assert healthcheck.check_json(world.stats + "/stats/health") is None
    assert set(get(world, "/stats/health")[1]["channels"][A]) == {
        "match", "warming", "players", "seasonsLoading", "updated", "error"}
