/* ==========================================================================
   Twitch Extension binding.

   Runs in three places:
     - Twitch video-overlay extension  -> real Twitch.ext
     - OBS Browser Source (file://)    -> shim
     - plain browser (dev harness)     -> shim

   Loading order matters: helpers.js must be first or Twitch.ext is undefined.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});
  var ext = (window.Twitch && window.Twitch.ext) ? window.Twitch.ext : null;

  /* The helper script loads everywhere, OBS included, so its presence proves nothing.
     Twitch serves the extension from its own host and adds these parameters to the URL,
     which is also what the helper itself goes by. */
  var where = window.location || {};
  var onTwitch = /\.ext-twitch\.tv$/i.test(where.hostname || '') ||
    (/[?&]anchor=/.test(where.search || '') && /[?&]mode=/.test(where.search || ''));

  TA.twitch = {
    isExtension: !!ext,
    onTwitch: onTwitch,
    auth: null,
    context: null,

    init: function (handlers) {
      handlers = handlers || {};

      if (!ext) {
        // Local shim. Public champion data needs no viewer identity, so a fake
        // authorisation is enough to exercise every code path.
        TA.twitch.auth = { channelId: 'local-dev', userId: 'local-dev', token: null };
        TA.twitch.context = { theme: 'dark', isFullscreen: false, isVideo: true };
        setTimeout(function () {
          if (handlers.authorized) handlers.authorized(TA.twitch.auth);
          if (handlers.context) handlers.context(TA.twitch.context);
        }, 0);
        return;
      }

      ext.onAuthorized(function (auth) {
        TA.twitch.auth = auth;
        if (handlers.authorized) handlers.authorized(auth);
      });

      if (ext.onContext) {
        ext.onContext(function (ctx) {
          TA.twitch.context = ctx;
          if (handlers.context) handlers.context(ctx);
        });
      }

      if (ext.onError) {
        ext.onError(function (err) {
          console.warn('[TA] Twitch extension error', err);
        });
      }
    },

    /* Twitch pauses overlay rendering when the viewer hides the player. */
    onVisibilityChanged: function (cb) {
      if (ext && ext.onVisibilityChanged) ext.onVisibilityChanged(cb);
    }
  };
})();
