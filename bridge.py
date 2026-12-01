"""The Archives - broadcast overlay bridge.

A single, dependency-free local helper. It does two jobs:

  1. Serves the overlay to OBS.
  2. Reads the running League spectator client and exposes *which champion is in
     which slot*, so the overlay shows real players instead of a demo roster.

Why a bridge is needed at all: Riot's Live Client Data API lives at
https://127.0.0.1:2999 with a self-signed certificate and no CORS headers, so a
browser (which is what an OBS Browser Source is) cannot read it directly. This
process reads it with certificate verification off and re-serves it over plain
HTTP on localhost.

Read-only: it only ever GETs /liveclientdata/allgamedata. It never talks to the
game, the lobby, or the client in any other way.

Usage:
    python bridge.py [--port 8770] [--no-open]
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import os
import socket
import socketserver
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

LIVE_URL = "https://127.0.0.1:2999/liveclientdata/allgamedata"
POLL_SECONDS = 2.0
REQUEST_TIMEOUT = 3.0

# Top -> bottom, which is the order the spectator HUD draws the side rails and
# therefore the order the overlay's hotspots expect.
POSITION_ORDER = {"TOP": 0, "JUNGLE": 1, "MIDDLE": 2, "BOTTOM": 3, "UTILITY": 4}

# ---------------------------------------------------------------------------- #
# Live client polling
# ---------------------------------------------------------------------------- #

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE


def normalize(all_game_data: dict) -> dict:
    """Turn Riot's allgamedata into the roster shape the overlay consumes.

    championName is deliberately passed through as the client reports it
    (e.g. "Kai'Sa", "Wukong"). The overlay resolves those to Data Dragon ids
    using Data Dragon's own name table, so there is no alias list to maintain
    here or to go stale on a new champion release.
    """
    players = all_game_data.get("allPlayers") or []

    teams: dict[str, list] = {"blue": [], "red": []}

    for side, riot_side in (("blue", "ORDER"), ("red", "CHAOS")):
        group = [p for p in players if str(p.get("team", "")).upper() == riot_side]
        group.sort(key=lambda p: (
            POSITION_ORDER.get(str(p.get("position", "")).upper(), 99),
            str(p.get("riotId") or p.get("summonerName") or ""),
        ))

        for index, player in enumerate(group[:5]):
            scores = player.get("scores") or {}
            teams[side].append({
                "slot": f"{side}-{index + 1}",
                "displayName": player.get("riotId") or player.get("summonerName") or "Unknown",
                "championName": player.get("championName"),
                "position": player.get("position"),
                "level": player.get("level"),
                "kills": scores.get("kills"),
                "deaths": scores.get("deaths"),
                "assists": scores.get("assists"),
                "creepScore": scores.get("creepScore"),
                "wardScore": scores.get("wardScore"),
                "isDead": player.get("isDead"),
                "respawnTimer": player.get("respawnTimer"),
            })

    game_data = all_game_data.get("gameData") or {}

    return {
        "connected": True,
        "phase": "InProgress",
        "gameTimeSeconds": game_data.get("gameTime"),
        "gameMode": game_data.get("gameMode"),
        "blue": teams["blue"],
        "red": teams["red"],
    }


DISCONNECTED = {
    "connected": False,
    "phase": "Disconnected",
    "gameTimeSeconds": None,
    "blue": [],
    "red": [],
}


class LivePoller:
    """Polls the Live Client Data API on a background thread."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._state = dict(DISCONNECTED)
        self._error: str | None = "not polled yet"
        self._last_success: float | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        thread = threading.Thread(target=self._run, name="live-poller", daemon=True)
        thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._poll_once()
            self._stop.wait(POLL_SECONDS)

    def _poll_once(self) -> None:
        request = urllib.request.Request(
            LIVE_URL, headers={"User-Agent": "TheArchivesOverlayBridge/1.0"}
        )
        try:
            with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT, context=_SSL) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            # 404 during loading screens / champ select is normal, not a failure.
            self._record_failure(f"HTTP {exc.code}")
            return
        except Exception as exc:  # noqa: BLE001 - any failure means "no game yet"
            self._record_failure(f"{type(exc).__name__}")
            return

        try:
            state = normalize(payload)
        except Exception as exc:  # noqa: BLE001 - never let a bad payload kill the poller
            self._record_failure(f"unexpected payload: {type(exc).__name__}")
            return

        with self._lock:
            self._state = state
            self._error = None
            self._last_success = time.time()

    def _record_failure(self, reason: str) -> None:
        with self._lock:
            self._state = dict(DISCONNECTED)
            self._error = reason

    def state(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self._state))  # cheap defensive copy

    def health(self) -> dict:
        with self._lock:
            connected = bool(self._state.get("connected"))
            return {
                "connected": connected,
                "error": None if connected else self._error,
                "gameTimeSeconds": self._state.get("gameTimeSeconds"),
                "blueCount": len(self._state.get("blue") or []),
                "redCount": len(self._state.get("red") or []),
                "lastSuccess": self._last_success,
                "liveUrl": LIVE_URL,
            }


