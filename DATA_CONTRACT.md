# Champion data contract

What the overlay needs from the group website. The overlay ships with a **Data Dragon
adapter that already works**, so this is not a blocker — but the moment a real endpoint
exists, pointing at it should be a one-line change (`?api=<base url>`), not a rewrite.

The adapter implementation is [app/js/sources.js](app/js/sources.js); the `group` source is
already written against this contract.

## Two endpoints

```
GET {base}/champions            -> { patch, champions: ChampionSummary[] }
GET {base}/champions/{id}       -> Champion
```

`{id}` is the champion's Data Dragon id (`Ahri`, `LeeSin`, `Kaisa`, `MonkeyKing`). If your
ids differ, say so and I'll map them in the adapter rather than change your data.

## Shapes

```jsonc
// ChampionSummary
{
  "id": "Ahri",
  "key": "103",
  "name": "Ahri",
  "title": "the Nine-Tailed Fox",
  "roles": ["Mage", "Assassin"],
  "portrait": "https://.../img/champion/Ahri.png"
}

// Champion: the same shape. Abilities, base stats and tips are not shown and not read.
```

### Field rules

| Field | Required | Notes |
|---|---|---|
| `id` | yes | Data Dragon id. Used as the cache key and in the URL. |
| `name`, `title` | yes | Shown verbatim. `title` is lowercase ("the Nine-Tailed Fox"). |
| `roles` | no | Up to 2 shown as tags. |
| `portrait` | no | **Absolute HTTPS URL.** A missing or 404 portrait degrades to the initials rather than a broken image. |

## Two things we need from you

1. **CORS.** The overlay runs in a Twitch iframe and fetches this directly from the viewer's
   browser. Without `Access-Control-Allow-Origin` for the extension origin, nothing loads.
   Twitch extension origins look like `https://<random>.ext-twitch.tv`. Either reflect the
   request origin or send `*` if the data is public.
   Twitch's extension CSP is an allowlist: the API origin has to be declared under
   "Allowlist for URL Fetching Domains" in the developer console before the extension can
   reach it. CORS is still required; the allowlist does not replace it.

2. **Tell us if your shape differs.** Matching the above means zero work on our side. A
   different shape means writing a mapper in [sources.js](app/js/sources.js) — cheap, but
   worth knowing early.

## Live match data (later)

Not needed for the POC. When we get to it, the overlay needs one more input: **which champion
is in which slot**, in the form

```json
{ "blue-1": "Jax", "blue-2": "Ahri", "red-1": "LeeSin", "...": "..." }
```

`blue-1..5` and `red-1..5` map directly to the ten measured hotspots
([out/hotspots.json](out/hotspots.json)). For the POC this comes from `?champs=a,b,c,...`
or the built-in mock roster in [app/js/main.js](app/js/main.js).

## Trying it right now

```bash
# offline, no network, synthetic data
overlay.html?source=stub

# live Riot static data (the default)
overlay.html?source=ddragon

# your endpoint, once it exists
overlay.html?source=group&api=https://example.com/api
```
