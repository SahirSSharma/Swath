"use strict";
// Loaded only by the GitHub Pages build. The local Python app keeps its API.
window.swathPages = (() => {
  const cache = new Map();
  const end = "2024-12-31";
  const noteKey = `swath-notes-v1:${new URL(".", document.baseURI).pathname}`;
  async function data(file) {
    if (!cache.has(file)) {
      cache.set(file, fetch(`data/${file}`).then((r) => {
        if (!r.ok) throw new Error("Couldn't load.");
        return r.json();
      }).catch((error) => { cache.delete(file); throw error; }));
    }
    return cache.get(file);
  }
  async function region(id) {
    const info = (await data("regions.json")).regions.find((r) => r.id === id);
    if (!info) throw new Error("Unknown study region");
    return info;
  }
  async function scenes(id) {
    await region(id);
    return Promise.all([2018, 2020, 2024].map((year) => data(`${id}-${year}.json`)));
  }
  async function events(id, through, category = "all", q = "") {
    const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
    return (await data("events.json")).filter((e) => e.regions.includes(id)
      && e.date <= through && (category === "all" || e.category === category)
      && terms.every((term) => JSON.stringify(e).toLowerCase().includes(term)));
  }
  async function glaciers(id, through) {
    await region(id);
    const inventory = await data(`glaciers-${id}.geojson`);
    const latest = new Map();
    for (const feature of inventory.features) {
      const p = feature.properties, observed = (p.src_date || "").slice(0, 10);
      if (!observed || observed > through) continue;
      const previous = latest.get(p.glac_id);
      if (!previous || observed > previous.properties.src_date.slice(0, 10)) latest.set(p.glac_id, feature);
    }
    const features = [...latest.values()];
    return { type: "FeatureCollection", features, meta: { ...inventory.meta,
      visible: features.length,
      source_years: [...new Set(features.map((f) => f.properties.src_date.slice(0, 4)))].sort(),
      selection: "Latest available outline for each glacier at or before the selected cutoff. Not all were observed in the selected year.",
    } };
  }
  function notes() {
    try { return JSON.parse(localStorage.getItem(noteKey) || "[]"); }
    catch { throw new Error("Browser storage is blocked."); }
  }
  function scenario(params) {
    const rate = Number(params.get("rate") ?? 0), spread = Number(params.get("spread") ?? 1);
    const years = Number(params.get("years") ?? 10);
    if (!Number.isFinite(rate) || rate < -5 || rate > 5 || !Number.isFinite(spread)
        || spread < 0 || spread > 3 || !Number.isInteger(years) || years < 1 || years > 30)
      throw new Error("Invalid scenario assumptions.");
    const value = (r, t) => Math.round(100 * (1 + r / 100) ** t * 100) / 100;
    return { kind: "illustrative_sensitivity", baseline: 100,
      formula: "index(t) = 100 × (1 + annual_rate / 100)^t",
      assumptions: { rate_percent_per_year: rate, spread_percentage_points: spread, years },
      series: Array.from({ length: years + 1 }, (_, year) => ({ year,
        low: value(rate - spread, year), central: value(rate, year), high: value(rate + spread, year) })),
      limitation: "User-defined sensitivity for a hypothetical glacier-area index. Not fitted to observations, not a local glacier forecast; the envelope is not a probability interval.",
    };
  }
  async function saveNote(note) {
    await region(note.region);
    if (!note.title || note.title.length < 3 || note.title.length > 160
        || !note.text || note.text.length < 5 || note.text.length > 3000
        || !["observation", "reported", "hypothesis"].includes(note.kind)
        || !["low", "medium", "high"].includes(note.confidence))
      throw new Error("Check the note fields.");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(note.observed_date)
        || !Number.isFinite(Date.parse(note.observed_date))
        || new Date(note.observed_date).toISOString().slice(0, 10) !== note.observed_date
        || note.observed_date > end)
      throw new Error("Enter a historical date up to 2024.");
    if (note.scene_id && !(await scenes(note.region)).some((s) => s.id === note.scene_id))
      throw new Error("Scene not in this region.");
    const valid = (await events(note.region, end)).map((e) => e.id);
    if (!Array.isArray(note.event_ids) || note.event_ids.length > 20
        || note.event_ids.some((id) => !valid.includes(id)))
      throw new Error("Event reference not in this region.");
    if (note.kind === "reported" && !note.source_url)
      throw new Error("Reported claims require a source URL.");
    if (note.source_url) {
      let url;
      try { url = new URL(note.source_url); } catch {}
      if (!url || !["http:", "https:"].includes(url.protocol))
        throw new Error("Use an http or https source URL.");
    }
    const saved = { ...note, id: crypto.randomUUID(), created_at: new Date().toISOString() };
    const existing = notes();
    try { localStorage.setItem(noteKey, JSON.stringify([saved, ...existing])); }
    catch { throw new Error("Couldn't save: storage full or blocked. Export a copy."); }
    return saved;
  }
  async function request(url, options = {}) {
    const parsed = new URL(url, document.baseURI), p = parsed.searchParams;
    const path = parsed.pathname, id = p.get("region") || "siachen";
    const through = (p.get("through") || end) < end ? p.get("through") : end;
    if (path === "/api/overview") return { ...await data("regions.json"),
      curated_events: (await data("events.json")).length };
    if (path.startsWith("/api/regions/")) {
      const selected = path.split("/").at(-1);
      return { ...await region(selected), scenes: await scenes(selected) };
    }
    if (path.startsWith("/api/glaciers/")) return glaciers(path.split("/").at(-1), through);
    if (path === "/api/scenario") return scenario(p);
    if (path === "/api/notes" && options.method === "POST") return saveNote(JSON.parse(options.body));
    await region(id);
    if (path === "/api/notes") return { notes: notes().filter((n) => n.region === id) };
    if (path === "/api/events") return { events: await events(id, through, p.get("category") || "all", p.get("q") || "") };
    if (path === "/api/export") {
      const info = await region(id), images = await scenes(id), view = p.get("view") || "explore";
      let comparison = null;
      if (view === "compare") {
        const before = images.find((s) => s.id === p.get("before")), after = images.find((s) => s.id === p.get("after"));
        if (!before || !after) throw new Error("Pick two images to export a comparison.");
        comparison = { before, after, note: "Comparison image dates are independent of the historical context cutoff." };
      }
      return { title: `Swath — ${info.name} evidence dossier`, generated_at: new Date().toISOString(),
        region: info, through, filters: { category: p.get("category") || "all", q: p.get("q") || "" },
        events: await events(id, through, p.get("category") || "all", p.get("q") || ""),
        scenes: images.filter((s) => s.datetime.slice(0, 10) <= through),
        notes: notes().filter((n) => n.region === id && n.observed_date <= through),
        glacier_inventory: (await glaciers(id, through)).meta, workspace_view: view, comparison,
        scenario: view === "scenarios" ? scenario(p) : null,
        limitations: ["Historical collection, not a live operational picture.",
          "Event links represent context, not proof of causation.",
          "Glacier outlines are dated inventory records, not measured retreat.",
          "Notebook claims are user-authored and not independently verified."],
      };
    }
    throw new Error("Unknown evidence request.");
  }
  return { request };
})();
