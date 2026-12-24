// Finds kind: Slicks. Interface: docs/FINDS.md; method and numbers: docs/FINDS-SLICKS.md.
// Possible slicks or look-alikes: open-water patches that return less radar signal than the sea around them
// (data/finds/slicks, written by scripts/slicks/publish.py). Pure: no DOM, Leaflet or fetch.
(function (root) {
  const many = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
  const num = (v, digits) => v.toLocaleString('en-US', {minimumFractionDigits: digits, maximumFractionDigits: digits});
  const area = v => num(v, v < 1 ? 2 : 1);
  // Dates as the core writes them ("Feb 22", "Feb 22, 2026"), with the UTC time.
  const dayMonth = new Intl.DateTimeFormat('en', {month: 'short', day: 'numeric', timeZone: 'UTC'});
  const dayYear = new Intl.DateTimeFormat('en', {month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC'});
  // No-break spaces: the table's first column keeps "Feb 11 02:13" on one line.
  const when = (iso, year) => `${(year ? dayYear : dayMonth).format(new Date(iso))} ${iso.slice(11, 16)}`.replace(/ /g, '\u00a0');
  // length_km is the longest end-to-end distance across the patch: metres to 10 m below 1 km.
  const span = km => km < 1 ? `${Math.round(km * 100) * 10} m` : `${num(km, 1)} km`;
  const size = d => `${d.clipped ? '≥' : ''}${area(d.area_km2)} km² · ${span(d.length_km)} long`;
  // Licence links: Open-Meteo asks for one next to its values; CC licences ask for a link to the licence.
  const LINKS = {
    'Weather data by Open-Meteo.com': 'https://open-meteo.com/',
    'CC BY 4.0': 'https://creativecommons.org/licenses/by/4.0/',
    'CC BY-SA 4.0': 'https://creativecommons.org/licenses/by-sa/4.0/',
    'OpenStreetMap contributors': 'https://www.openstreetmap.org/copyright',
    // ERA5's catalogue citation (the CDS entry asks for it), linked through its DOI
    '10.24381/cds.adbb2d47': 'https://doi.org/10.24381/cds.adbb2d47',
  };
  // Every occurrence is linked, in reading order: ICEYE's, Open-Meteo's and Copernicus's "CC BY 4.0" each link the licence.
  const linked = (text, tone, extra = {}) => ({text, tone, links: Object.entries({...LINKS, ...extra})
    .flatMap(([t, href]) => text.split(t).slice(1).map((_, n) => ({text: t, href, at: text.split(t, n + 1).join(t).length})))
    .sort((a, b) => a.at - b.at).map(({text: t, href}) => ({text: t, href}))});
  const kind = {
    id: 'slicks',
    label: 'Slicks',
    heading: 'Possible slicks',
    noun: ['possible slick', 'possible slicks'],
    icon: '<path d="M4.5 13.5c0-3.2 3-5.2 6-5 2.2.1 3.4-2.5 6-2 2.8.6 3.4 4.4 1 6.5-1.6 1.4-1.4 3.6-4 4.5-3.4 1.2-9 .6-9-4z"/><path d="M2.5 20.5c2-1 4-1 6 0s4 1 6 0 4-1 6 0"/>',
    index: 'data/finds/slicks/index.json',
    order: 3,
    // For the core once it reads them (core request): slider label, the word in the empty list line, and the score as
    // shown by the slider and the night line. The score is 0-1 and not a probability, so it is never shown as a percentage.
    scoreLabel: 'Minimum score',
    scoreNoun: 'score',
    scoreText: v => num(v, 2),
    // No status line: the heading, the step summary and the intro already say what is shown and where.
    hover: 'Possible slicks',
    places: index => index.sites,
    filters: () => [],
    // Only the honesty fact: some images could not show a slick (unreadable, not clean). The blurb stays in the data.
    intro(ds, ctx) {
      const all = ds.passes.length + ds.excluded_passes.length;
      return ds.excluded_passes.length ? `Readable sea: ${ctx.total} of ${many(all, ctx.word)}.` : '';
    },
    row(d, ctx) {
      const badges = [];
      if (d.low_wind) badges.push({text: 'Low wind', tone: 'attention'});
      if (d.rain) badges.push({text: 'Rain', tone: 'attention'});
      if (d.passes_seen >= 3) badges.push({text: `Same spot ${d.passes_seen} ${ctx.word}s`, tone: 'attention'});
      return {text: size(d), badges};
    },
    tooltip: d => `${size(d)} · ${num(-d.contrast_db, 1)} dB below nearby sea`,
    mark: d => ({shape: 'area', ring: d.outline, modifiers: d.low_wind || d.rain || d.passes_seen >= 3 ? ['attention'] : []}),
    card(ds) {
      const rows = [...ds.passes.map(p => ({p, state: 'Yes'})), ...ds.excluded_passes.map(p => ({p, state: p.sea.state === 'unknown' ? 'Unknown' : 'No'}))]
        .sort((a, b) => a.p.datetime.localeCompare(b.p.datetime));
      const years = new Set(rows.map(({p}) => p.datetime.slice(0, 4))).size > 1 || rows.length === 1;
      const table = rows.map(({p, state}) => [when(p.datetime, years), p.sea.margin_db === null ? '–' : `${num(p.sea.margin_db, 1)} dB`, `${num(p.wind_ms, 1)} m/s`, `${num(p.rain_mm, 1)} mm`, state]);
      // The credits sit right under the table of images, wind and rain they cover.
      const ev = ds.evaluation, blocks = [
        {text: ds.limitations[0], tone: 'plain'},
        {text: ds.limitations[1], tone: 'hint'},
        {table: {head: ['Image (UTC)', 'Sea above noise', 'Wind', 'Rain', 'Readable'], rows: table}},
        linked(ds.attribution, 'hint'),
      ];
      if (ev) {
        const at = ev.share_at_or_above[ds.min_score.toFixed(1)], pctOf = v => `${Math.round(v * 100)}%`;
        blocks.push(
          // "Oil" only as the outside dataset's own class labels (docs/FINDS.md).
          {text: `Outside check: ${ev.chips_used.toLocaleString('en-US')} labelled Sentinel-1 chips (C-band).`, tone: 'hint'},
          {table: {head: ['Chips', 'Labelled oil', 'Labelled not oil', 'Score AUC (95% range)'], rows: ev.rows.map(r => [r.label, r.oil.toLocaleString('en-US'), r.other.toLocaleString('en-US'), `${num(r.auc, 2)} (${num(r.ci95[0], 2)}–${num(r.ci95[1], 2)})`])}},
          ...(at ? [{text: `Score ${kind.scoreText(ds.min_score)} or more: ${pctOf(at.oil)} of chips labelled oil, ${pctOf(at.other)} of the rest.`, tone: 'hint'}] : []),
          linked(`Chips: ${ev.source.credit}.`, 'hint', {[ev.source.url.replace('https://doi.org/', 'doi:')]: ev.source.url}));
      }
      return [...blocks, ...ds.limitations.slice(2).map(text => ({text, tone: 'caveat'}))];
    },
    bubble: {
      title: 'How we built this slick finder',
      steps: [
        ['Calibrate.', 'Each image to backscatter (σ0).'],
        ['Compare.', 'Each 20 m sea cell vs the 1.5 km around it; 3 dB lower or more kept.'],
        ['Shape.', 'Patches over 0.02 km², 200 m clear of shore, structures and ship-like returns, scored on depth, edges, elongation and size.'],
        ['Check.', 'Sea near the noise floor: unreadable. Low wind and rain (ERA5): flagged.'],
      ],
      note: null,
    },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = kind;
  else (root.SwathFindKinds = root.SwathFindKinds || []).push(kind);
})(typeof window === 'undefined' ? globalThis : window);
