"""The Archives - broadcast relay.

Runs on a public server, 24/7. It is the only piece viewers' browsers talk to.

Why it is needed: the caster's PC reads the game at https://127.0.0.1:2999, but a
viewer's browser cannot reach the caster's machine (it is behind NAT). So the
caster's bridge POSTs match state here, and viewers GET it from here.

  caster PC                    public server                 viewer
  ---------                    -------------                 ------
  bridge.py  --POST /api/publish-->  relay.py  <--GET /api/state-- extension
   (token)                       (memory)

Deliberately dumb: no database, no accounts, in-memory state with a TTL. If the
process restarts, casters re-publish within a couple of seconds.

Each Twitch channel is its own stream. Publishing to one takes a claim token from the
hub that holds `overlay:<channel>`; see hubauth.py.

Environment:
    TA_HUB_JWKS_URL        default http://127.0.0.1:38060/hub/.well-known/jwks.json
    TA_HUB_CHANNELS_URL    default http://127.0.0.1:38060/hub/channels
    TA_HUB_ISSUER          default https://lca.budaslounge.com/hub   exact `iss`
    TA_RELAY_LEGACY_TOKEN  default 1; 0 refuses the old shared token
    TA_AUDIT_DIR           default /var/log/the-archives-relay/audit
    TA_BROADCASTERS        Twitch broadcaster ids and their channels: <id>:<channel>,...

Usage:
    python relay.py --port 8080
    python relay.py --port 8080 --token SECRET --static ../app
"""

from __future__ import annotations

import argparse
import collections
import functools
import hashlib
import http.server
import json
import math
import os
import secrets
import socketserver
import sys
import threading
import time
import urllib.parse

from audit import AuditLog
from hubauth import Channels, HubAuth, HubKeys, Refused

# A roster is ~1.5 KB. Anything wildly bigger is a mistake or abuse.
MAX_PUBLISH_BYTES = 64 * 1024

# After this long with no publish, report the channel as disconnected rather
# than serving frozen data that looks live.
STALE_AFTER_SECONDS = 15.0

PUBLISHES_PER_MINUTE = 30  # per channel; casters publish every 5 s
REFUSALS_PER_MINUTE = 20

# The game client renames a transformed champion. He is still the same pick: Data Dragon
# has no "Mega Gnar", and a changed name reads as a new match to the stats service.
CHAMPION_FORMS = {"Mega Gnar": "Gnar"}


# ---------------------------------------------------------------------------- #
# State
# ---------------------------------------------------------------------------- #

def make_etag(channel: str, body: str) -> str:
    digest = hashlib.sha256(f"{channel}\n{body}".encode("utf-8")).hexdigest()
    return f'"{digest[:24]}"'


def name_the_pick(payload: dict) -> None:
    """Replaces the name of a transformation by the champion's own, in place."""
    for side in ("blue", "red"):
        players = payload.get(side)
        for player in players if isinstance(players, list) else []:
            name = player.get("championName") if isinstance(player, dict) else None
            if isinstance(name, str):
                player["championName"] = CHAMPION_FORMS.get(name, name)


def roster_of(payload: dict) -> tuple:
    """Who plays what. Kills, gold and the clock change on every publish; this does not."""
    sides = []
    for side in ("blue", "red"):
        players = payload.get(side)
        sides.append(tuple(
            json.dumps([p.get("slot"), p.get("displayName"), p.get("championName")])
            for p in (players if isinstance(players, list) else []) if isinstance(p, dict)
        ))
    return bool(payload.get("connected")), *sides


