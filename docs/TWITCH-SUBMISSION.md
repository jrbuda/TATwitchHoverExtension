# Twitch submission copy

Copy-ready values for the Extension Manager. Keep this in sync with the actual
build; the legal pages are served at the URLs below.

## Basics

| Field | Value |
|---|---|
| Name | `The Archives — Champion Hover` |
| Type | Video – Fullscreen |
| Summary | `Hover a champion portrait on The Archives broadcast for abilities and live player stats.` |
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

## Description

> The Archives Champion Hover adds a hover layer to The Archives' League of Legends
> broadcast. Hover a champion portrait down the left or right edge to see the
> champion's abilities, the player's ranked standing, their record on that
> champion, recent games, and their current tournament/team record. Hover the
> team-logo zones at the top for the team's tournament standing and roster. The
> card is a tooltip: it does not block the Twitch player controls.
>
> Data comes from Riot's Live Client Data API via the caster's PC, a small
> public relay, and Riot's public Data Dragon and Match APIs. Viewers install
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

> Activate the extension on a live channel. Hover any champion portrait on the
> left or right edge of the video. A card opens beside the portrait.
>
> The card opens on Tournament: the player's current team, tournament record,
> KDA/CS/KP/damage and team standing. The other tabs are Champion (season record
> for the champion in this match), All (the player's SoloQ champion pool), SoloQ
> (rank and season stats) and History (last ten games). Click a tab to switch.
>
> Hover the two gold team-logo zones at the very top of the frame for a team
> card with seed, record, team stats and the starting roster.
>
> Data without a live game: the extension shows a demo roster with a red
> "Live match data unavailable" banner. That is the designed fallback, not an
> error. A live review channel with the caster bridge running will show real
> data; the bridge is a broadcaster-side tool and is not downloaded by viewers.
>
> Reviewer availability for live data: <fill in, 9am–5pm PT>.

## Access

- **Streamer Allowlist**: add the numeric ID of `thearchiveslol` (and any
  other tournament channels) before submitting. With a non-empty list the
  extension is Invite Only and will not appear in the public directory.
- **Testing Account Allowlist**: add the accounts used for Local/Hosted Test.

## Review assets

- Logo 100×100: `brand/twitch-logo-100.png`
- Taskbar 24×24: `brand/twitch-taskbar-24.png`
- Discovery 300×200: `brand/twitch-discovery-300x200.png`
- Screenshot 1024×768: `brand/twitch-screenshot-1024x768.png` and the close-up

## Before submitting

1. Host the privacy/terms pages at the URLs above.
2. Confirm the Streamer Allowlist contains the channel ID.
3. Run Local Test and Hosted Test on the real channel.
4. Check the extension description does not imply Twitch or Riot endorsement.
5. Keep the review channel live during the review window where possible.
