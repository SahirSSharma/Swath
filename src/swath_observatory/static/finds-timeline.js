// Finds chart layout and the ships timeline enricher. Interface: docs/FINDS.md;
// method and numbers: docs/FINDS-TIMELINE.md. Pure: no DOM.
// layout(): one bar per UTC day, with a gap marker where consecutive images are more than 30 days apart, when several
// images share a day across two days or more (Oban, at every width) or when one bar per image would be under minBar px;
// otherwise one bar per image (Los Angeles' two images of one day stay two bars). The core draws what this returns.
// Enricher: joins data/finds/ships/timeline/<place>.json (scripts/finds/timeline.py) for deep stacks. It adds a
// "New" chip, a badge and an amber ring on finds on the foreshore, in inland water or near a bridge (never compared,
// so never New), and a card on viewing geometry, sea clutter and zones. Dashed rings stay the core's (passes_seen), so a ring's
// style always agrees with its row and tooltip.
(function (root) {
  function layout(datetimes, width = 352, gap = 3, gapMarker = 24, minBar = 12) {
    const perImage = (width - gap * (datetimes.length - 1)) / datetimes.length;
    const days = new Set(datetimes.map(t => t.slice(0, 10))).size, shared = days > 1 && days < datetimes.length;
    const items = [];
    if (perImage >= minBar && !shared) datetimes.forEach((t, i) => items.push({type: 'bar', label: t.slice(0, 16), passes: [i]}));
    else {
      datetimes.forEach((t, i) => {
        const last = items.at(-1), day = t.slice(0, 10);
        if (last && last.type === 'bar' && last.label === day) { last.passes.push(i); return; }
        const months = Math.round((Date.parse(t) - Date.parse(datetimes[i - 1])) / (864e5 * 30.44));
        if (last && (Date.parse(t) - Date.parse(datetimes[i - 1])) / 864e5 > 30) items.push({type: 'gap', label: `${months} month${months === 1 ? '' : 's'} later`});
        items.push({type: 'bar', label: day, passes: [i]});
      });
    }
    const bars = items.filter(x => x.type === 'bar').length, gaps = items.length - bars;
    const barWidth = (width - gaps * gapMarker - gap * (items.length - 1)) / bars;
    return {items, bars, gaps, barWidth: Math.round(barWidth * 10) / 10, pitch: Math.round((barWidth + gap) * 10) / 10};
  }

  const PLACES = ['oban'];   // places with a published sidecar; any other returns null so the core never fetches
  const month = new Intl.DateTimeFormat('en', {month: 'long', year: 'numeric', timeZone: 'UTC'});
  const median = xs => { const s = [...xs].sort((a, b) => a - b), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  // "May 4, 2024 15:43 · May 6 10:26 · …": each image in the date line's style (UTC), the year on the first of each year;
  // no-break spaces keep each image on one line
  const shortDay = new Intl.DateTimeFormat('en', {month: 'short', day: 'numeric', timeZone: 'UTC'});
  const times = ps => ps.map((p, k) => { const d = new Date(p.datetime), y = d.getUTCFullYear();
    return `${shortDay.format(d)}${k && new Date(ps[k - 1].datetime).getUTCFullYear() === y ? '' : `, ${y}`} ${p.datetime.slice(11, 16)}`.replaceAll(' ', '\u00a0'); }).join(' · ');
  const LICENCE_URL = {'Open Government Licence v3.0': 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'};
  const zoneText = (side, z) =>({bridge: `Near ${side.zones.bridge.title}`, inland: 'Inland water'})[z] || 'Intertidal';
  const looks = p => p.mixed_geometry ? 'Two looks combined'
    : `${p.products[0].orbit[0].toUpperCase()}${p.products[0].orbit.slice(1)}, ${p.products[0].look}-looking`;

  const api = {
    layout,
    kind: 'ships',
    id: 'timeline',
    sidecar: place => PLACES.includes(place.id) ? `data/finds/ships/timeline/${place.id}.json` : null,
    apply(ds, side) {
      if (!side || side.based_on?.generated_at !== ds.generated_at || side.passes?.length !== ds.passes.length) return false;
      const fits = side.passes.every((p, n) => p.datetime === ds.passes[n].datetime && p.detections.every(e => ds.passes[n].detections[e.i]));
      if (!fits) return false;
      side.passes.forEach((p, n) => {
        ds.passes[n].timeline = {seaBright: p.sea_bright};
        p.detections.forEach(e => { ds.passes[n].detections[e.i].timeline = {status: e.status, seen: e.seen_before, zone: e.zone ? zoneText(side, e.zone) : null}; });
      });
      return true;
    },
    // Per-image note on the date line (the core appends it after the count): images with no finds carry no badge,
    // so the flag has to show there too. No-break spaces wrap it as one piece on phones.
    note: (ds, n) => ds.passes[n].timeline?.seaBright ? 'sea brighter than land'.replaceAll(' ', '\u00a0') : null,
    filters: ds => ds.passes.some(p => p.detections.some(d => d.timeline?.status === 'new'))
      ? [{id: 'new', label: 'New', test: d => d.timeline?.status === 'new'}] : [],
    badges: d => d.timeline?.zone ? [{text: d.timeline.zone, tone: 'attention'}] : [],
    // Appended to the kind's map tooltip by the core, so a zone find's tooltip names its zone like its badge.
    tooltip: d => d.timeline?.zone || null,
    // Amber on every zone find, not only the six listed rows. No 'steady': the sidecar's seen_before is per burst on
    // offset-corrected positions, the row's "seen here in N" is the whole stack on raw ones.
    modifiers: d => d.timeline?.zone ? ['attention'] : [],
    card(ds, side) {
      const t = ds.default_score, groups = new Map();
      side.passes.forEach((p, n) => {
        const g = groups.get(looks(p)) || {images: 0, inc: [], counts: []};
        g.images++; g.inc.push(...p.products.map(x => x.incidence_deg));
        g.counts.push(ds.passes[n].detections.filter(d => d.score >= t).length); groups.set(looks(p), g);
      });
      const rows = [...groups].sort((a, b) => b[1].images - a[1].images)
        .map(([label, g]) => [label, String(g.images), `${Math.round(Math.min(...g.inc))}–${Math.round(Math.max(...g.inc))}°`, String(median(g.counts))]);
      const bright = side.passes.filter(p => p.sea_bright), pc = `${Math.round(t * 100)}%`;
      const high = side.passes.flatMap((p, n) => p.detections.filter(e => ds.passes[n].detections[e.i].score >= t));
      const zoned = high.filter(e => e.zone).length, fore = side.sources.find(x => x.title.startsWith('OS ')), osm = side.sources.find(x => x.title === 'OpenStreetMap');
      // Credits with their licences linked: OS asks for the Open Government Licence, OSM for its copyright page.
      const credit = [fore && `Intertidal ground: ${fore.attribution}, ${fore.license}.`, osm && `Inland water and ${side.zones.bridge.title}: ${osm.attribution}.`].filter(Boolean).join(' ');
      const links = [...(fore && LICENCE_URL[fore.license] ? [{text: fore.license, href: LICENCE_URL[fore.license]}] : []), ...(osm ? [{text: 'OpenStreetMap contributors', href: osm.url}] : [])];
      return [
        {text: 'Counts from different viewing geometries don\'t compare directly.', tone: 'caveat'},
        {table: {head: ['Orbit, look', 'Images', 'Incidence', `Median at ${pc}`], rows}},
        ...(bright.length ? [{text: `Sea brighter than land in ${bright.length} of ${side.passes.length} images, counts unreliable (UTC): ${times(bright)}.`, tone: 'caveat'}] : []),
        ...(zoned ? [{text: `Amber rings: intertidal, inland water or within ${side.zones.bridge.within_m} m of ${side.zones.bridge.title}; may be false. ${zoned} of ${high.length} finds at ${pc}: counted, never New.`, tone: 'caveat'}] : []),
        {text: `New: nothing within ${side.method.match_radius_m} m in an earlier image of the same burst (${side.bursts.map(b => month.format(new Date(b.first))).join(', ')}). Not proof of an arrival.`, tone: 'hint'},
        ...(credit ? [{text: credit, tone: 'hint', links}] : []),
      ];
    },
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else { root.SwathFindsTimeline = api; (root.SwathFindEnrichers = root.SwathFindEnrichers || []).push(api); }
})(typeof window === 'undefined' ? globalThis : window);
