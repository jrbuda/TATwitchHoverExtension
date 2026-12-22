# Twitch launch runbook

Everything up to the Twitch console is done. This is the remaining path, in order, with the
exact console fields and who has to do what.

> **Read [docs/TWITCH-PRESUBMIT.md](docs/TWITCH-PRESUBMIT.md) before Stage 6.** It covers the
> remaining work — new screenshots and the Invite Only disclosure question. Abilities are
> intentionally out of v1; do not re-add them.

**Already live:** relay at `https://overlay.budaslounge.com` (systemd, Apache, Cloudflare),
TLS wildcard reused, extension zip built with that origin baked in, caster exe smoke-tested.

**Extension identifiers (public, not secrets):**

| Thing | Value |
|---|---|
| Twitch Client ID / Extension ID | `58zwmfqrcibkqfpwcn1vz05zhjw3ha` |
| Extension type | Video – Fullscreen |

**Only the channel owner can do stages 1–3 and 7–8** (they need 2FA on the account that owns
the channel). Everything else can be prepared.

---

## Stage 0 — preflight (done)

```bash
curl -s https://overlay.budaslounge.com/api/health
# {"ok": true, "channels": [...]}
python tools/build_extension.py          # bakes https://overlay.budaslounge.com
```

---

## Stage 1 — account prerequisites (you, 10 min)

1. Turn on **2FA** for the Twitch account that owns the group channel. The dev console refuses
   to create an extension without it.
2. Sign in at <https://dev.twitch.tv/console/extensions> as that account and accept the
   Developer Agreement if prompted.
3. This account becomes the extension owner. If the channel is owned by a shared/org account,
   decide now — ownership is awkward to transfer later.

---

## Stage 2 — create the extension (you, 10 min)

<https://dev.twitch.tv/console/extensions> → **Create Extension**

| Field | Value |
|---|---|
| Name | `The Archives — Champion Hover` (must be unique across Twitch; add a suffix if taken) |
| Type of Extension | **Video – Fullscreen** |

Then open **Manage** / **Asset Hosting** and fill:

| Field | Value |
|---|---|
| Testing Base URI | `https://overlay.budaslounge.com/` |
| Type of Extension | Video – Fullscreen |
| Video – Fullscreen Viewer Path | `overlay.html` |
| Config Path | `config.html` |

The console refuses to leave Config Path blank (it refills `config.html` on save), even with
"No configuration" selected. `app/config.html` is a small no-op page that says there is
nothing to configure, so set the path and ship that file. It is already in the zip and already
served at `https://overlay.budaslounge.com/config.html`.

**Capabilities:**

- Request Identity Link: **No**
- Chat Capabilities: **No**
- Configuration method: **No configuration**

**Monetization:** no Bits support, no subscription status.

### Allowlists — the one that silently breaks everything

These are on the **Capabilities** tab, not Asset Hosting: three comma-separated text boxes,
pre-populated with Twitch's defaults. **Append** to each list; do not replace it.

| Box | Append |
|---|---|
| Allowlist for Image Domains | `https://ddragon.leagueoflegends.com`, `https://overlay.budaslounge.com` |
| Allowlist for Media Domains | *(nothing)* |
| Allowlist for URL Fetching Domains | `https://overlay.budaslounge.com`, `https://ddragon.leagueoflegends.com` |

Data Dragon is needed in **both** boxes: the overlay fetches `versions.json` and the champion
JSON from it (`connect-src`) *and* loads champion portraits from it (`img-src`). If
the box already contains Twitch's `https://twitch.tv, https://dev.twitch.tv` defaults, append
with commas; if that text is grey placeholder text, replace it.

### Allow more than you need today — the list freezes at submission

The console warns that the allowlist cannot be edited after submitting for review, and that
editing it later requires a re-submission. You can edit freely **until** you click Submit for
Review, so decide now, not on release day.

Two origins are plausible future dependencies:

| Future feature | Origin | Add now? |
|---|---|---|
| Resolved ability tooltips / newer icons (`docs/LEAGUECASTASSIST-INTEGRATION.md` recommends CommunityDragon) | `https://raw.communitydragon.org`, `https://cdn.communitydragon.org` | **Yes**, if that work is likely |
| Group website API (`source=group`, P1 in PLAN.md) | the group's own origin | Only if the URL is known |

Both CommunityDragon origins were checked on 2026-11-30: HTTP 200 and
`Access-Control-Allow-Origin: *`, so they work for `fetch()` as well as `<img>`. They are
community-run, not Riot; the UI already degrades to initials if they disappear, so listing
them commits us to nothing. Add them to **both** image and fetching lists if you add them.

The overlay host is also in the image list because team logos are proxied through
`/stats/icon`; viewers never load `thearchiveslol.com` directly.

Anything not on the list is not automatically fatal later: the relay is our own server, so new
data sources can be fetched and re-served **through** `overlay.budaslounge.com` without
touching CSP. The rule to remember is: a new *viewer-side* origin means a resubmission; a new
*relay-side* source is free.

If the relay is reachable but every champion portrait is an initial and every ability is a
slot letter, the image entry is usually the one that was missed — or the URL was put in the
fetch box. The generated CSP is cached per version, so after changing an allowlist, reload
the channel or move the version back and forth to Local Test.

---

## Stage 3 — Local Test (you + one helper, ~1 hour)

This is where the one remaining channel question (the pre-release disclosure) gets answered.
Pointer events are already verified; do not re-test red-3..red-5. Do not skip to Hosted Test.

1. **Go live on the group channel.** The extension only renders while the channel is live.
   A private/unlisted test stream at low bitrate is fine; nobody needs to watch.
2. Channel page → **Extensions** (or Creator Dashboard → Extensions) → **My Extensions** →
   find the extension → **Add** → **Activate** → slot **Overlay 1**.
3. Open the channel in a second browser as a normal viewer (or add a test account to
   **Testing Account Allowlist** on the Access tab first — it takes numeric account IDs).
4. **Expect a pre-release disclosure click-through.** Twitch shows viewers a disclosure for any
   extension that is not yet approved and in the directory; test accounts have to accept it.
   This is the closest thing to "opt-in" and it is the thing to measure — note how intrusive it
   looks, because it may also apply to an Invite Only release.

Then check, in this order:

1. **Does the overlay appear at all** for the viewer, with no click besides the disclosure?
2. **Do all ten hover targets still work?** Pointer events are verified (including red-3..red-5);
   this is a smoke check, not a re-investigation.
3. **Do player controls still work** while the overlay is active — play/pause, volume, settings,
   fullscreen? Twitch layers the overlay below its controls, so controls should win; confirm it.
4. **Repeat in theatre, normal and fullscreen**, and at a small player size.
5. **Feed it real data.** Either cast a real game with the bridge publishing
   (`TheArchivesOverlay.exe --publish https://overlay.budaslounge.com/api/publish --token …`),
   or publish a fixture from the repo. Instructions in [TESTING.md](TESTING.md).
   Cards should also show ranked, champion W/L and recent form, served from
   `https://overlay.budaslounge.com/stats/`. That is the same origin already on the connect-src
   allowlist, so there is no console change. If hovers show "Loading player history…" for more
   than a few seconds, check `https://overlay.budaslounge.com/stats/health`.
   The SoloQ tab fills in during the match; its footer shows `Season loading · N games` until
   the ranked history walk finishes, then switches to `Season · N ranked games`.
6. **Stop publishing** and confirm the gold "Waiting on the game to start — showing the last
   match" banner appears within ~15 s, the card says **Last match**, and the last roster stays.
   That is deliberate, not a bug.

Two things that look like problems but are not:

- **"Move To Hosted Test" is greyed out** until the zip is uploaded under **Files**. That is the
  normal Local Test state, not an error.