class Publisher:
    """Pushes state to a public relay so viewers can reach it.

    Viewers' browsers cannot reach this machine, so without this the Twitch
    extension has nothing to read. Republishing on a fixed interval also acts as
    a heartbeat: the relay marks a channel disconnected when publishes stop, so
    a stalled caster shows the honest fallback instead of frozen data.
    """

    def __init__(self, url: str, token: str, channel: str,
                 poller: LivePoller, interval: float = 5.0) -> None:
        self.url = url
        self.token = token
        self.channel = channel
        self.poller = poller
        self.interval = interval
        self._stop = threading.Event()
        self._last_error: str | None = None
        self.published = 0

    def start(self) -> None:
        threading.Thread(target=self._run, name="publisher", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.is_set():
            self._publish_once()
            self._stop.wait(self.interval)

    def _publish_once(self) -> None:
        body = json.dumps(self.poller.state()).encode("utf-8")
        url = f"{self.url}?channel={urllib.parse.quote(self.channel)}"
        request = urllib.request.Request(
            url,
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.token}",
                "User-Agent": "TheArchivesOverlayBridge/1.0",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=5.0) as resp:
                resp.read()
        except Exception as exc:  # noqa: BLE001 - never let a relay outage stop the overlay
            message = f"{type(exc).__name__}: {exc}"
            if message != self._last_error:
                self._last_error = message
                print(f"  ! relay publish failed: {message}")
            return

        if self._last_error is not None:
            self._last_error = None
            print("  relay publish recovered")
        self.published += 1


# ---------------------------------------------------------------------------- #
# HTTP server
# ---------------------------------------------------------------------------- #