class Store:
    """In-memory, one entry per channel."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, dict] = {}
        self._claimed: dict[str, float] = {}

    def claimed(self, channel: str) -> bool:
        """Whether somebody with a claim published here in the last minute."""
        with self._lock:
            return time.monotonic() - self._claimed.get(channel, -math.inf) < 60

    def publish(self, channel: str, payload: dict, claimed: bool = False) -> bool:
        """Returns whether the channel's roster changed."""
        name_the_pick(payload)
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        roster = roster_of(payload)
        live = bool(payload.get("connected"))
        with self._lock:
            before = self._channels.get(channel)
            # Keep the last connected roster. The bridge keeps publishing
            # `connected: false` while it waits for the next game, so without
            # this the last match would be overwritten by an empty payload
            # seconds after the game ends.
            last = before["last"] if before else None
            if live and any(roster[1:]):
                last = payload
            if claimed:
                self._claimed[channel] = time.monotonic()
            self._channels[channel] = {
                "body": body,
                "etag": make_etag(channel, body),
                "received": time.time(),
                "roster": roster,
                "live": live,
                "last": last,
            }
        return before is None or before["roster"] != roster

    def get(self, channel: str) -> dict | None:
        """Returns the stored entry, or None if this channel has never published."""
        with self._lock:
            entry = self._channels.get(channel)
            return dict(entry) if entry else None

    def channels(self) -> list[dict]:
        now = time.time()
        with self._lock:
            return [
                {
                    "channel": name,
                    "ageSeconds": round(now - entry["received"], 1),
                    "stale": (now - entry["received"]) > STALE_AFTER_SECONDS,
                }
                for name, entry in sorted(self._channels.items())
            ]

    def connected_body(self, channel: str) -> tuple[str, str]:
        """Body + ETag to serve, downgrading to disconnected when stale.

        A disconnected channel still gets its own last connected roster, flagged
        `lastMatch`, so the overlay can show the previous game instead of an
        empty demo roster while the next one is being set up.
        """
        entry = self.get(channel)
        if entry and entry["live"]:
            if (time.time() - entry["received"]) <= STALE_AFTER_SECONDS:
                return entry["body"], entry["etag"]

        payload = {"connected": False, "phase": "Disconnected", "blue": [], "red": []}
        if entry and entry["last"]:
            payload = {**entry["last"], "connected": False, "phase": "Disconnected",
                       "stale": True, "lastMatch": True}
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        return body, make_etag(channel, body)


