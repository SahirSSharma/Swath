// Finds enricher: ships · AIS cross-check ("No AIS match"). Interface: docs/FINDS.md; method: docs/FINDS-AIS.md.
// Joins data/finds/ships/ais/<place>.json (scripts/finds/ais.py) into the ships detections by pass and index.
// Pure: no DOM, Leaflet or fetch. Never names a vessel and never calls a find anything but a radar find with no AIS match.
(function (root) {
  const PLACES = new Set(['oresund', 'goldengate']);   // places with a sidecar; every other place gets null (no fetch)
  const NEAR = {mark: 'Near sea mark', structure: 'Near structure', bridge: 'Near bridge', islet: 'Near islet or rock', shore: 'Near shore'};
  const pct = v => `${Math.round(v * 100)}%`;
  const enricher = {
    kind: 'ships',
    id: 'ais',
    sidecar: place => PLACES.has(place.id) ? `data/finds/ships/ais/${place.id}.json` : null,
    apply(ds, side) {
      if (!side || !side.based_on || side.based_on.generated_at !== ds.generated_at || side.passes.length !== ds.passes.length ||
          side.passes.some((p, n) => p.datetime !== ds.passes[n].datetime)) return false;
      side.passes.forEach((p, n) => p.detections.forEach(e => {
        const d = ds.passes[n].detections[e.i];
        if (d) d.ais = {state: e.ais, near: e.near, m: e.distance_m};
      }));
      ds.ais = {covered: side.passes.some(p => p.coverage), credit: side.credit};   // credit: the shape card leaves it out of its own AIS line
      return true;
    },
    filters: ds => ds.ais && ds.ais.covered ? [{id: 'no-ais', label: 'No AIS match', test: d => Boolean(d.ais && d.ais.state === 'unmatched')}] : [],
    badges(d, ctx) {
      const a = d.ais;
      if (!a || a.state === 'matched') return [];
      if (a.state === 'unmatched') return [{text: 'No AIS match', tone: 'attention'}];
      return [{text: a.near === 'repeat' ? (ctx.total === 2 ? 'Same spot both images' : 'Same spot, other images') : NEAR[a.near] || 'Near fixed object', tone: 'plain'}];
    },
    modifiers: d => d.ais && d.ais.state === 'unmatched' ? ['attention'] : [],
    card(ds, side) {
      const s = side.summary;
      if (!side.passes.some(p => p.coverage) || !s) return [];
      const median = s.match_distance_m && s.match_distance_m.median;   // over the matched finds at the default score
      const blocks = [{text: `AIS ships on the water: ${s.vessels_seen} of ${s.vessels_on_water} seen.`, tone: 'plain'}];
      if (s.by_length.length > 1) blocks.push({table: {head: ['AIS length', 'On water', `Seen at ≥${pct(s.score)}`],
        rows: s.by_length.map(b => [b.band.replace('-', '–'), String(b.on_water), String(b.seen)])}});
      blocks.push(
        {text: `Finds at ≥${pct(s.score)}: ${s.matched} AIS match${median == null ? '' : s.matched === 1 ? ` (${median} m)` : ` (median ${median} m)`} · ${s.unmatched} no AIS match · ${s.fixed} near shore or fixed objects.`, tone: 'plain'},
        {text: 'Small boats need not carry AIS, and the model makes false alarms.', tone: 'caveat'},
        // Fixed objects (Near shore, islet or rock, sea mark, structure, bridge) come from OpenStreetMap.
        {text: `AIS: ${side.credit}. Shore and structures © OpenStreetMap contributors.`, tone: 'hint', links: [{text: 'OpenStreetMap contributors', href: 'https://www.openstreetmap.org/copyright'}]});
      return blocks;
    },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = enricher;
  else (root.SwathFindEnrichers = root.SwathFindEnrichers || []).push(enricher);
})(typeof window === 'undefined' ? globalThis : window);
