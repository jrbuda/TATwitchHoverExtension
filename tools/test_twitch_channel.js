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
    mount: () => ({
      setStatus: (text) => seen.statuses.push(text),
      setMatch: (match) => seen.matches.push(match['blue-1']),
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
      assert.deepStrictEqual(seen.matches, ['Ahri', 'Ahri']);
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

  'a missing, stale or 404 feed: the idle state and no roster': async () => {
    const stale = { ...game('Ahri').body, connected: false, stale: true };
    for (const feed of [{ status: 404 }, { body: { connected: false } }, { body: stale }]) {
      const seen = await page({ search: TWITCH, ext: true, answer: () => feed });
      seen.authorize({ channelId: '999' });
      for (let i = 0; i < 3; i++) {
        await settle();
        seen.tick();
      }
      await settle();
      assert.match(seen.statuses.at(-1), /^Live match data unavailable/);
      assert.deepStrictEqual(seen.matches, []);
      assert(seen.urls.every((url) => url.endsWith('?broadcaster=999')));
    }
  },

  'Twitch never says who: the idle state and no request': async () => {
    const seen = await page({ search: TWITCH, ext: true });
    for (let i = 0; i < 3; i++) seen.tick();
    assert.match(seen.statuses.at(-1), /^Live match data unavailable/);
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
