"""What viewers do must not multiply into requests to the tournament website, and one failed
answer of that website must not cost a game its tournament numbers."""

from __future__ import annotations

import copy
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import riot_stats
import tournament

TOURNAMENTS = 12


class Site:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.down: set[str] = set()  # endings of paths that fail
        self.lookups = 0
        self._lock = threading.Lock()

    def fetch(self, path: str):
        with self._lock:
            self.calls.append(path)
        time.sleep(0.002)
        if any(path.endswith(end) for end in self.down):
            raise OSError("down")
        if path == "/api/tournaments":
            return [{"tournament_id": n, "active": "1" if n == 1 else "0", "name": f"T{n}"}
                    for n in range(1, TOURNAMENTS + 1)]
        if path == "/api/tournament/1/rosters":
            return {"rosters": {team: [{"gameName": f"{team}{n}", "tagLine": "NA1",
                                        "puuid": f"p-{team}{n}"} for n in range(5)]
                                for team in ("Red Foxes", "Blue Owls")}}
        if path == "/api/tournament/1/stats":
            return {"playersByTeam": {team: [
                {"gameName": f"{team}{n}", "tagLine": "NA1", "games": 3} for n in range(5)]
                for team in ("Red Foxes", "Blue Owls")}}
        if path == "/api/tournament/1/matches":
            return {"matches": [{"id": 9, "team1": "Red Foxes", "team2": "Blue Owls",
                                 "games": [{"matchId": "NA1_5", "gameDate": "2026-11-01"}]}]}
        if path.startswith("/api/match/"):
            return {"parsed": {"blueTeam": {"win": True}}}
        return {}


@pytest.fixture
def site(monkeypatch):
    fake = Site()
    empty = {key: type(value)() for key, value in tournament._CACHE.items()}
    monkeypatch.setattr(tournament, "_CACHE", empty)
    monkeypatch.setattr(tournament, "_fetch", fake.fetch)

    def lookup(req, timeout):
        fake.lookups += 1
        raise OSError("down")

    monkeypatch.setattr(tournament.urllib.request, "urlopen", lookup)
    return fake


def roster() -> list[dict]:
    return [{"slot": f"{side}-{n + 1}", "displayName": f"{team}{n}#NA1", "championName": "Ahri"}
            for side, team in (("blue", "Blue Owls"), ("red", "Red Foxes")) for n in range(5)]


def players() -> dict:
    return {p["displayName"]: {"riotId": p["displayName"]} for p in roster()}


def test_made_up_teams_cost_the_website_nothing(site) -> None:
    for n in range(20):
        assert tournament.h2h(f"x{n}", "y") is None
        assert tournament.match_detail(f"NA1_{n}", "x", "y") is None
    assert site.calls == []
    assert not tournament.knows_team("x") and not tournament.knows_team("z")
    assert len(site.calls) == 2  # the list of tournaments and one roster, once


def test_an_audience_that_opens_the_same_card_is_one_question(site) -> None:
    assert set(tournament.team_payloads(roster(), players())) == {"blue", "red"}
    site.calls.clear()
    with ThreadPoolExecutor(20) as pool:
        found = list(pool.map(lambda _: tournament.h2h("Blue Owls", "Red Foxes"), range(20)))
    assert all(f["games"][0]["matchId"] == "NA1_5" for f in found)
    assert sum(path.endswith("/matches") for path in site.calls) <= TOURNAMENTS + 1

    site.calls.clear()
    assert tournament.match_detail("NA1_5", "Red Foxes", "Blue Owls")["matchId"] == "NA1_5"
    assert tournament.match_detail("NA1_5", "Red Foxes", "Blue Owls")
    assert tournament.match_detail("NA1_6", "Red Foxes", "Blue Owls") is None
    assert len(site.calls) == 2  # that game and its gold, once


def test_no_history_is_not_believed_when_the_website_was_away(site) -> None:
    tournament.team_payloads(roster(), players())
    site.down = {"/1/matches"}
    assert tournament.h2h("Blue Owls", "Red Foxes")["games"] == []
    (entry,) = tournament._CACHE["h2h"].values()
    assert entry["until"] - time.time() <= tournament.RETRY
    entry["until"] = 0
    site.down = set()
    assert tournament.h2h("Blue Owls", "Red Foxes")["games"]


