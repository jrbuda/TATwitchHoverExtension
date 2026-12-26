# Pre-submission checklist — 2026-12-25

Checked against Twitch's
[Guidelines and Policies](https://dev.twitch.tv/docs/extensions/guidelines-and-policies/),
[Submission Best Practices](https://dev.twitch.tv/docs/extensions/submission-best-practices/),
[Life Cycle](https://dev.twitch.tv/docs/extensions/life-cycle/) and
[Video Overlay Guidelines](https://dev.twitch.tv/docs/extensions/designing/video-overlay-guidelines).
The copy to paste is in [TWITCH-SUBMISSION.md](TWITCH-SUBMISSION.md).

Settled, do not re-open: abilities are not part of v1; pointer events work on all ten slots and both team
zones; released overlays need no viewer opt-in; the release is Invite Only.

## Must be done before Submit

- [x] **Deploy** `app/` and `legal/` of this version, and upload the new `dist/the-archives-overlay.zip`.
- [x] **All five channels on the server**: the hub and the relay both know them.
- [x] **Replace the texts and images** in the console.
- [x] **Hosted Test** is on.
- [ ] **The review channel is live** on `bigbuda` with data, and stays so for the whole review (1.1, 1.4).
      See below.
- [ ] **Keep the match's tournament known**: `TA_EXTRA_TOURNAMENTS=59` for the stats service
      ([stats/README.md](../stats/README.md#environment)). Without it, new sign-ups on the tournament site
      push that tournament out of the list and the Tournament tab goes empty.
- [ ] **Go through the Hosted Test matrix** below, on `bigbuda` with the review match.
- [ ] Support Email set, Author Email link clicked.
- [ ] Put the walkthrough of TWITCH-SUBMISSION.md in the console again: it now says that the review match is
      a recording and when it is live.

## The review channel

It needs three things: the Testing Account Allowlist, the hub's channel list and `TA_BROADCASTERS`.

| Channel | Testing list | Streamer list | Hub |
|---|---|---|---|
| `bigbuda` | yes | yes | yes |
| `TheArchivesLoL` | yes | yes | yes |
| `thearchiveslol2`, `thearchiveslol3`, `MrMonstarTV` | no | yes | yes |

The review runs on `bigbuda`. It keeps the extension after the release, so the next version can be reviewed
there too. The other channels are for real casts and are never used for a test.

**Reviewers may also try it on a Twitch-owned test channel.** There it can only show the waiting card, since
every channel sees its own feed. The walkthrough says so and points them to the review channel.

### A replay keeps it alive

Checked on 25 December with a replay on patch 16.24: the local API gives all ten positions, Riot IDs and
teams, and the bridge's order matched the spectator HUD on both sides. So a replay in a loop is enough.

It plays on one of our own machines, around the clock, and nobody's PC has to stay on. A review kit in a
private repository does it: it opens the replay again when it ends or breaks,
publishes the live data with this repository's `bridge.py` and a hub claim, and streams the picture.

- Replays only play on the patch they were recorded on. After a League patch the stream shows a waiting screen
  and the extension "Last match", until the kit gets a replay from the new patch.
- Between two runs the extension says "Waiting on the game to start" for a moment. That is expected.
- Use a tournament game, or the Tournament tab says "No tournament profile for this player".
- Start it a few minutes early: the stats load at the start of every run.

## Policies

| Policy | State |
|---|---|
| 1.2, 1.5 loads and configures without error | Nothing to configure; the config page says so |
| 2.2 no iframes, 2.5 readable code | Yes; the build stops on iframes and inline scripts |
| 2.7 fetched data is processed before it reaches the page | Yes: text is escaped, numbers come from our own service |
| 2.8 everything in the zip, nothing unused | Yes; the dev page and artwork are left out |
| 2.9 Extension Helper is the first script on **every** page | Fixed 25 December: `config.html` had none. The build checks it now |
| 2.12 every fetched URL listed | In the walkthrough |
| 4.1 screenshots show the real front end | New ones on 25 December |
| 4.2 description is complete | In TWITCH-SUBMISSION.md |
| 4.3 no Twitch branding, 4.4 no ads, 4.6 no links | None |
| 4.8 viewers download nothing | Right. The producers' software is allowed (4.7) |
| 4.10 global overlay rules | Do not apply: there is a Streamer Allowlist |

**Player controls.** Twitch keeps the bottom 80 px, the right 80 px and the top 90 px (or 12%) of the player
for itself. The card stays above the bottom strip at any player size, and a closed card no longer catches the
mouse. The red portraits and the team logos are inside the right and top zones, because that is where the
game draws them. They were tested on a live channel. They are hover targets, never buttons, and the
walkthrough explains it. This is the one design guideline a reviewer could still raise.

## Images

In `brand/` on the owner's PC, not in the repository.

| Field | File |
|---|---|
| Logo 100x100 | `twitch-logo-100-opaque.png` |
| Taskbar 24x24 | `twitch-taskbar-24-book.png` |
| Discovery 300x200 | `twitch-discovery-300x200.png` |
| Screenshots 1024x768 | `twitch-screenshot-1-overview`, `-2-history`, `-3-champion-pool`, `-4-team-matches` |

The screenshots are the real overlay over a real replay. Players, teams and their numbers are made up, so
that nobody appears in the listing without having agreed to it. Delete the old screenshot in the console: it
shows an ability card that no longer exists.

## Frozen by submitting

- **Streamer Allowlist**: `TheArchivesLoL`, `thearchiveslol2`, `thearchiveslol3`, `bigbuda`, `MrMonstarTV`
  (set). It makes the release Invite Only.
- **URL Fetching**: `https://overlay.budaslounge.com`, `https://ddragon.leagueoflegends.com`
- **Images**: the same two. **Media**: none.

A new origin in the viewer's browser means another review. A new source behind the relay does not.

## Hosted Test

- [ ] All ten portraits and both team logos open the right card; the tabs work.
- [ ] Play/pause, volume, settings and fullscreen work, also where a card was open a moment ago.
- [ ] Normal, theatre, fullscreen and a small player.
- [ ] Publishing stopped: gold banner, and cards labelled **Last match**.
- [ ] A new game replaces the last match.
- [ ] Console: no CSP errors. (Cloudflare's beacon only appears in Local Test.)
