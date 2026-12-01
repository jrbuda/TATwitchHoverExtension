/* ==========================================================================
   Champion data sources. Every adapter returns the same normalised shape:

     summary : { id, name, title, roles[], portrait }
     detail  : summary + { patch, abilities[], stats{}, tips{} }

   abilities[]: { slot: 'Passive'|'Q'|'W'|'E'|'R', name, icon, description,
                  cooldown, cost }

   See DATA_CONTRACT.md for what we need the group website to serve.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});
  var DDRAGON = 'https://ddragon.leagueoflegends.com';
  var LOCALE = 'en_US';

  function stripTags(html) {
    if (!html) return '';
    return String(html)
      .replace(/<br\s*\/?>/gi, '\n')
      .replace(/<[^>]+>/g, '')
      .replace(/&nbsp;/g, ' ')
      .replace(/&amp;/g, '&')
      .replace(/&lt;/g, '<')
      .replace(/&gt;/g, '>')
      .replace(/&quot;/g, '"')
      .replace(/\n{2,}/g, '\n')
      .trim();
  }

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
  TA.stripTags = stripTags;
  TA.initials = initials;

  /* ------------------------------------------------------- Data Dragon --- */

  var ddVersion = null;
  var ddList = null;
  var ddDetail = {};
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
      if (ddDetail[id]) return ddDetail[id];
      await this.list();
      var r = await fetch(DDRAGON + '/cdn/' + ddVersion + '/data/' + LOCALE +
                          '/champion/' + encodeURIComponent(id) + '.json');
      if (!r.ok) throw new Error('champion/' + id + ' -> HTTP ' + r.status);
      var j = await r.json();
      var c = j.data[id];
      if (!c) throw new Error('champion/' + id + ' not in Data Dragon');

      var abilities = [];
      if (c.passive) {
        abilities.push({
          slot: 'Passive',
          name: c.passive.name,
          icon: c.passive.image
            ? DDRAGON + '/cdn/' + ddVersion + '/img/passive/' + c.passive.image.full
            : null,
          description: stripTags(c.passive.description),
          cooldown: null,
          cost: null
        });
      }
      ['Q', 'W', 'E', 'R'].forEach(function (slot, i) {
        var s = (c.spells || [])[i];
        if (!s) return;
        abilities.push({
          slot: slot,
          name: s.name,
          icon: s.image ? DDRAGON + '/cdn/' + ddVersion + '/img/spell/' + s.image.full : null,
          description: stripTags(s.description),
          cooldown: (s.cooldown && s.cooldown[0]) || null,
          cost: (s.cost && s.cost[0]) || null
        });
      });

      var st = c.stats || {};
      var out = {
        id: c.id,
        key: c.key,
        name: c.name,
        title: c.title,
        roles: c.tags || [],
        portrait: DDRAGON + '/cdn/' + ddVersion + '/img/champion/' + c.image.full,
        patch: ddVersion,
        abilities: abilities,
        stats: {
          hp: st.hp,
          hpPerLevel: st.hpperlevel,
          armor: st.armor,
          attackDamage: st.attackdamage,
          moveSpeed: st.movespeed,
          attackSpeed: st.attackspeed
        },
        tips: {}
      };
      ddDetail[id] = out;
      return out;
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

  function stubChampion(id, i) {
    var hue = (i * 41) % 360;
    return {
      id: id,
      name: id,
      title: 'offline placeholder',
      roles: ['Stub'],
      portrait: null,
      hue: hue,
      patch: 'stub',
      abilities: ['Passive', 'Q', 'W', 'E', 'R'].map(function (s) {
        return {
          slot: s,
          name: s + ' slot',
          icon: null,
          description: 'Placeholder data - no network. Slot ' + s + ' for ' + id + '.',
          cooldown: null,
          cost: null
        };
      }),
      stats: {
        hp: 500 + i * 22,
        hpPerLevel: 90,
        armor: 20 + i,
        attackDamage: 50 + i * 2,
        moveSpeed: 330,
        attackSpeed: 0.65
      },
      tips: {}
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
      var i = Math.max(0, STUB_NAMES.indexOf(id));
      return stubChampion(id, i);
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