def test_a_player_the_website_does_not_know_is_not_asked_again_and_again(site) -> None:
    people = [*roster()[:4], {"slot": "blue-5", "displayName": "Renamed#1"}, *roster()[5:]]
    known = {**players(), "Renamed#1": {}, }
    known["Renamed#1"]["riotId"] = "Renamed#1"
    for _ in range(5):
        assert tournament.team_payloads(people, known)
    assert site.lookups == 1


def test_a_short_outage_keeps_the_rosters_we_have(site) -> None:
    tournament._memberships()
    site.down = {"/rosters"}
    tournament._CACHE["rosters_at"] = 1
    assert "blue owls0#na1" in tournament._memberships()
    assert time.time() - tournament._CACHE["rosters_at"] >= tournament.TTL - tournament.RETRY
    site.down = {"/tournaments"}
    tournament._CACHE.update(rosters_at=1, tournaments_at=0)
    assert "blue owls0#na1" in tournament._memberships()


def test_a_game_gets_its_tournament_numbers_after_the_website_is_back(site, monkeypatch) -> None:
    monkeypatch.setattr(riot_stats, "_champ_names", dict)

    def check() -> None:
        """One look, until the thread it may start is done."""
        before = set(threading.enumerate())
        riot_stats._check(live, state)
        while set(threading.enumerate()) - before:
            time.sleep(0.002)

    live = riot_stats.Live("a")
    people = roster()
    signature = riot_stats._signature(people)
    live.store.update(match=signature, players=players(), roster=people, retried=True)
    state = {"connected": True, "gameTimeSeconds": 60, "blue": people[:5], "red": people[5:]}

    site.down = {"/rosters"}
    check()
    assert riot_stats._without_team(people, live.store["players"])
    site.down = set()
    check()  # too early
    assert riot_stats._without_team(people, live.store["players"])
    live.store["attachedAt"] = 0
    tournament._CACHE["rosters_at"] = 1
    check()
    assert all(p["tournament"]["games"] == 3 for p in live.store["players"].values())
    live.store["attachedAt"] = 0
    calls = len(site.calls)
    check()
    assert len(site.calls) == calls


def test_only_one_visitor_makes_the_team_cards(monkeypatch) -> None:
    gate, made = threading.Event(), []

    def cards(*args):
        made.append(1)
        gate.wait(5)
        return {"blue": {}}

    monkeypatch.setattr(tournament, "team_payloads", cards)
    live = riot_stats.Live("a")
    ask = lambda: riot_stats.Handler._teams(live, [1], {})  # noqa: E731
    with ThreadPoolExecutor(1) as pool:
        first = pool.submit(ask)
        while not made:
            time.sleep(0.001)
        assert ask() is None  # "still loading", at once
        gate.set()
        assert first.result() == {"blue": {}}
    assert ask() == {"blue": {}}
    assert len(made) == 1


def test_the_riot_key_goes_to_riots_api_only(monkeypatch) -> None:
    sent = {}

    class Answer:
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *args: None  # noqa: E731
        read = lambda self: b"{}"  # noqa: E731

    def urlopen(req, timeout):
        sent[req.host] = req.get_header("X-riot-token")
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(riot_stats, "RIOT_API_KEY", "k")
    riot_stats._get_json(f"{riot_stats.PLATFORM_BASE}/lol/x")
    riot_stats._get_json("https://ddragon.leagueoflegends.com/api/versions.json")
    assert list(sent.values()) == ["k", None]


@pytest.mark.parametrize("team, file", [
    ("Red Foxes", "Red_Foxes"),
    ("BLIGHT: Ascendant", "BLIGHT__Ascendant"),  # one "_" for each character
])
def test_the_icon_is_asked_for_by_the_websites_file_name(monkeypatch, team, file) -> None:
    asked = []

    def urlopen(req, timeout):
        asked.append(req.full_url)
        raise OSError("down")

    monkeypatch.setattr(tournament, "_CACHE", {"icons": {}, "icon_miss": {}})
    monkeypatch.setattr(tournament.urllib.request, "urlopen", urlopen)
    assert tournament.icon(team) is None
    assert asked == [f"{tournament.BASE}/icons/{file}.png"]


def test_an_older_tournament_can_be_kept(site, monkeypatch):
    assert [t["tournament_id"] for t in tournament._tournaments()] == [1]
    monkeypatch.setitem(tournament._CACHE, "tournaments", [])
    monkeypatch.setattr(tournament, "EXTRA", frozenset({1, 11, 999}))
    assert [t["tournament_id"] for t in tournament._tournaments()] == [1, 11]