- **A CSP error for `static.cloudflareinsights.com`** in the browser console. Cloudflare
  injects its analytics beacon into HTML served from our relay; Twitch's CSP blocks it. It is
  harmless noise. Do not chase it, and do not disable zone analytics for it.

### Using a real spectated game

This is the best Local Test, and it does not involve LeagueCastAssist. The bridge reads
Riot's live endpoint directly:

```powershell
cd E:\code_stuff\TAStreamOverlay
$tok = (Get-Content relay\relay-token.txt -Raw).Trim()
python bridge.py --no-open --publish https://overlay.budaslounge.com/api/publish --token $tok
```

Then confirm both hops before opening Twitch:

```powershell
curl.exe -s http://127.0.0.1:8770/api/health     # connected:true, blueCount:5, redCount:5
curl.exe -s https://overlay.budaslounge.com/api/channels   # ageSeconds under 15
```

LeagueCastAssist reads the same live client but is **not** a data source for this extension
yet: it has no publish endpoint, and the overlay has no `match=castassist` adapter (the spec in
`docs/LEAGUECASTASSIST-INTEGRATION.md` is still proposed). Running it alongside the bridge is
fine — both only read. The payoff of that integration is resolved ability text, not transport,
so it is not needed for the Twitch test.

Write the results into [TESTING.md](TESTING.md) — especially the disclosure and the red-side
hover results, because they decide whether the geometry is viable as designed.

---

## Stage 4 — Hosted Test (you, 20 min)

