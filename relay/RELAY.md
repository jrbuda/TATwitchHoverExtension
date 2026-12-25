# Relay deployment

The relay is the only piece viewers' browsers talk to. It runs on your public server, 24/7.

## Why it exists

The caster's PC reads the game at `https://127.0.0.1:2999`. A viewer's browser cannot reach
that machine — it is behind NAT. So:

```
caster PC                        your server                     viewer
---------                        -----------                     ------
League spectator client
  127.0.0.1:2999
        |
        v
  bridge.py  ---- POST /api/publish ---->  relay.py  <---- GET /api/state ---- extension
  (reads game)        (Bearer token)     (in memory)         (ETag, CORS)
```

Deliberately dumb: no database, no accounts, in-memory state with a TTL. Restart it and
casters re-publish within a few seconds. It also serves the extension's static assets, which
Twitch requires during Hosted Test.

---

## This deployment (live)

The relay is running and reachable at **`https://overlay.budaslounge.com`**.

| Piece | Value |
|---|---|
| Host | `192.168.1.9` (`webserver`, Ubuntu 22.04) |
| Public HTTPS | `https://overlay.budaslounge.com` (Cloudflare → Apache 443) |
| Relay bind | `127.0.0.1:38040` (`--static /opt/the-archives/app`) |
| Service | `the-archives-relay.service`, enabled, runs as `www-data` |
| Files | `/opt/the-archives/relay/relay.py`, `/opt/the-archives/app/` |
| Apache vhost | `/etc/apache2/sites-available/overlay.budaslounge.com.conf` |
| Who may publish | whoever holds the channel's overlay claim in LeagueCastAssist (LCA), checked with the LCA Hub's public keys |
| Audit log | `/var/log/the-archives-relay/audit` |
| Old shared token | `/opt/the-archives/relay/relay-token.txt` (0600, `www-data`), until it is switched off |
| DNS | `overlay` CNAME → `budaslounge.com`, proxied (Cloudflare) |

