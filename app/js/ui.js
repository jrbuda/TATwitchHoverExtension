/* ==========================================================================
   Overlay UI: hotspot layer + hover card.

   Everything is drawn on a 1920x1080 logical canvas which is scaled to fit the
   video area, so the measured hotspot coordinates stay exact at any size.
   ========================================================================== */

(function () {
  'use strict';

  var TA = (window.TA = window.TA || {});

  var DESIGN = { w: 1920, h: 1080 };
  var CARD_MARGIN = 132;   /* gap between the rail and the card edge */
  var CARD_WIDTH = 540;
  var TEAM_CARD_WIDTH = 600;
  var CARD_ANCHOR = 92;    /* fixed px from card top to slot centre */
  var CARD_TALLEST = 530;  /* the History tab with ten games */
  var CONTROLS = 80;       /* screen px at the bottom that belong to Twitch's player controls */

  function el(tag, cls, parent) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (parent) parent.appendChild(n);
    return n;
  }

  function escapeHtml(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtNum(v) {
    if (v === null || v === undefined || v === '') return '-';
    var n = Number(v);
    if (!isFinite(n)) return escapeHtml(v);
    return String(n >= 100 ? Math.round(n) : Math.round(n * 10) / 10);
  }

  TA.ui = {
    mount: function (stage, state) {
      var slots = TA.HOTSPOTS.slots;
      var teamZones = TA.HOTSPOTS.teams || [];
      var teamHots = {};
      var teamData = {};
      var teamViews = {};
      var teamH2H = {};
      var teamLoading = {};
      var teamMatch = {};
      var detailCache = {};
      var inflight = {};
      var lastPlayerSig = {};
      var lastMatchKey = '';
      var statsTimers = {};
      var statsPollCount = {};
      var hideTimer = null;
      var scale = 1;

      var canvas = el('div', 'ta-canvas', stage);
      canvas.id = 'ta-canvas';

      var hots = {};
      var halos = {};

      slots.forEach(function (s) {
        /* The highlight tracks the hit target, not the artwork ring. The target is
           fitted to the in-game spectator HUD's champion info block, so the glow
           must sit on the same block or the visual and the clickable area disagree. */
        var halo = el('div', 'ta-halo ta-halo--' + s.team, canvas);
        halo.style.left = s.hit.x + 'px';
        halo.style.top = s.hit.y + 'px';
        halo.style.width = s.hit.w + 'px';
        halo.style.height = s.hit.h + 'px';
        halos[s.id] = halo;

        var hot = el('div', 'ta-hot', canvas);
        hot.style.left = s.hit.x + 'px';
        hot.style.top = s.hit.y + 'px';
        hot.style.width = s.hit.w + 'px';
        hot.style.height = s.hit.h + 'px';
        hot.setAttribute('data-slot', s.id);
        hots[s.id] = hot;
      });

      teamZones.forEach(function (t) {
        var hot = el('div', 'ta-hot ta-team-hot', canvas);
        hot.style.left = t.hit.x + 'px';
        hot.style.top = t.hit.y + 'px';
        hot.style.width = t.hit.w + 'px';
        hot.style.height = t.hit.h + 'px';
        hot.setAttribute('data-team', t.team);
        teamHots[t.team] = hot;
      });

      var card = el('div', 'ta-card', canvas);

      function cancelHide() {
        if (hideTimer) { clearTimeout(hideTimer); hideTimer = null; }
      }

      /* Shown only when live match data is unavailable. A caster needs to notice
         that the overlay has fallen back BEFORE the audience does. */
      var banner = el('div', 'ta-banner', canvas);
      banner.style.display = 'none';

      function slotById(id) {
        for (var i = 0; i < slots.length; i++) {
          if (slots[i].id === id) return slots[i];
        }
        return null;
      }

      /* A broken portrait degrades to initials; no inline handlers (Twitch CSP). */
      function wirePortraitFallback(champ) {
        var img = card.querySelector('.ta-card__portrait');
        if (!img) return;
        img.addEventListener('error', function () {
          var box = document.createElement('div');
          box.className = 'ta-card__portrait ta-card__portrait--none';
          box.textContent = TA.initials ? TA.initials(champ.name) : '?';
          if (img.parentNode) img.parentNode.replaceChild(box, img);
        });
      }

      function renderCard(champ, slotId) {
        var player = state.players && state.players[slotId];
        var riotId = player && player.displayName;
        var view = (state.views && state.views[slotId]) || 'tournament';
        var stats = riotId ? TA.stats.cached(riotId) : null;

        card.setAttribute('data-champ', String(champ.id));
        card.setAttribute('data-view', view);
        card.innerHTML = TA.cards.render(view, {
          champ: champ,
          player: player,
          stats: stats,
          slot: slotId,
          view: view,
          stale: !!state.stale,
          waiting: !!state.waiting
        });
        wirePortraitFallback(champ);
        var p = player || {};
        lastPlayerSig[slotId] = [p.kills, p.deaths, p.assists, p.creepScore, p.level, p.isDead].join('|');

        if (riotId && !stats) loadStats(riotId, slotId, champ);

        /* Season history streams in during the match; poll until it settles. */
        if (stats && stats.season && stats.season.loading) {
          scheduleSeasonPoll(riotId, slotId, champ);
        } else if (statsTimers[slotId]) {
          clearTimeout(statsTimers[slotId]);
          delete statsTimers[slotId];
          delete statsPollCount[slotId];
        }
      }

      function scheduleSeasonPoll(riotId, slotId, champ) {
        if (statsTimers[slotId]) return;
        statsPollCount[slotId] = (statsPollCount[slotId] || 0) + 1;
        if (statsPollCount[slotId] > 360) return;
        statsTimers[slotId] = setTimeout(function () {
          delete statsTimers[slotId];
          if (card.getAttribute('data-slot') !== slotId) return;
          TA.stats.get(riotId, true).then(function () {
            if (card.getAttribute('data-slot') !== slotId ||
                card.getAttribute('data-champ') !== String(champ.id)) return;
            renderCard(champ, slotId);
            placeCard(slotById(slotId));
          }).catch(function () {});
        }, 2500);
      }

      function loadStats(riotId, slotId, champ) {
        TA.stats.get(riotId).then(function () {
          if (card.getAttribute('data-slot') === slotId &&
              card.getAttribute('data-champ') === String(champ.id)) {
            renderCard(champ, slotId);
            placeCard(slotById(slotId));
          }
        }).catch(function (err) {
          if (card.getAttribute('data-slot') !== slotId) return;
          card.innerHTML = TA.cards.render(
            (state.views && state.views[slotId]) || 'tournament',
            {
            champ: champ,
            player: state.players && state.players[slotId],
            stats: { error: 'History unavailable: ' + err.message },
            slot: slotId
            }
          );
          placeCard(slotById(slotId));
        });
      }

      function message(kind, text) {
        card.innerHTML = '<div class="ta-card__msg' +
          (kind === 'err' ? ' ta-card__msg--err' : '') + '">' + escapeHtml(text) + '</div>';
      }

      function placeCard(slot) {
        var left = slot.team === 'blue'
          ? CARD_MARGIN
          : DESIGN.w - CARD_MARGIN - CARD_WIDTH;
        /* Anchor the header to the slot instead of centring the whole card:
           switching tabs changes the card height, and a centred card would
           move its own controls under the cursor. */
        var top = slot.hit.y + slot.hit.h / 2 - CARD_ANCHOR;
        /* Stay above the player controls. Room is left for the tallest tab whichever
           one is open, for the same reason: the tabs must not move. */
        var floor = DESIGN.h - CONTROLS / scale;
        top = Math.max(10, Math.min(top, floor - Math.max(CARD_TALLEST, card.offsetHeight)));
        card.style.left = left + 'px';
        card.style.top = top + 'px';
      }

      function placeTeamCard(side) {
        card.style.left = (side === 'blue'
          ? CARD_MARGIN
          : DESIGN.w - CARD_MARGIN - TEAM_CARD_WIDTH) + 'px';
        card.style.top = '78px';
      }

      function showTeam(side) {
        cancelHide();
        card.removeAttribute('data-slot');
        card.setAttribute('data-team', side);
        card.classList.add('is-open', 'ta-card--team');
        card.innerHTML = '<div class="ta-card__msg">Loading team\u2026</div>';
        placeTeamCard(side);
        TA.stats.teams().then(function (data) {
          if (card.getAttribute('data-team') !== side) return;
          if (data.loading) { showTeam(side); return; }
          var team = (data.teams || {})[side];
          if (!team) {
            card.innerHTML = '<div class="ta-card__msg">No tournament team for this side.</div>';
            return;
          }
          var otherSide = side === 'blue' ? 'red' : 'blue';
          teamData[side] = { team: team, other: (data.teams || {})[otherSide] };
          teamViews[side] = 'roster';
          teamH2H[side] = null;
          teamLoading[side] = false;
          teamMatch[side] = null;
          renderTeamCard(side);
        }).catch(function () {
          if (card.getAttribute('data-team') !== side) return;
          card.innerHTML = '<div class="ta-card__msg">Team stats unavailable.</div>';
        });
      }

      function renderTeamCard(side) {
        var d = teamData[side];
        if (!d) return;
        card.innerHTML = TA.cards.renderTeam(
          d.team, teamViews[side] || 'roster', teamH2H[side],
          d.other, !!teamLoading[side], teamMatch[side]
        );
        placeTeamCard(side);
      }

      function hideTeam(side) {
        if (card.getAttribute('data-team') !== side) return;
        if (hideTimer) clearTimeout(hideTimer);
        hideTimer = setTimeout(function () {
          card.classList.remove('is-open', 'ta-card--team');
          card.removeAttribute('data-team');
          card.removeAttribute('data-slot');
        }, 600);
      }

      function show(slotId) {
        cancelHide();
        statsPollCount[slotId] = 0;
        var slot = slotById(slotId);
        if (!slot) return;

        card.removeAttribute('data-team');
        card.classList.remove('ta-card--team');
        card.setAttribute('data-slot', slotId);
        card.classList.add('is-open');
        if (halos[slotId]) halos[slotId].classList.add('is-on');

        var champId = state.match[slotId];
        if (!champId) {
          message('', 'No champion assigned to ' + slotId);
          placeCard(slot);
          return;
        }
        if (detailCache[champId]) {
          renderCard(detailCache[champId], slotId);
          placeCard(slot);
          return;
        }
        message('', 'Loading ' + champId + '...');
        placeCard(slot);

        if (!inflight[champId]) {
          inflight[champId] = state.source.detail(champId);
        }
        inflight[champId].then(function (champ) {
          detailCache[champId] = champ;
          if (card.getAttribute('data-slot') === slotId) {
            renderCard(champ, slotId);
            placeCard(slot);
          }
        }).catch(function (err) {
          delete inflight[champId];
          if (card.getAttribute('data-slot') === slotId) {
            message('err', champId + ': ' + err.message);
            placeCard(slot);
          }
        });
      }

      function hide(slotId) {
        if (halos[slotId]) halos[slotId].classList.remove('is-on');
        if (statsTimers[slotId]) {
          clearTimeout(statsTimers[slotId]);
          delete statsTimers[slotId];
        }
        if (hideTimer) clearTimeout(hideTimer);
        hideTimer = setTimeout(function () {
          card.classList.remove('is-open');
          card.removeAttribute('data-slot');
        }, 600);
      }

      /* Interactive card: the data tabs are the only reason the card opts out
         of pointer-events:none. */
      card.addEventListener('mouseenter', cancelHide);
      card.addEventListener('mouseleave', function () {
        var slotId = card.getAttribute('data-slot');
        if (slotId) hide(slotId);
        var teamSide = card.getAttribute('data-team');
        if (teamSide) hideTeam(teamSide);
      });

      card.addEventListener('mouseenter', cancelHide);

      card.addEventListener('click', function (e) {
        var teamSide = card.getAttribute('data-team');
        if (teamSide) {
          var matchBtn = e.target && e.target.closest &&
            e.target.closest('[data-team-match]');
          if (matchBtn) {
            var h = teamH2H[teamSide];
            var current = teamMatch[teamSide];
            var games = (h && h.games) || [];
            if (!games.length || !current) return;
            var dir = matchBtn.getAttribute('data-team-match');
            var idx = current.index + (dir === 'next' ? 1 : -1);
            idx = Math.max(0, Math.min(games.length - 1, idx));
            if (idx === current.index) return;
            var game = games[idx];
            teamMatch[teamSide] = { index: idx, data: current.data, loading: true };
            renderTeamCard(teamSide);
            TA.stats.match(game).then(function (data) {
              if (card.getAttribute('data-team') !== teamSide) return;
              teamMatch[teamSide] = { index: idx, data: data, loading: false };
              renderTeamCard(teamSide);
            }).catch(function () {
              if (card.getAttribute('data-team') !== teamSide) return;
              teamMatch[teamSide] = { index: idx, data: null, loading: false };
              renderTeamCard(teamSide);
            });
            return;
          }
          var teamBtn = e.target && e.target.closest &&
            e.target.closest('[data-team-view]');
          if (!teamBtn) return;
          var view = teamBtn.getAttribute('data-team-view');
          teamViews[teamSide] = view;
          if (view === 'matches' && !teamH2H[teamSide] &&
              !teamLoading[teamSide] && teamData[teamSide] &&
              teamData[teamSide].other) {
            teamLoading[teamSide] = true;
            renderTeamCard(teamSide);
            TA.stats.h2h(
              teamData[teamSide].team.team,
              teamData[teamSide].other.team
            ).then(function (data) {
              if (card.getAttribute('data-team') !== teamSide) return;
              teamH2H[teamSide] = data;
              teamMatch[teamSide] = {
                index: 0, data: data.latest || null, loading: false
              };
              teamLoading[teamSide] = false;
              renderTeamCard(teamSide);
            }).catch(function () {
              if (card.getAttribute('data-team') !== teamSide) return;
              teamLoading[teamSide] = false;
              teamH2H[teamSide] = { series: [] };
              renderTeamCard(teamSide);
            });
          } else {
            renderTeamCard(teamSide);
          }
          return;
        }
        var slotId = card.getAttribute('data-slot');
        if (!slotId || !e.target || !e.target.closest) return;
        cancelHide();

        var viewBtn = e.target.closest('[data-view]');
        if (viewBtn) {
          state.views = state.views || {};
          state.views[slotId] = viewBtn.getAttribute('data-view');
          rerenderOpen(slotId);
        }
      });

      function rerenderOpen(slotId) {
        var champ = detailCache[state.match[slotId]];
        if (!champ) return;
        renderCard(champ, slotId);
        placeCard(slotById(slotId));
      }

      slots.forEach(function (s) {
        hots[s.id].addEventListener('mouseenter', function () { show(s.id); });
        hots[s.id].addEventListener('mouseleave', function () { hide(s.id); });
      });

      teamZones.forEach(function (t) {
        teamHots[t.team].addEventListener('mouseenter', function () { showTeam(t.team); });
        teamHots[t.team].addEventListener('mouseleave', function () { hideTeam(t.team); });
      });

      function fit() {
        var W = stage.clientWidth;
        var H = stage.clientHeight;
        var k = Math.min(W / DESIGN.w, H / DESIGN.h);
        scale = k || 1;
        canvas.style.transform = 'scale(' + k + ')';
        canvas.style.left = ((W - DESIGN.w * k) / 2) + 'px';
        canvas.style.top = ((H - DESIGN.h * k) / 2) + 'px';
      }

      window.addEventListener('resize', fit);
      fit();

      return {
        fit: fit,

        /* match:   { 'blue-1': 'Ahri', ... }  champion ids per slot
           players: { 'blue-1': {displayName, kills, ...}, ... }  live data, optional */
        setMatch: function (match, players, opts) {
          opts = opts || {};
          var wasWaiting = !!state.waiting;
          var wasStale = !!state.stale;
          state.match = match;
          state.players = players || {};
          state.stale = !!opts.stale;
          state.waiting = !!opts.waiting;
          var matchKey = Object.keys(match).sort().map(function (k) {
            return k + '=' + match[k];
          }).join('|') + '|' + Object.keys(state.players).sort().map(function (k) {
            return (state.players[k] || {}).displayName || '';
          }).join('|');
          if (matchKey !== lastMatchKey) {
            lastMatchKey = matchKey;
            TA.stats.setPlayers(state.players);
          }

          var openSlot = card.getAttribute('data-slot');
          if (!openSlot) return;

          /* A change between live / last-match / waiting changes the card
             chrome, not just the player line. */
          if (wasWaiting !== state.waiting || wasStale !== state.stale) {
            var flagChamp = detailCache[state.match[openSlot]];
            if (flagChamp) {
              renderCard(flagChamp, openSlot);
              placeCard(slotById(openSlot));
              return;
            }
          }

          /* Rebuild only when the champion or the live line actually changed:
             live polls arrive every 2 s and the card may be mid-fetch. */
          if (card.getAttribute('data-champ') !== String(state.match[openSlot])) {
            show(openSlot);
          } else {
            var p = state.players[openSlot] || {};
            var sig = [p.kills, p.deaths, p.assists, p.creepScore, p.level, p.isDead].join('|');
            if (lastPlayerSig[openSlot] !== sig) {
              lastPlayerSig[openSlot] = sig;
              var champ = detailCache[state.match[openSlot]];
              if (champ) {
                renderCard(champ, openSlot);
                placeCard(slotById(openSlot));
              }
            }
          }
        },

        setStatus: function (text, kind) {
          banner.className = 'ta-banner' + (kind ? ' ta-banner--' + kind : '');
          if (text) {
            banner.textContent = text;
            banner.style.display = '';
          } else {
            banner.style.display = 'none';
          }
        },

        showSlot: show,
        card: card,
        canvas: canvas
      };
    }
  };
})();
