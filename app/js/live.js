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
    /* ?channel= from the page URL. For OBS and local use only; see _query. */
    channel: '',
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

    /* Which feed to ask for, or null while that is not known. On Twitch it is always the
       channel being watched, as Twitch itself names it, whatever the page URL says. */
    _query: function () {
      if (TA.twitch && TA.twitch.onTwitch) {
        var id = TA.twitch.auth && TA.twitch.auth.channelId;
        return id ? '?broadcaster=' + encodeURIComponent(id) : null;
      }
      return this.channel ? '?channel=' + encodeURIComponent(this.channel) : '';
    },

    /* Ask now instead of at the next tick. */
    refresh: function () {
      if (this._timer) this._poll();
    },

    _poll: function () {
      var self = this;
      var query = this._query();
      if (query === null) {
        this._status = { connected: false, message: 'waiting for Twitch' };
        this._onUpdate(null);
        return;
      }
      fetch(this.apiBase + '/api/state' + query, { cache: 'no-store' })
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
