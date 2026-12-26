/* ==========================================================================
   Champion data sources. Every adapter returns the same normalised shape:

     { id, name, title, roles[], portrait }

   See DATA_CONTRACT.md for what we need the group website to serve.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});
  var DDRAGON = 'https://ddragon.leagueoflegends.com';
  var LOCALE = 'en_US';

  function initials(name) {
    return String(name || '?').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || '?';
  }

  /* Riot's live client reports champion *display* names ("Kai'Sa", "Wukong",
     "Nunu & Willump") while Data Dragon is keyed by id ("Kaisa", "MonkeyKing",
     "Nunu"). Normalising both to letters+digits and matching on that covers
     every current champion without a hand-maintained alias table that would go
     stale on the next release. */
  function normalizeName(value) {
    return String(value == null ? '' : value).toLowerCase().replace(/[^a-z0-9]/g, '');
  }

  var sources = {};
  TA.sources = sources;
  TA.initials = initials;

  /* ------------------------------------------------------- Data Dragon --- */

  var ddVersion = null;
  var ddList = null;
  var ddNameIndex = null;

  sources.ddragon = {
    id: 'ddragon',
    label: 'Data Dragon (live)',
    describe: function () {
      return ddVersion ? 'Riot static CDN, patch ' + ddVersion : 'Riot static CDN';
    },
    list: async function () {
      if (ddList) return ddList;
      if (!ddVersion) {
        var vr = await fetch(DDRAGON + '/api/versions.json');
        if (!vr.ok) throw new Error('versions.json -> HTTP ' + vr.status);
        ddVersion = (await vr.json())[0];
      }
      var r = await fetch(DDRAGON + '/cdn/' + ddVersion + '/data/' + LOCALE + '/champion.json');
      if (!r.ok) throw new Error('champion.json -> HTTP ' + r.status);
      var j = await r.json();
      ddList = Object.keys(j.data).map(function (k) {
        var c = j.data[k];
        return {
          id: c.id,
          key: c.key,
          name: c.name,
          title: c.title,
          roles: c.tags || [],
          portrait: DDRAGON + '/cdn/' + ddVersion + '/img/champion/' + c.image.full
        };
      }).sort(function (a, b) { return a.name.localeCompare(b.name); });
      return ddList;
    },
    detail: async function (id) {
      var champ = (await this.list()).filter(function (c) { return c.id === id; })[0];
      if (!champ) throw new Error('champion/' + id + ' not in Data Dragon');
      return champ;
    },

    /* Resolve a live-client champion display name to a Data Dragon id.
       Returns null for anything unrecognised rather than guessing. */
    idForName: async function (displayName) {
      await this.list();
      if (!ddNameIndex) {
        ddNameIndex = {};
        ddList.forEach(function (c) {
          ddNameIndex[normalizeName(c.name)] = c.id;
          ddNameIndex[normalizeName(c.id)] = c.id;
        });
      }
      return ddNameIndex[normalizeName(displayName)] || null;
    }
  };

  /* ------------------------------------------------------------- Stub --- */

  var STUB_NAMES = ['Aurelion', 'Brann', 'Corvin', 'Dahlia', 'Ezek',
                    'Fiora', 'Grimm', 'Halia', 'Ilya', 'Juno'];

  function stubChampion(id) {
    return {
      id: id,
      name: id,
      title: 'offline placeholder',
      roles: ['Stub'],
      portrait: null
    };
  }

  sources.stub = {
    id: 'stub',
    label: 'Stub (offline)',
    describe: function () { return 'Synthetic placeholder data, no network required'; },
    list: async function () {
      return STUB_NAMES.map(function (n) {
        return { id: n, name: n, title: 'offline placeholder', roles: ['Stub'], portrait: null };
      });
    },
    detail: async function (id) {
      return stubChampion(id);
    }
  };

  /* ------------------------------------------------ Group website (real) --- */

  sources.group = {
    id: 'group',
    label: 'Group website',
    base: null,
    describe: function () {
      return this.base || 'no ?api=<base url> given';
    },
    _root: function () {
      if (!this.base) throw new Error('group source needs ?api=<base url>');
      return String(this.base).replace(/\/+$/, '');
    },
    list: async function () {
      var r = await fetch(this._root() + '/champions');
      if (!r.ok) throw new Error('GET /champions -> HTTP ' + r.status);
      var j = await r.json();
      return j.champions || j;
    },
    detail: async function (id) {
      var r = await fetch(this._root() + '/champions/' + encodeURIComponent(id));
      if (!r.ok) throw new Error('GET /champions/' + id + ' -> HTTP ' + r.status);
      return await r.json();
    }
  };

  TA.pickSource = function (name) {
    return sources[name] || sources.ddragon;
  };
})();
