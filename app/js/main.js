/* ==========================================================================
   Bootstrap. Reads configuration from the query string and mounts the overlay.

   Query params (all optional):
     match=live|mock|manual      where the champion roster comes from
                                   live   - poll the local bridge (default)
                                   manual - use ?champs=
                                   mock   - built-in demo roster
     source=ddragon|stub|group   which champion-data source to use
     api=<base url>              base URL for the group source
     bridge=<base url>           where the live bridge lives (default: same origin)
     channel=<name>              which channel to show, when bridge= is the public relay;
                                 ignored on Twitch, where it is the channel being watched
     champs=a,b,c,d,e,f,g,h,i,j  blue 1-5 then red 1-5
     debug=1                     show hotspot outlines
     slot=blue-2                 pin one card open
     frame=<url>                 draw broadcast artwork behind the hotspots
     view=tournament|champion|all|ranked|history   default data tab (default tournament)
     views=blue-1:all,red-3:history             per-slot data tab overrides
     stats=<base url>            override the stats service origin
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});

  /* Demo roster. Only used when there is no live bridge, so the overlay still
     demonstrates itself. Real matches come from bridge.py. */
  var DEFAULT_MATCH = {
    'blue-1': 'Jax',
    'blue-2': 'Ahri',
    'blue-3': 'Pantheon',
    'blue-4': 'Malzahar',
    'blue-5': 'Zoe',
    'red-1': 'LeeSin',
    'red-2': 'Kaisa',
    'red-3': 'Thresh',
    'red-4': 'Orianna',
    'red-5': 'Garen'
  };

  var SLOT_ORDER = ['blue-1', 'blue-2', 'blue-3', 'blue-4', 'blue-5',
                    'red-1', 'red-2', 'red-3', 'red-4', 'red-5'];

  function params() {
    var out = {};
    var qs = location.search.replace(/^\?/, '');
    if (!qs) return out;
    qs.split('&').forEach(function (kv) {
      if (!kv) return;
      var i = kv.indexOf('=');
      var k = decodeURIComponent(i < 0 ? kv : kv.slice(0, i));
      var v = i < 0 ? '' : decodeURIComponent(kv.slice(i + 1).replace(/\+/g, ' '));
      out[k] = v;
    });
    return out;
  }

  function matchFromCsv(csv) {
    var ids = String(csv).split(',').map(function (s) { return s.trim(); });
    var m = {};
    SLOT_ORDER.forEach(function (key, i) {
      if (ids[i]) m[key] = ids[i];
    });
    return m;
  }

  function clone(o) {
    var out = {};
    Object.keys(o).forEach(function (k) { out[k] = o[k]; });
    return out;
  }

  function dataViews(q) {
    var fallback = q.view || 'tournament';
    var map = {};
    SLOT_ORDER.forEach(function (key) { map[key] = fallback; });
    if (q.views) {
      String(q.views).split(',').forEach(function (pair) {
        var i = pair.indexOf(':');
        if (i < 0) return;
        var slot = pair.slice(0, i).trim();
        var view = pair.slice(i + 1).trim();
        if (slot && view) map[slot] = view;
      });
    }
    return map;
  }

  /* Slot comes from array position, not from the payload's own slot field, so the
     ordering contract lives in exactly one place: the bridge. */
  function splitLivePayload(payload) {
    var match = {};
    var players = {};
    ['blue', 'red'].forEach(function (team) {
      var list = (payload && payload[team]) || [];
      list.slice(0, 5).forEach(function (player, index) {
        var slot = team + '-' + (index + 1);
        players[slot] = player;
        match[slot] = null;   /* filled once the name resolves */
      });
    });
    return { match: match, players: players };
  }

  function startLive(q, ui, state) {
    var live = TA.matchSources && TA.matchSources.live;
    if (!live) return;

    if (q.bridge) live.apiBase = String(q.bridge).replace(/\/+$/, '');
    if (q.channel) live.channel = String(q.channel);

    var resolvedNames = {};   /* display name -> Data Dragon id */
    var applySeq = 0;
    var misses = 0;

    function applyRoster(payload) {
      var seq = ++applySeq;
      var parsed = splitLivePayload(payload);
      var names = [];
      Object.keys(parsed.players).forEach(function (slot) {
        var n = parsed.players[slot].championName;
        if (n && resolvedNames[n] === undefined && names.indexOf(n) === -1) names.push(n);
      });

      /* ddragon knows how to map a display name to an id; other sources may not. */
      var resolverSource = state.source.idForName ? state.source : TA.sources.ddragon;

      Promise.all(names.map(function (n) {
        return resolverSource.idForName(n).then(function (id) {
          resolvedNames[n] = id;
        });
      })).then(function () {
        if (seq !== applySeq) return;   /* a newer poll already won */
        Object.keys(parsed.players).forEach(function (slot) {
          var n = parsed.players[slot].championName;
          parsed.match[slot] = n ? (resolvedNames[n] || null) : null;
        });
        ui.setMatch(parsed.match, parsed.players, {
          stale: !payload.connected,
          waiting: false
        });
      }).catch(function (err) {
        if (seq !== applySeq) return;
        console.warn('[TA] champion name resolution failed', err);
        ui.setMatch(parsed.match, parsed.players, {
          stale: !payload.connected,
          waiting: false
        });
      });
    }

    live.start(function (payload) {
      var hasRoster = !!(payload && (
        (payload.blue && payload.blue.length) ||
        (payload.red && payload.red.length)
      ));

      /* One failed request is not the end of the game: keep what is shown until
         the third in a row. */
      misses = payload ? 0 : misses + 1;
      if (!payload && misses < 3 && !state.waiting) return;

      if (!payload || (!payload.connected && !hasRoster)) {
        applySeq++;   /* cancel any name resolution still in flight */
        ui.setStatus('Waiting on the game to start\u2026', 'wait');
        ui.setMatch(state.match, {}, { waiting: true });
        return;
      }

      if (payload.connected) {
        ui.setStatus('');
      } else {
        /* The relay keeps the last connected roster and marks it stale. Show
           it, clearly labelled, while the next game is being set up. */
        ui.setStatus('Waiting on the game to start \u2014 showing the last match', 'wait');
      }
      applyRoster(payload);
    });
  }

  function boot() {
    var q = params();
    var stage = document.getElementById('ta-stage');
    if (!stage) return;

    if (q.stats && TA.CONFIG) TA.CONFIG.statsUrl = String(q.stats);

    var source = TA.pickSource(q.source || 'ddragon');
    if (source.base !== undefined) source.base = q.api || null;

    if (q.debug === '1' || q.debug === 'true' || q.debug === '') {
      stage.classList.add('ta-debug');
    }

    var mode = q.match || (q.champs ? 'manual' : 'live');

    var state = {
      source: source,
      match: q.champs ? matchFromCsv(q.champs) : clone(DEFAULT_MATCH),
      players: {},
      views: dataViews(q),
      stale: false,
      waiting: mode === 'live'
    };

    /* ?frame=<url> drops the broadcast artwork in behind the hotspots so the two
       can be compared. Dev aid only - it never runs in production. */
    if (q.frame) {
      var art = document.createElement('div');
      art.className = 'ta-art';
      art.style.backgroundImage = 'url("' + String(q.frame).replace(/["\\]/g, '') + '")';
      stage.appendChild(art);
    }

    var ui = TA.ui.mount(stage, state);

    TA.app = { state: state, ui: ui, source: source, params: q, mode: mode };

    if (mode === 'live') startLive(q, ui, state);

    TA.twitch.init({
      authorized: function () {
        /* Only now is the channel known. */
        if (mode === 'live' && TA.twitch.onTwitch) TA.matchSources.live.refresh();
      }
    });

    TA.twitch.onVisibilityChanged(function (visible) {
      stage.style.display = visible === false ? 'none' : '';
    });

    /* ?slot=blue-1 pins a card open. Useful for screenshots. */
    if (q.slot) {
      setTimeout(function () { ui.showSlot(q.slot); }, 0);
    }

    try {
      window.dispatchEvent(new CustomEvent('ta-ready', { detail: TA.app }));
    } catch (e) {
      /* CustomEvent is unavailable in some very old embedded browsers. */
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
