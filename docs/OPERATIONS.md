# Operations: changes, distribution, resolution

## 1. Changing it later

There are two kinds of change, and only one costs a Twitch review.

| Change | Where it lives | Twitch review? |
|---|---|---|
| New data, same card fields (tournament API, extra Riot fields) | `stats/` + relay | **No** |
| New card layout, tabs, labels, styling | `app/` (the extension zip) | **Yes** |
| Relay/host/config/token | server | No |

The extension zip is uploaded to Twitch's CDN, so any change under `app/` means a
new extension version, Hosted Test, and review (currently 8–14 days). Server
changes are live on the next deploy. Design the tournament integration
server-side for that reason.

### Tournament API integration

Have the website API called by `stats/riot_stats.py`, not by the browser:

```
browser -> https://overlay.budaslounge.com/stats/player
                    |
                    +--> Riot API (player, ranked, matches)
                    +--> https://<tournament-api>/...   (server-side, token)
```

Benefits: no new CSP allowlist, no CORS requirement on their side, their token
stays out of the browser, and you can cache/fail soft. The response should add
a `tournament` object to the existing player payload. If that object needs new
UI, that part is a reviewed extension version.

Questions to settle with the other dev:

- identity: Riot `puuid` vs Riot ID vs a tournament player id
- team/roster ids, tournament id, season/split id
- auth: server-to-server token, source IP allowlist, TLS
- timeout and failure behaviour; what the card shows when their API is down
- freshness and cache TTL
- which stats are public under Riot's API terms

### Day-to-day workflow

```bash
git checkout -b feature/tournament-stats
python tools/serve.py                 # or: python bridge.py --no-open
node tools/test_sources.js
node --check app/js/*.js
python tools/build_extension.py       # for app changes
python tools/build_exe.ps1            # for caster app changes
```

Deploy server changes to `/opt/the-archives/`, then restart
`ta-stats.service` and/or `the-archives-relay.service`. For app changes, upload
the zip in the Twitch console, run Hosted Test, then submit/release.

**Commit before handing the repo to another dev.** The working tree currently
contains all of this work uncommitted.

---

## 2. How producers use it

Two separate artifacts:

| Artifact | Who runs it | Why |
|---|---|---|
| Twitch extension | viewers' browsers (nothing to install) | the hover layer |
| `TheArchivesOverlay.exe` + token | the caster's PC | reads the game and publishes to the relay |

The producer does **not** need to install anything for viewers, and the OBS
Browser Source is optional (caster's second screen only). The caster PC must
be the machine running the League spectator client and must run:

```
TheArchivesOverlay.exe --publish https://overlay.budaslounge.com/api/publish --token <token>
```

Leave it running for the whole cast; publishing every 5 s is also the
heartbeat. The token is distributed privately and never committed.

### One token or one per producer?

There is currently **one relay publish token** for channel `default`. That is the right choice
while there is one production team and one channel: share it privately with the casters who
feed the relay. It is not a viewer credential.

- Where it lives: `/opt/the-archives/relay/relay-token.txt` on the relay host, and the
  gitignored `relay/relay-token.txt` locally.
- Rotate it if it leaks or someone leaves: restart the relay with a new `--token` (or replace
  the file) and update the caster shortcut. The old token stops working immediately.
- Per-producer tokens are not supported by the relay yet; it has a single bearer secret. LCA's
  auth system, or a small relay change mapping tokens to channels, is the point to add them.
  Until then, do not invent separate tokens in the shortcuts; they would all be the same
  secret.

### Distribution today

1. Create/release the extension once in the Twitch console.
2. Each channel owner/editor installs and activates it in Extensions Manager.
3. Each caster gets the exe, the token, and a shortcut with the publish
   arguments baked in. `SETUP-FOR-CASTERS.md` covers the caster side.
4. Keep the relay and stats services running 24/7; monitor `/api/health` and
   `/stats/health`.

### Concurrent streams

The relay supports named channels, but the extension still always asks for
`channel=default`, and `stats/riot_stats.py` watches only `default`. That is
fine for one live stream at a time. For multiple simultaneous casts you need
per-channel routing: the extension requests its Twitch `channelId`, the bridge
publishes with `--channel <id>`, and the stats watcher runs per channel. That
is a feature, not a config toggle.

### LeagueCastAssist later

LCA would publish `MatchState` to the relay (the spec is in
`LEAGUECASTASSIST-INTEGRATION.md`), replacing the bridge as the caster-side
publisher. The exe then becomes optional. Nothing here depends on LCA yet.

---

## 3. The channel

`https://www.twitch.tv/thearchiveslol` can use the extension as soon as it is
reviewed and released. The dev account owns the extension; the channel owner
or an editor activates it. For an **Invite Only** release, add the channel's
numeric ID to the Streamer Allowlist **before** submitting for review; changing
that list after release requires another review. Viewers then see it while the
channel is live, with no install.

---

## 4. 1440p and HUD scale

**No 1440p switch is needed.** All coordinates are fractions of a 16:9 frame:
the 1920×1080 canvas is scaled uniformly to the video, so a 1440p game captured
and streamed at 1080p lands on the same fractions. The artwork's 35 px ring at
1440p is 26.25 px at 1080p; the hit targets scale the same way.

What *does* move the HUD is the game's **HUD Scale** setting. If a producer
runs a non-default scale, the player panels move relative to the frame and the
hotspots shift. Resolution is safe; HUD scale is the calibration knob. If that
ever becomes a problem, the right feature is a small HUD-scale profile, not a
resolution switch. A non-16:9 capture also breaks it.

---

## 5. Health alerts

`tools/healthcheck.py` runs from a systemd timer every two minutes and posts to
a private Discord webhook on state changes only (plus one reminder every six
hours while down). It checks:

- `the-archives-relay`, `ta-stats` and `apache2` are active
- the loopback relay and stats health endpoints
- the public HTTPS health endpoints

The webhook lives at `/etc/the-archives/discord-webhook` (root:www-data, 0640)
and is never committed. State lives in `/var/lib/the-archives/health.json`.
Run a one-off test with `python3 /opt/the-archives/bin/healthcheck.py --test`.
