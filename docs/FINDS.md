# Finds: one explorer step for every kind of radar find

Step 3 of the explorer is **Finds**. It shows precomputed results for a fixed set of places, one *kind* at a time
(Ships and Slicks today; Planes next), with *enrichers* that add fields to a kind's detections (for ships: AIS
cross-check, size and heading, timeline). The step reuses one place picker, chart, Play, score slider, filter row,
list, map layer and "How reliable is this?" card for every kind.

## Architecture

```
explorer.html   tab, panel and one <script defer> per module, all before explorer.js
static/finds-*.js   pure modules: describe a kind, an enricher or the chart layout (no DOM, Leaflet or fetch)
static/explorer.js  the Finds core: fetches indexes, place files and sidecars; renders and draws
static/explorer-globe.js   one amber dot per place id, from window.SwathFinds.ready
```

The core loads every registered kind's index in parallel. Kinds with at least one place are *available*; the
lowest `order` is shown first. The kind switch (Ships · Planes · Slicks) appears only when two or more kinds are
available, so with ships alone the step looks and behaves as the Ships step did.

For the place being shown, the core:

1. loads the place file (`kind.load` or `data`) and each enricher's sidecar for that kind and place in parallel,
   applies the sidecars in load order (AIS, shape, timeline) and keeps those whose `apply()` accepts them; a place
   whose sidecar could not be fetched is shown without it but not cached, so the next visit fetches it again;
2. counts the *visible* finds per image: score at or above the slider **and** every active filter. The chart bars,
   the date line, the map badge, the list and the filter chip counts all use that one count. With a chip pressed, the
   date line, the map badge and an empty list name it and give the image's count without it: "Nov 5, 2025 · 20:47 UTC
   · No AIS match: 1 of 26 vessels at ≥60%", "Image 2 of 2 · Nov 5 · No AIS match: 1 of 26", "New: 0 of 9 vessels at
   ≥60% in this image." (several chips join with " + "). Every filter of the place is a chip with its count as if it
   were pressed; an unpressed chip at 0 is disabled, never removed (pressing one size chip disables the others), and
   each count keeps the width of its largest at the place (`chipDigits`), so the chip row never rewraps. The page never
   gets shorter while a place is shown: the date line keeps the tallest height it reached, and the list may shrink while
   a spacer after Continue makes up the difference (so "How reliable is this?" stays right under the list and the blank
   sits at the end of the step). The spacer takes the list's tallest height before each redraw, so no layout read
   during it sees a shorter page, and scroll anchoring is off (`html{overflow-anchor:none}`), so content growing below
   the controls never scrolls the page; both reset for each place, kind and panel width. So stepping images, moving the
   slider or pressing a chip never moves the chart, ‹ ›, the chips or the slider, even with the page scrolled to its
   end. One thing still moves, away from the finger: the date line can gain a line when an image carries a note ("sea
   brighter than land" at Oban) or a pressed chip's name lengthens it, which moves the slider down while the finger is
   on ‹ › or the chip; dragging the slider never changes the date line's height (swept at every place, image and chip,
   390–2200 px). The step summary repeats nothing shown below it: empty for a kind with a place picker (the pressed
   button names the place and its images, the chart the counts and the busiest image), the place's name alone for a
   kind with one place ("Los Cristianos, Tenerife"). The slider
   runs from the place file's `min_score` to its top score rounded down to a 5-point step (never below
   `default_score`) and starts at `default_score`;
3. lays out the chart with `SwathFindsTimeline.layout`: one bar per UTC day, with a "N months later" marker across
   gaps over 30 days, when several images share a day across two days or more (Oban, at every panel width) or when
   one bar per image would be under 12 px; otherwise one bar per image (Los Angeles' two images of one day stay two
   bars; Panama's and Rotterdam's two images stay two bars with no marker). A day bar shows the
   image on screen when it holds it, otherwise its busiest image; Play steps through the bars, showing each
   one's busiest image, and its label counts them ("13 days"); ‹ › walk single images;
4. preloads the shown image and the two either side.

