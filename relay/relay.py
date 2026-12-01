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

Usage:
    python relay.py --port 8080
    python relay.py --port 8080 --token SECRET --static ../app
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import http.server
import json
import os
import secrets
import socketserver
import sys
import threading
import time
import urllib.parse

# A roster is ~1.5 KB. Anything wildly bigger is a mistake or abuse.
MAX_PUBLISH_BYTES = 64 * 1024

# After this long with no publish, report the channel as disconnected rather
# than serving frozen data that looks live.
STALE_AFTER_SECONDS = 15.0


# ---------------------------------------------------------------------------- #
# State
# ---------------------------------------------------------------------------- #

class Store:
    """In-memory, one entry per channel."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._channels: dict[str, dict] = {}

    def publish(self, channel: str, payload: dict) -> None:
        body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
        etag = '"' + hashlib.sha256(body.encode("utf-8")).hexdigest()[:24] + '"'
        with self._lock:
            self._channels[channel] = {
                "body": body,
                "etag": etag,
                "received": time.time(),
            }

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
        """Body + ETag to serve, downgrading to disconnected when stale."""
        entry = self.get(channel)
        if entry is None:
            body = json.dumps(
                {"connected": False, "phase": "Disconnected", "blue": [], "red": []},
                separators=(",", ":"), sort_keys=True,
            )
            return body, '"empty"'

        if (time.time() - entry["received"]) > STALE_AFTER_SECONDS:
            stale = json.loads(entry["body"])
            stale["connected"] = False
            stale["phase"] = "Disconnected"
            stale["stale"] = True
            body = json.dumps(stale, separators=(",", ":"), sort_keys=True)
            return body, '"stale"'

        return entry["body"], entry["etag"]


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
    token: str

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
        query = urllib.parse.parse_qs(parsed.query)
        channel = (query.get("channel") or ["default"])[0]

        if path == "/api/state":
            body, etag = self.store.connected_body(channel)

            # Cheap polling: a viewer whose copy is unchanged gets a 304 with no
            # body. Keeps a home-hosted server's upstream quiet.
            if self.headers.get("If-None-Match") == etag:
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

        return super().do_GET()

    def do_POST(self) -> None:  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path != "/api/publish":
            return self._json(404, {"error": "not found"})

        header = self.headers.get("Authorization", "")
        supplied = header[7:] if header.lower().startswith("bearer ") else ""
        # Constant-time compare so the token cannot be guessed byte by byte.
        if not supplied or not secrets.compare_digest(supplied, self.token):
            return self._json(401, {"error": "bad or missing token"})

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self._json(400, {"error": "bad content length"})
        if length <= 0 or length > MAX_PUBLISH_BYTES:
            return self._json(413, {"error": f"body must be 1..{MAX_PUBLISH_BYTES} bytes"})

        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return self._json(400, {"error": f"invalid json: {exc}"})
        if not isinstance(payload, dict):
            return self._json(400, {"error": "body must be a JSON object"})

        query = urllib.parse.parse_qs(parsed.query)
        channel = (query.get("channel") or ["default"])[0]
        # Keep the key boring: it ends up in a query string.
        channel = "".join(ch for ch in channel if ch.isalnum() or ch in "-_")[:64] or "default"

        self.store.publish(channel, payload)
        return self._json(200, {"ok": True, "channel": channel})

    def log_message(self, fmt: str, *args) -> None:
        if "/api/state" in (fmt % args):
            return  # too chatty: every viewer polls this
        sys.stderr.write("  %s\n" % (fmt % args))


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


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

    token = load_token(args.token, args.token_file)

    Handler.store = Store()
    Handler.token = token

    directory = args.static or os.path.dirname(os.path.abspath(__file__))
    handler = functools.partial(Handler, directory=directory)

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
    if args.static:
        print(f"  static root : {directory}")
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
