/* After a new game starts, a card must never show an answer about the last one.
   Usage: node tools/test_stats_new_game.js */

const assert = require('assert');

let server;
let asked = 0;
global.window = global;
const realTimeout = setTimeout;
global.setTimeout = (run) => realTimeout(run, 1);
global.fetch = async (url) => {
  asked++;
  const { status = 200, body } = await server(url.includes('/teams') ? 'teams' : 'player');
  return { ok: status < 300, status, json: async () => body };
};
global.TA = { CONFIG: { statsUrl: 'https://stats.test/stats' }, twitch: {} };
require('../app/js/live.js');
require('../app/js/stats.js');
const { stats } = global.TA;

const player = (champion) => ({ body: { riotId: 'Bo#NA1', playing: champion } });
const teams = (blue, red) => ({ body: { teams: { blue: { team: blue } }, roster: { blue: [blue], red: [red] } } });
const onScreen = (champion, side = 'blue') => stats.setPlayers({
  [side + '-1']: { displayName: 'Bo#NA1', championName: champion },
  [(side === 'blue' ? 'red' : 'blue') + '-1']: { displayName: 'Al#NA1', championName: 'Zed' }
});

const tests = {
  'a player on a new champion is asked for again': async () => {
    onScreen('Garen');
    server = () => player('Garen');
    assert.strictEqual((await stats.get('Bo#NA1')).playing, 'Garen');
    onScreen('Ornn');
    assert.strictEqual(stats.cached('Bo#NA1'), null);
    let left = 3;
    server = () => player(left-- > 0 ? 'Garen' : 'Ornn');  // still warming at first
    assert.strictEqual((await stats.get('Bo#NA1')).playing, 'Ornn');
    assert.strictEqual(stats.cached('Bo#NA1').playing, 'Ornn');
  },

  'old teams are never shown or kept': async () => {
    onScreen('Ornn', 'red');  // the teams swapped sides
    server = () => teams('Bo#NA1', 'Al#NA1');
    assert.deepStrictEqual(await stats.teams(), { loading: true });
    server = () => teams('Al#NA1', 'Bo#NA1');
    assert.strictEqual((await stats.teams()).teams.blue.team, 'Al#NA1');
  },

  'still loading is not remembered as an answer': async () => {
    onScreen('Lux');
    server = () => ({ status: 202, body: { status: 'loading', teams: {} } });
    asked = 0;
    assert.deepStrictEqual(await stats.get('Bo#NA1'), { loading: true });
    assert.deepStrictEqual(await stats.teams(), { loading: true });
    assert.strictEqual(asked, 18);  // nine each, with a pause after every one
    assert.strictEqual(stats.cached('Bo#NA1'), null);
    server = (what) => (what === 'teams' ? teams('Bo#NA1', 'Al#NA1') : player('Lux'));
    assert.strictEqual((await stats.get('Bo#NA1')).playing, 'Lux');
    assert((await stats.teams()).teams.blue);
  },

  'an answer that arrives after the game changed is dropped': async () => {
    onScreen('Garen');
    let answer;
    server = () => new Promise((resolve) => { answer = resolve; });
    const late = stats.get('Bo#NA1');
    onScreen('Ornn');
    answer(player('Garen'));
    server = () => player('Ornn');
    const fresh = stats.get('Bo#NA1');
    assert.strictEqual((await fresh).playing, 'Ornn');
    assert.deepStrictEqual(await late, { loading: true });
    assert.strictEqual(stats.cached('Bo#NA1').playing, 'Ornn');
  },

  'a service that does not name the game is believed': async () => {
    onScreen('Garen');
    server = (what) => ({ body: what === 'teams' ? { teams: { blue: {} } } : { riotId: 'Bo#NA1' } });
    assert((await stats.get('Bo#NA1')).riotId);
    assert((await stats.teams()).teams.blue);
  }
};

(async () => {
  for (const [name, run] of Object.entries(tests)) {
    try {
      await run();
      console.log('ok   ' + name);
    } catch (err) {
      console.log('FAIL ' + name + '\n     ' + err.message);
      process.exitCode = 1;
    }
  }
})();
