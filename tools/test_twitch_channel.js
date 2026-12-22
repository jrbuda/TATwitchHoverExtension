/* Which feed the overlay asks for, on Twitch and off it. Runs the real scripts with a
   stubbed page.
   Usage: node tools/test_twitch_channel.js */

const assert = require('assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const JS = path.join(__dirname, '..', 'app', 'js');
const RELAY = 'https://relay.test';
const TWITCH = '?anchor=video_overlay&language=en&mode=viewer&platform=web&state=released';
const settle = () => new Promise((resolve) => setTimeout(resolve, 5));

/* Loads the overlay. `ext`: the Twitch helper is on the page, as it also is in OBS. */
async function page({ search = '', hostname = 'localhost', ext = false, answer }) {
  const seen = { urls: [], statuses: [], matches: [], tick: null, authorize: null };
  const window = {
    location: { search, hostname },
    document: {
      readyState: 'complete',
      getElementById: () => ({ classList: { add() {} }, style: {} })
    },
    fetch: async (url) => {
      seen.urls.push(url);
      const { status = 200, body = {} } = answer ? answer(url) : {};
      return { ok: status === 200, status, json: async () => body };
    },
    setInterval: (poll) => { seen.tick = poll; return 1; },
    clearInterval() {},
    setTimeout,
    console,
    dispatchEvent() {},
    CustomEvent: class {}
  };
  if (ext) {
    window.Twitch = { ext: { onAuthorized: (cb) => { seen.authorize = cb; } } };
  }
  window.window = window;
  vm.createContext(window);
  const load = (name) => vm.runInContext(fs.readFileSync(path.join(JS, name), 'utf8'), window);
  load('config.js');
  window.TA.CONFIG.dataUrl = RELAY;
  load('twitch.js');
  load('live.js');
  const source = { idForName: async (name) => name };
  window.TA.sources = { ddragon: source };
  window.TA.pickSource = () => source;
  window.TA.ui = {
    mount: (stage, state) => ({
      setStatus: (text) => seen.statuses.push(text),
      setMatch: (match, players, opts) => {
        const { stale, waiting } = opts;
        Object.assign(state, { match, players, stale, waiting });  // as the real one does
        seen.matches.push(waiting ? 'waiting' : (stale ? 'last: ' : '') + match['blue-1']);
      },
      showSlot() {}
    })
  };
  load('main.js');
  await settle();
  return seen;
}

const game = (champion) => ({
  body: { connected: true, blue: [{ championName: champion }], red: [] }
});

const tests = {
  'on Twitch: the watched broadcaster, never a channel': async () => {
    for (const where of [
      { search: TWITCH + '&channel=thearchiveslol2' },
      { search: '?channel=thearchiveslol2', hostname: 'abc123.ext-twitch.tv' }
    ]) {
      const seen = await page({ ...where, ext: true, answer: () => game('Ahri') });
      assert.deepStrictEqual(seen.urls, [], 'nothing may be asked before Twitch says who');
      seen.authorize({ channelId: '101' });
      await settle();
      seen.tick();
      await settle();
      const url = RELAY + '/api/state?broadcaster=101';
      assert.deepStrictEqual(seen.urls, [url, url]);
      assert.deepStrictEqual(seen.matches, ['waiting', 'Ahri', 'Ahri']);
    }
  },

  'off Twitch: the channel from the page URL, also with the helper loaded': async () => {
    for (const ext of [false, true]) {
      const seen = await page({ search: '?channel=thearchiveslol2', ext });
      assert.deepStrictEqual(seen.urls, [RELAY + '/api/state?channel=thearchiveslol2']);
    }
  },

  'off Twitch without a channel: the bridge is asked as before': async () => {
    for (const ext of [false, true]) {
      const seen = await page({ ext, answer: () => game('Lux') });
      assert.deepStrictEqual(seen.urls, [RELAY + '/api/state']);
      assert.deepStrictEqual(seen.matches, ['Lux']);
    }
  },

  'a missing or 404 feed: waiting, and no roster': async () => {
    for (const feed of [{ status: 404 }, { body: { connected: false, blue: [], red: [] } }]) {
      const seen = await page({ search: TWITCH, ext: true, answer: () => feed });
      seen.authorize({ channelId: '999' });
      await settle();
      assert.match(seen.statuses.at(-1), /^Waiting on the game to start\u2026$/);
      assert(seen.matches.every((shown) => shown === 'waiting'));
      assert(seen.urls.every((url) => url.endsWith('?broadcaster=999')));
    }
  },

  'after a game: the last match, labelled, until the next one': async () => {
    let feed = game('Ahri');
    const seen = await page({ search: TWITCH, ext: true, answer: () => feed });
    const poll = async (next) => { feed = next; seen.tick(); await settle(); };
    seen.authorize({ channelId: '101' });
    await settle();
    await poll({ body: { ...game('Ahri').body, connected: false, stale: true, lastMatch: true } });
    assert.strictEqual(seen.matches.at(-1), 'last: Ahri');
    assert.match(seen.statuses.at(-1), /showing the last match$/);
    await poll(game('Lux'));
    assert.strictEqual(seen.matches.at(-1), 'Lux');
    assert.strictEqual(seen.statuses.at(-1), '');
  },

  'a failed request or two does not clear a running game': async () => {
    let feed = game('Ahri');
    const seen = await page({ search: TWITCH, ext: true, answer: () => feed });
    const poll = async (next) => { feed = next; seen.tick(); await settle(); };
    seen.authorize({ channelId: '101' });
    await settle();
    await poll({ status: 502 });
    await poll({ status: 502 });
    await poll(game('Ahri'));
    await poll({ status: 502 });
    await poll({ status: 502 });
    assert.strictEqual(seen.matches.at(-1), 'Ahri');
    await poll({ status: 502 });
    assert.strictEqual(seen.matches.at(-1), 'waiting');
  },

  'Twitch never says who: waiting, and no request': async () => {
    const seen = await page({ search: TWITCH, ext: true });
    for (let i = 0; i < 3; i++) seen.tick();
    assert.match(seen.statuses.at(-1), /^Waiting on the game to start/);
    assert.deepStrictEqual(seen.urls, []);
  }
};

(async () => {
  let failures = 0;
  for (const [name, run] of Object.entries(tests)) {
    try {
      await run();
      console.log('ok   ' + name);
    } catch (err) {
      failures++;
      console.log('FAIL ' + name + '\n     ' + err.message);
    }
  }
  process.exitCode = failures ? 1 : 0;
})();
