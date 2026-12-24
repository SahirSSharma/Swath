/* Shared, deterministic calculations for the browser workspace and its tests. */
(function (root) {
  'use strict';
  const dispositions = {site: ['unresolved', 'meaningful-change', 'likely-artifact'],
    maritime: ['unresolved', 'plausible-match', 'needs-more-evidence'],
    cryosphere: ['unresolved', 'likely-artifact', 'needs-more-evidence']};
  function number(value, name, min, max) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max) throw new Error(`${name} must be between ${min} and ${max}.`);
    return value;
  }
  function text(value, name, min = 1, max = 200) {
    if (typeof value !== 'string' || value.trim().length < min || value.length > max) throw new Error(`${name} must contain ${min}–${max} characters.`);
    return value.trim();
  }
  function timestamp(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/.test(value) || !Number.isFinite(Date.parse(value))) throw new Error('Use a valid UTC timestamp, such as 2026-02-11T10:00:00Z.');
    if (new Date(value).toISOString().slice(0, 10) !== value.slice(0, 10)) throw new Error('Timestamp contains an invalid calendar date.');
    return Date.parse(value);
  }
  function distance(a, b) {
    const rad = Math.PI / 180, dlat = (b.lat - a.lat) * rad, dlon = (b.lon - a.lon) * rad;
    const h = Math.sin(dlat / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(dlon / 2) ** 2;
    return 6371008.8 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(Math.max(0, 1 - h)));
  }
  function validateMaritime(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('Import an object with detections and ais arrays.');
    const provenance = text(value.provenance, 'Provenance', 5, 1500);
    if (!['synthetic', 'user-provided', 'public'].includes(value.origin)) throw new Error('Declare origin: synthetic, user-provided, or public.');
    const arrays = {};
    for (const key of ['detections', 'ais']) {
      if (!Array.isArray(value[key]) || value[key].length > 500 || (key === 'detections' && !value[key].length)) throw new Error(`${key} must be an array of up to 500 records; at least one detection is required.`);
      const ids = new Set();
      arrays[key] = value[key].map(p => {
        const id = text(p.id, 'Record ID', 1, 120);
        if (ids.has(id)) throw new Error(`Duplicate ${key} ID: ${id}`);
        ids.add(id); timestamp(p.time);
        const record = {id, time: p.time, lat: number(p.lat, 'Latitude', -90, 90), lon: number(p.lon, 'Longitude', -180, 180)};
        if (key === 'ais') record.vessel = text(p.vessel, 'Vessel identifier', 1, 120);
        if (p.note) record.note = text(p.note, 'Record note', 1, 1000);
        return record;
      });
    }
    return {origin: value.origin, provenance, ...arrays};
  }
  function matchMaritime(input, options) {
    const data = validateMaritime(input);
    const radius = number(options.radius_m, 'Max distance', 50, 10000);
    const minutes = number(options.minutes, 'Max time gap', 1, 120);
    const results = data.detections.map(d => {
      const byVessel = new Map();
      let nearbyStale = 0;
      for (const report of data.ais) {
        const meters = distance(d, report), delta = (timestamp(report.time) - timestamp(d.time)) / 60000;
        if (meters > radius) continue;
        if (Math.abs(delta) > minutes) { nearbyStale++; continue; }
        const candidate = {...report, distance_m: Math.round(meters), offset_minutes: Math.round(delta * 10) / 10};
        const old = byVessel.get(report.vessel);
        if (!old || Math.abs(delta) < Math.abs((timestamp(old.time) - timestamp(d.time)) / 60000)) byVessel.set(report.vessel, candidate);
      }
      const candidates = [...byVessel.values()].sort((a, b) => a.distance_m - b.distance_m || a.vessel.localeCompare(b.vessel));
      return {detection: d, candidates, nearby_stale_reports: nearbyStale};
    });
    const uses = new Map();
    for (const r of results) for (const c of r.candidates) {
      if (!uses.has(c.vessel)) uses.set(c.vessel, []);
      uses.get(c.vessel).push(r.detection);
    }
    for (const r of results) {
      // Repeated observations on different days do not compete for one identity.
      r.shared_vessels = r.candidates.filter(c => uses.get(c.vessel).some(d =>
        d.id !== r.detection.id && Math.abs(timestamp(d.time) - timestamp(r.detection.time)) <= minutes * 120000)).map(c => c.vessel);
      r.status = !data.ais.length ? 'no-ais-data' : !r.candidates.length ? 'no-match' : r.candidates.length > 1 || r.shared_vessels.length ? 'ambiguous' : 'plausible';
    }
    return results;
  }
  function review(value) {
    const scope = text(value.scope, 'Review scope', 1, 256);
    if (!['site', 'maritime', 'cryosphere'].includes(value.kind)) throw new Error('Unknown review kind.');
    if (!dispositions[value.kind].includes(value.disposition)) throw new Error('Pick a valid verdict.');
    return {...value, scope, reason: text(value.reason, 'Reasoning', 5, 3000),
      lat: number(value.lat, 'Latitude', -90, 90), lon: number(value.lon, 'Longitude', -180, 180)};
  }
  function plan(request) {
    const pass = timestamp(request.pass_time), now = timestamp(request.decision_time);
    const limit = number(request.minutes_before, 'Cutoff', 0, 1440);
    const capacity = number(request.capacity, 'Capacity', 1, 100);
    if (!Number.isInteger(capacity)) throw new Error('Capacity must be a whole number.');
    const count = number(request.scenes, 'Scenes', 1, 100);
    if (!Number.isInteger(count)) throw new Error('Scenes must be a whole number.');
    if (!['cloud', 'edge', 'antenna'].includes(request.delivery)) throw new Error('Choose a delivery configuration.');
    const latency = number(request.delivery_minutes, 'Delivery delay', 1, 1440);
    return {simulated: true, assumptions: {...request}, cutoff: new Date(pass - limit * 60000).toISOString(),
      eligible: now <= pass - limit * 60000 && count <= capacity,
      reason: now > pass - limit * 60000 ? 'Cutoff missed' : count > capacity ? 'Too many scenes' : 'Within the entered timing and capacity assumptions',
      expected_delivery: new Date(pass + latency * 60000).toISOString(),
      limitation: 'Illustrative scheduling arithmetic only. No orbit prediction, collection feasibility, reservation, price, or service guarantee.'};
  }
  function loadHistory(storage, key) {
    const raw = storage.getItem(key);
    if (!raw) return [];
    let history;
    try { history = JSON.parse(raw); } catch { throw new Error('Saved reviews unreadable. Download them before resetting; nothing was overwritten.'); }
    if (!Array.isArray(history)) throw new Error('Saved reviews in unknown format; nothing overwritten.');
    for (const r of history) { review(r); timestamp(r.created_at); }
    return history;
  }
  function saveReview(storage, key, value, createdAt, id) {
    timestamp(createdAt);
    const history = loadHistory(storage, key);
    const entry = {...review(value), created_at: createdAt, id};
    const next = [...history, entry];
    storage.setItem(key, JSON.stringify(next));
    return next;
  }
  function dossier(state) {
    return {schema: 'swath-evidence-dossier/v1', generated_at: new Date().toISOString(),
      site: state.site, selected_pair: state.pair, selected_layer: state.layer,
      maritime: {inputs: state.maritime, gates: state.gates, matches: matchMaritime(state.maritime, state.gates)},
      cryosphere: state.cryosphere, plan: state.plan, reviews: state.reviews,
      limitations: ['Historical SAR imagery; no live tasking.', 'Maritime origins are explicitly declared; proximity is not identity or intent.',
        'Reviews are user judgments, not calibrated confidence or independent ground truth.', 'Reviews are browser-local; export to retain or share them.']};
  }
  const api = {distance, timestamp, validateMaritime, matchMaritime, review, plan, loadHistory, saveReview, dossier};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.SwathEvidence = api;
})(typeof window !== 'undefined' ? window : this);
