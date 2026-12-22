# Pre-submission audit — 2026-12-10

**Status: code and copy are ready; screenshots are the remaining asset task. The viewer
disclosure question is resolved.**

Abilities are **intentionally out of v1**. Do not re-add them. Pointer events are **verified**
on a live channel; do not re-open red-3..red-5.

---

## Resolved: abilities are intentionally gone

The card is the five-tab stats card: Tournament, Champion, All, SoloQ, History. It renders the
champion portrait, name, title and roles, then player/tournament/ranked data. It does not render
`champ.abilities`, and that is deliberate.

The listing, walkthrough and summary have been de-scoped in
[TWITCH-SUBMISSION.md](TWITCH-SUBMISSION.md), and `AGENTS.md` now tells future agents not to
re-add abilities. `sources.js` still fetches the ability payload and some old ability CSS is
still present; that is dead weight, not a feature. Removing it is optional cleanup, not a review
blocker.

The only remaining artifact mismatch is the screenshot set, which still shows the old
single-card ability design.

## Fixed: no-live-data fallback

Previously, when no caster was publishing, the demo roster had no players, so no stats fetch
started and the card sat on “Loading player history…” forever.

Now:

- `relay/relay.py` keeps the **last connected roster** per channel. The bridge keeps publishing
  `connected: false` while it waits for the next game, so the relay no longer lets that empty
  publish overwrite the last match.
- `/api/state` returns that roster with `connected: false`, `stale: true`, `lastMatch: true`.
- The overlay shows a gold **“Waiting on the game to start — showing the last match”** banner,
  labels the card **Last match**, and still resolves the last teams’ cards and stats.
- If there is no last roster at all, hovering shows a compact **“Waiting on the game to start…”**
  card instead of a spinner.

Verified with a mock bridge, a real relay round-trip, and headless renders:
`out/fallback-last-match.png` and `out/fallback-waiting3.png`.

