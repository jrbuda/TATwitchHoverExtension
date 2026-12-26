# Twitch submission copy

Copy-ready values for the Extension Manager. Keep this in sync with the actual
build; the legal pages are served at the URLs below.

> **Read [TWITCH-PRESUBMIT.md](TWITCH-PRESUBMIT.md) first.** Abilities are
> intentionally de-scoped from v1 — do not re-add them.

## Basics

| Field | Value |
|---|---|
| Name | `The Archives — Champion Hover` |
| Type | Video – Fullscreen |
| Summary | `Hover a champion portrait on The Archives broadcast for live player stats and tournament history.` |
| General Category | Extension for Games |
| Game Category | League of Legends |
| Request Identity Link | No |
| Chat Capabilities | No |
| Configuration | No configuration |
| Testing Base URI | `https://overlay.budaslounge.com/` |
| Viewer Path | `overlay.html` |
| Video – Fullscreen View Path | `overlay.html` |
| Config Path | `config.html` |
| Privacy Policy URL | `https://overlay.budaslounge.com/legal/privacy.html` |
| EULA / ToS URL | `https://overlay.budaslounge.com/legal/terms.html` |
| Support Email | set in the Twitch console |
| Mobile | not enabled |

## Description

> The Archives Champion Hover adds a hover layer to The Archives' League of Legends
> broadcast. Hover a champion portrait down the left or right edge to see the
> player's live KDA, CS and level, plus their tournament record, ranked standing,
> record on that champion, SoloQ champion pool and last ten games. Hover the
> team-logo zones at the top for the team's tournament standing and roster. The
> card is a tooltip: it does not block the Twitch player controls.
>
> Data comes from the game on the producer's PC, our own server, Riot's public
> APIs and The Archives' tournament site. Viewers install
> nothing and are not asked to sign in. The extension does not request an
> identity link or chat permissions.
>
> The extension is released to an allowlist of tournament channels.
>
> The Archives Champion Hover was created under Riot Games' "Legal Jibber
> Jabber" policy using assets owned by Riot Games. Riot Games does not endorse
> or sponsor this project.

## Capabilities / allowlists

| Field | Value |
|---|---|
| Allowlist for URL Fetching Domains | `https://overlay.budaslounge.com`, `https://ddragon.leagueoflegends.com` |
| Allowlist for Image Domains | `https://ddragon.leagueoflegends.com`, `https://overlay.budaslounge.com` |
| Allowlist for Media Domains | *(none)* |

The tournament API is called by the stats service, and team logos are proxied
through `/stats/icon`; the viewer still contacts only Twitch, Data Dragon and
our overlay host.

## Walkthrough guide (for reviewers)

> Backend / source / game requirements: human-readable vanilla JavaScript, no
> build step and no obfuscation. No viewer account, identity link or chat
> permission. Viewer-side origins are `https://overlay.budaslounge.com` and
> `https://ddragon.leagueoflegends.com`; team logos are proxied by the overlay
> host. Every URL the front end fetches (GET only):
>
> - `https://overlay.budaslounge.com/api/state` (who is playing, every 2 s)
> - `https://overlay.budaslounge.com/stats/player`, `/stats/teams`, `/stats/h2h`,
>   `/stats/h2h-match` (statistics)
> - `https://overlay.budaslounge.com/stats/icon` (team logo images)
> - `https://ddragon.leagueoflegends.com/api/versions.json` and
>   `/cdn/<patch>/data/en_US/champion.json` (champion names)
> - `https://ddragon.leagueoflegends.com/cdn/<patch>/img/champion/` (portraits)
>
> The live match is published by our producers with their own desktop program;
> viewers never run it.
>
> **Please test on the review channel.** Each channel only ever shows its own match,
> and only The Archives' channels have one. On any other channel the extension
> shows "Waiting on the game to start…", which is correct. The review channel is
> https://www.twitch.tv/bigbuda.
>
> There is no tournament match during the review, so that channel plays a recording of
> a real one from December 2026, over and over. The game client reads out the recording
> the way it reads out a live match, so the extension gets the same data by the same
> path as during a broadcast. When the match ends it starts again within a few minutes;
> until then you see the "Waiting on the game to start" banner over the last match.
>
> Change log — v1.0.0 (first release):
> - Five-tab champion hover card: Tournament, Champion, All, SoloQ, History.
> - Live KDA/CS/level line from Riot's Live Client Data API.
> - Team cards on the two top gold logo zones.
> - Last-match fallback and a waiting state when no match is being published.
>
> Testing steps: open the review channel while live; accept the pre-release
> disclosure if shown; hover any of the ten portraits down the left or right
> edge; click through the tabs; hover either gold team-logo zone at the top;
> confirm play/pause, volume and fullscreen still work.
>
> The card opens on Tournament: the player's current team, tournament record,
> KDA/CS/KP/damage and team standing. The other tabs are Champion (season record
> for the champion in this match), All (the player's SoloQ champion pool), SoloQ
> (rank and season stats) and History (last ten games). Click a tab to switch.
>
> Hover the two gold team-logo zones at the very top of the frame for a team
> card with seed, record, team stats and the starting roster.
>
> Data without a live game: the relay keeps the last connected roster and the
> extension labels it "Last match" with a gold "Waiting on the game to start"
> banner. With no previous roster it shows a compact waiting card. That is the
> designed fallback, not an error.
>
> The hover areas lie over what the game itself draws at the edge of the picture:
> player portraits left and right, team logos at the top. They only react to
> hovering, so nothing has to be clicked near the player controls, and cards always
> open clear of the control bar.
>
> Live data for reviewers: around the clock on https://www.twitch.tv/bigbuda, for the
> whole review. If the channel is offline or shows only a waiting screen, please write
> to the support email and we will bring it back.

## Access

- **Streamer Allowlist**: `TheArchivesLoL`, `thearchiveslol2`, `thearchiveslol3`, `bigbuda`,
  `MrMonstarTV`. With a non-empty list the extension is Invite Only and does not appear in
  the public directory.
- **Testing Account Allowlist**: `bigbuda`, `UncoolBi`, `TheArchivesLoL`. The review channel
  must be on it.

## Review assets

The files are listed in [TWITCH-PRESUBMIT.md](TWITCH-PRESUBMIT.md#images).

## Before submitting

Work through [TWITCH-PRESUBMIT.md](TWITCH-PRESUBMIT.md).