**The last match needs the new relay.** The new zip also works with the old relay, but then the
previous match is usually gone seconds after a game ends. Upload the zip first, then update the
relay as described in [relay/RELAY.md](relay/RELAY.md#updating-to-the-per-channel-relay).
**Do not copy `relay.py` alone:** it no longer starts without its other files.

1. `python tools/build_extension.py` → `dist/the-archives-overlay.zip`.
2. Console → **Files** → **Upload Version Assets** → choose the zip. The zip root must contain
   `overlay.html`, `css/`, `js/` (it does).
3. **Move to Hosted Test** and accept. Twitch now serves the assets from its CDN.
4. Re-run the Stage 3 checks. The only thing that should change is where the files load from.
5. If you need to edit anything, you must move back to Local Test first; Hosted Test is
   read-only for version details.

---

## Stage 5 — review metadata (you, 1–2 h; some assets to prepare)

Required before you can submit:

| Field | Notes |
|---|---|
| Name, Summary, Description | Streamer-facing wording. Draft below. |
| Author Name | The group or the individual submitting. |
| Author Email | Twitch sends a verification link — click it or review mail is lost. |
| General Category | **Extension for Games**. |
| Game Category | **League of Legends**. |
| Logo Image | `brand/twitch-logo-100-opaque.png` (100×100) |
| Taskbar Icon Image | `brand/twitch-taskbar-24-opaque.png` (24×24; only used by video components, fill it anyway) |
| Discovery Image | `brand/twitch-discovery-300x200.png` (300×200, opaque) |
| Screenshot Image | `brand/twitch-screenshot-1024x768.png` (full frame) and `brand/twitch-screenshot-closeup-1024x768.png` (readable close-up), both 4:3 |
| EULA / ToS URL | `https://overlay.budaslounge.com/legal/terms.html` |
| Privacy Policy URL | `https://overlay.budaslounge.com/legal/privacy.html` |
| Support Email | set in the Twitch console |

Both legal pages are hosted outside the extension zip; copy-ready listing text and the full
submission checklist are in `docs/TWITCH-SUBMISSION.md`.

**Access tab (do this before review, not after):**

- **Streamer Allowlist**: numeric IDs of the group's channel(s). Non-empty ⇒ the released
  extension is Invite Only and never appears in the public directory.
- **Testing Account Allowlist**: numeric IDs of developers/casters who need to see test builds.
  You can always see it on your own channel.

**There is no separate Twitch reviewer account to add.** Twitch staff can see test builds; the
review team watches the **Extension Review Channel URL**, so that channel is the one that must
have the extension active. If BigBuda is the review channel, BigBuda needs to be on the
Testing Account Allowlist (it is); if BigBuda should also keep the extension after release,
add it to the Streamer Allowlist now.

Changing the Streamer Allowlist after release requires another review. Get the IDs right first.

---

## Stage 6 — submit (you, 30 min + queue)

Console → **Status** → **Submit for Review**. You need:

- **Extension Review Channel URL** — the group channel.
- **Walkthrough Guide and Change Log** — template below.

Review is currently quoted at **8–14 days**. Game-integrated extensions are asked for reviewer
availability **9 AM–5 PM PT** and a live channel; if the reviewer needs live League data, the
caster has to be running the bridge and publishing during that window. The overlay does work
without live data (last match + gold waiting banner), but say so explicitly in the walkthrough so a
missing caster is not read as a broken extension.

### Walkthrough draft

> The Archives Champion Hover is a video-overlay extension for a League of Legends tournament
> broadcast. When the channel is live, viewers hover the ten champion portraits drawn down the
> left and right edges of the broadcast frame. A tooltip card opens beside the portrait with
> the player's live KDA/CS/level, tournament record, ranked standing, champion pool and last
> ten games.
>
> Data flow: the caster's PC reads Riot's local Live Client Data API and publishes a small
> roster JSON to `https://overlay.budaslounge.com/api/publish` every 5 s. Viewers' browsers poll
> `https://overlay.budaslounge.com/api/state` (CORS enabled, no viewer identity, no cookies, no
> accounts). Champion art comes from Data Dragon at `https://ddragon.leagueoflegends.com`.
>
> To test without a live game: open the channel with the extension activated. If the relay has
> a previous game it shows that roster with a gold "Waiting on the game to start — showing the
> last match" banner and a **Last match** label; with no previous game it shows a compact
> "Waiting on the game to start…" card. That is the designed fallback, not an error.
>
> The hover targets and the card's own data tabs are interactive. The card sits below Twitch's
> player controls and never covers them; clicks on the card body do not reach the video.
>
> The Archives Champion Hover was created under Riot Games' "Legal Jibber Jabber" policy using
> assets owned by Riot Games. Riot Games does not endorse or sponsor this project.
>
> Reviewer availability for live data: _<fill in>_ (9 AM–5 PM PT).

---

## Stage 7 — release (you, 5 min)

After approval: **Release**. With a Streamer Allowlist set, the extension is visible only to
those channels and can be added from the **Invite Only** tab of their Extensions Manager.

Post-release checks:

1. Tune into the group's channel as a normal viewer — no disclosure if it is approved and
   installed; if Invite Only still shows one, that is the finding to act on.
2. Hover a few portraits at normal, theatre and fullscreen sizes.
3. Confirm the card matches the player actually in that slot (the ordering bug is the one that
   looks plausible while being wrong).

---

## Ongoing operations (me, on request)

- **Deploy code changes:** copy the whole `relay/` and `app/` folders to `/opt/the-archives/` and
  `systemctl restart the-archives-relay`; rebuild and re-upload the zip for asset changes.
- **Token rotation:** restart the relay with a new `--token` (or replace
  `/opt/the-archives/relay/relay-token.txt`) and update the caster shortcut. The old token stops
  working immediately; viewers are unaffected.
- **Health:** `curl -s https://overlay.budaslounge.com/api/health` — `channels` empty while a
  caster is streaming means the publish leg is failing; check the bridge console for
  `! relay publish failed`.
- **Logs:** `journalctl -u the-archives-relay` and
  `/var/log/apache2/ta-overlay-error.log` on `192.168.1.9`.

---

## What I need from you to finish the prep

1. Channel login with 2FA (or you drive the console and I watch/supply text).
2. The group's channel name + numeric account IDs for the two allowlists.
3. A logo/wordmark, or approval to use a neutral placeholder.
4. Sign-off on privacy policy and terms wording — these are legal statements about the group.
5. A yes/no on Invite Only (recommended) versus public directory listing.