class RateLimit:
    """At most `limit` hits in any 60 seconds, counted per channel."""

    def __init__(self, limit: int = PUBLISHES_PER_MINUTE, clock=time.monotonic) -> None:
        self._limit = limit
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, collections.deque] = {}

    def hit(self, channel: str) -> int:
        """0 when allowed, else the seconds to wait."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(channel, collections.deque())
            while hits and now - hits[0] >= 60:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(1, math.ceil(hits[0] + 60 - now))
            hits.append(now)
            return 0


# ---------------------------------------------------------------------------- #
# HTTP
# ---------------------------------------------------------------------------- #

STATUS_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>The Archives relay</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; background:#0b0d12; color:#f0e6d2;
         font:15px/1.6 "Segoe UI",system-ui,sans-serif; }
  .wrap { max-width:720px; margin:0 auto; padding:34px 22px; }
  h1 { font-size:20px; margin:0 0 3px; font-weight:600; }
  .sub { color:#7d7a70; font-size:13px; margin-bottom:22px; }
  table { width:100%; border-collapse:collapse; background:#151922;
          border:1px solid #2a3040; border-radius:8px; overflow:hidden; }
  th, td { text-align:left; padding:10px 14px; font-size:14px;
           border-bottom:1px solid #222839; }
  th { color:#7d7a70; font-weight:500; font-size:12px;
       text-transform:uppercase; letter-spacing:.6px; }
  tr:last-child td { border-bottom:0; }
  .ok { color:#5fd39a; } .stale { color:#e6b45c; }
  code { background:#0b0d12; border:1px solid #38415a; border-radius:4px;
         padding:2px 6px; font:12.5px ui-monospace,Consolas,monospace; color:#c8aa6e; }
  .none { color:#7d7a70; padding:16px; }
</style></head>
<body><div class="wrap">
  <h1>The Archives &mdash; broadcast relay</h1>
  <div class="sub">Receiving from casters, serving to viewers.</div>
  <table id="t"><thead><tr><th>Channel</th><th>Last publish</th><th>State</th></tr></thead>
  <tbody><tr><td colspan="3" class="none">loading&hellip;</td></tr></tbody></table>
  <p style="color:#565349;font-size:11.5px;margin-top:22px">
    The Archives Champion Hover was created under Riot Games&rsquo; &ldquo;Legal Jibber Jabber&rdquo;
    policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
  </p>
</div>
<script>
function tick() {
  fetch('/api/channels', {cache:'no-store'}).then(r => r.json()).then(function (d) {
    var tb = document.querySelector('#t tbody');
    if (!d.channels.length) {
      tb.innerHTML = '<tr><td colspan="3" class="none">No caster has published yet.</td></tr>';
      return;
    }
    tb.innerHTML = d.channels.map(function (c) {
      var cls = c.stale ? 'stale' : 'ok';
      var label = c.stale ? 'stale' : 'live';
      return '<tr><td><code>' + c.channel + '</code></td><td>' +
             c.ageSeconds + 's ago</td><td class="' + cls + '">' + label + '</td></tr>';
    }).join('');
  }).catch(function () {});
}
tick(); setInterval(tick, 2000);
</script>
</body></html>
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    store: Store
    token: str | None  # the old shared token; None refuses it
    auth: HubAuth
    channels: Channels
    limit: RateLimit
    strangers: RateLimit  # refusals without a valid token that are written to the audit log
    audit: AuditLog
    broadcasters: dict[str, str] = {}  # Twitch broadcaster id -> channel
    # Off unless --static names a folder. This script's own folder holds the token file.
    serves_files = False

    def _cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send(self, status: int, content_type: str, body: bytes,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload, extra: dict | None = None) -> None:
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(payload).encode("utf-8"), extra)

    def _refuse(self, refused: Refused) -> None:
        self._json(refused.status,
                   {"ok": False, "error": refused.code, "detail": refused.detail},
                   refused.headers)

    def _state_channel(self, query: str) -> str:
        """Whose state to serve: the extension names a broadcaster, OBS a channel."""
        wanted = urllib.parse.parse_qs(query, keep_blank_values=True).get("broadcaster")
        if wanted is None:
            return self._channel(query)
        channel = self.broadcasters.get(wanted[0])
        if channel is None or channel not in self.channels:
            raise Refused(404, "not_found", "There is no channel for that broadcaster.")
        return channel

    def _channel(self, query: str) -> str:
        """The channel the request names, exactly as the hub spells it, or raises Refused."""
        channel = (urllib.parse.parse_qs(query).get("channel") or [""])[0]
        if not channel:
            raise Refused(400, "invalid_request", "The channel parameter is missing.")
        if channel not in self.channels:
            raise Refused(404, "not_found", "There is no such channel.")
        return channel

    def end_headers(self) -> None:
        # Static assets served from here must never be cached either - during
        # Hosted Test the extension assets are served from this host.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # -- routes ------------------------------------------------------------ #

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/state":
            try:
                channel = self._state_channel(parsed.query)
            except Refused as refused:
                return self._refuse(refused)
            body, etag = self.store.connected_body(channel)

            # Cheap polling: a viewer whose copy is unchanged gets a 304 with no
            # body. Keeps a home-hosted server's upstream quiet.
            # Cloudflare marks the tag of a compressed answer as weak.
            if (self.headers.get("If-None-Match") or "").removeprefix("W/") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self._cors()
                self.end_headers()
                return

            return self._send(200, "application/json; charset=utf-8",
                              body.encode("utf-8"), {"ETag": etag})

        if path == "/api/channels":
            return self._json(200, {"channels": self.store.channels()})

        if path == "/api/health":
            return self._json(200, {"ok": True, "channels": self.store.channels()})

        if path in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", STATUS_PAGE.encode("utf-8"))

        if not self.serves_files:
            return self._refuse(Refused(404, "not_found", "There is no such route."))
        return super().do_GET()

    def do_HEAD(self) -> None:  # noqa: N802
        if not self.serves_files:
            return self._refuse(Refused(404, "not_found", "There is no such route."))
        return super().do_HEAD()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        # Read before anything can be refused: closing with the body unread can cost the
        # client the answer.
        raw = self._read_body()
        if parsed.path != "/api/publish":
            return self._refuse(Refused(404, "not_found", "There is no such route."))

        channel, via, claims = "", "lca", {}
        try:
            channel = self._channel(parsed.query)
            via, claims = self._authorize(channel)
            wait = self.limit.hit(channel)
            if wait:
                raise Refused(429, "rate_limited", "Too many publishes to this channel.",
                              claims, {"Retry-After": str(wait)})
            payload = self._payload(raw, claims)
        except Refused as refused:
            if not channel:  # as the client named it
                named = urllib.parse.parse_qs(parsed.query).get("channel") or [""]
                channel = named[0][:64]
            # Anybody can be refused as often as they like. That must not fill the disk.
            if refused.claims or via == "legacy" or not self.strangers.hit(""):
                self.audit.write(claims=refused.claims, via=via, channel=channel,
                                 result=refused.code, detail=refused.detail)
            return self._refuse(refused)

        if self.store.publish(channel, payload, claimed=via == "lca"):
            self.audit.write(claims=claims, via=via, channel=channel, result="ok",
                             detail="roster changed")
        return self._json(200, {"ok": True, "channel": channel})

    def _authorize(self, channel: str) -> tuple[str, dict]:
        """How the caller may publish to `channel`, and as whom, or raises Refused."""
        header = self.headers.get("Authorization", "")
        supplied = header[7:].strip() if header.lower().startswith("bearer ") else ""
        # Constant-time compare so the token cannot be guessed byte by byte. As bytes,
        # because compare_digest raises on text outside ASCII.
        if self.token and secrets.compare_digest(supplied.encode("utf-8"),
                                                 self.token.encode("utf-8")):
            # An old bridge that somebody forgot would keep replacing the live game.
            if self.store.claimed(channel):
                raise Refused(409, "claimed_by_other",
                              "LeagueCastAssist publishes this channel now.")
            return "legacy", {}
        return "lca", self.auth.verify_claim(header, channel)

    def _read_body(self) -> bytes | None:
        """None when there is no body or its length is not acceptable."""
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if length <= 0:
            return None
        raw = self.rfile.read(min(length, 4 * MAX_PUBLISH_BYTES))
        return raw if length <= MAX_PUBLISH_BYTES else None

    @staticmethod
    def _payload(raw: bytes | None, claims: dict) -> dict:
        if raw is None:
            detail = f"The body must be 1 to {MAX_PUBLISH_BYTES} bytes."
            raise Refused(400, "invalid_request", detail, claims)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            raise Refused(400, "invalid_request", "The body is not JSON.", claims) from None
        if not isinstance(payload, dict):
            raise Refused(400, "invalid_request", "The body must be a JSON object.", claims)
        return payload

    def log_message(self, fmt: str, *args) -> None:
        if "/api/state" in (fmt % args):
            return  # too chatty: every viewer polls this
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 256


# ---------------------------------------------------------------------------- #
# Entry point
# ---------------------------------------------------------------------------- #

def load_token(explicit: str | None, path: str) -> str:
    """Token precedence: --token, then TA_RELAY_TOKEN, then a file, else generate."""
    if explicit:
        return explicit
    if os.environ.get("TA_RELAY_TOKEN"):
        return os.environ["TA_RELAY_TOKEN"]
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            existing = fh.read().strip()
            if existing:
                return existing

    generated = secrets.token_urlsafe(24)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(generated)
    print(f"  Generated a new publish token in {path}")
    print("  Keep this secret. Casters need it; viewers never see it.")
    return generated


def parse_broadcasters(text: str) -> dict[str, str]:
    """`<id>:<channel>,<id>:<channel>`. A mistake stops the relay instead of hiding a feed."""
    found: dict[str, str] = {}
    for entry in filter(None, (part.strip() for part in text.split(","))):
        broadcaster, _, channel = (part.strip() for part in entry.partition(":"))
        if not (broadcaster.isascii() and broadcaster.isdigit() and channel):
            raise SystemExit(f"TA_BROADCASTERS: {entry!r} is not <broadcaster id>:<channel>")
        if broadcaster in found:
            raise SystemExit(f"TA_BROADCASTERS: {broadcaster} is there twice")
        found[broadcaster] = channel
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="The Archives broadcast relay")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--host", default="127.0.0.1",
                        help="bind address; put a TLS reverse proxy in front and keep this "
                             "on localhost unless you terminate TLS here")
    parser.add_argument("--token", help="shared secret casters publish with")
    parser.add_argument("--token-file", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "relay-token.txt"))
    parser.add_argument("--static", help="directory to also serve (e.g. the extension app/ "
                                         "folder, for Twitch Hosted Test)")
    args = parser.parse_args()

    legacy = os.environ.get("TA_RELAY_LEGACY_TOKEN", "1").strip() != "0"
    hub = "http://127.0.0.1:38060/hub"

    Handler.store = Store()
    Handler.token = load_token(args.token, args.token_file) if legacy else None
    Handler.auth = HubAuth(
        HubKeys(os.environ.get("TA_HUB_JWKS_URL", f"{hub}/.well-known/jwks.json")),
        os.environ.get("TA_HUB_ISSUER", "https://lca.budaslounge.com/hub"),
    )
    Handler.channels = Channels(os.environ.get("TA_HUB_CHANNELS_URL", f"{hub}/channels"))
    Handler.limit = RateLimit()
    Handler.strangers = RateLimit(REFUSALS_PER_MINUTE)
    Handler.audit = AuditLog(
        os.environ.get("TA_AUDIT_DIR", "/var/log/the-archives-relay/audit"))
    Handler.broadcasters = parse_broadcasters(os.environ.get("TA_BROADCASTERS", ""))
    Handler.channels.start()

    Handler.serves_files = bool(args.static)
    handler = functools.partial(Handler, directory=args.static)

    try:
        httpd = Server((args.host, args.port), handler)
    except OSError as exc:
        raise SystemExit(f"Could not bind {args.host}:{args.port} - {exc}") from exc

    print()
    print("  The Archives - broadcast relay")
    print("  " + "-" * 46)
    print(f"  listening   : http://{args.host}:{args.port}")
    print(f"  publishing  : POST /api/publish?channel=<name>  (Bearer token)")
    print(f"  viewers     : GET  /api/state?channel=<name>")
    print(f"  extension   : GET  /api/state?broadcaster=<id>  "
          f"({len(Handler.broadcasters)} known)")
    print(f"  old token   : {'accepted' if legacy else 'refused'}")
    if args.static:
        print(f"  static root : {args.static}")
    print()
    print("  Put a TLS reverse proxy (Caddy, nginx) in front of this -")
    print("  Twitch requires HTTPS. See RELAY.md.")
    print()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopped")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