The pure parts of this (the AND of the pressed chips, chip counts and widths, dropping chips a new place lacks, a
bar's image, where Play starts, the kind switch's place, a row's badge, a tooltip and a mark) are
`ExplorerCore` helpers (`findsVisible`, `activeFilters`, `chips`, `chipDigits`, `pruneActive`, `lead`, `barPass`,
`playStart`, `kindPlace`, `findRow`, `findTip`, `findMark`), run on the published places by
`tests/test_explorer.cjs`. The wiring around them in `explorer.js` is checked in a real browser by
`tests/test_finds_ui.py` (Playwright with Chromium: `python3 -m pytest -q tests/test_finds_ui.py`; skipped where
Playwright is missing, which includes the project venv and CI). Around them:

- The place picker shows only for a kind with two or more places (Slicks has one, Tenerife, named by the step
  summary and the intro).
- A kind switch blanks the panel, the map badge and the step summary until the new kind's place loads (‹ › do nothing
  meanwhile). The place carries over when the user picked it (a place button, a map dot, a globe dot); otherwise the
  kind returns to the place it last showed, then the place on screen if that kind has it, then its featured place:
  Oban → Slicks shows Tenerife, Slicks → Ships returns to Oban, and Panama, shown by the globe's "See ships found by
  AI" button, comes back the same way. That button, after a trip to another kind, also returns to the place Ships
  last showed.
- A place is recorded (pressed, last shown, picked) only once it has loaded: when a place file fails, the place on
  screen stays pressed and summarised, a kind switch never returns to the failed place, and the error line clears at
  the next place that loads. A place file that arrives after the user picked another place or kind is dropped. The
  error line says "Try another place." for a kind with several places and "Reload the page to try again." for a kind
  with one (Slicks); the slider is off while no place of the kind is shown.
- A kind switch sets the kind's `status` line, or clears the line when the kind has none (Slicks).
- Chips, chart bars and Locate are rebuilt on every redraw; the one that had the keyboard focus gets it back (a chip
  released at 0, now disabled, passes it to the chip row).
- The Tenerife example leaves the status line empty (declutter, 2026-10-08): the six rows say what loaded and the
  "Finds →" button at the end of Imagery names the next step; it opens whichever kind is shown.
- A place that finishes loading after the user left the step (or started a new search) fills the panel but draws
  nothing; entering the step draws it and fits the map to it.
- Map tooltips, the finds' marks and the gold site dots alike (`find-tip`), are text nodes, set beside the mark on the
  side with more room (Leaflet `direction: 'auto'`), wrapped within half the map, and moved inside (arrow still on the
  mark) when the mark is near the map's top or bottom edge, so they never run off it on any side.
- With "Show on the map" off, the list hint drops "marked on the map" and the dashed-ring line, and Locate turns the
  layer back on.

`window.SwathFinds = {ready, open(kind, id)}`: `ready` resolves to every place of every kind, each with `kind`,
`label` and `hover`; `open` switches to that kind and place and shows the step. Every redraw (image change, slider,
filter chip, map-layer toggle) dispatches a `finds-change` window event with `{kind, place, pass}`.

## File layout

```
src/swath_observatory/data/
  ships/                          ships kind: index sites.json + <id>-ships.json + previews (scripts/ships/world.py)
  finds/
    ships/ais/<place>.json        AIS sidecar (B1)
    ships/shape/<place>.json      size and heading sidecar (B2)
    ships/timeline/<place>.json   timeline sidecar: viewing geometry, zones, New (B4)
    planes/index.json             planes index, place files <place>.json, previews <place>-<YYYY-MM-DDTHHMM>.webp (B3)
    slicks/...                    same layout (B5)
```

- `data/ships/` is written only by `world.py`. `stage_publish` rewrites `<id>-ships.json` wholesale and re-sorts
  detections, and `write_index` globs `data/ships/*-ships.json`; so new kinds never write there, and enrichers never
  edit a ships file (they write sidecars).
- Below a kind folder, every subfolder is an enricher's sidecar folder; `tests/test_finds.py` reads
  `data/finds/*/index.json` as kind indexes and `data/finds/*/*/*.json` as sidecars.
- A place present in several kinds uses the same place `id` in each (e.g. `oban` in ships and planes). Its files may
  point `preview` at the same `data/ships/oban-*.webp` when it is the same image.

## Schemas

**Index** (`data/finds/<kind>/index.json`):
`{schema_version: 1, kind, featured, sites: [{id, name, country, data, bounds: [w, s, e, n], passes, pass_label, first, last, most}]}`.
Ships keeps `data/ships/sites.json` (`most_vessels`); its kind module maps it.

**Place file** (ships schema v2 plus `kind`):
`{schema_version: 2, kind, id, site, country, blurb, generated_at, preview_bounds, pass_label, pixel_m, min_score, default_score,
license, attribution, model, site_check | null, registration?, passes: [{id, datetime, preview: 'data/…', preview_sha256,
products: [{id, source_url, metadata_url}], detections: […]}], excluded_passes, limitations}`.

