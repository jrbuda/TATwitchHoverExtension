/* A player without history must not be asked for again and again.
   Usage: node tools/test_stats_unavailable.js */

const assert = require('assert');

let asked = 0;
let answer = { status: 404 };
let expire = null;
global.window = global;
global.setTimeout = (run) => { expire = run; };
global.fetch = async () => {
  asked++;
  return { ok: answer.status === 200, status: answer.status, json: async () => answer.body };
};
require('../app/js/live.js');
require('../app/js/stats.js');
const stats = global.TA.stats;

(async () => {
  assert.deepStrictEqual(await stats.get('Bo#NA1'), { unavailable: true });
  assert.deepStrictEqual(stats.cached('Bo#NA1'), { unavailable: true });  // the card can draw it
  await stats.get('Bo#NA1');
  assert.strictEqual(asked, 1);

  answer = { status: 200, body: { riotId: 'Bo#NA1' } };
  expire();
  assert.deepStrictEqual(await stats.get('Bo#NA1'), answer.body);
  expire();  // a late timer must not drop the real history
  assert.deepStrictEqual(stats.cached('Bo#NA1'), answer.body);
  assert.strictEqual(asked, 2);
  console.log('ok');
})().catch((err) => { console.log('FAIL ' + err.message); process.exitCode = 1; });
