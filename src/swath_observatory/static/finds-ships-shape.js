// Finds enricher: ships · size and heading axis. Interface: docs/FINDS.md; method and numbers: docs/FINDS-SHAPE.md.
// Joins data/finds/ships/shape/<place>.json (scripts/finds/shape.py) into each measured detection as
// d.shape = {length_m, heading_deg, size_class, center, text: '~180 m' | 'under 25 m' | 'under 30 m', axis: '040° / 220°' | null}.
// Pure: no DOM, Leaflet or fetch.
(function (root) {
  const PLACES = ["bosphorus", "goldengate", "hongkong", "losangeles", "malacca", "oban", "oresund", "panama", "raslaffan", "rotterdam", "sandiego", "singapore", "tenerife"];   // written by scripts/finds/shape.py
  const CLASSES = [['over 100 m', 'Over 100 m', 'over-100'], ['25–100 m', '25–100 m', '25-100'], ['under 25 m', 'Under 25 m', 'under-25']];
  const MIN_N = 10;     // fewer AIS-checked lengths of stationary ships than this give no error figure
  const ROUND_M = 10;   // shown precision: the same ship measured on two overlapping tiles of one image differs by a median 8 m
  const bearing = v => `${String(Math.round(v) % 360).padStart(3, '0')}°`;
  // Below 25 m (10 px) no number: the class, or 'under 30 m' when the length band reaches 25 m (shape.py keeps it under 30 m).
  // 'over 100 m' where rounding would print ~100 m for a find whose whole band is over 100 m (104 m), so no row under the
  // 'Over 100 m' chip reads ~100 m.
  const text = e => {
    const m = Math.round(e.length_m / ROUND_M) * ROUND_M;
    return e.size_class === 'under 25 m' ? 'under 25 m' : e.length_m < 25 ? 'under 30 m' : e.size_class === 'over 100 m' && m <= 100 ? 'over 100 m' : `~${m} m`;
  };
  const and = list => list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}` : list.join('');
  const where = list => `(${list.join(', ')})`;
  // Size chips only where the list rows and map tooltips print the measured size (static/finds-ships.js): rows that
  // print the detector box would contradict a chip ('Over 100 m' above '~99 m box'). Probed, so they cannot ship apart.
  const PROBE = '\u2063size';
  const rowsShowSize = () => {
    const ships = (root.SwathFindKinds || []).find(k => k.id === 'ships'), c = {total: 1, word: 'image', passIndex: 0};
    const d = {lon: 0, lat: 0, score: 1, extent_m: 1, passes_seen: 1, box: [], shape: {length_m: 1, heading_deg: null, size_class: null, center: null, text: PROBE, axis: null}};
    try { return !!ships && ships.row(d, c).text.includes(PROBE) && ships.tooltip(d, c).includes(PROBE); } catch { return false; }
  };
  const fits = (ds, side) => !!side && side.based_on?.generated_at === ds.generated_at && side.passes?.length === ds.passes.length &&
    side.passes.every((p, n) => p.datetime === ds.passes[n].datetime && p.detections.every(e => e.i >= 0 && e.i < ds.passes[n].detections.length));
  const enricher = {
    kind: 'ships',
    id: 'shape',
    sidecar: place => PLACES.includes(place.id) ? `data/finds/ships/shape/${place.id}.json` : null,
    apply(ds, side) {
      if (!fits(ds, side)) return false;
      side.passes.forEach((p, n) => p.detections.forEach(e => {
        if (e.length_m == null) return;
        ds.passes[n].detections[e.i].shape = {length_m: e.length_m, heading_deg: e.heading_deg, size_class: e.size_class, center: e.center || null,
          text: text(e), axis: e.heading_deg == null ? null : `${bearing(e.heading_deg)} / ${bearing(e.heading_deg + 180)}`};
      }));
      return true;
    },
    // One chip per size class found on every image at the default confidence, only when there are at least two: chip
    // counts are per image, so a class missing from one image would show a 0 chip there. The core ANDs active chips.
    filters(ds) {
      if (!rowsShowSize()) return [];
      const has = (p, c) => p.detections.some(d => d.score >= ds.default_score && d.shape?.size_class === c);
      const shown = CLASSES.filter(([c]) => ds.passes.every(p => has(p, c)));
      return shown.length < 2 ? [] : shown.map(([c, label, slug]) => ({id: `size-${slug}`, label, test: d => d.shape?.size_class === c}));
    },
    // Outline along the measured axis: the measured length, drawn a quarter as wide (the width is not measured).
    ring(d) {
      const s = d.shape;
      if (!s || s.heading_deg == null || !s.center) return null;
      const [lon, lat] = s.center, t = s.heading_deg * Math.PI / 180, kx = 111320 * Math.cos(lat * Math.PI / 180), ky = 110570;
      const half = s.length_m / 2, side = s.length_m / 8, u = [Math.sin(t), Math.cos(t)], v = [Math.cos(t), -Math.sin(t)];
      return [[half, side], [half, -side], [-half, -side], [-half, side]]
        .map(([a, b]) => [+(lon + (a * u[0] + b * v[0]) / kx).toFixed(6), +(lat + (a * u[1] + b * v[1]) / ky).toFixed(6)]);
    },
    card(ds, side) {
      const v = side.validation || {}, blocks = [{text: 'Size: radar-return length, not a measured hull; outline width not measured.', tone: 'caveat'}];
      // One check over the multi-tile images it could run on; the line names them so it does not read as this place's own.
      if (v.repeat?.pairs) blocks.push({text: `Repeat check ${where(v.repeat.places)}: ${v.repeat.pairs} finds measured twice, median ${v.repeat.median_abs_diff_m} m apart.`, tone: 'hint'});
      // One check over the places with AIS data (scripts/finds/shape.py --validate), shown at every place once it has an
      // error figure (MIN_N stationary ships; moving ships are smeared). Below that it says nothing the size caveat above
      // does not, so neither the line nor its AIS credit shows.
      if (v.ais && v.ais.stationary.measured >= MIN_N) {
        const a = v.ais, sum = k => (a.stationary[k] || 0) + (a.moving[k] || 0), n = sum('measured'), parts = [`${n} measurable`];
        parts.push(`${sum('longer')} of ${n} longer than AIS`);
        if (sum('classed')) parts.push(`${sum('same_class')} of ${sum('classed')} in the AIS size class`);   // a length across a class boundary has no class
        blocks.push({text: `AIS length check ${where([...new Set(a.images.map(i => i.place))])}: ${parts.join(', ')}; median error ${a.stationary.median_abs_error_m} m.`, tone: 'caveat'});
        // Each AIS source credited once per card: where the AIS card already credits this place's source (Golden Gate,
        // Øresund; the AIS card prints only where an image has AIS coverage), this line credits only the other places'.
        const credited = ds.ais?.covered ? ds.ais.credit : null, rest = a.sources.map(x => x.credit).filter(c => c !== credited);
        const others = [...new Set(a.images.filter(i => i.site !== side.site).map(i => i.place))];
        if (rest.length) blocks.push({text: rest.length < a.sources.length ? `AIS, ${and(others)}: ${rest.join('; ')}.` : `AIS lengths: ${rest.join('; ')}.`, tone: 'hint'});
      }
      return blocks;
    },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = enricher;
  else (root.SwathFindEnrichers = root.SwathFindEnrichers || []).push(enricher);
})(typeof window === 'undefined' ? globalThis : window);
