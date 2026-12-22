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
  var UNAVAILABLE_MS = 15000;

  function base() {
    if (TA.CONFIG && TA.CONFIG.statsUrl) {
      return String(TA.CONFIG.statsUrl).replace(/\/+$/, '');
    }
    return String((TA.CONFIG && TA.CONFIG.dataUrl) || '').replace(/\/+$/, '') + '/stats';
  }

  /* The channel's own match, asked for by the same rule as the live roster. */
  function matchUrl(path, more) {
    var query = TA.matchSources.live._query();
    if (query === null) return null;   /* Twitch has not said which channel this is */
    if (more) query += (query ? '&' : '?') + more;
    return base() + path + query;
  }

  TA.stats = {
    _cache: {},
    _inflight: {},
    _teams: null,
    _teamsInflight: null,
    _h2h: {},
    _h2hInflight: {},
    _match: {},
    _matchInflight: {},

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
      var url = matchUrl('/player', 'riotId=' + encodeURIComponent(riotId));
      if (!url) return Promise.reject(new Error('waiting for Twitch'));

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
        self._cache[riotId] = data;
        /* "No history" is remembered too, or the open card asks again the moment it is
           drawn, hundreds of times a second. Only for a while: it may be there soon. */
        if (data.unavailable) {
          setTimeout(function () {
            if (self._cache[riotId] === data) delete self._cache[riotId];
          }, UNAVAILABLE_MS);
        }
        return data;
      }).catch(function (err) {
        delete self._inflight[riotId];
        throw err;
      });

      this._inflight[riotId] = p;
      return p;
    },

    /* Team cards are shared by both top hotspots; one fetch per match. */
    teams: function (force) {
      if (force) {
        this._teams = null;
        this._teamsInflight = null;
      }
      if (this._teams) return Promise.resolve(this._teams);
      if (this._teamsInflight) return this._teamsInflight;

      var self = this;
      var url = matchUrl('/teams');
      if (!url) return Promise.reject(new Error('waiting for Twitch'));

      function attempt(n) {
        return fetch(url, { cache: 'no-store' }).then(function (r) {
          if (r.status === 202 && n < 8) {
            return new Promise(function (resolve) { setTimeout(resolve, 1200); })
              .then(function () { return attempt(n + 1); });
          }
          if (!r.ok) throw new Error('teams HTTP ' + r.status);
          return r.json();
        });
      }

      var p = attempt(0).then(function (data) {
        delete self._teamsInflight;
        self._teams = data;
        return data;
      }).catch(function (err) {
        delete self._teamsInflight;
        throw err;
      });

      this._teamsInflight = p;
      return p;
    },

    iconUrl: function (team) {
      return base() + '/icon?team=' + encodeURIComponent(team);
    },

    h2h: function (team1, team2) {
      var key = [team1, team2].sort().join('|');
      if (this._h2h[key]) return Promise.resolve(this._h2h[key]);
      if (this._h2hInflight[key]) return this._h2hInflight[key];
      var self = this;
      var url = base() + '/h2h?team1=' + encodeURIComponent(team1) +
        '&team2=' + encodeURIComponent(team2);
      var p = fetch(url, { cache: 'no-store' }).then(function (r) {
        if (!r.ok) throw new Error('h2h HTTP ' + r.status);
        return r.json();
      }).then(function (data) {
        delete self._h2hInflight[key];
        self._h2h[key] = data;
        return data;
      }).catch(function (err) {
        delete self._h2hInflight[key];
        throw err;
      });
      this._h2hInflight[key] = p;
      return p;
    },

    match: function (game) {
      var key = game.matchId;
      if (this._match[key]) return Promise.resolve(this._match[key]);
      if (this._matchInflight[key]) return this._matchInflight[key];
      var self = this;
      var q = [
        'matchId=' + encodeURIComponent(game.matchId),
        'tid=' + encodeURIComponent(game.tournamentId),
        'team1=' + encodeURIComponent(game.team1),
        'team2=' + encodeURIComponent(game.team2),
        'date=' + encodeURIComponent(game.date || ''),
        'score=' + encodeURIComponent(game.seriesScore || '')
      ].join('&');
      var p = fetch(base() + '/h2h-match?' + q, { cache: 'no-store' })
        .then(function (r) {
          if (!r.ok) throw new Error('match HTTP ' + r.status);
          return r.json();
        }).then(function (data) {
          delete self._matchInflight[key];
          self._match[key] = data.match;
          return data.match;
        }).catch(function (err) {
          delete self._matchInflight[key];
          throw err;
        });
      this._matchInflight[key] = p;
      return p;
    }
  };
})();
