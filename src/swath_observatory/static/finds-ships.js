// Finds kind: Ships. Interface: docs/FINDS.md.
// The trained radar ship detector's results (data/ships, written by scripts/ships/world.py).
// Pure: no DOM, Leaflet or fetch; the explorer core renders what this returns.
(function (root) {
  const pct = v => `${Math.round(v * 100)}%`;
  // A find's score is a model output, not a calibrated probability: 0.995 and up shows 99%, never 100%.
  const conf = v => `${Math.min(99, Math.round(v * 100))}%`;
  const many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  // Licence links on the credit line: CC BY asks for a link to the licence, OpenStreetMap for its copyright page.
  const LINKS = {'CC BY 4.0': 'https://creativecommons.org/licenses/by/4.0/', 'OpenStreetMap contributors': 'https://www.openstreetmap.org/copyright'};
  const kind = {
    id: 'ships',
    label: 'Ships',
    heading: 'Ship-like objects',   // the honesty noun is the heading, so no intro sentence repeats it
    noun: ['vessel', 'vessels'],
    icon: '<path d="M3 14.5h18l-2.6 5.5H5.6z"/><path d="M12 3.5v11M12 5l6 7.5h-6"/>',
    index: 'data/ships/sites.json',
    order: 1,
    status: '',   // no status line: the heading says what is shown
    hover: 'Ship-like objects',
    places: index => index.sites.map(site => ({...site, most: site.most_vessels})),
    filters: () => [],
    // No intro: the heading carries the honesty noun ("Ship-like objects"); the place's blurb stays in its data file.
    intro: () => '',
    // Rows sit right under the "Minimum confidence" slider, so the bare % is labelled there; "seen N of M" only when
    // the find recurs (one image is the default).
    row: (d, ctx) => ({
      text: `${conf(d.score)} · ${d.shape ? d.shape.text : `~${d.extent_m} m box`}${ctx.total > 1 && d.passes_seen > 1 ? ` · seen ${d.passes_seen} of ${many(ctx.total, ctx.word)}` : ''}`,
      badges: [],
    }),
    // A map tooltip sits far from the slider, so it keeps the word: a bare 99% would read as a probability.
    tooltip: (d, ctx) => `${conf(d.score)} confidence · ${d.shape ? d.shape.text : `~${d.extent_m} m box`}${d.shape?.axis ? ` · axis ${d.shape.axis.replace(' / ', '/')}` : ''}${ctx.total > 1 ? ` · seen ${d.passes_seen} of ${many(ctx.total, ctx.word)}` : ''}`,
    mark: (d, ctx) => ({shape: 'ring', ring: d.box, modifiers: ctx.total > 2 && d.passes_seen >= 3 ? ['steady'] : []}),
    card(ds) {
      const m = ds.model, h = m.held_out, t = m.tenerife_check, here = ds.site_check;
      const tests = [['HRSID (independent, 1,962 chips)', h['hrsid-test']], ['SSDD', h['ssdd-test']],
        ['MRSSD, all sensors', h['mrssd-scene-test']], ['MRSSD, ICEYE', h['mrssd-iceye-scene-test']]];
      // The model card's provenance, compacted for display (the place file keeps the full wording); licences stay named.
      const arch = m.architecture.replace('Faster R-CNN, ', 'Faster R-CNN ').replace('), COCO-pretrained', ', COCO-pretrained)');
      const trained = m.training_data.map(x => x.replace(', regrouped by scene', '').replace('Official SSDD train split', 'SSDD train')).join(' and ');
      return [
        {text: 'On unseen test images, the model finds most ships; most marks are right. Small boats are missed more, and bridges, buoys and jetty ends can look like ships.', tone: 'plain'},
        here ? {text: `Hand check here: ${here.found} of ${here.labeled_targets} small boats found, ${many(here.false_alarms, 'false alarm')} in ${Math.round(here.water_km2)} km² of water (small sample, labeled before the model ran).`, tone: 'hint'}
          // Only Tenerife was checked by hand (site_check is null everywhere else): said once, with Tenerife's numbers.
          : {text: `Not checked here. Hand-checked on Tenerife only: ${t.found} of ${t.labeled_targets} small boats found, ${many(t.false_alarms, 'false alarm')}.`, tone: 'caveat'},
        {text: `${arch}, trained on ${trained}. Score = AP50; the other two columns at 60% confidence.`, tone: 'hint'},
        {table: {head: ['Unseen test images', 'Score', 'Marks right', 'Ships found'],
          rows: tests.filter(([, r]) => r).map(([name, r]) => [name, pct(r.AP50), pct(r.precision), pct(r.recall)])}},
        ...ds.limitations.map(text => ({text, tone: 'caveat'})),
        {text: ds.attribution, tone: 'hint', links: Object.entries(LINKS).filter(([t]) => ds.attribution.includes(t))
          .sort(([a], [b]) => ds.attribution.indexOf(a) - ds.attribution.indexOf(b)).map(([text, href]) => ({text, href}))},
      ];
    },
    bubble: null,   // the ships bubble is static HTML (#model-bubble, data-kind="ships"), pinned by tests/test_model_bubble.py
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = kind;
  else (root.SwathFindKinds = root.SwathFindKinds || []).push(kind);
})(typeof window === 'undefined' ? globalThis : window);
