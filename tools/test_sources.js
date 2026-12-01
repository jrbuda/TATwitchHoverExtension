/* Exercises the source adapters under Node (Node 22 has global fetch).
   Usage: node tools/test_sources.js */

global.window = global;
require('../app/js/sources.js');

const TA = global.TA;

function shapeOk(c) {
  const problems = [];
  if (!c.id) problems.push('id');
  if (!c.name) problems.push('name');
  if (!Array.isArray(c.abilities)) problems.push('abilities[]');
  if (!c.abilities.some(a => a.slot === 'Passive')) problems.push('passive');
  if (!['Q', 'W', 'E', 'R'].every(s => c.abilities.some(a => a.slot === s))) {
    problems.push('Q/W/E/R');
  }
  if (!c.stats || c.stats.hp === undefined) problems.push('stats.hp');
  return problems;
}

(async () => {
  let failures = 0;

  console.log('=== hotspots sanity ===');
  const H = global.TA && global.TA.HOTSPOTS;
  // hotspots.js is a separate classic script; load it too.
  require('../app/js/hotspots.js');
  const HH = global.TA.HOTSPOTS;
  const ids = HH.slots.map(s => s.id);
  console.log('slots:', HH.slots.length, ids.join(' '));
  if (HH.slots.length !== 10) { console.log('FAIL: expected 10 slots'); failures++; }
  const overlapping = [];
  for (let i = 0; i < HH.slots.length; i++) {
    for (let j = i + 1; j < HH.slots.length; j++) {
      const a = HH.slots[i].hit, b = HH.slots[j].hit;
      if (a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h) {
        overlapping.push(`${HH.slots[i].id}/${HH.slots[j].id}`);
      }
    }
  }
  console.log('overlapping hit areas:', overlapping.length ? overlapping.join(' ') : 'none');
  if (overlapping.length) failures++;

  console.log('\n=== ddragon ===');
  try {
    const list = await TA.sources.ddragon.list();
    console.log('champions:', list.length);
    console.log('sample   :', JSON.stringify(list[0]));

    for (const id of ['Ahri', 'Jax', 'Kaisa', 'Thresh']) {
      const d = await TA.sources.ddragon.detail(id);
      const problems = shapeOk(d);
      const abilities = d.abilities.map(a => a.slot).join('/');
      console.log(
        `${problems.length ? 'FAIL' : 'ok  '} ${id.padEnd(8)} ` +
        `abilities=${abilities.padEnd(14)} ` +
        `hp=${d.stats.hp} ad=${d.stats.attackDamage} ms=${d.stats.moveSpeed} ` +
        `patch=${d.patch} portrait=${d.portrait ? 'yes' : 'NO'}`
      );
      if (problems.length) { console.log('     problems:', problems.join(', ')); failures++; }
      const q = d.abilities.find(a => a.slot === 'Q');
      if (q) console.log(`     Q: ${q.name} | cd=${q.cooldown} cost=${q.cost} | icon=${q.icon ? 'yes' : 'no'}`);
    }
  } catch (e) {
    console.log('FAIL ddragon:', e.message);
    failures++;
  }

  console.log('\n=== stub ===');
  try {
    const d = await TA.sources.stub.detail('Ahri');
    const problems = shapeOk(d);
    console.log(`${problems.length ? 'FAIL' : 'ok  '} stub/${d.id} abilities=${d.abilities.length}`);
    if (problems.length) { console.log('     problems:', problems.join(', ')); failures++; }
  } catch (e) {
    console.log('FAIL stub:', e.message);
    failures++;
  }

  console.log('\n=== group (expected to fail without ?api=) ===');
  try {
    await TA.sources.group.list();
    console.log('unexpectedly succeeded');
    failures++;
  } catch (e) {
    console.log('ok   rejected as expected:', e.message);
  }

  console.log(`\n${failures ? failures + ' FAILURE(S)' : 'all checks passed'}`);
  process.exit(failures ? 1 : 0);
})();