The vhost reuses the existing `*.budaslounge.com` certificate, so there is nothing new to
issue or renew. Only the relay is exposed; `app/assets/` (the group's artwork) and
`app/index.html` are deliberately not copied to the server.

Operational notes:

- **Cloudflare rewrites the relay's ETag to a weak ETag**, so the `304` polling optimisation
  does not fire through the proxy. Viewers still get `Cache-Control: no-store`; only the
  bandwidth saving is lost.
- **Cloudflare Web Analytics injects a beacon `<script>` into HTML responses** on this zone.
  The shipped extension zip is served from Twitch's CDN, so release assets are unaffected.
  During Hosted Test that beacon may be blocked by Twitch's CSP — console noise, not a
  functional problem.
- Redeploy the code with `rsync`/`scp` to `/opt/the-archives/`, then
  `sudo systemctl restart the-archives-relay`. Copy the whole `relay/` folder, never
  `relay.py` alone.

### What it needs besides `relay.py`

1. `hubauth.py` and `audit.py` next to it, and the packages in `relay/requirements.txt` for the Python that
   runs it.
2. The LCA Hub: the relay gets its channel list and the keys for checking producers' tokens from it.
3. `TA_BROADCASTERS=<twitch id>:<channel>,...` in the service's environment. Without it the extension gets
   no data on any channel.
4. A folder for its audit log: `LogsDirectory=the-archives-relay` in the unit.

---

## 1. Run it

Copy the `relay/` folder and the `app/` folder to the server:

```
/opt/the-archives/
  relay/                <- the whole folder
  app/                 <- extension assets, served for Twitch Hosted Test
```

Start it:

```bash
python3 relay/relay.py --port 8080 --static /opt/the-archives/app
```

Producers publish with LCA: its token names the channel they claimed, and the relay checks it with the
hub's keys. The rules are in
[the integration contract](https://github.com/jrbuda/LeagueCastAssist/blob/main/docs/integration/CONTRACT.md)
(sections 3.5 and 11.2).

The relay also prints the **old shared token**, stored in `relay/relay-token.txt`. It is a secret, lets its
owner publish to any channel, and only exists for producers who do not use LCA yet. Set
`TA_RELAY_LEGACY_TOKEN=0` to refuse it. It is also refused for a minute after LeagueCastAssist
published to the same channel, so an old bridge that somebody forgot cannot replace a live game.

### Options

| Flag | Default | Notes |
|---|---|---|
| `--host` | `127.0.0.1` | Keep on localhost and terminate TLS in a reverse proxy. |
| `--port` | `8080` | |
| `--token` | generated | Or env `TA_RELAY_TOKEN`, or `relay-token.txt`. |
| `--static` | script dir | Directory of extra files to serve, e.g. `app/`. |

| Environment | Default | Notes |
|---|---|---|
| `TA_BROADCASTERS` | empty | Twitch broadcaster ids and their channels: `<id>:<channel>,...` |
| `TA_HUB_CHANNELS_URL`, `TA_HUB_JWKS_URL` | the hub on the same machine | channel list and public keys |
| `TA_HUB_ISSUER` | `https://lca.budaslounge.com/hub` | must match the tokens exactly |
| `TA_RELAY_LEGACY_TOKEN` | `1` | `0` refuses the old shared token |
| `TA_AUDIT_DIR` | `/var/log/the-archives-relay/audit` | |

---

## 2. Put TLS in front of it

**Twitch requires HTTPS.** The extension will not load over plain HTTP.

Caddy is the least work — it gets a certificate automatically:

```
overlay.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

nginx equivalent:

```nginx
server {
    listen 443 ssl;
    server_name overlay.example.com;
    ssl_certificate     /etc/letsencrypt/live/overlay.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/overlay.example.com/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
    }
}
```

CORS is already handled by the relay, so no extra headers are needed.

### Keep it running

Linux — `/etc/systemd/system/the-archives-relay.service`:

```ini
[Unit]
Description=The Archives relay
After=network.target

[Service]
WorkingDirectory=/opt/the-archives
ExecStart=/usr/bin/python3 relay/relay.py --port 8080 --static /opt/the-archives/app
Restart=always
RestartSec=3
User=www-data

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now the-archives-relay
```

Windows — either NSSM, or a Task Scheduler task with trigger *At startup*, action
`python.exe`, arguments `relay\relay.py --port 8080 --static C:\the-archives\app`, and
*Run whether user is logged on or not*.

---

## 3. Point the caster at it

**With LCA:** sign in, claim the channel with **Overlay** ticked, and leave LCA running on the PC that has the
game open. There is nothing to configure.

**Without LCA**, as long as the old shared token is accepted:

```bash
python bridge.py --publish https://overlay.example.com/api/publish \
                 --token <the token> \
                 --channel <twitch login>
```

`Start Overlay.bat` forwards its arguments, so a caster can have a shortcut with these baked
in. Republishing every 5 s doubles as a heartbeat: if the caster's machine dies or the app is
closed, the relay marks the channel disconnected within 15 s. It keeps the last connected
roster and serves it with `lastMatch: true`, so viewers see a clearly labelled last match
instead of frozen "live" data or an empty overlay.

---

## 4. Point the extension at it

Twitch serves the uploaded zip from `ext-twitch.tv`, so the **zip's** `js/config.js` must carry
an absolute URL. Do not hand-edit `app/js/config.js` for this — that would also redirect the
OBS/bridge path off localhost. Bake it in at build time instead:

```bash
python tools/build_extension.py --data-url https://overlay.budaslounge.com
```

The script rewrites only the real `dataUrl` assignment in the packaged copy, leaves the
checked-in file alone, and prints the resulting value. `TA_DATA_URL` works as an alternative
to `--data-url`.

For **Hosted Test**, set the Testing Base URI to `https://overlay.budaslounge.com/` — the relay
serves `app/` from `--static`, so the same host does both jobs.

---

## Channels

Each Twitch channel is its own stream, named by its Twitch login. The list comes from the hub, and an unknown
channel is refused. Several channels can run at once; no request ever reads or changes another channel.

The extension asks with the broadcaster id Twitch gives it, and `TA_BROADCASTERS` turns that into the
channel.

---

## Verifying it works

```bash
# 1. is the relay up and has anyone published?
curl -s https://overlay.example.com/api/channels
#    -> {"channels":[{"channel":"<twitch login>","ageSeconds":1.2,"stale":false}]}

# 2. what would a viewer see?
curl -s https://overlay.example.com/api/state?channel=<twitch login>

# 3. can I publish? (should be 401 with a bad token)
curl -s -o /dev/null -w '%{http_code}\n' -X POST \
  https://overlay.example.com/api/publish -H 'Authorization: Bearer wrong' -d '{}'
```

If `/api/channels` is empty while a caster is streaming, the caster's publish is failing —
look at the Overlay tab in LCA, or at the bridge console for `! relay publish failed`.

---

## Security notes

- **Publishing needs a claim.** LCA's token lasts a minute, counts for one channel, and is worth nothing once
  the claim ends.
- **The old shared token is the weak spot.** Anyone with it can publish to any channel. Treat it like a
  password, and switch it off when every producer uses LCA.
- **Viewer endpoints are public by design.** The data is already on a public stream.
- **No per-viewer data, no accounts, no PII** is stored. Only the roster, in memory.
- **The relay never talks to Riot.** It only accepts and serves JSON.
- `POST` bodies are capped at 64 KB and channel keys are sanitised to `[A-Za-z0-9_-]`.
- Traffic is a caster POST every 5 s plus viewer polls. Viewer polls carry an ETag, so an
  unchanged roster returns `304` with no body — cheap enough for a home connection.
