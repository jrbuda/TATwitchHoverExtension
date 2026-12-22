/* ==========================================================================
   Card views.

   Every tab renders the same top block (portrait, champion, score line, level,
   CS). Champion is the Summary layout; All is the SoloQ champion pool; SoloQ
   is the rank/season dashboard; History is the last ten champion games.

   The card is interactive so the tabs work; nothing else in it may be.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});

  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function initials(name) {
    return TA.initials ? TA.initials(name) : String(name || '?').slice(0, 2).toUpperCase();
  }

  function pct(v) {
    return (v === null || v === undefined || !isFinite(v)) ? '-' : Math.round(v * 100) + '%';
  }

  function dec(v, digits) {
    if (v === null || v === undefined || !isFinite(v)) return '-';
    return Number(v).toFixed(digits === undefined ? 1 : digits);
  }

  function tierText(tier) {
    if (!tier) return '';
    var t = String(tier).toLowerCase();
    return t.charAt(0).toUpperCase() + t.slice(1);
  }

  function compactNumber(n) {
    if (n === null || n === undefined || !isFinite(n)) return '-';
    if (n >= 1000000) return (n / 1000000).toFixed(1) + 'm';
    if (n >= 1000) return Math.round(n / 1000) + 'k';
    return String(n);
  }

  function duration(sec) {
    sec = Math.max(0, Math.round(sec || 0));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  function playerLine(player) {
    if (!player) return '';
    var bits = [];
    if (player.kills !== null && player.kills !== undefined) {
      bits.push(player.kills + '/' + player.deaths + '/' + player.assists);
    }
    if (player.creepScore !== null && player.creepScore !== undefined) {
      bits.push(player.creepScore + ' CS');
    }
    if (player.level !== null && player.level !== undefined) bits.push('Lv ' + player.level);
    if (player.isDead) bits.push('dead');
    if (!player.displayName && !bits.length) return '';
    return '<div class="ta-card__player">' +
      (player.displayName
        ? '<span class="ta-card__pname">' + esc(player.displayName) + '</span>'
        : '') +
      (bits.length
        ? '<span class="ta-card__pstat">' + esc(bits.join(' \u00b7 ')) + '</span>'
        : '') +
      '</div>';
  }

  function top(ctx) {
    var champ = ctx.champ || {};
    var portrait = champ.portrait
      ? '<img class="ta-card__portrait" src="' + esc(champ.portrait) + '" alt="">'
      : '<div class="ta-card__portrait ta-card__portrait--none">' + esc(initials(champ.name)) + '</div>';
    var roles = (champ.roles || []).slice(0, 2).map(function (r) {
      return '<span class="ta-card__role">' + esc(r) + '</span>';
    }).join('');
    if (ctx.stale) {
      roles = '<span class="ta-card__role ta-card__role--stale">Last match</span>' + roles;
    }

    return '<div class="ta-card__head">' + portrait +
      '<div class="ta-card__names">' +
        '<div class="ta-card__name">' + esc(champ.name) + '</div>' +
        '<div class="ta-card__title">' + esc(champ.title || '') + '</div>' +
        playerLine(ctx.player) +
      '</div>' +
      '<div class="ta-card__roles">' + roles + '</div>' +
    '</div>';
  }

  function rankLine(stats) {
    var solo = stats && stats.ranked && stats.ranked.solo;
    if (!solo) return '<div class="ta-rank"><span class="ta-rank__tier">Unranked</span></div>';
    return '<div class="ta-rank">' +
      '<span class="ta-rank__tier">' + esc(tierText(solo.tier)) + ' ' + esc(solo.rank) + '</span>' +
      '<span class="ta-rank__lp">' + esc(solo.lp) + ' LP</span>' +
      '<span class="ta-rank__record">Split ' + esc(solo.wins) + 'W ' + esc(solo.losses) +
        'L \u00b7 ' + pct(solo.winRate) + '</span>' +
    '</div>';
  }

  function winBar(rate, cls) {
    var w = Math.max(2, Math.min(100, Math.round((rate || 0) * 100)));
    return '<div class="ta-bar ' + (cls || '') + '"><i style="width:' + w + '%"></i></div>';
  }

  function formDots(form) {
    return '<span class="ta-form">' + (form || []).slice(0, 10).map(function (r) {
      return '<i class="ta-form__dot ta-form__dot--' + (r === 'W' ? 'w' : 'l') + '">' + r + '</i>';
    }).join('') + '</span>';
  }

  function champBlock(ctx, stats) {
    var champ = stats && stats.champion;
    if (!champ || !champ.games) {
      var empty = stats && stats.season && stats.season.loading
        ? 'Loading ranked history\u2026'
        : 'No games in the last ' + (stats ? stats.sample : 0);
      return '<div class="ta-col">' +
        '<div class="ta-col__k">' + esc(stats.scope || ('On ' + ctx.champ.name)) + '</div>' +
        '<div class="ta-col__sub">' + esc(empty) + '</div>' +
      '</div>';
    }
    var count = stats.season ? (champ.games || 0) : stats.sample;
    var suffix;
    if (stats.season && stats.season.loading) {
      suffix = ' \u00b7 loading';
    } else if (stats.season) {
      suffix = ' \u00b7 ' + esc(count) + ' games';
    } else {
      suffix = ' \u00b7 last ' + esc(count);
    }
    return '<div class="ta-col">' +
      '<div class="ta-col__k">' + esc(stats.scope || ('On ' + ctx.champ.name)) +
        suffix + '</div>' +
      '<div class="ta-col__big">' + champ.wins + 'W ' + champ.losses + 'L</div>' +
      '<div class="ta-col__sub">' + pct(champ.winRate) + ' \u00b7 ' + dec(champ.kda, 2) +
        ' KDA \u00b7 ' + dec(champ.csPerMin, 1) + ' CS/min</div>' +
      winBar(champ.winRate) +
    '</div>';
  }

  function recentBlock(stats) {
    var r = stats && stats.recent;
    if (!r || !r.games) return '';
    return '<div class="ta-col">' +
      '<div class="ta-col__k">Recent \u00b7 last ' + r.games + '</div>' +
      '<div class="ta-col__big">' + r.wins + 'W ' + r.losses + 'L</div>' +
      formDots(stats.recentForm) +
      '<div class="ta-col__sub">' + dec(r.kda, 2) + ' KDA \u00b7 ' + dec(r.csPerMin, 1) +
        ' CS/min</div>' +
    '</div>';
  }

  function masteryLine(stats) {
    if (!stats || !stats.mastery) return '';
    return '<span>Mastery ' + esc(stats.mastery.level) + ' \u00b7 ' +
      compactNumber(stats.mastery.points) + '</span>';
  }

  function sampleMeta(s) {
    if (s.season) {
      if (s.season.loading) {
        if (s.season.total) {
          var pct = Math.round(100 * s.season.loaded / s.season.total);
          return '<span>Season loading \u00b7 ' + pct + '%</span>';
        }
        return '<span>Season loading \u00b7 ' + s.season.loaded + ' games</span>';
      }
      if (s.season.error) return '<span>Season unavailable</span>';
      return '<span>Season \u00b7 ' + s.season.games + ' ranked games</span>';
    }
    return '<span>Sample \u00b7 last ' + esc(s.sample) + ' games</span>';
  }

  function champLine(ctx, stats) {
    var c = (stats && stats.champion) || {};
    if (!c.games) {
      return '<div class="ta-champ-line">' +
        '<span class="ta-champ-line__k">' + esc(stats.scope || ('On ' + ctx.champ.name)) + '</span>' +
        '<span>' + (stats.season && stats.season.loading
          ? 'Loading ranked history\u2026' : 'No recent games') + '</span>' +
      '</div>';
    }
    return '<div class="ta-champ-line">' +
      '<span class="ta-champ-line__k">' + esc(stats.scope || ('On ' + ctx.champ.name)) + '</span>' +
      '<b>' + c.wins + 'W ' + c.losses + 'L</b>' +
      '<span>' + pct(c.winRate) + '</span>' +
      winBar(c.winRate) +
    '</div>';
  }

  var EMPTY_AGG = {
    games: 0, wins: 0, losses: 0, winRate: null, kda: null,
    csPerMin: null, killParticipation: null, damagePerMin: null
  };

  /* Tab scoping: the card can show the current champion, all champions, or
     ranked-solo-only slices of the same cached match data. */
  function viewData(stats, view, champ) {
    if (!stats || stats.unavailable || stats.error) return stats;
    var sea = stats.season;
    var hasSeason = sea && (sea.loading || sea.games);

    if (view === 'champion') {
      if (hasSeason) {
        return {
          ranked: stats.ranked,
          mastery: stats.mastery,
          champion: sea.champion || EMPTY_AGG,
          recent: sea.champRecent || EMPTY_AGG,
          recentForm: sea.champForm || [],
          championGames: sea.championGames || [],
          sample: sea.games || 0,
          scope: 'Season \u00b7 ' + champ.name,
          season: sea
        };
      }
      return {
        ranked: stats.ranked,
        mastery: stats.mastery,
        champion: stats.champion || EMPTY_AGG,
        recent: stats.recent || EMPTY_AGG,
        recentForm: stats.recentForm || [],
        championGames: stats.championGames || [],
        sample: stats.sample || 0,
        scope: 'Sample \u00b7 ' + champ.name
      };
    }

    if (view === 'all') {
      if (hasSeason) {
        return {
          ranked: stats.ranked,
          mastery: stats.mastery,
          champion: EMPTY_AGG,
          recent: null,
          recentForm: [],
          championGames: [],
          sample: sea.games || 0,
          scope: 'All champions',
          season: sea,
          pool: sea.champions || []
        };
      }
      return {
        ranked: stats.ranked,
        mastery: stats.mastery,
        champion: stats.recent || EMPTY_AGG,
        recent: null,
        recentForm: stats.recentForm || [],
        championGames: stats.recentGames || [],
        sample: (stats.recent && stats.recent.games) || 0,
        scope: 'All champions'
      };
    }
    if (view === 'ranked') {
      if (hasSeason) {
        return {
          ranked: stats.ranked,
          mastery: stats.mastery,
          champion: sea.champion || EMPTY_AGG,
          recent: sea.recent || EMPTY_AGG,
          recentForm: sea.form || [],
          championGames: sea.championGames || [],
          sample: sea.games || 0,
          scope: 'SoloQ',
          season: sea,
          months: sea.months || []
        };
      }
      return {
        ranked: stats.ranked,
        mastery: stats.mastery,
        champion: stats.rankedChampion || EMPTY_AGG,
        recent: stats.rankedRecent || EMPTY_AGG,
        recentForm: stats.rankedForm || [],
        championGames: stats.rankedChampionGames || [],
        sample: stats.rankedSample || 0,
        scope: 'SoloQ \u00b7 ' + champ.name
      };
    }

    if (view === 'history') {
      if (hasSeason) {
        return {
          ranked: stats.ranked,
          mastery: stats.mastery,
          champion: sea.champion || EMPTY_AGG,
          recent: sea.champRecent || EMPTY_AGG,
          recentForm: sea.champForm || [],
          championGames: sea.championGames || [],
          sample: sea.games || 0,
          scope: 'Season \u00b7 ' + champ.name,
          season: sea
        };
      }
      return {
        ranked: stats.ranked,
        mastery: stats.mastery,
        champion: stats.champion || EMPTY_AGG,
        recent: stats.recent || EMPTY_AGG,
        recentForm: stats.recentForm || [],
        championGames: stats.championGames || [],
        sample: stats.sample || 0,
        scope: 'Sample \u00b7 ' + champ.name
      };
    }

    if (view === 'tournament') {
      return {
        tournament: stats.tournament || null,
        ranked: stats.ranked,
        mastery: stats.mastery
      };
    }

    return { ranked: stats.ranked, mastery: stats.mastery };
  }

  function controls(ctx) {
    var view = ctx.view || 'tournament';
    var tabs = [['tournament', 'Tournament'], ['champion', 'Champion'],
                ['all', 'All'], ['ranked', 'SoloQ'], ['history', 'History']]
      .map(function (t) {
        return '<button type="button" class="ta-tab' + (view === t[0] ? ' is-on' : '') +
          '" data-view="' + t[0] + '">' + t[1] + '</button>';
      }).join('');
    return '<div class="ta-controls"><div class="ta-tabs">' + tabs + '</div></div>';
  }

  function roleLabel(role) {
    return ({
      TOP: 'TOP', JUNGLE: 'JUNGLE', MIDDLE: 'MID', MID: 'MID',
      BOTTOM: 'BOT', ADC: 'BOT', UTILITY: 'SUPPORT', SUPPORT: 'SUPPORT'
    })[role] || role || '';
  }

  function renderTournament(ctx) {
    var t = ctx.stats && ctx.stats.tournament;
    if (!t) {
      return '<div class="ta-card__msg">No tournament profile for this player.</div>';
    }
    var standing = (t.teamStats && t.teamStats.standing) || {};
    var teamWins = standing.wins;
    if (teamWins === undefined) teamWins = t.teamStats && t.teamStats.wins;
    var teamLosses = standing.losses;
    if (teamLosses === undefined && teamWins !== undefined) {
      teamLosses = ((t.teamStats && t.teamStats.games) || 0) - teamWins;
    }
    var seed = standing.seed ? 'Seed ' + standing.seed : '';
    var teamLine = [];
    if (teamWins !== undefined) teamLine.push('Team ' + teamWins + 'W ' + teamLosses + 'L');
    if (seed) teamLine.push(seed);
    var champs = t.champions || [];
    var champName = (ctx.champ && ctx.champ.name) || '';
    var cur = null;
    champs.forEach(function (c) {
      if (String(c.champion || '').toLowerCase() === champName.toLowerCase()) cur = c;
    });
    var pool = champs.slice(0, 3).map(function (c) {
      return '<span>' + esc(c.champion) + ' <b>' + Math.round(c.winPct || 0) + '%</b></span>';
    }).join('');
    var champBlock = champName
      ? '<div class="ta-champ">' +
          '<div class="ta-champ__head">This split \u00b7 ' + esc(champName) + '</div>' +
          (cur
            ? '<div class="ta-champ__record">' + cur.wins + 'W ' + cur.losses + 'L \u00b7 ' +
                Math.round(cur.winPct || 0) + '%</div>' +
              '<div class="ta-champ__sub">' + dec(cur.kda, 2) + ' KDA \u00b7 ' +
                dec(cur.csPerMin, 1) + ' CS/min \u00b7 ' +
                Math.round(cur.dmgPerMin || 0) + ' DMG/min</div>'
            : '<div class="ta-champ__sub">No tournament games on this champion.</div>') +
        '</div>'
      : '';
    return '' +
      '<div class="ta-team">' +
        '<div class="ta-team__head">' +
          '<img class="ta-team__logo" alt="" src="' +
            esc(TA.stats.iconUrl(t.team)) + '">' +
          '<div>' +
            '<div class="ta-team__name">' + esc(t.team) + '</div>' +
            '<div class="ta-team__meta">' + esc(t.name) +
              (t.role ? ' \u00b7 ' + esc(roleLabel(t.role)) : '') + '</div>' +
          '</div>' +
        '</div>' +
      '</div>' +
      '<div class="ta-season">' +
        '<div class="ta-season__record">' + (t.wins || 0) + 'W ' + (t.losses || 0) + 'L</div>' +
        '<div class="ta-season__sub">' + Math.round(t.winPct || 0) + '% \u00b7 ' +
          dec(t.kda, 2) + ' KDA \u00b7 ' + dec(t.csPerMin, 1) + ' CS/min \u00b7 ' +
          Math.round(t.killParticipation || 0) + '% KP</div>' +
      '</div>' +
      '<div class="ta-grid">' +
        '<div class="ta-cell"><b>' + dec(t.kda, 2) + '</b><span>KDA</span></div>' +
        '<div class="ta-cell"><b>' + dec(t.csPerMin, 1) + '</b><span>CS/min</span></div>' +
        '<div class="ta-cell"><b>' + Math.round(t.killParticipation || 0) + '%</b><span>KP</span></div>' +
        '<div class="ta-cell"><b>' + Math.round(t.dmgPerMin || 0) + '</b><span>DMG/min</span></div>' +
      '</div>' +
      (teamLine.length
        ? '<div class="ta-team__standing">' + esc(teamLine.join(' \u00b7 ')) + '</div>'
        : '') +
      champBlock +
      (pool ? '<div class="ta-champ-pool">' + pool + '</div>' : '') +
      '<div class="ta-meta"><span>' + esc(t.name) + '</span>' +
        '<span>' + (t.start ? 'Since ' + esc(t.start) + ' \u00b7 ' : '') +
          (t.games || 0) + ' games</span></div>';
  }

  function goldChart(points) {
    if (!points || !points.length) return '';
    var maxMin = 1;
    var maxAbs = 1;
    points.forEach(function (p) {
      maxMin = Math.max(maxMin, p.minute || 0);
      maxAbs = Math.max(maxAbs, Math.abs(p.diff || 0));
    });
    function coords(valueFn) {
      return points.map(function (p) {
        return [
          6 + (p.minute / maxMin) * 488,
          40 - (valueFn(p.diff || 0) / maxAbs) * 30
        ];
      });
    }
    function path(c) {
      return c.map(function (p, i) {
        return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1);
      }).join(' ');
    }
    function area(c) {
      return path(c) + ' L' + c[c.length - 1][0].toFixed(1) + ' 40 ' +
        'L' + c[0][0].toFixed(1) + ' 40 Z';
    }
    var pos = coords(function (d) { return Math.max(0, d); });
    var neg = coords(function (d) { return Math.min(0, d); });
    var line = coords(function (d) { return d; });
    var linePath = path(line);
    return '<div class="ta-gold">' +
      '<div class="ta-gold__head">Gold difference</div>' +
      '<svg viewBox="0 0 500 80" role="img">' +
        '<path d="' + area(neg) + '" fill="rgba(213,107,120,.16)"/>' +
        '<path d="' + path(neg) + '" fill="none" stroke="#d56b78" stroke-width="2"/>' +
        '<path d="' + area(pos) + '" fill="rgba(100,170,230,.18)"/>' +
        '<path d="' + path(pos) + '" fill="none" stroke="#6aaee0" stroke-width="2"/>' +
        '<line x1="6" y1="40" x2="494" y2="40" stroke="#3a3428" stroke-width="1"/>' +
        '<path d="' + linePath + '" fill="none" stroke="rgba(255,255,255,.10)" stroke-width="1"/>' +
      '</svg>' +
    '</div>';
  }

  function matchTeamHtml(team, cls) {
    var players = (team.players || []).map(function (p) {
      return '<div class="ta-match__row">' +
        '<span class="ta-match__name">' + esc(p.name) + '</span>' +
        '<span>' + p.kills + '/' + p.deaths + '/' + p.assists + '</span>' +
        '<span>' + p.cs + '</span>' +
        '<span>' + compactNumber(p.damage) + '</span>' +
        '<span>' + p.kp + '%</span>' +
      '</div>';
    }).join('');
    return '<div class="ta-match__team ' + cls + '">' +
      '<div class="ta-match__head">' +
        '<span>' + esc(team.name) + '</span>' +
        '<span>' + (team.win ? 'WIN' : 'LOSS') + ' \u00b7 ' +
          team.kills + '/' + team.deaths + '/' + team.assists + '</span>' +
      '</div>' +
      '<div class="ta-match__obj">' + team.towers + ' towers \u00b7 ' +
        team.dragons + ' dragons \u00b7 ' + team.barons + ' barons \u00b7 ' +
        compactNumber(team.gold) + ' gold</div>' +
      '<div class="ta-match__cols"><span>PLAYER</span><span>K/D/A</span>' +
        '<span>CS</span><span>DMG</span><span>KP</span></div>' +
      players +
    '</div>';
  }

  function h2hBody(h2h, opponent, loading, matchState) {
    var vs = opponent ? 'vs ' + opponent.team : 'Head to head';
    if (loading) {
      return '<div class="ta-h2h__vs">' + esc(vs) + '</div>' +
        '<div class="ta-card__msg">Loading match history\u2026</div>';
    }
    var series = (h2h && h2h.series) || [];
    if (!series.length) {
      return '<div class="ta-h2h__vs">' + esc(vs) + '</div>' +
        '<div class="ta-card__msg">No previous matches between these teams.</div>';
    }
    var games = (h2h && h2h.games) || [];
    var state = matchState || {};
    var index = state.index || 0;
    var latest = state.data || (h2h && h2h.latest);
    var body = '<div class="ta-h2h__vs">' + esc(vs) + '</div>';
    if (games.length) {
      var game = games[index] || games[0];
      var date = String((latest && latest.date) || game.date || '').slice(0, 10);
      var winner = (latest && latest.winner) || game.seriesWinner || '';
      body += '<div class="ta-h2h__nav">' +
        '<button type="button" data-team-match="prev"' +
          (index <= 0 ? ' disabled' : '') + '>\u2039</button>' +
        '<span>MATCH ' + (index + 1) + ' OF ' + games.length +
          ' \u00b7 ' + esc(date) + (winner ? ' \u00b7 ' + esc(winner) + ' won' : '') +
        '</span>' +
        '<button type="button" data-team-match="next"' +
          (index >= games.length - 1 ? ' disabled' : '') + '>\u203a</button>' +
      '</div>';
      if (state.loading) {
        body += '<div class="ta-card__msg">Loading match\u2026</div>';
      }
    }
    if (latest && latest.blue && latest.red) {
      body += matchTeamHtml(latest.blue, 'is-blue') +
        matchTeamHtml(latest.red, 'is-red') +
        goldChart(latest.gold);
    }
    body += '<div class="ta-h2h">' + series.map(function (g) {
      var date = String(g.date || '').slice(0, 10);
      var score = g.score || ((g.t1Wins || 0) + '-' + (g.t2Wins || 0));
      return '<div class="ta-h2h__row">' +
        '<span class="ta-h2h__date">' + esc(date) + '</span>' +
        '<span class="ta-h2h__score">' + esc(score) + '</span>' +
        '<span class="ta-h2h__tour">' + esc(g.tournamentName || '') +
          (g.winner ? ' \u00b7 ' + esc(g.winner) : '') + '</span>' +
      '</div>';
    }).join('') + '</div>';
    return body;
  }

  function renderTeam(team, view, h2h, opponent, loading, matchState) {
    var t = team || {};
    var s = t.stats || {};
    var st = t.standing || {};
    var info = t.tournament || {};
    var wins = st.wins !== undefined ? st.wins : s.wins;
    var losses = st.losses !== undefined ? st.losses
      : (typeof s.games === 'number' && typeof wins === 'number'
        ? s.games - wins : undefined);
    var record = typeof wins === 'number' && typeof losses === 'number'
      ? wins + 'W ' + losses + 'L' : '';
    var meta = [info.name, st.seed ? 'Seed ' + st.seed : '']
      .filter(Boolean).join(' \u00b7 ');
    var roster = (t.roster || []).map(function (p) {
      var role = p.active ? (p.activeRole || p.role) : p.role;
      var roleText = roleLabel(role);
      if (p.active && !p.main && p.replacing) {
        roleText += ' \u00b7 sub for ' + p.replacing;
      }
      return '<div class="ta-roster__row' + (p.active ? ' is-active' : '') + '">' +
        '<span class="ta-roster__name">' + esc(p.gameName) +
          (p.tagLine ? ' #' + esc(p.tagLine) : '') +
          (!p.main ? ' <em>SUB</em>' : '') +
          (p.active ? ' <em class="in">IN</em>' : '') + '</span>' +
        '<span class="ta-roster__role">' + esc(roleText) + '</span>' +
      '</div>';
    }).join('');
    var tabs = '<div class="ta-team-tabs">' +
      '<button type="button" data-team-view="roster" class="' +
        (view === 'matches' ? '' : 'is-on') + '">Roster</button>' +
      '<button type="button" data-team-view="matches" class="' +
        (view === 'matches' ? 'is-on' : '') + '">Matches</button>' +
    '</div>';
    var body;
    if (view === 'matches') {
      body = h2hBody(h2h, opponent, loading, matchState);
    } else {
      body = '<div class="ta-season">' +
          '<div class="ta-season__record">' + esc(record) + '</div>' +
          '<div class="ta-season__sub">' + Math.round(s.winPct || 0) + '% \u00b7 ' +
            (s.games || 0) + ' games</div>' +
        '</div>' +
        '<div class="ta-grid">' +
          '<div class="ta-cell"><b>' + dec(s.avgKills, 1) + '</b><span>KILLS</span></div>' +
          '<div class="ta-cell"><b>' + dec(s.avgDeaths, 1) + '</b><span>DEATHS</span></div>' +
          '<div class="ta-cell"><b>' + dec(s.avgAssists, 1) + '</b><span>ASSISTS</span></div>' +
          '<div class="ta-cell"><b>' + dec(s.avgDragons, 1) + '</b><span>DRAGONS</span></div>' +
        '</div>' +
        (roster ? '<div class="ta-roster">' + roster + '</div>' : '');
    }
    return '<div class="ta-teamcard">' +
      '<div class="ta-team__head">' +
        '<img class="ta-team__logo ta-team__logo--lg" alt="" src="' +
          esc(TA.stats.iconUrl(t.team)) + '">' +
        '<div>' +
          '<div class="ta-team__name">' + esc(t.team) + '</div>' +
          '<div class="ta-team__meta">' + esc(meta) + '</div>' +
        '</div>' +
      '</div>' +
      tabs +
      body +
    '</div>';
  }

  /* --------------------------------------------------------------- designs --- */

  function summary(ctx) {
    var s = ctx.stats;
    return rankLine(s) +
      '<div class="ta-cols">' + champBlock(ctx, s) + recentBlock(s) + '</div>' +
      '<div class="ta-meta">' + masteryLine(s) +
        sampleMeta(s) + '</div>';
  }

  function history(ctx) {
    var s = ctx.stats;
    var games = (s.championGames || []).slice(0, 10);
    var rows = games.length
      ? games.map(function (g) {
          return '<div class="ta-hist">' +
            '<i class="ta-hist__res ta-hist__res--' + (g.win ? 'w' : 'l') + '">' +
              (g.win ? 'W' : 'L') + '</i>' +
            '<span class="ta-hist__kda">' + g.kills + '/' + g.deaths + '/' + g.assists + '</span>' +
            '<span class="ta-hist__cs">' + g.cs + ' CS</span>' +
            '<span class="ta-hist__csm">' + dec(g.csPerMin, 1) + ' CS/m</span>' +
            '<span class="ta-hist__kp">' + pct(g.killParticipation) + ' KP</span>' +
            '<span class="ta-hist__dmg">' + compactNumber(g.totalDamage) + ' DMG</span>' +
            '<span class="ta-hist__time">' + duration(g.durationSec) + '</span>' +
          '</div>';
        }).join('')
      : '<div class="ta-card__msg">' + (s.season && s.season.loading
          ? 'Loading ranked history\u2026'
          : 'No recent games for ' + esc(s.scope || ctx.champ.name)) + '</div>';

    return rankLine(s) +
      champLine(ctx, s) +
      '<div class="ta-history__legend">DMG = total damage to champions</div>' +
      '<div class="ta-history">' + rows + '</div>' +
      '<div class="ta-meta">' + masteryLine(s) +
        sampleMeta(s) + '</div>';
  }

  function renderPool(ctx) {
    var s = ctx.stats;
    var all = s.pool || [];
    var pool = all.slice(0, 10);
    var body = pool.map(function (c) {
      var width = Math.max(2, Math.round((c.winRate || 0) * 100));
      return '<div class="ta-pool__row">' +
        '<span class="ta-pool__name">' + esc(c.name) + '</span>' +
        '<span class="ta-pool__games">' + c.games + '</span>' +
        '<span class="ta-pool__rec">' + c.wins + 'W ' + c.losses + 'L</span>' +
        '<span class="ta-pool__wr">' + pct(c.winRate) + '</span>' +
        '<i class="ta-pool__bar"><b style="width:' + width + '%"></b></i>' +
      '</div>';
    }).join('');
    if (!body) {
      body = '<div class="ta-card__msg">' + (s.season && s.season.loading
        ? 'Loading ranked champions\u2026'
        : 'No ranked champions this season') + '</div>';
    } else {
      body = '<div class="ta-pool__head">' +
        '<span>Champion</span><span>Games</span><span>Record</span><span>Win%</span><span></span>' +
      '</div>' + body;
    }
    return rankLine(s) +
      '<div class="ta-pool">' + body + '</div>' +
      '<div class="ta-meta">' + sampleMeta(s) +
        '<span>Top ' + pool.length + ' of ' + all.length + '</span></div>';
  }

  function renderRanked(ctx) {
    var s = ctx.stats;
    var sea = s.season || {};
    var st = sea.streak || {};
    var streak = st.type
      ? (st.type === 'W' ? 'Current ' + st.count + 'W' : 'Current ' + st.count + 'L')
      : 'No games';
    var avg = sea.avgMinutes ? duration(Math.round(sea.avgMinutes * 60)) : '\u2014';

    return rankLine(s) +
      '<div class="ta-season">' +
        '<div class="ta-season__record">' + (sea.wins || 0) + 'W ' + (sea.losses || 0) + 'L</div>' +
        '<div class="ta-season__sub">' + pct(sea.winRate) + ' \u00b7 ' +
          dec(sea.kda, 2) + ' KDA \u00b7 ' + dec(sea.csPerMin, 1) + ' CS/min \u00b7 ' +
          pct(sea.killParticipation) + ' KP</div>' +
      '</div>' +
      '<div class="ta-grid">' +
        '<div class="ta-cell"><b>' + dec(sea.kda, 2) + '</b><span>KDA</span></div>' +
        '<div class="ta-cell"><b>' + dec(sea.csPerMin, 1) + '</b><span>CS/min</span></div>' +
        '<div class="ta-cell"><b>' + pct(sea.killParticipation) + '</b><span>KP</span></div>' +
        '<div class="ta-cell"><b>' + Math.round(sea.damagePerMin || 0) + '</b><span>DMG/min</span></div>' +
      '</div>' +
      '<div class="ta-streaks">' +
        '<span>' + streak + '</span>' +
        '<span>Best ' + (st.bestWin || 0) + 'W</span>' +
        '<span>Worst ' + (st.worstLoss || 0) + 'L</span>' +
        '<span>Avg ' + avg + '</span>' +
      '</div>' +
      (sea.loading
        ? '<div class="ta-card__msg">Loading ranked season\u2026</div>' : '') +
      '<div class="ta-meta">' +
        (sea.seasonStart ? '<span>Since ' + esc(sea.seasonStart) + '</span>' : '<span></span>') +
        sampleMeta(s) +
      '</div>';
  }

  TA.cards = {
    renderTeam: renderTeam,

    render: function (view, ctx) {
      ctx = {
        champ: ctx.champ,
        player: ctx.player,
        view: view || 'tournament',
        stats: viewData(ctx.stats, view || 'tournament', ctx.champ),
        stale: !!ctx.stale,
        waiting: !!ctx.waiting
      };

      if (ctx.waiting) {
        return '<div class="ta-card__msg ta-card__msg--wait">Waiting on the game to start\u2026</div>';
      }

      var body;
      if (!ctx.stats) {
        body = ctx.player
          ? '<div class="ta-card__msg">Loading player history\u2026</div>'
          : '<div class="ta-card__msg">No live player data for this slot.</div>';
      } else if (ctx.stats.unavailable) {
        body = '<div class="ta-card__msg">No Riot history available for this player</div>';
      } else if (ctx.stats.error) {
        var text = /account/i.test(ctx.stats.error)
          ? 'No Riot account found for this player'
          : 'Riot history unavailable for this player';
        body = '<div class="ta-card__msg">' + esc(text) + '</div>';
      } else {
        if (ctx.view === 'tournament') {
          body = renderTournament(ctx);
        } else if (ctx.view === 'all' && ctx.stats.pool) {
          body = renderPool(ctx);
        } else if (ctx.view === 'ranked' && ctx.stats.season) {
          body = renderRanked(ctx);
        } else if (ctx.view === 'history') {
          body = history(ctx);
        } else {
          body = summary(ctx);
        }
      }

      return top(ctx) + controls(ctx) +
        '<div class="ta-body ta-body--' + ctx.view + '">' + body + '</div>';
    }
  };
})();
