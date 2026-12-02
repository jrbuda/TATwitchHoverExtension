# The Archives Tournament API — static reference

This folder is a self-contained Swagger UI for the observed tournament API.
No build step and no CDN: `vendor/` contains the Swagger UI assets.

## Host it

Unzip this folder anywhere under a static web root and serve it over HTTPS:

```text
/api-docs/
  index.html
  swagger-initializer.js
  openapi.yaml
  vendor/
```

Keep `openapi.yaml` and `vendor/` relative to `index.html`.

## Try it out

Try it out is **off by default**. On the API origin (`https://thearchiveslol.com`),
open the page with `?try=1`:

```text
https://thearchiveslol.com/api-docs/?try=1
```

Same-origin requests avoid CORS and work without any API change.

If you host this on a different origin, the API's CORS policy must allow that
origin. It currently rejects `https://overlay.budaslounge.com`:

```text
{"ok":false,"error":"CORS blocked: https://overlay.budaslounge.com"}
```

To make Try it out the default on your copy, set `var interactive = true;` in
`swagger-initializer.js` (or remove the `?try=1` condition).

## Editing

- **API title/description/endpoints** — `openapi.yaml`.
- **API host** — `servers` in `openapi.yaml`; currently
  `https://thearchiveslol.com`.
- **Enable methods** — `supportedSubmitMethods` in `swagger-initializer.js`;
  currently only `GET`.
- **Theme** — the small style block in `index.html` plus `vendor/swagger-ui.css`.

## CSP

The page uses only local scripts/styles, so a `script-src 'self'` policy is
enough. Swagger UI uses inline style attributes; if your site has a strict
`style-src`, allow the stylesheet and inline styles for this path.

## Files

| File | Purpose |
|---|---|
| `index.html` | page shell and header note |
| `swagger-initializer.js` | Swagger UI configuration |
| `openapi.yaml` | OpenAPI 3.0.3 spec (13 paths, 27 schemas) |
| `vendor/swagger-ui.css` | Swagger UI styles |
| `vendor/swagger-ui-bundle.js` | Swagger UI bundle |
| `vendor/swagger-ui-standalone-preset.js` | standalone preset |
| `vendor/LICENSE` | Swagger UI license (Apache 2.0) |

The spec is an observed reference, not an official contract. It notes the
empty ban-stats feed, the cross-tournament `/player/profile` behavior, and
deriving split start from the earliest played game.
