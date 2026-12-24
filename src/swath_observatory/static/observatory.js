"use strict";
const $ = (selector) => document.querySelector(selector);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const formatDate = (value, precision = "day") =>
  new Intl.DateTimeFormat(
    "en-GB",
    precision === "month"
      ? { month: "short", year: "numeric", timeZone: "UTC" }
      : { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" },
  ).format(new Date(value));
const safeURL = (value) => {
  try {
    const u = new URL(value);
    return ["https:", "http:"].includes(u.protocol) ? u.href : "#";
  } catch {
    return "#";
  }
};
let state = {
  region: "siachen",
  view: "explore",
  year: 2024,
  category: "all",
  q: "",
  scenes: [],
  events: [],
  allEvents: [],
  notes: [],
  expanded: null,
};
let map,
  imageLayer,
  beforeLayer,
  glacierLayer,
  regionBox,
  regionSequence = 0,
  contextSequence = 0,
  glacierSequence = 0,
  scenarioSequence = 0;
let currentScene = null,
  currentInventory = null;
const cutoff = () => `${state.year}-12-31`;
function status(message, error = false) {
  $("#app-status").textContent = message;
  $("#app-status").classList.toggle("error", error);
}
async function getJSON(url, options) {
  if (window.swathPages) return window.swathPages.request(url, options);
  const r = await fetch(url, options);
  if (!r.ok) {
    let detail;
    try {
      detail = (await r.json()).detail;
    } catch {}
    throw new Error(
      typeof detail === "string"
        ? detail
        : `Request failed (${r.status}).`,
    );
  }
  return r.json();
}
function external(url, label, title = "") {
  return `<a href="${esc(safeURL(url))}"${title ? ` title="${esc(title)}"` : ""} target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
}
function initMap() {
  map = L.map("map", {
    zoomControl: false,
    zoomSnap: 0.1,
    preferCanvas: true,
    zoomAnimation: false,
    fadeAnimation: false,
    minZoom: 4,
    maxZoom: 11,
  }).setView([35.425, 77.125], 8);
  // Each layer carries its own credit, so the line names only what is on the map (Leaflet's BSD-2 notice stays in
  // static/vendor/leaflet.js).
  map.attributionControl.setPrefix(false);
  L.control.zoom({ position: "topright" }).addTo(map);
  L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);
  // The imagery mosaic, not a contemporary satellite basemap, is the evidence surface.
  L.tileLayer(
    "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg",
    {
      maxZoom: 11,
      maxNativeZoom: 8,
      className: "terrain-basemap",
      attribution: "NASA Blue Marble",
    },
  ).addTo(map);
  map.createPane("archive");
  map.getPane("archive").style.zIndex = 250;
  map.createPane("before");
  map.getPane("before").style.zIndex = 260;
  map.on("move zoomend resize", updateClip);
}
function fitRegion() {
  if (state.info) {
    const [w, s, e, n] = state.info.bbox;
    map.fitBounds(
      [
        [s, w],
        [n, e],
      ],
      { padding: [12, 12], animate: false },
    );
  }
}
async function selectRegion(id) {
  const seq = ++regionSequence;
  ++contextSequence;
  ++glacierSequence;
  state.region = id;
  state.expanded = null;
  state.scenes = [];
  currentScene = null;
  if (imageLayer) {
    map.removeLayer(imageLayer);
    imageLayer = null;
  }
  if (beforeLayer) {
    map.removeLayer(beforeLayer);
    beforeLayer = null;
  }
  if (glacierLayer) {
    map.removeLayer(glacierLayer);
    glacierLayer = null;
  }
  status("Loading…");
  document.querySelectorAll(".region-button").forEach((b) => {
    b.classList.toggle("active", b.dataset.region === id);
    b.setAttribute("aria-pressed", String(b.dataset.region === id));
  });
  try {
    const [info, all, notes] = await Promise.all([
      getJSON(`/api/regions/${id}`),
      getJSON(`/api/events?region=${id}`),
      getJSON(`/api/notes?region=${id}`),
    ]);
    if (seq !== regionSequence) return;
    state.info = info;
    state.scenes = info.scenes;
    state.allEvents = all.events;
    state.notes = notes.notes;
    $("#region-title").textContent = info.name;
    fitRegion();
    if (regionBox) map.removeLayer(regionBox);
    const [w, s, e, n] = info.bbox;
    regionBox = L.rectangle(
      [
        [s, w],
        [n, e],
      ],
      {
        color: "#9eaaa8",
        weight: 1,
        fill: false,
        dashArray: "4 6",
        interactive: false,
      },
    ).addTo(map);
    populateScenes();
    renderNotes();
    populateNotebook();
    await Promise.all([loadEvents(), loadGlaciers()]);
    if (seq !== regionSequence) return;
    renderImagery();
    // The year buttons and the event count say what loaded; the line speaks only when something is missing.
    status(state.scenes.length < 3 ? "Some imagery missing." : "");
  } catch (error) {
    if (seq === regionSequence) status(`Couldn't load: ${error.message}`, true);
  }
}
function populateScenes() {
  const options = state.scenes
    .map(
      (s) => `<option value="${esc(s.id)}">${formatDate(s.datetime)}</option>`,
    )
    .join("");
  $("#before-scene").innerHTML = options;
  $("#after-scene").innerHTML = options;
  if (state.scenes.length) {
    $("#before-scene").value = state.scenes[0].id;
    $("#after-scene").value = state.scenes.at(-1).id;
  }
  $("#scene-shortcuts").innerHTML = state.scenes.length
    ? `<span class="shortcut-label">Images</span>${state.scenes
        .map(
          (s) =>
            `<button data-scene-year="${s.year}" class="${state.year === s.year ? "active" : ""}" aria-label="Show ${s.year} image">${s.year}</button>`,
        )
        .join("")}`
    : "";
}
function sceneBounds(scene) {
  const [w, s, e, n] = scene.bbox;
  return [
    [s, w],
    [n, e],
  ];
}
function renderImagery() {
  if (imageLayer) {
    map.removeLayer(imageLayer);
    imageLayer = null;
  }
  if (beforeLayer) {
    map.removeLayer(beforeLayer);
    beforeLayer = null;
  }
  const comparing = state.view === "compare";
  const scene = comparing
    ? state.scenes.find((s) => s.id === $("#after-scene").value)
    : state.scenes.filter((s) => s.datetime.slice(0, 10) <= cutoff()).at(-1);
  const before = comparing
    ? state.scenes.find((s) => s.id === $("#before-scene").value)
    : null;
  currentScene = scene || null;
  $("#map-empty").hidden = Boolean(scene);
  $("#compare-divider").hidden = !comparing || !scene;
  if (!scene) {
    $("#map-date").textContent = "No image";
    if (state.scenes.length)
      $("#map-empty").textContent = `Imagery starts ${state.scenes[0].year}.`;
    $("#coverage").textContent = "";
    $("#scene-details").textContent = "No image.";
    return;
  }
  // The Copernicus Sentinel notice with the year of each image on the map; it leaves with the image (before 2018 there
  // is none), and compare mode names both years once.
  const years = [...new Set([before, scene].filter(Boolean).map((s) => s.datetime.slice(0, 4)))].sort();
  imageLayer = L.imageOverlay(scene.preview, sceneBounds(scene), {
    pane: "archive",
    interactive: false,
    attribution: `Contains modified Copernicus Sentinel data ${years.join(" and ")}`,
  }).addTo(map);
  imageLayer.on("error", () => status("Image failed to load.", true));
  $("#map-date").textContent = formatDate(scene.datetime);
  // The resolution says how coarse the preview is; coverage only matters when it is partial.
  $("#coverage").textContent =
    `~${scene.preview_meters_per_pixel} m/px${scene.coverage_percent < 100 ? ` · ${scene.coverage_percent}% coverage` : ""}`;
  if (before) {
    beforeLayer = L.imageOverlay(before.preview, sceneBounds(before), {
      pane: "before",
    }).addTo(map);
    beforeLayer.on("load", updateClip);
    $("#map-date").textContent =
      `${formatDate(before.datetime)} ↔ ${formatDate(scene.datetime)}`;
  }
  renderProvenance(scene);
  updateClip();
}
function renderProvenance(scene) {
  const tiles = scene.tiles || [
    { id: scene.id, item_url: scene.item_url, cloud_cover: scene.cloud_cover },
  ];
  // The Copernicus notice in its prescribed words with the image's year; the selection and resolution limits in short
  // (the scene file keeps scripts/refresh_observatory.py's full wording, and the export carries it). The date is the
  // map's own label.
  $("#scene-details").innerHTML =
    `<p>Contains modified Copernicus Sentinel data ${scene.datetime.slice(0, 4)}.</p><p>Clearest Sept–Oct same-day mosaic. Cloud % is per whole tile, not this view.</p><p>Reduced preview: too coarse to identify small objects.</p>${tiles.map((t) => `<p>${external(t.item_url, t.id)}<br><span class="fine">${Number(t.cloud_cover).toFixed(1)}% cloud</span></p>`).join("")}`;
}
function updateClip() {
  const value = Number($("#swipe").value);
  $("#compare-divider").style.left = `${value}%`;
  if (!beforeLayer?.getElement()) return;
  const element = beforeLayer.getElement();
  const point = map.containerPointToLayerPoint([
    (map.getSize().x * value) / 100,
    0,
  ]);
  const pos = L.DomUtil.getPosition(element);
  const width = element.clientWidth;
  const visible = Math.max(0, Math.min(width, point.x - pos.x));
  element.style.clipPath = `inset(0px ${width - visible}px 0px 0px)`;
}
async function loadGlaciers() {
  const seq = ++glacierSequence;
  const region = state.region;
  try {
    const data = await getJSON(`/api/glaciers/${region}?through=${cutoff()}`);
    if (seq !== glacierSequence || region !== state.region) return;
    currentInventory = data;
    if (glacierLayer) map.removeLayer(glacierLayer);
    glacierLayer = L.geoJSON(data, {
      attribution: "GLIMS/NSIDC",
      style: {
        color: "#91cbd8",
        weight: 0.8,
        fillColor: "#91cbd8",
        fillOpacity: 0.035,
      },
      smoothFactor: 1.5,
      onEachFeature: (f, layer) => {
        const p = f.properties;
        // Some names carry the World Glacier Inventory code ("IN5Q151B0013 Siachen Glacier"), some are only the code.
        const name =
          (p.glac_name && p.glac_name !== "None"
            ? p.glac_name.replace(/^[A-Z]{2}\d[A-Z]\d{3}[A-Z]\d{4}\s*/, "")
            : "") || "Unnamed glacier";
        // The record's analysts' institution stays on the source link's tooltip (GLIMS asks citations to credit them).
        layer.bindPopup(
          `<b>${esc(name)}</b><br>Outline ${formatDate(p.src_date)}<br>${Number(p.db_area).toFixed(2)} km²<br><span class="fine">Dated outline, not today's edge.<br>Area differences between methods aren't retreat.</span><br>${external("https://www.glims.org/glacierdata/", "GLIMS source", p.chief_affl ? `Outline by ${p.chief_affl}` : "")}`,
        );
      },
    });
    if ($("#glacier-toggle").checked) glacierLayer.addTo(map);
    // The outlines' own years on the toggle: they are older than the image under them.
    const years = data.meta.source_years;
    $("#glacier-years").textContent = years.length
      ? ` ${years[0]}${years.at(-1) !== years[0] ? `–${years.at(-1)}` : ""}`
      : " (none)";
  } catch (error) {
    if (seq === glacierSequence) {
      $("#glacier-years").textContent = " (unavailable)";
      status("Glacier outlines unavailable.", true);
    }
  }
}
async function loadEvents() {
  const seq = ++contextSequence;
  const params = new URLSearchParams({
    region: state.region,
    through: cutoff(),
    category: state.category,
    q: state.q,
  });
  const result = await getJSON(`/api/events?${params}`);
  if (seq !== contextSequence) return;
  state.events = result.events;
  renderEvents();
}
function renderEvents() {
  // The year joins the count only when it hides events: on a phone the slider is far above this line.
  const end = Number($("#year").max);
  $("#event-count").textContent =
    `${state.events.length} ${state.events.length === 1 ? "event" : "events"}${state.year < end ? ` · to ${state.year}` : ""}`;
  // A feed: titles first, the title opens its card. While a search is on, each hit shows the summary it matched in.
  const searching = Boolean(state.q.trim());
  $("#events-list").innerHTML = state.events.length
    ? [...state.events]
        .reverse()
        .map((e) => {
          const expanded = state.expanded === e.id;
          const related = e.related
            .map((id) => state.allEvents.find((r) => r.id === id))
            .filter(Boolean);
          const when = formatDate(e.date, e.date_precision),
            published = formatDate(e.published_date, e.date_precision);
          return `<article class="event ${e.category}"><div class="event-header"><span class="event-dot"></span><time datetime="${e.date}">${when}</time><span>${e.category === "cryosphere" ? "Ice & water" : e.category[0].toUpperCase() + e.category.slice(1)}</span></div><button class="event-title" data-event="${e.id}" aria-expanded="${expanded}">${esc(e.title)}<span class="chevron" aria-hidden="true">${expanded ? "▾" : "▸"}</span></button>${expanded || searching ? `<p class="event-summary">${esc(e.summary)}</p>` : ""}${expanded ? `<div class="event-expanded">${published !== when ? `<p>Published ${published}</p>` : ""}<p class="caveat">${esc(e.caveat)}</p><h3>Sources</h3>${e.sources.map((s) => external(s.url, `${s.title} · ${s.type}`)).join("")}${related.length ? `<h3>Related</h3>${related.map((r) => `<p>${formatDate(r.date, r.date_precision)} — ${esc(r.title)}</p>`).join("")}` : ""}<div class="event-links"><button class="text-button" data-link-event="${e.id}">Add note</button></div></div>` : ""}</article>`;
        })
        .join("")
    : '<p class="empty">No matching events.</p>';
}
function setView(view) {
  state.view = view;
  document.querySelectorAll(".view-button").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === view);
    b.setAttribute("aria-pressed", String(b.dataset.view === view));
  });
  $("#map-view").hidden = !["explore", "compare"].includes(view);
  $("#scenarios-view").hidden = view !== "scenarios";
  $("#notebook-view").hidden = view !== "notebook";
  $("#compare-controls").hidden = view !== "compare";
  if (["explore", "compare"].includes(view)) {
    map.invalidateSize();
    renderImagery();
  }
  if (view === "scenarios") updateScenario();
  if (view === "notebook") populateNotebook();
}
function populateNotebook() {
  $("#note-scene").innerHTML =
    '<option value="">None</option>' +
    state.scenes
      .map((s) => `<option value="${esc(s.id)}">${formatDate(s.datetime)}</option>`)
      .join("");
  if (currentScene) $("#note-scene").value = currentScene.id;
  $("#note-event").innerHTML =
    '<option value="">None</option>' +
    state.allEvents
      .map(
        (e) =>
          `<option value="${e.id}">${formatDate(e.date, e.date_precision)} · ${esc(e.title)}</option>`,
      )
      .join("");
  $("#note-form").elements.observed_date.value =
    currentScene?.datetime.slice(0, 10) || cutoff();
}
// The form's own words for a note's kind and confidence (the stored values are ids).
const noteKinds = { observation: "Observation", reported: "Reported claim", hypothesis: "Hypothesis" };
const noteConfidence = { low: "Low", medium: "Medium", high: "High" };
function renderNotes() {
  $("#note-count").textContent = state.notes.length || "";
  $("#notes-list").innerHTML = state.notes.length
    ? state.notes
        .map(
          (n) =>
            `<article class="note"><small>${esc(noteKinds[n.kind] || n.kind)} · ${esc(noteConfidence[n.confidence] || n.confidence)} confidence · ${formatDate(n.observed_date)}</small><h3>${esc(n.title)}</h3><p>${esc(n.text)}</p>${n.scene_id ? `<p class="fine">Image ${esc(n.scene_id)}</p>` : ""}${n.event_ids.length ? `<p class="fine">Event: ${n.event_ids.map((id) => esc(state.allEvents.find((e) => e.id === id)?.title || id)).join("; ")}</p>` : ""}${n.source_url ? external(n.source_url, "Source") : ""}</article>`,
        )
        .join("")
    : '<p class="empty">No notes yet.</p>';
}
async function saveNote(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const fields = new FormData(form);
  const submit = form.querySelector('[type="submit"]');
  submit.disabled = true;
  $("#note-feedback").textContent = "Saving…";
  const payload = Object.fromEntries(fields);
  payload.region = state.region;
  payload.source_url = payload.source_url || null;
  payload.scene_id = payload.scene_id || null;
  payload.event_ids = payload.event_id ? [payload.event_id] : [];
  delete payload.event_id;
  try {
    const note = await getJSON("/api/notes", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (note.region === state.region) {
      state.notes.unshift(note);
      renderNotes();
    }
    form.elements.title.value = "";
    form.elements.text.value = "";
    $("#note-feedback").textContent = "Saved.";   // where notes live is the line above the form
  } catch (error) {
    $("#note-feedback").textContent = error.message;
  } finally {
    submit.disabled = false;
  }
}
async function updateScenario() {
  const seq = ++scenarioSequence;
  const rate = Number($("#rate").value),
    spread = Number($("#spread").value),
    years = Number($("#horizon").value);
  $("#rate-value").textContent = `${rate > 0 ? "+" : ""}${rate}%`;
  $("#spread-value").textContent = `±${spread} pp`;
  $("#horizon-value").textContent = `${years} years`;
  try {
    const result = await getJSON(
      `/api/scenario?rate=${rate}&spread=${spread}&years=${years}`,
    );
    if (seq !== scenarioSequence) return;
    const series = result.series;
    const min = Math.min(95, ...series.map((s) => s.low)),
      max = Math.max(105, ...series.map((s) => s.high));
    const x = (t) => 52 + (t / years) * 660,
      y = (v) => 235 - ((v - min) / (max - min)) * 195;
    const line = (key) =>
      series
        .map(
          (s, i) =>
            `${i ? "L" : "M"}${x(s.year).toFixed(1)},${y(s[key]).toFixed(1)}`,
        )
        .join(" ");
    const band = `${line("low")} ${[...series]
      .reverse()
      .map((s) => `L${x(s.year)},${y(s.high)}`)
      .join(" ")} Z`;
    const grid = [min, (min + max) / 2, max]
      .map(
        (v) =>
          `<line x1="52" x2="712" y1="${y(v)}" y2="${y(v)}" stroke="#3b3b3b"/><text x="42" y="${y(v) + 4}" text-anchor="end" fill="#aaa" font-size="11">${v.toFixed(0)}</text>`,
      )
      .join("");
    $("#scenario-chart").innerHTML =
      `<title>Hypothetical glacier-area index; user-defined rates, not a forecast</title>${grid}<path d="${band}" fill="#91cbd8" fill-opacity=".13"/><path d="${line("central")}" fill="none" stroke="#91cbd8" stroke-width="2"/><text x="52" y="265" fill="#aaa" font-size="11">Year 0</text><text x="712" y="265" text-anchor="end" fill="#aaa" font-size="11">Year ${years}</text><text x="52" y="20" fill="#aaa" font-size="11">Area index</text>`;
    const last = series.at(-1), one = (v) => Number(v.toFixed(1));
    $("#scenario-result").textContent =
      `Year ${years}: ${one(last.central)} (range ${one(last.low)}–${one(last.high)})`;
  } catch (error) {
    $("#scenario-result").textContent = error.message;
  }
}
async function updateYear() {
  state.year = Number($("#year").value);
  $("#cutoff-label").textContent = String(state.year);
  document
    .querySelectorAll("[data-scene-year]")
    .forEach((b) =>
      b.classList.toggle("active", Number(b.dataset.sceneYear) === state.year),
    );
  if (state.view !== "compare") renderImagery();
  try {
    await Promise.all([loadEvents(), loadGlaciers()]);
  } catch (error) {
    status(error.message, true);
  }
}
function bindControls() {
  $("#region-list").addEventListener("click", (e) => {
    const b = e.target.closest("[data-region]");
    if (b) selectRegion(b.dataset.region);
  });
  document
    .querySelectorAll(".view-button")
    .forEach((b) => b.addEventListener("click", () => setView(b.dataset.view)));
  $("#fit-region").addEventListener("click", fitRegion);
  $("#glacier-toggle").addEventListener("change", (e) => {
    if (glacierLayer)
      e.target.checked
        ? glacierLayer.addTo(map)
        : map.removeLayer(glacierLayer);
  });
  $("#year").addEventListener("input", () => {
    $("#cutoff-label").textContent = $("#year").value;
  });
  $("#year").addEventListener("change", updateYear);
  $("#scene-shortcuts").addEventListener("click", (e) => {
    const b = e.target.closest("[data-scene-year]");
    if (b) {
      $("#year").value = b.dataset.sceneYear;
      updateYear();
    }
  });
  $("#before-scene").addEventListener("change", renderImagery);
  $("#after-scene").addEventListener("change", renderImagery);
  $("#swipe").addEventListener("input", updateClip);
  // One door to the image's source, the map's limits and the source links.
  $("#scene-details-toggle").addEventListener("click", (e) => {
    const panel = $("#sources");
    panel.hidden = !panel.hidden;
    e.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) panel.scrollIntoView({ block: "nearest" });
  });
  document.querySelectorAll("[data-category]").forEach((b) =>
    b.addEventListener("click", () => {
      state.category = b.dataset.category;
      document.querySelectorAll("[data-category]").forEach((x) => {
        x.classList.toggle("active", x === b);
        x.setAttribute("aria-pressed", String(x === b));
      });
      loadEvents().catch((e) => status(e.message, true));
    }),
  );
  let searchTimer;
  $("#search").addEventListener("input", (e) => {
    state.q = e.target.value;
    clearTimeout(searchTimer);
    searchTimer = setTimeout(
      () => loadEvents().catch((e) => status(e.message, true)),
      180,
    );
  });
  $("#events-list").addEventListener("click", (e) => {
    const toggle = e.target.closest("[data-event]");
    if (toggle) {
      state.expanded =
        state.expanded === toggle.dataset.event ? null : toggle.dataset.event;
      renderEvents();
    }
    const link = e.target.closest("[data-link-event]");
    if (link) {
      setView("notebook");
      $("#note-event").value = link.dataset.linkEvent;
      $("#note-form").elements.title.focus();
    }
  });
  $("#note-form").addEventListener("submit", saveNote);
  for (const id of ["rate", "spread", "horizon"])
    $("#" + id).addEventListener("input", updateScenario);
  $("#export").addEventListener("click", async () => {
    const b = $("#export");
    b.disabled = true;
    try {
      const params = new URLSearchParams({
        region: state.region,
        through: cutoff(),
        category: state.category,
        q: state.q,
        view: state.view,
        rate: $("#rate").value,
        spread: $("#spread").value,
        years: $("#horizon").value,
      });
      if (state.view === "compare") {
        params.set("before", $("#before-scene").value);
        params.set("after", $("#after-scene").value);
      }
      const dossier = await getJSON(`/api/export?${params}`);
      const blob = new Blob([JSON.stringify(dossier, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `swath-${state.region}-dossier.json`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      status("Exported.");
    } catch (error) {
      status(error.message, true);
    } finally {
      b.disabled = false;
    }
  });
}
async function start() {
  try {
    const data = await getJSON("/api/overview");
    $("#region-list").innerHTML = data.regions
      .map(
        (r) =>
          `<button class="region-button ${r.id === state.region ? "active" : ""}" data-region="${r.id}" aria-pressed="${r.id === state.region}">${esc(r.name)}</button>`,
      )
      .join("");
    initMap();
    bindControls();
    await selectRegion(state.region);
  } catch (error) {
    status(`Couldn't load: ${error.message}`, true);
  }
}
start();
