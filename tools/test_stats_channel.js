/* Whose match the overlay asks the stats service about, on Twitch and off it.
   Usage: node tools/test_stats_channel.js */

const assert = require('assert');

const urls = [];
global.window = global;
global.fetch = async (url) => {
  urls.push(url);
  return { ok: true, status: 200, json: async () => ({ teams: {} }) };
};
global.TA = { CONFIG: { statsUrl: 'https://stats.test/stats' }, twitch: {} };
require('../app/js/live.js');
require('../app/js/stats.js');
const { stats, twitch, matchSources: { live } } = global.TA;

async function asked() {
  urls.length = 0;
  await stats.get('Bo#NA1', true);
  await stats.teams(true);
  return urls.map((url) => url.replace('https://stats.test/stats', ''));
}

(async () => {
  live.channel = 'the archives';
  assert.deepStrictEqual(await asked(), [
    '/player?channel=the%20archives&riotId=Bo%23NA1', '/teams?channel=the%20archives']);

  twitch.onTwitch = true;  // the page's own channel no longer counts
  await assert.rejects(stats.get('Bo#NA1', true), /waiting for Twitch/);
  await assert.rejects(stats.teams(true), /waiting for Twitch/);
  twitch.auth = { channelId: '101' };
  assert.deepStrictEqual(await asked(), [
    '/player?broadcaster=101&riotId=Bo%23NA1', '/teams?broadcaster=101']);

  twitch.onTwitch = false;
  live.channel = '';
  assert.deepStrictEqual(await asked(), ['/player?riotId=Bo%23NA1', '/teams']);
  console.log('ok');
})().catch((err) => { console.log('FAIL ' + err.message); process.exitCode = 1; });
