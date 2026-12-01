/* ==========================================================================
   Deployment configuration.

   This is the one file to edit when deploying. Everything else is driven from
   here or from the query string.

   Two deployment shapes:

   1. OBS / desktop (bridge on the caster's PC)
        dataUrl: ''   -> same origin, i.e. http://127.0.0.1:8770
      The overlay is served by bridge.py, so "same origin" is already correct.

   2. Twitch extension (viewers' browsers)
        dataUrl: 'https://overlay.example.com'
      Viewers cannot reach the caster's machine, so this must point at the
      public relay. Baked in here because viewers load the extension with no
      query string.
   ========================================================================== */

window.TA = window.TA || {};

window.TA.CONFIG = {
  /* Base URL for live match data. '' means same origin. */
  dataUrl: '',

  /* Player-history service (ranked, champion W/L, recent form). Empty would
     fall back to <dataUrl>/stats; the public relay is used explicitly so the
     OBS build gets history too, not just the Twitch extension. */
  statsUrl: 'https://overlay.budaslounge.com/stats',

  /* How often to poll for the live roster, in milliseconds.
     Only used when there is no push channel. */
  pollMs: 2000,

  /* Shown in the card footer so a viewer can tell which data they are seeing. */
  environment: 'local'
};