**Still to do:** rebuild `dist/the-archives-overlay.zip` and upload it, then update the relay as
described in [relay/RELAY.md](../relay/RELAY.md#updating-to-the-per-channel-relay). The live relay
serves the old behaviour until then.

## Remaining asset task: new screenshots

The current `brand/twitch-screenshot-1024x768.png` and close-up are from 30 November, before the
tabbed card. They show the old single-card ability UI and the old footer. Re-capture on the
dedicated streaming machine when ready.

Requirements: one or more screenshots, **1024×768, 4:3, under 10 MB**
([Life Cycle → Version Details](https://dev.twitch.tv/docs/extensions/life-cycle/#version-details)).
Use 3–5:

1. Full 16:9 broadcast frame with the card open, real team names, no debug outlines.
2. Close-up of the Tournament tab with a real player line and team standing.
3. History tab with ten games.
4. SoloQ or All tab.
5. Team card from a top logo zone, if convenient.

Do **not** use `?debug=1` captures; the green dashed hotspots and gold circles are dev aids.
`out/live-fallback.png` is a debug capture and is not usable.

### Logo / taskbar transparency

`brand/twitch-logo-100.png` is 56% transparent pixels and `brand/twitch-taskbar-24.png` is 70%.
Twitch asks you to avoid transparency in image assets. Opaque variants are ready:

- `brand/twitch-logo-100-opaque.png`
- `brand/twitch-taskbar-24-opaque.png`

Use those uploads if the transparent originals look fragile on Twitch’s light surfaces.

---

## Resolved: no viewer opt-in after release

Viewers do **not** opt in to a released overlay, and cannot disable it (only minimise it). The
channel owner activates it once; that is Twitch’s model and is unavoidable.

Twitch’s Extensions Manager Access tab says test disclosures “will disappear once the extension
is released.” That answers the earlier Invite Only ambiguity: the pre-release click-through is
only for test/unapproved builds, not for the released extension. No public direct-listing
release is needed to remove it.

The screenshot decision still stands: use a dedicated review/test channel if you can, so the
main audience never sees the test overlay or its disclosure. Add every intended channel to the
Streamer Allowlist before submitting.

---

## Submission fields that are still blank

| Field | Current state | Action |
|---|---|---|
| Extension Review Channel URL | not recorded in the repo | the group channel; extension must be activated there |
| Walkthrough Guide and Change Log | draft in `TWITCH-SUBMISSION.md`, contains `<fill in>` | fill the availability block |
| Support Email | not recorded in the repo | set it in the Twitch console |
| Author Email | not recorded | click the verification link Twitch sends |
| EULA / ToS URL | live | `https://overlay.budaslounge.com/legal/terms.html` |
| Privacy Policy URL | live | `https://overlay.budaslounge.com/legal/privacy.html` |
| Screenshot Image | stale | re-capture (above) |

List every fetched URL in the walkthrough, as policy 2.12 asks:
`https://overlay.budaslounge.com` and `https://ddragon.leagueoflegends.com`. Team logos are
served by the overlay host (`/stats/icon`), so the viewer contacts no other origin.

---

## Decisions that freeze at submission

**Streamer Allowlist.** A non-empty list makes the release Invite Only. That is right for a
single-tournament extension: it stays out of the public directory and avoids the global-overlay
policy. The test disclosure is removed on release, so Invite Only does not force viewer opt-in.
If BigBuda will be the review channel and should also keep the extension after release, add
BigBuda to the Streamer Allowlist now; changing that list after release requires another
review. Twitch reviewers themselves are staff accounts and do **not** need a Testing Account
Allowlist entry.

**Allowlist URLs.** The list freezes at submission. Today:

- URL Fetching: `https://overlay.budaslounge.com`, `https://ddragon.leagueoflegends.com`
- Image: `https://ddragon.leagueoflegends.com`, `https://overlay.budaslounge.com`
- Media: none

If resolved ability tooltips are likely in the next version or two, add
`https://raw.communitydragon.org` and `https://cdn.communitydragon.org` to **both** the image
and fetching lists now. A new viewer-side origin after release means a resubmission.

---

## Test matrix before Submit

Hosted Test, with the new relay and zip:

- [ ] A normal viewer sees the overlay with no click besides the disclosure (and note whether
      the disclosure appears at all).
- [ ] All ten champion hovers still work. Pointer events are verified; this is a smoke check,
      not a re-litigation of red-3..red-5.
- [ ] Play/pause, volume, settings and fullscreen still work.
- [ ] Normal, theatre, fullscreen and embed layouts; plus a small player window.
- [ ] With publishing stopped, the gold “Waiting on the game to start — showing the last match”
      banner appears, the card says **Last match**, and the last roster/team data remains.
- [ ] With the relay cleared/no last roster, the compact waiting card appears instead of a
      spinner.
- [ ] A new game replaces the last-match state promptly and the banner disappears.
- [ ] Browser console: no CSP violation other than the known Cloudflare
      `static.cloudflareinsights.com` beacon.

## Other review risks to close while you wait

- **Stale screenshots are still the most likely rejection.** They show an ability card
  that does not exist, an old footer and no tabs. Replace them before the version goes to
  Hosted Test: Version Details are locked in Hosted Test, so editing them later means moving
  back to Local Test, re-uploading assets and re-running Hosted Test.
- **The review channel has to be live, with a real game and the bridge publishing, during
  the stated 9 AM–5 PM PT window.** The new fallback means a missing caster no longer shows a
  stuck card, but a reviewer who only ever sees “Waiting on the game to start” or “Last match”
  has not seen the extension work. State specific times and be live at them.
- **Pre-warm the match before the window.** Stats are warmed per match and can show
  “Loading player history…” for a while (and season history streams in during the game). A
  reviewer who hovers at the very start of a game may see loading rather than data.
- **Use tournament players/teams for the review game.** The Tournament tab is resolved from
  the players in the match; a random test game with non-tournament players will show “No
  tournament profile for this player” even though the other tabs work.
- **Populate both Access lists, not just the Streamer Allowlist.** Twitch’s docs say an empty
  Testing Account Allowlist can let all streamers install the extension, and there are forum
  reports of the two allowlists getting out of sync. Put the review channel and every intended
  channel on both lists, and verify from a non-test account after release. The review channel’s
  account must be able to activate the extension there.
- **The extension is private infrastructure, not a self-serve product.** Real data requires
  your caster bridge and relay. Keep it Invite Only, say that plainly in the walkthrough, and
  do not imply a reviewer can install it on an arbitrary channel and get live data.
- **Cloudflare’s injected analytics beacon** is blocked by Twitch’s CSP and shows up as a
  console error. It is harmless, but disabling Web Analytics injection for the overlay host is
  a cheap way to keep the reviewer console clean.

## Using a Riot client replay for the review loop

A replay is a good way to keep the review channel live for hours with a stable match, **if** the
Live Client Data API is populated in replay mode. Check these before relying on it:

1. **`allPlayers[].position` is present.** The bridge sorts each team by
   `TOP / JUNGLE / MIDDLE / BOTTOM / UTILITY`. If replay positions are blank it falls back to
   alphabetical Riot ID order, which puts every card beside the wrong player while still
   looking plausible. This is the slot-ordering bug the AGENTS file warns about.
2. **`riotId` (or `summonerName`) is present and not anonymized.** Without it the player line
   is “Unknown” and the stats/tournament tabs cannot resolve.
3. **`team` is `ORDER` / `CHAOS`, five players per side**, and `gameData.gameTime` advances
   with the replay timeline.
4. **The replay is from the current patch.** League replay files are patch-bound; old official
   match replays usually will not play on a newer client.

Inspect the raw payload while the replay is running with:

```powershell
curl.exe -k https://127.0.0.1:2999/liveclientdata/allgamedata > replay.json
```

If positions are missing, do not use the replay for review until the bridge has a safe fallback
(or use a live game instead). If names are missing, the Tournament/SoloQ/History tabs will not
work for that replay.

---

## Listing copy (abilities de-scoped)

> The Archives Champion Hover adds a hover layer to The Archives’ League of Legends broadcast.
> Hover a champion portrait down the left or right edge to see the player’s live KDA, CS and
> level, plus their tournament record, ranked standing, record on that champion, SoloQ champion
> pool and last ten games. Hover the team-logo zones at the top for the team’s tournament
> standing and roster. The card is a tooltip: it does not block the Twitch player controls.
>
> Data comes from Riot’s Live Client Data API via the caster’s PC, a small public relay, and
> Riot’s public Data Dragon and Match APIs. Viewers install nothing and are not asked to sign
> in. The extension does not request an identity link or chat permissions.
>
> The extension is released to an allowlist of tournament channels.
>
> The Archives Champion Hover was created under Riot Games’ “Legal Jibber Jabber” policy using
> assets owned by Riot Games. Riot Games does not endorse or sponsor this project.

## Walkthrough skeleton

Use Twitch’s template from
[Submission Best Practices](https://dev.twitch.tv/docs/extensions/submission-best-practices/#template-for-a-helpful-walkthrough-guide-and-change-log).

> **Backend / source / game requirements**
> Human-readable vanilla JavaScript, no build step, no obfuscation. No viewer account, identity
> link or chat permission. Viewer-side origins: `https://overlay.budaslounge.com` and
> `https://ddragon.leagueoflegends.com`; team logos are proxied by the overlay host. Live match
> data depends on a broadcaster-side Python bridge that publishes to the relay; viewers never
> run it. A live game is required for real data. When no game is running, the relay keeps the
> last connected roster and the overlay labels it “Last match”; with no roster at all it shows a
> compact “Waiting on the game to start…” card.
>
> **Change log — v1.0.0 (first release)**
> - Five-tab champion hover card: Tournament, Champion, All, SoloQ, History.
> - Live KDA/CS/level line from Riot’s Live Client Data API.
> - Team cards on the two top gold logo zones.
> - Last-match fallback and waiting state when no live game is being published.
>
> **Steps for testing**
> 1. Open the review channel while live. The extension is already activated as an overlay.
> 2. Accept the pre-release disclosure if shown.
> 3. Hover any of the ten champion portraits down the left/right edge. A card opens beside it.
> 4. Click the tabs; each shows a different slice of the player’s history.
> 5. Hover either gold team logo zone at the top for the team card.
> 6. Confirm play/pause, volume and fullscreen still work.
> 7. If the gold waiting banner is visible, the caster bridge is not publishing a live game;
>    the card is showing the last match by design, not an error.
>
> **Reviewer availability (9 AM–5 PM PT)**
> `<specific dates/times when the channel is live and the bridge is publishing>`
>
> **Additional**
> The hover targets and the card tabs are the only interactive surfaces. The card sits below
> Twitch’s player controls and never covers them. Mobile is not supported (video overlay
> extension).

---

## Timing

Review is quoted at **8–14 days**, with weekends and US holidays stretching it
([Life Cycle → Review](https://dev.twitch.tv/docs/extensions/life-cycle/#review)). A submission
on 10 December realistically lands in early January. If the group needs it for a January event,
submit as soon as the screenshots and relay deploy are done.
