/* ==========================================================================
   Live match source: polls the local bridge (bridge.py) for who is in which slot.

   The bridge re-serves Riot's Live Client Data API over plain localhost HTTP,
   because a browser cannot read https://127.0.0.1:2999 directly.

   Payload shape (see bridge.py):
     { connected, phase, gameTimeSeconds, blue: [PlayerSlot x5], red: [...] }
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});
  TA.matchSources = TA.matchSources || {};

  TA.matchSources.live = {
    id: 'live',
    label: 'Live',
    /* '' = same origin (the bridge serving this page). Overridden for the Twitch
       extension by js/config.js, which points at the public relay. */
    apiBase: (TA.CONFIG && TA.CONFIG.dataUrl) || '',
    intervalMs: (TA.CONFIG && TA.CONFIG.pollMs) || 2000,
    _timer: null,
    _onUpdate: null,
    _status: { connected: false, message: 'starting' },

    start: function (onUpdate) {
      this._onUpdate = onUpdate;
      var self = this;
      var poll = function () { self._poll(); };
      poll();
      if (this._timer) clearInterval(this._timer);
      this._timer = setInterval(poll, this.intervalMs);
    },

    stop: function () {
      if (this._timer) {
        clearInterval(this._timer);
        this._timer = null;
      }
    },

    status: function () {
      return this._status;
    },

    _poll: function () {
      var self = this;
      fetch(this.apiBase + '/api/state', { cache: 'no-store' })
        .then(function (r) {
          if (!r.ok) throw new Error('bridge returned HTTP ' + r.status);
          return r.json();
        })
        .then(function (data) {
          self._status = {
            connected: !!data.connected,
            message: data.connected ? '' : 'no game in progress'
          };
          self._onUpdate(data);
        })
        .catch(function (err) {
          /* No bridge at all: the overlay should degrade, not break. */
          self._status = { connected: false, message: err.message };
          self._onUpdate(null);
        });
    }
  };
})();
