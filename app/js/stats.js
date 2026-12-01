/* ==========================================================================
   Riot stats client.

   The stats service warms one cache per match, so a hover is normally a single
   memory read on the relay host. If the warm is still running it answers 202
   and this retries briefly; the card shows a loading state meanwhile.

   Base URL: TA.CONFIG.statsUrl if set, else the data origin + /stats. That
   keeps Local Test (same origin), OBS (bridge) and the Twitch CDN build (baked
   absolute dataUrl) on one rule.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});

  function base() {
    if (TA.CONFIG && TA.CONFIG.statsUrl) {
      return String(TA.CONFIG.statsUrl).replace(/\/+$/, '');
    }
    return String((TA.CONFIG && TA.CONFIG.dataUrl) || '').replace(/\/+$/, '') + '/stats';
  }

  TA.stats = {
    _cache: {},
    _inflight: {},

    /* Synchronous peek, so a card can render immediately on re-hover. */
    cached: function (riotId) {
      return this._cache[riotId] || null;
    },

    get: function (riotId, force) {
      if (!riotId) return Promise.resolve({ unavailable: true });
      if (force) {
        delete this._cache[riotId];
        delete this._inflight[riotId];
      }
      if (this._cache[riotId]) return Promise.resolve(this._cache[riotId]);
      if (this._inflight[riotId]) return this._inflight[riotId];

      var self = this;
      var url = base() + '/player?riotId=' + encodeURIComponent(riotId);

      function attempt(n) {
        return fetch(url, { cache: 'no-store' }).then(function (r) {
          if (r.status === 202 && n < 8) {
            return new Promise(function (resolve) { setTimeout(resolve, 1200); })
              .then(function () { return attempt(n + 1); });
          }
          if (r.status === 404) return { unavailable: true };
          if (!r.ok) throw new Error('stats HTTP ' + r.status);
          return r.json();
        });
      }

      var p = attempt(0).then(function (data) {
        delete self._inflight[riotId];
        if (!data.unavailable) self._cache[riotId] = data;
        return data;
      }).catch(function (err) {
        delete self._inflight[riotId];
        throw err;
      });

      this._inflight[riotId] = p;
      return p;
    }
  };
})();