- Point detection: `{lon, lat, score, box: [4 × [lon, lat]], extent_m, passes_seen}`.
- Area detection (slicks): `{lon, lat (centroid), score, outline: [[lon, lat]…], area_km2, extent_m, passes_seen}`.
- `limitations` must include the honesty sentence, a "-like" noun and "not an identified …", e.g. "A detection is a
  plane-like radar return, not an identified aircraft." Slicks: "possible slick". "Oil" appears only in the denial
  "not an identified oil slick" and as the outside dataset's class names, labelled as that dataset's labels
  ("Labelled oil", "Labelled not oil", "chips labelled oil"); never as a claim about a find.
- `min_score ≤ score ≤ 1`, detections inside `preview_bounds`, `preview_sha256` matches the file.

**AIS sidecar** (`data/finds/ships/ais/<place>.json`):
`{schema_version: 1, site, based_on: {file, generated_at}, source: {title, url, license}, credit, match_rule: {radius_m, window_min, …},
summary, passes: [{datetime, coverage: bool, tiles, vessels, detections: [{i, ais: 'matched' | 'unmatched' | 'fixed', distance_m?, near?}]}],
limitations}`. `match_rule` holds every matching threshold and `summary` the counts the card shows (full list in
`docs/FINDS-AIS.md`); `fixed` finds carry `near` (`shore`, `islet`, `mark`, `structure`, `bridge` or `repeat`).
No `mmsi`, `imo`, `name`, `callsign` (or `shipname`, `vessel_name`) key anywhere in the file, which is why the source is
`title`, not `name`. A pass without coverage carries no `unmatched` entry: missing AIS data is never shown as a missing
match, and nothing is ever called "dark".

**Shape sidecar** (`data/finds/ships/shape/<place>.json`):
`{schema_version: 1, site, based_on: {file, generated_at}, method, classes, reasons, validation, passes: [{datetime,
detections: [{i, length_m, width_m (always null), heading_deg (0–180, axial), size_class, center?, reason?}]}], limitations}`
(details in `docs/FINDS-SHAPE.md`).

**Timeline sidecar** (`data/finds/ships/timeline/<place>.json`):
`{schema_version: 1, site, based_on: {file, generated_at}, method, bursts, zones, water_km2, sources, passes: [{datetime,
burst, offset_m, products, mixed_geometry, sea_bright, water_minus_land_db, detections: [{i, status: 'new' | 'seen' | null,
seen_before, zone}]}], limitations}` (details in `docs/FINDS-TIMELINE.md`).

Sidecars join their place file by pass index and detection index `i`. `based_on.generated_at` must equal the place
file's `generated_at`; a republished ships file makes its sidecars stale until they are regenerated (the core then
ignores them and `tests/test_finds.py` fails).

## Module interface

Every module is a pure IIFE with the Node shim used by `explorer-core.js`:
`if (typeof module !== 'undefined' && module.exports) module.exports = x; else (root.SwathFindKinds = root.SwathFindKinds || []).push(x);`
(`SwathFindEnrichers` for enrichers; `root.SwathFindsTimeline = {layout}` for the chart layout, which
`finds-timeline.js` also pushes to `SwathFindEnrichers` as the ships `timeline` enricher).

**Kind** (pushed to `window.SwathFindKinds`). `ctx = {total, word, passIndex}`: number of images, the place's
`pass_label` ("image", "night"), the shown image. What Play steps through is the Play button's own label ("▶ Play 13
days"), so no intro repeats it.

| Field | Type | Used for |
| --- | --- | --- |
| `id` | string | folder under `data/finds/`, `data-kind` on the switch |
| `label` | string | switch label (≤ 7 characters) |
| `heading` | string | step heading while the kind is shown |
| `noun` | `[one, many]` | counts: "1 vessel", "134 vessels" |
| `icon` | inner SVG markup, 24×24 | switch icon, stroked in `currentColor` |
| `index` | `'data/…'` path | the index JSON |
| `order` | number | switch order; the lowest available kind is shown first |
| `status` | string, optional | status line when opened from a globe dot or the kind switch; omitted, the line is cleared (Slicks) |
| `hover` | string, optional | globe hover text after "Place: " (defaults to `label`) |
| `places(index)` | → `[place]` | places with `id, name, country, data, bounds, passes, pass_label` |
| `load(place, fetchJSON)` | → Promise, optional | place file; default `fetchJSON(place.data)` |
| `filters(ds)` | → `[{id, label, test(d) → bool}]` | filter chips with counts; active chips AND with the slider |
| `intro(ds, ctx)` | → string | the line under the places |
| `row(d, ctx)` | → `{text, badges: [{text, tone: 'plain' \| 'attention'}]}` | list row; the row shows one badge (below) |
| `tooltip(d, ctx)` | → string | map tooltip; ships print `d.shape.text` (and the axis) when the shape enricher measured one, else `~X m box` |
| `mark(d, ctx)` | → `{shape: 'ring' \| 'area', ring: [[lon, lat]…], modifiers: ['steady' \| 'attention']}` | map mark |
| `card(ds)` | → `[{text, tone: 'plain' \| 'hint' \| 'caveat', links?: [{text, href}]} \| {table: {head, rows}}]` | "How reliable is this?", in order; each `links` text is wrapped in a link where it next appears (credits and licences) |
| `scoreLabel`, `scoreNoun`, `scoreText(v)` | optional | slider label, the word in "No … above this score", the threshold as shown (slider and date line); default "Minimum confidence", "confidence", a percentage |
| `bubble` | `{title, steps: [[bold, text]], note}` or `null` | "How we built this …" bubble (a `null` note shows no closing line); ships keeps its static HTML bubble |

