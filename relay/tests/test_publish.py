"""The relay over real HTTP, with a fake hub that serves its keys and its channel list."""

from __future__ import annotations

import functools
import http.server
import json
import threading
import time
import urllib.error
import urllib.request

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

import relay as relay_module
from audit import AuditLog
from hubauth import Channels, HubAuth, HubKeys, Refused

ISSUER = "https://hub.test/hub"
A, B = "thearchiveslol", "thearchiveslol2"
LEGACY = "legacy-shared-secret"
KEY, STRANGER = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()


def jwk(key: Ed25519PrivateKey, kid: str) -> dict:
    return {**json.loads(OKPAlgorithm.to_jwk(key.public_key())), "kid": kid}


def serve(handler) -> tuple[relay_module.Server, str]:
    server = relay_module.Server(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01},
                     daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


@pytest.fixture(scope="module")
def hub_url():
    answers = {"/jwks": {"keys": [jwk(KEY, "k1")]}, "/channels": {"channels": [A, B]}}

    class Hub(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps(answers[self.path]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    server, url = serve(Hub)
    yield url
    server.shutdown()
    server.server_close()


def claim(channel: str = A, *, key=KEY, kid="k1", drop=(), **changes) -> str:
    now = int(time.time())
    claims = {
        "iss": ISSUER, "sub": "1234", "name": "Ana", "aud": "overlay", "claim_id": "clm_1",
        "server": "99", "channel": channel, "resources": [f"overlay:{channel}"],
        "scopes": ["overlay:publish"], "iat": now, "nbf": now, "exp": now + 60, "typ": "claim",
        **changes,
    }
    claims = {name: value for name, value in claims.items() if name not in drop}
    return jwt.encode(claims, key, algorithm="EdDSA", headers={"kid": kid})


def access(**changes) -> str:
    aud = ["hub", "voicebots", "overlay", "leaguestream", "media"]
    return claim(aud=aud, typ="access", drop=("claim_id", "channel", "resources"), **changes)


def roster(champion: str, kills: int = 0) -> dict:
    player = {"slot": "blue-1", "displayName": "Bo#NA1", "championName": champion, "kills": kills}
    return {"connected": True, "phase": "InProgress", "blue": [player], "red": []}


class Relay:
    def __init__(self, url: str, handler, audit_dir) -> None:
        self.url, self.handler, self.audit_dir = url, handler, audit_dir

    def call(self, method: str, path: str, body=None, token=None, headers=None):
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = body if body is None or isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(self.url + path, data=data, method=method,
                                         headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=10) as resp:
                return resp.status, resp.headers, json.loads(resp.read())
        except urllib.error.HTTPError as error:
            raw = error.read()
            return error.code, error.headers, json.loads(raw) if raw else None

    def publish(self, channel: str, body, token=None):
        status, _, answer = self.call("POST", f"/api/publish?channel={channel}", body, token)
        return status, answer

    def state(self, channel: str, etag: str | None = None):
        headers = {"If-None-Match": etag} if etag else None
        status, answered, body = self.call("GET", f"/api/state?channel={channel}",
                                           headers=headers)
        return status, answered["ETag"], body

    def audit(self) -> list[dict]:
        return [json.loads(line) for path in sorted(self.audit_dir.glob("*.jsonl"))
                for line in path.read_text("utf-8").splitlines()]


@pytest.fixture
def relay(hub_url, tmp_path):
    channels = Channels(f"{hub_url}/channels")
    assert channels.refresh()

    class Handler(relay_module.Handler):
        pass

    Handler.store = relay_module.Store()
    Handler.token = LEGACY
    Handler.auth = HubAuth(HubKeys(f"{hub_url}/jwks"), ISSUER)
    Handler.channels = channels
    Handler.limit = relay_module.RateLimit()
    Handler.strangers = relay_module.RateLimit(relay_module.REFUSALS_PER_MINUTE)
    Handler.audit = AuditLog(str(tmp_path / "audit"))
    server, url = serve(Handler)
    yield Relay(url, Handler, tmp_path / "audit")
    server.shutdown()
    server.server_close()


def refused(answer, status: int, code: str) -> None:
    assert answer[0] == status, answer
    assert answer[1]["ok"] is False and answer[1]["error"] == code and answer[1]["detail"]


# -- isolation --------------------------------------------------------------- #

def test_two_channels_at_once_read_back_independently(relay) -> None:
    def cast(channel: str, champion: str) -> None:
        for kills in range(10):
            assert relay.publish(channel, roster(champion, kills), claim(channel))[0] == 200

    threads = [threading.Thread(target=cast, args=args) for args in ((A, "Ahri"), (B, "Lux"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert relay.state(A)[2] == roster("Ahri", 9)
    assert relay.state(B)[2] == roster("Lux", 9)


def test_a_token_for_one_channel_cannot_touch_another(relay) -> None:
    assert relay.publish(A, roster("Ahri"), claim(A))[0] == 200
    before = relay.state(A), relay.state(B)
    refused(relay.publish(B, roster("Lux"), claim(A)), 403, "not_permitted")
    assert (relay.state(A), relay.state(B)) == before
    assert before[1][2]["connected"] is False
    assert relay.publish(B, roster("Lux"), claim(B))[0] == 200
    assert relay.state(A) == before[0]


def test_etags_belong_to_one_channel(relay) -> None:
    empty = relay.state(A)[1], relay.state(B)[1]
    assert empty[0] != empty[1]
    for channel in (A, B):
        relay.publish(channel, roster("Ahri"), claim(channel))
    etag = relay.state(A)[1]
    assert etag != relay.state(B)[1]
    assert relay.state(A, etag)[0] == 304
    assert relay.state(B, etag)[0] == 200


def test_a_stale_channel_says_so_and_leaves_the_other_alone(relay, monkeypatch) -> None:
    relay.publish(A, roster("Ahri"), claim(A))
    relay.handler.store._channels[A]["received"] -= 20
    relay.publish(B, roster("Lux"), claim(B))
    old = relay.state(A)
    assert old[2]["connected"] is False and old[2]["stale"] is True
    assert relay.state(B)[2]["connected"] is True
    health = relay.call("GET", "/api/health")[2]
    assert {c["channel"]: c["stale"] for c in health["channels"]} == {A: True, B: False}
    # The next game going stale is not "unchanged" to a viewer who saw this one.
    relay.publish(A, roster("Vi"), claim(A))
    relay.handler.store._channels[A]["received"] -= 20
    assert relay.state(A, old[1])[0] == 200


def test_a_transformed_champion_is_still_the_same_pick(relay) -> None:
    relay.publish(A, roster("Gnar"), claim(A))
    before = relay.state(A)
    lines = len(relay.audit())
    relay.publish(A, roster("Mega Gnar"), claim(A))
    assert relay.state(A)[2] == roster("Gnar")
    assert relay.state(A, before[1])[0] == 304
    assert len(relay.audit()) == lines  # no "roster changed"
    relay.publish(A, WAITING, claim(A))
    assert relay.state(A)[2]["blue"] == roster("Gnar")["blue"]
    for odd in ([{"championName": ["Mega Gnar"]}, "x", {}], "x", None):
        assert relay.publish(A, {**roster("Gnar"), "blue": odd}, claim(A))[0] == 200


# -- the last match ---------------------------------------------------------- #

WAITING = {"connected": False, "phase": "Disconnected", "gameTimeSeconds": None,
           "blue": [], "red": []}  # what the bridge publishes between games


def test_the_last_match_stays_until_the_next_one(relay) -> None:
    relay.publish(A, WAITING, claim(A))
    before = relay.state(A)[2]
    assert before["connected"] is False and before["blue"] == [] and "lastMatch" not in before

    relay.publish(A, roster("Ahri", 7), claim(A))
    assert "lastMatch" not in relay.state(A)[2]
    loading = {**WAITING, "connected": True}  # the next game, before it names its players
    for between in (WAITING, WAITING, loading, WAITING):
        assert relay.publish(A, between, claim(A))[0] == 200
    last = relay.state(A)
    assert last[2] == {**roster("Ahri", 7), "connected": False, "phase": "Disconnected",
                       "stale": True, "lastMatch": True}
    assert relay.state(A, last[1])[0] == 304

    relay.publish(A, roster("Lux"), claim(A))
    assert relay.state(A)[2] == roster("Lux")


def test_the_last_match_of_one_channel_is_never_shown_on_another(relay) -> None:
    relay.publish(A, roster("Ahri"), claim(A))
    for channel in (A, B):
        relay.publish(channel, WAITING, claim(channel))
    assert relay.state(A)[2]["lastMatch"] is True
    assert relay.state(B)[2]["blue"] == [] and "lastMatch" not in relay.state(B)[2]
    relay.publish(B, roster("Lux"), claim(B))
    relay.publish(B, WAITING, claim(B))
    assert [relay.state(c)[2]["blue"][0]["championName"] for c in (A, B)] == ["Ahri", "Lux"]


# -- the Twitch extension's feed --------------------------------------------- #

def test_each_broadcaster_gets_only_its_own_channel(relay) -> None:
    third = "thearchiveslol3"
    relay.handler.channels = Channels("url", FakeFetch({"channels": [A, B, third]}))
    relay.handler.channels.refresh()
    ids = {"101": A, "102": B, "103": third}
    relay.handler.broadcasters = relay_module.parse_broadcasters(
        ",".join(f"{broadcaster}:{channel}" for broadcaster, channel in ids.items()))
    champions = {A: "Ahri", B: "Lux"}
    for channel, champion in champions.items():
        relay.publish(channel, roster(champion), claim(channel))

    def ask(query: str, headers=None):
        return relay.call("GET", f"/api/state?{query}", headers=headers)

    for broadcaster, channel in ids.items():
        status, headers, body = ask(f"broadcaster={broadcaster}")
        assert status == 200 and body == relay.state(channel)[2]
        assert ask(f"broadcaster={broadcaster}", {"If-None-Match": headers["ETag"]})[0] == 304
    assert ask("broadcaster=102")[2] == roster("Lux")
    assert ask("broadcaster=103")[2]["connected"] is False
    # An unknown one never falls back to anything, not even to a channel named beside it.
    for query in ("broadcaster=999", "broadcaster=", f"broadcaster={A}",
                  f"broadcaster=999&channel={A}", f"channel={A}&broadcaster=999"):
        status, _, body = ask(query)
        refused((status, body), 404, "not_found")
    # A broadcaster id cannot be used to publish.
    status, _, body = relay.call("POST", "/api/publish?broadcaster=101", roster("Vi"), claim())
    refused((status, body), 400, "invalid_request")


def test_a_broadcaster_mapped_to_a_channel_the_hub_does_not_know(relay) -> None:
    relay.handler.broadcasters = {"101": "someoneelse"}
    status, _, body = relay.call("GET", "/api/state?broadcaster=101")
    refused((status, body), 404, "not_found")


def test_parse_broadcasters() -> None:
    parse = relay_module.parse_broadcasters
    assert parse("") == {}
    assert parse(f" 1:{A} , 2:{B},") == {"1": A, "2": B}
    for bad in (A, f"{A}:1", "1:", f":{A}", f"1:{A},1:{B}"):
        with pytest.raises(SystemExit, match="TA_BROADCASTERS"):
            parse(bad)


# -- who may publish --------------------------------------------------------- #

@pytest.mark.parametrize(
    ("token", "status", "code"),
    [
        (lambda: None, 401, "token_missing"),
        (lambda: "nonsense", 401, "token_invalid"),
        (lambda: "\u00e9\u00e8", 401, "token_invalid"),
        (access, 403, "claim_required"),
        (lambda: claim(resources=[]), 409, "not_claimed"),
        (lambda: claim(resources=[f"overlay:{B}"]), 409, "not_claimed"),
        (lambda: claim(resources=f"overlay:{B}"), 409, "not_claimed"),  # starts with A's name
        (lambda: claim(scopes=["overlay:view"]), 403, "not_permitted"),
        (lambda: claim(aud="voicebots"), 401, "token_invalid"),
        (lambda: claim(aud=["overlay", "media"]), 401, "token_invalid"),
        (lambda: claim(iss="https://elsewhere/hub"), 401, "token_invalid"),
        (lambda: claim(exp=int(time.time()) - 31), 401, "token_invalid"),
        (lambda: claim(nbf=int(time.time()) + 3600), 401, "token_invalid"),
        (lambda: claim(typ="refresh"), 401, "token_invalid"),
        (lambda: claim(drop=("exp",)), 401, "token_invalid"),
        (lambda: claim(key=STRANGER), 401, "token_invalid"),
        (lambda: claim(kid="k2"), 401, "token_invalid"),
        (lambda: jwt.encode({"typ": "claim"}, "x" * 32, algorithm="HS256",
                            headers={"kid": "k1"}), 401, "token_invalid"),
    ],
)
def test_refused_tokens(relay, token, status, code) -> None:
    refused(relay.publish(A, roster("Ahri"), token()), status, code)
    assert relay.state(A)[2]["connected"] is False
    assert [line["result"] for line in relay.audit()] == [code]


def test_thirty_seconds_of_clock_skew_are_allowed(relay) -> None:
    late = claim(exp=int(time.time()) - 15)
    assert relay.publish(A, roster("Ahri"), late)[0] == 200


def test_the_old_shared_token_works_until_it_is_switched_off(relay) -> None:
    assert relay.publish(A, roster("Ahri"), LEGACY)[0] == 200
    relay.handler.token = None
    refused(relay.publish(A, roster("Lux"), LEGACY), 401, "token_invalid")
    assert relay.state(A)[2] == roster("Ahri")
    assert [(line["via"], line["result"]) for line in relay.audit()] == [
        ("legacy", "ok"), ("lca", "token_invalid")]


# -- the request ------------------------------------------------------------- #

@pytest.mark.parametrize("channel", ["default", "thearchives", A.upper(), f"{A}!", f"%20{A}"])
def test_unknown_channels(relay, channel) -> None:
    for token in (claim(channel), LEGACY):
        refused(relay.publish(channel, roster("Ahri"), token), 404, "not_found")
    status, _, body = relay.call("GET", f"/api/state?channel={channel}")
    refused((status, body), 404, "not_found")
    assert relay.call("GET", "/api/channels")[2] == {"channels": []}


def test_a_missing_channel_is_not_guessed(relay) -> None:
    status, _, body = relay.call("GET", "/api/state")
    refused((status, body), 400, "invalid_request")
    status, _, body = relay.call("POST", "/api/publish", roster("Ahri"), LEGACY)
    refused((status, body), 400, "invalid_request")


@pytest.mark.parametrize("body", [b"", b"{", b"[1]", b"\xff", b"[" * 60000,
                                  b" " * (relay_module.MAX_PUBLISH_BYTES + 1)],
                         ids=["empty", "cut off", "list", "not text", "deep", "too big"])
def test_bad_bodies(relay, body) -> None:
    refused(relay.publish(A, body, claim()), 400, "invalid_request")


def test_files_are_served_only_from_a_named_folder(relay, tmp_path, monkeypatch) -> None:
    folder = tmp_path / "relay"
    folder.mkdir()
    (folder / "relay-token.txt").write_text('"secret"')
    monkeypatch.chdir(folder)  # where files would come from by default
    for method in ("GET", "HEAD"):
        assert relay.call(method, "/relay-token.txt")[0] == 404

    class WithFiles(relay.handler):
        serves_files = True

    app = tmp_path / "app"
    app.mkdir()
    (app / "page.json").write_text('"hello"')
    server, url = serve(functools.partial(WithFiles, directory=str(app)))
    files = Relay(url, WithFiles, relay.audit_dir)
    try:
        assert files.call("GET", "/page.json")[2] == "hello"
        for path in ("/relay-token.txt", "/../relay/relay-token.txt",
                     "/%2e%2e/relay/relay-token.txt"):
            with pytest.raises(json.JSONDecodeError):  # the standard HTML 404
                files.call("GET", path)
    finally:
        server.shutdown()
        server.server_close()


def test_other_routes_answer_in_the_same_shape(relay) -> None:
    status, _, body = relay.call("POST", "/api/other", {})
    refused((status, body), 404, "not_found")


def test_rate_limit_is_per_channel(relay) -> None:
    now = [1000.0]
    relay.handler.limit = relay_module.RateLimit(clock=lambda: now[0])
    for _ in range(30):
        assert relay.publish(A, roster("Ahri"), claim(A))[0] == 200
        refused(relay.publish(A, roster("Ahri"), "nonsense"), 401, "token_invalid")
    now[0] += 20.5
    path = f"/api/publish?channel={A}"
    status, headers, body = relay.call("POST", path, roster("Lux"), claim(A))
    refused((status, body), 429, "rate_limited")
    assert headers["Retry-After"] == "40"
    assert relay.state(A)[2] == roster("Ahri")
    assert relay.publish(B, roster("Lux"), claim(B))[0] == 200
    now[0] += 40
    assert relay.publish(A, roster("Lux"), claim(A))[0] == 200


# -- audit and logs ---------------------------------------------------------- #

def test_audit_has_a_line_per_roster_change_and_per_refusal(relay) -> None:
    for body in (roster("Ahri"), roster("Ahri", kills=3), roster("Lux", kills=3)):
        assert relay.publish(A, body, claim())[0] == 200
    relay.publish(B, roster("Lux"), claim(A))
    lines = relay.audit()
    assert [(line["channel"], line["result"]) for line in lines] == [
        (A, "ok"), (A, "ok"), (B, "not_permitted")]
    assert lines[0].pop("ts").endswith("Z")
    assert lines[0] == {
        "actor_id": "1234", "actor_name": "Ana", "via": "lca", "claim_id": "clm_1",
        "channel": A, "action": "overlay.publish", "target": f"overlay:{A}", "result": "ok",
        "detail": "roster changed"}
    assert lines[2]["actor_id"] == "1234"


def test_no_token_reaches_a_log_or_an_answer(relay, capfd) -> None:
    tokens = [claim(), claim(B), access(), claim(key=STRANGER), LEGACY, "nonsense-token"]
    answers = [relay.publish(A, roster("Ahri"), token) for token in tokens]
    relay.handler.token = None
    answers.append(relay.publish(A, roster("Ahri"), LEGACY))
    out, err = capfd.readouterr()
    assert "/api/publish" in err  # there is a log to look at
    text = out + err + json.dumps(relay.audit()) + json.dumps(answers)
    for token in tokens:
        for part in token.split("."):
            assert part not in text


def test_audit_files_are_per_utc_day_and_kept_for_90_days(tmp_path) -> None:
    now = [1_800_000_000.0]  # 2027-01-15 08:00 UTC
    log = AuditLog(str(tmp_path), clock=lambda: now[0])
    for name in ("audit-2026-10-17.jsonl", "audit-2026-10-16.jsonl", "notes.txt"):
        (tmp_path / name).write_text("")
    log.write(claims={}, via="lca", channel=A, result="ok")
    now[0] += 86400
    log.write(claims={}, via="lca", channel=A, result="ok")
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "audit-2027-01-15.jsonl", "audit-2027-01-16.jsonl", "notes.txt"]


def test_an_audit_log_that_cannot_be_written_does_not_stop_the_overlay(relay, tmp_path) -> None:
    (tmp_path / "file").write_text("")
    relay.handler.audit = AuditLog(str(tmp_path / "file"))
    assert relay.publish(A, roster("Ahri"), claim())[0] == 200


# -- what comes from the hub ------------------------------------------------- #

class FakeFetch:
    def __init__(self, answer) -> None:
        self.answer, self.calls = answer, 0

    def __call__(self, _url: str):
        self.calls += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_keys_are_cached_and_refetched_as_the_contract_says() -> None:
    now, fetch = [0.0], FakeFetch({"keys": [jwk(KEY, "k1")]})
    keys = HubKeys("url", fetch, lambda: now[0])
    assert keys.key_for("k1") and keys.key_for("k1") and fetch.calls == 1
    assert keys.key_for("k2") is None and fetch.calls == 1  # within 10 s
    now[0] = 11
    fetch.answer = {"keys": [jwk(KEY, "k1"), jwk(STRANGER, "k2")]}
    assert keys.key_for("k2") and fetch.calls == 2  # unknown: at once
    now[0] = 310.9
    assert keys.key_for("k1") and fetch.calls == 2
    now[0] = 311
    fetch.answer = OSError("down")
    assert keys.key_for("k1") and fetch.calls == 3  # the last good keys stay


def test_the_last_good_channel_list_is_kept() -> None:
    fetch = FakeFetch(OSError("down"))
    channels = Channels("url", fetch)
    assert not channels.refresh() and A not in channels
    fetch.answer = {"channels": [A]}
    assert channels.refresh() and A in channels and B not in channels
    for bad in (OSError("down"), {}, [], {"channels": []}, {"channels": [1]}, {"channels": A}):
        fetch.answer = bad
        assert not channels.refresh() and A in channels
    fetch.answer = {"channels": [B]}
    assert channels.refresh() and B in channels and A not in channels


def test_refused_never_quotes_the_header() -> None:
    auth = HubAuth(HubKeys("url", FakeFetch({"keys": []})), ISSUER)
    for header in (None, "", "Bearer", "Bearer ", "Basic abc", "Bearer a.b.c"):
        with pytest.raises(Refused) as caught:
            auth.verify_claim(header, A)
        assert caught.value.status == 401 and "a.b.c" not in caught.value.detail


def test_a_flood_of_refusals_does_not_fill_the_disk(relay) -> None:
    for _ in range(relay_module.REFUSALS_PER_MINUTE + 5):
        refused(relay.publish(A, roster("Ahri"), "nonsense"), 401, "token_invalid")
    assert len(relay.audit()) == relay_module.REFUSALS_PER_MINUTE
    relay.publish(B, roster("Lux"), claim(A))  # somebody we know is always written down
    assert relay.audit()[-1]["result"] == "not_permitted"


def test_a_forgotten_old_bridge_does_not_replace_the_live_game(relay, monkeypatch) -> None:
    assert relay.publish(A, roster("Ahri"), claim())[0] == 200
    refused(relay.publish(A, {"connected": False}, LEGACY), 409, "claimed_by_other")
    assert relay.state(A)[2] == roster("Ahri")
    assert relay.publish(B, roster("Lux"), LEGACY)[0] == 200  # another channel
    relay.handler.store._claimed[A] -= 61
    assert relay.publish(A, roster("Lux"), LEGACY)[0] == 200
