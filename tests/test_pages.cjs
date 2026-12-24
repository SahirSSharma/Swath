const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { webcrypto } = require('node:crypto');
const root = path.resolve(__dirname, '../dist');
function app(storage = new Map()) {
  const context = { window: {}, URL, crypto: webcrypto,
    document: { baseURI: 'https://example.github.io/Swath/' },
    localStorage: { getItem: (key) => storage.get(key), setItem: (key, value) => storage.set(key, value) },
    fetch: async (url) => {
      assert.ok(url.startsWith('data/'), `Must load beneath project path: ${url}`);
      return { ok: true, json: async () => JSON.parse(fs.readFileSync(path.join(root, url), 'utf8')) };
    },
  };
  vm.runInNewContext(fs.readFileSync(path.join(root, 'static/pages-api.js'), 'utf8'), context);
  return context.window.swathPages.request;
}
const plain = (value) => JSON.parse(JSON.stringify(value));
test('static build uses project-relative assets and excludes notebooks and credentials', async () => {
  const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8');
  assert.ok(html.includes('static/pages-api.js'));
  assert.ok(html.includes('only in this browser'));
  assert.ok(!/(?:src|href)="\//.test(html));
  assert.deepEqual(fs.readdirSync(root).sort(), ['.nojekyll', 'data', 'evidence.html', 'explorer.html', 'index.html', 'static']);
  assert.ok(!fs.existsSync(path.join(root, 'static/mapkit-tokens.json')));
  const api = app();
  for (const region of (await api('/api/overview')).regions) {
    const info = await api(`/api/regions/${region.id}`);
    assert.equal(info.scenes.length, 3);
    for (const scene of info.scenes) {
      assert.ok(scene.preview.startsWith('data/'));
      assert.ok(fs.existsSync(path.join(root, scene.preview)));
    }
    const inventory = await api(`/api/glaciers/${region.id}?through=2024-12-31`);
    assert.ok(inventory.features.length > 0);
    assert.ok(inventory.features.every((f) => f.properties.src_date.slice(0, 10) <= '2024-12-31'));
    const early = await api(`/api/glaciers/${region.id}?through=1949-12-31`);
    assert.equal(early.features.length, 0);
  }
});
test('historical filters, categories and empty search retain expected behavior', async () => {
  const api = app();
  const result = await api('/api/events?region=ladakh&through=2020-06-16');
  assert.ok(result.events.some((e) => e.id === 'galwan-2020'));
  assert.ok(!result.events.some((e) => e.id === 'pact-2024'));
  assert.deepEqual(plain((await api('/api/events?region=ladakh&category=politics&q=patrolling')).events.map((e) => e.id)), ['pact-2024']);
  assert.equal((await api('/api/events?q=no-matching-word')).events.length, 0);
});
test('notes persist across loads, remain regional, and validate sources and dates', async () => {
  const storage = new Map(), api = app(storage);
  const note = { region: 'siachen', title: 'Test observation', text: 'A dated comparison with a source.',
    kind: 'reported', confidence: 'low', observed_date: '2020-10-01', event_ids: [] };
  const save = (n) => api('/api/notes', { method: 'POST', body: JSON.stringify(n) });
  await assert.rejects(save(note), /source URL/);
  note.source_url = 'https://science.nasa.gov/';
  await save(note);
  assert.equal((await app(storage)('/api/notes?region=siachen')).notes[0].title, note.title);
  assert.equal((await api('/api/notes?region=ladakh')).notes.length, 0);
  await assert.rejects(save({ ...note, event_ids: ['pact-2024'] }), /event reference/i);
  await assert.rejects(save({ ...note, scene_id: 'ladakh-2020' }), /scene/i);
  await assert.rejects(save({ ...note, source_url: 'javascript:alert(1)' }), /source URL/);
  for (const observed_date of ['2026-01-01', '2024-02-31'])
    await assert.rejects(save({ ...note, observed_date }), /historical date/);
  const dossier = await api('/api/export?through=2020-12-31');
  assert.equal(dossier.notes.length, 1);
  assert.equal((await api('/api/export?through=2018-12-31')).notes.length, 0);
});
test('scenario and exports retain assumptions, provenance and comparison dates', async () => {
  const api = app();
  const result = await api('/api/scenario?rate=-1&spread=0.5&years=10');
  assert.deepEqual(plain(result.series[0]), {year: 0, low: 100, central: 100, high: 100});
  assert.equal(result.series.at(-1).central, 90.44);
  assert.ok(result.series.every((p) => p.low <= p.central && p.central <= p.high));
  for (const query of ['rate=nan', 'rate=100', 'spread=-1', 'years=0'])
    await assert.rejects(api('/api/scenario?' + query));
  const dossier = await api('/api/export?region=ladakh&through=2020-12-31&category=military');
  assert.ok(dossier.events.length > 0);
  assert.ok(dossier.events.every((e) => e.date <= '2020-12-31' && e.category === 'military'));
  assert.ok(dossier.scenes.every((s) => s.datetime.slice(0, 10) <= '2020-12-31'));
  assert.ok(dossier.events[0].sources[0].url.startsWith('https://'));
  const scenes = (await api('/api/regions/ladakh')).scenes;
  const comparison = await api(`/api/export?region=ladakh&through=2020-12-31&view=compare&before=${scenes[0].id}&after=${scenes[2].id}`);
  assert.equal(comparison.comparison.after.year, 2024);
  const projected = await api('/api/export?view=scenarios&rate=-1&spread=0&years=5');
  assert.equal(projected.scenario.series.at(-1).central, 95.1);
});