Marks use one closed vocabulary so every kind reads as one product: `ring` draws the box outline plus a 9 px
circle (tooltip and click target); `area` draws the outline with a light fill; `steady` dashes the line (seen 3 or
more times; the list's dashed-ring hint shows only while a dashed mark is drawn); `attention` turns it amber.

A list row shows **one badge**: the first `attention` badge, else the first `plain` one, taking the kind's badges
first and then each enricher's in load order (AIS, shape, timeline; `ExplorerCore.rowBadge`). So "No AIS match"
outranks a zone badge ("Intertidal", "Near Connel Bridge", "Inland water"), which outranks "Near shore" and the
other plain badges.

**Enricher** (pushed to `window.SwathFindEnrichers`):

| Field | Type | Used for |
| --- | --- | --- |
| `kind`, `id` | strings | the kind it enriches; its sidecar folder |
| `sidecar(place)` | → `'data/finds/<kind>/<id>/<place>.json'` or `null` | `null` where there is no file: the core never fetches it |
| `apply(ds, side)` | → bool | joins the sidecar into `ds`; returns `false` (and changes nothing) when `side.based_on.generated_at !== ds.generated_at` |
| `filters(ds)` | optional | extra filter chips, only when the data supports them |
| `badges(d, ctx)` | optional | exception badges only (e.g. "No AIS match"); no positive badges |
| `modifiers(d)` | optional | adds `attention` or `steady` to the mark |
| `ring(d)` | optional | replaces the kind's ring (e.g. a rotated hull outline) |
| `card(ds, side)` | optional | blocks appended to the kind's card |
| `tooltip(d, ctx)` | optional, → string or `null` | appended to the kind's map tooltip after " · " (e.g. the zone, "Intertidal") |
| `note(ds, passIndex)` | optional, → string or `null` | appended to the date line for that image (e.g. "sea brighter than land") |

**Chart layout** (`window.SwathFindsTimeline`): `layout(datetimes, width)` →
`{items: [{type: 'bar', label, passes: [i…]} | {type: 'gap', label}], bars, gaps, barWidth, pitch}`. The core uses
`items` only; every image must appear in exactly one bar, in order.

## Adding a kind or an enricher

1. Publish the data first: the index, place files and previews under `data/finds/<kind>/` (or sidecars under
   `data/finds/<kind>/<enricher>/`), every path relative (`data/…`), the honesty sentence in `limitations`.
2. Replace your stub `static/finds-<name>.js` with the module. Register it only once its index exists: a kind
   whose index 404s, or an enricher whose `sidecar()` names a missing file, logs a network error in every visitor's
   console.
3. Run `.venv/bin/python -m pytest -q tests/`, `python3 scripts/build_pages.py`, then
   `for f in tests/*.cjs; do node "$f"; done`. `tests/test_finds.py` checks your index, place files and sidecars;
   `tests/test_finds.cjs` runs your module on every published place. Add your own `tests/test_finds_<name>.*` for
   anything specific (model card, match rule, size classes).
4. Run `python3 -m pytest -q tests/test_finds_ui.py` (needs Playwright with Chromium), and check the page at 390, 1440
   and 2200 px: kind switch, shared places, filter chip count = list count = chart bar, Play, no horizontal overflow,
   no console or network errors.

Copy: every visible word has a job. Labels and counts, no hints that restate the obvious, no explainer sentences,
no marketing; "-like" nouns, never an identification; "No AIS match", never "dark ship".

## Build caveats

- `build_pages.py` copies `static/` and `data/` (`dirs_exist_ok`), so new modules and `data/finds/**` ship
  automatically. Its `"/data/` rewrite touches only top-level `data/*.json`, so every path must be written
  relative from the start.
- `tests/test_pages.cjs` pins the `dist/` root listing; new files go under `static/` or `data/` only.