STATUS_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>The Archives overlay &mdash; status</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; background:#0b0d12; color:#f0e6d2; font:15px/1.6 "Segoe UI",system-ui,sans-serif; }
  .wrap { max-width:760px; margin:0 auto; padding:36px 24px; }
  h1 { font-size:22px; margin:0 0 4px; font-weight:600; letter-spacing:.3px; }
  .sub { color:#7d7a70; margin-bottom:26px; font-size:13px; }
  .card { background:#151922; border:1px solid #2a3040; border-radius:8px; padding:18px 20px; margin-bottom:16px; }
  .pill { display:inline-block; padding:5px 12px; border-radius:999px; font-size:13px; font-weight:600; }
  .ok   { background:rgba(60,190,110,.15); color:#5fd39a; border:1px solid rgba(60,190,110,.5); }
  .wait { background:rgba(230,170,60,.13); color:#e6b45c; border:1px solid rgba(230,170,60,.45); }
  .url { display:flex; gap:8px; align-items:center; margin-top:10px; }
  code { background:#0b0d12; border:1px solid #38415a; border-radius:4px; padding:9px 11px;
         font:13px ui-monospace,Consolas,monospace; color:#c8aa6e; flex:1; overflow-x:auto; white-space:nowrap; }
  button { background:#1e2432; color:#f0e6d2; border:1px solid #38415a; border-radius:4px;
           padding:9px 14px; font:inherit; font-size:13px; cursor:pointer; }
  button:hover { border-color:#c8aa6e; }
  ol { margin:10px 0 0; padding-left:22px; color:#a09b8c; font-size:14px; }
  ol li { margin:5px 0; }
  .k { color:#a09b8c; font-size:13px; }
  .fine { color:#565349; font-size:11.5px; margin-top:26px; line-height:1.5; }
</style></head>
<body><div class="wrap">
  <h1>The Archives &mdash; champion hover overlay</h1>
  <div class="sub">Local bridge running. Leave this window open while you cast.</div>

  <div class="card">
    <div id="status"><span class="pill wait">Starting&hellip;</span></div>
    <div class="k" id="detail" style="margin-top:8px">&nbsp;</div>
  </div>

  <div class="card">
    <div class="k">OBS Browser Source URL &mdash; width 1920, height 1080, position 0,0</div>
    <div class="url">
      <code id="obsurl">__OBS_URL__</code>
      <button onclick="copyUrl(this)">Copy</button>
    </div>
    <ol>
      <li>In OBS: <b>+</b> &rarr; <b>Browser</b></li>
      <li>Paste the URL above</li>
      <li>Width <b>1920</b>, Height <b>1080</b>, leave X and Y at <b>0</b></li>
      <li>Put the source <b>above</b> your frame artwork</li>
    </ol>
  </div>

  <div class="fine">
    The Archives Champion Hover was created under Riot Games&rsquo; &ldquo;Legal Jibber Jabber&rdquo;
    policy using assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
  </div>
</div>
<script>
function copyUrl(btn) {
  var el = document.getElementById('obsurl');
  navigator.clipboard.writeText(el.textContent).then(function () {
    var t = btn.textContent; btn.textContent = 'Copied';
    setTimeout(function () { btn.textContent = t; }, 1200);
  });
}
function tick() {
  fetch('/api/health', { cache: 'no-store' }).then(function (r) { return r.json(); }).then(function (h) {
    var s = document.getElementById('status');
    var d = document.getElementById('detail');
    if (h.connected) {
      s.innerHTML = '<span class="pill ok">League client connected</span>';
      var t = h.gameTimeSeconds;
      var mm = t == null ? '--' : String(Math.floor(t / 60)).padStart(2, '0');
      var ss = t == null ? '--' : String(Math.floor(t % 60)).padStart(2, '0');
      d.textContent = 'Game time ' + mm + ':' + ss + '  \\u00b7  ' +
        h.blueCount + ' blue / ' + h.redCount + ' red players found';
    } else {
      s.innerHTML = '<span class="pill wait">Waiting for a spectated game</span>';
      d.textContent = 'Start spectating a custom game and this will turn green. ' +
        'The overlay works either way.';
    }
  }).catch(function () {});
}
tick(); setInterval(tick, 2000);
</script>
</body></html>
"""


class Handler(http.server.SimpleHTTPRequestHandler):
    poller: LivePoller
    obs_url: str = ""

    # -- helpers ----------------------------------------------------------- #

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # Public match data, read by a Twitch iframe and by OBS.
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict) -> None:
        self._send(status, "application/json; charset=utf-8",
                   json.dumps(payload).encode("utf-8"))

    def end_headers(self) -> None:
        # Applies to static assets as well as API routes, so OBS never caches a
        # stale overlay.css or hotspots.js between casting sessions.
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    # -- routes ------------------------------------------------------------ #

    def do_OPTIONS(self) -> None:  # noqa: N802 - stdlib naming
        self._send(204, "text/plain", b"")

    def do_GET(self) -> None:  # noqa: N802 - stdlib naming
        path = urllib.parse.urlparse(self.path).path

        if path == "/api/state":
            return self._json(200, self.poller.state())
        if path == "/api/health":
            return self._json(200, self.poller.health())
        if path in ("/", "/index.html"):
            body = STATUS_PAGE.replace("__OBS_URL__", self.obs_url).encode("utf-8")
            return self._send(200, "text/html; charset=utf-8", body)

        return super().do_GET()

    def log_message(self, fmt: str, *args) -> None:
        # Keep the console readable for a non-technical operator.
        if "/api/" in (fmt % args):
            return
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


# ---------------------------------------------------------------------------- #
# Entry point
# ---------------------------------------------------------------------------- #

def app_root() -> str:
    """Locate app/ both when run from source and when frozen by PyInstaller."""
    bundled = getattr(sys, "_MEIPASS", None)
    if bundled:
        return os.path.join(bundled, "app")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "app")


def pick_port(preferred: int, attempts: int = 12) -> int:
    for offset in range(attempts):
        port = preferred + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit(
        f"Could not find a free port near {preferred}. Close whatever is using it and retry."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="The Archives overlay bridge")
    parser.add_argument("--port", type=int, default=8770)
    parser.add_argument("--no-open", action="store_true",
                        help="do not open the status page in a browser")
    parser.add_argument("--publish", metavar="URL",
                        help="public relay endpoint, e.g. https://overlay.example.com/api/publish")
    parser.add_argument("--token", help="publish token issued by the relay")
    parser.add_argument("--channel", default="default",
                        help="channel key; must match what viewers request")
    parser.add_argument("--publish-interval", type=float, default=5.0,
                        help="seconds between publishes; must be under the relay's stale "
                             "timeout so the heartbeat keeps the channel marked live")
    args = parser.parse_args()

    root = app_root()
    if not os.path.isdir(root):
        raise SystemExit(f"Could not find the overlay files at {root}")

    port = pick_port(args.port)
    base = f"http://127.0.0.1:{port}"
    # The handler serves app/ as its document root, so the overlay sits at the
    # base URL directly. Short URL = less for a caster to mistype into OBS.
    obs_url = f"{base}/overlay.html"

    poller = LivePoller()
    poller.start()

    publisher = None
    if args.publish:
        if not args.token:
            raise SystemExit(
                "--publish needs --token. The relay prints or stores the token; see RELAY.md."
            )
        publisher = Publisher(args.publish, args.token, args.channel,
                              poller, args.publish_interval)
        publisher.start()

    Handler.poller = poller
    Handler.obs_url = obs_url
    handler = functools.partial(Handler, directory=root)

    try:
        httpd = Server(("127.0.0.1", port), handler)
    except OSError as exc:
        raise SystemExit(f"Could not bind 127.0.0.1:{port} - {exc}") from exc

    print()
    print("  The Archives - champion hover overlay")
    print("  " + "-" * 46)
    print(f"  Status page : {base}")
    print(f"  OBS URL     : {obs_url}")
    if publisher:
        print(f"  Publishing  : {args.publish}  (channel '{args.channel}', "
              f"every {args.publish_interval:g}s)")
    print()
    print("  Add the OBS URL as a Browser Source (1920x1080 at 0,0).")
    print("  Waiting for a spectated game...")
    print()
    print("  Leave this window open while you cast. Ctrl+C or close to stop.")
    print()

    if not args.no_open:
        threading.Timer(1.0, lambda: webbrowser.open(base)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopped")
    finally:
        poller.stop()
        if publisher:
            publisher.stop()
        httpd.server_close()


if __name__ == "__main__":
    main()
