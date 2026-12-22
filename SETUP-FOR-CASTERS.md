# Setup — for casters

Two steps. You do them once.

---

## Step 1 — Start the overlay app

Double-click **`TheArchivesOverlay.exe`**

A black window opens and your browser opens a status page. Leave both alone.

- 🟡 **"Waiting for a spectated game"** — normal. It turns green once you're spectating.
- 🟢 **"League client connected"** — it can see the game. You're good.

You do **not** need to have the game open yet. Start the app whenever you like.

---

## Step 2 — Add it to OBS

Once ever, per scene:

1. In OBS, click **+** under *Sources* → **Browser**
2. Name it `Champion Hover` → **OK**
3. **URL** — copy it from the status page (there's a **Copy** button), or type:

   ```
   http://127.0.0.1:8770/overlay.html
   ```

4. **Width** `1920`  **Height** `1080`
5. Leave **X** and **Y** at `0`
6. **OK**

Then drag the source so it sits **above your frame artwork** in the Sources list.

That's it. It's saved in your scene from now on.

> The port in the URL must match the one in the black window. If the app says `8771`
> because `8770` was busy, use `8771`.

---

## Checking it works

Move your mouse over the stream in OBS and click **"Interact"** at the top of the preview.
Hover a champion portrait. A card should appear with the champion and the player.

**Click "Interact" again when you're done**, or your mouse clicks will keep going to the
overlay instead of OBS.

> You only need Interact to *test* it. Your viewers on Twitch hover normally.

---

## Every time you cast

1. Double-click `TheArchivesOverlay.exe`
2. Cast

OBS remembers the Browser Source, so you never add it again.

---

## If you are also feeding the Twitch extension

The OBS overlay and the Twitch extension read from two different places. OBS reads the app on
your PC; the extension reads the public relay, because a viewer's browser cannot reach your
machine. So the casting PC has to **publish**:

```
TheArchivesOverlay.exe --publish https://overlay.budaslounge.com/api/publish --token <yours>
```

Ask the maintainer for your token (it is not in this file, and never commit it). Easiest is a
shortcut with those arguments baked in. In the repo, `Publish Overlay.bat` reads
`relay\relay-token.txt` and starts the published bridge; `Start Overlay.bat` is the local/OBS
launcher and does not publish.
Leave the app running for the whole cast — the publish doubles as a heartbeat, and the
extension switches to its labelled last-match state about 15 seconds after it stops.

---

## If something looks wrong

**A gold bar across the top says "Waiting on the game to start — showing the last match"**

The app can't see a current game. The card is showing the previous game and is labelled
**Last match**; hover it and the data will say so. If there has never been a game, hovering
shows a small "Waiting on the game to start…" card instead.

- Is the app window still open?
- Are you actually spectating? The app only sees the game during a live game, not in the
  client menus or champ select.
- Did League update? Restart the app.

**No cards at all when I hover**

You probably forgot **Interact**. See *Checking it works* above.

**Nothing appears at all in OBS**

The Browser Source is below the frame artwork in the Sources list. Drag it up.

**A card shows the wrong player**

Tell whoever maintains this — that's a bug worth fixing, not something to work around.

---

## What it does and doesn't do

**Does:** reads the game you're spectating and shows which champion and which player is in
each slot, with live KDA/CS/level, tournament record, ranked standing, champion pool and recent
games on hover.

**Doesn't:** touch the game or your account. It only *reads*. It never joins a lobby, never
picks anything, never sends anything to Riot.

If you close the black window, the overlay stops updating. Open it again when you need it.
