# Himalayan Observatory

## Run

Install with `pip install -e ".[dev,observatory]"`, then `bash scripts/observatory.sh`.
The server binds only to 127.0.0.1:8790. The original mock desk still runs with scripts/dev.sh.

## Data sources and processing

- **Earth Search STAC API**: https://earth-search.aws.element84.com/v1 — collection sentinel-2-l2a.
  Searches use three fixed broad study windows and September–October in 2018, 2020, 2024.
  Up to 100 low-cloud results per search are grouped by acquisition day. The chosen group maximizes
  geographic coverage, breaking ties with mean tile-wide cloud cover. Adjacent same-day tiles are
  reprojected from the source Cloud Optimized GeoTIFFs to Web Mercator and downsampled to 1000 pixels
  across each regional window. Alpha masks preserve missing data. This is optical imagery, not SAR.
  Every manifest preserves tile IDs, dates, cloud figures, source URLs, selection logic and retrieval time.
  All nine bundled previews have 100% valid-pixel coverage of their study windows; this does not mean
  cloud-free or equally interpretable. Preview pixel scale is approximate ground distance at the study-window center, corrected for Web Mercator latitude distortion.
- **GLIMS WFS**: https://www.glims.org/geoserver/ows — GLIMS:GLIMS_Glacier_Outlines, EPSG:4326.
  Source: GLIMS and NSIDC, Global Land Ice Measurements from Space Glacier Database, Version 1,
  https://doi.org/10.7265/N5V98602. Keep source contributor, observation date, analysis ID and geometry.
  Queries are capped at 6000 records; the shipped windows returned fewer than this cap.
  Only glacier-boundary records dated 1900–2024 are retained. Earlier reconstructed historical
  outlines (including records dated 1450) are excluded. The visible map chooses the latest available
  record for each glacier at or before the cutoff. Many records are from the 2000s, not 2024.
  Different methods/definitions mean inventory-area differences cannot be called measured retreat.
- **NASA GIBS Blue Marble**: static terrain reference only, not selected-date evidence.
  https://nasa-gibs.github.io/gibs-api-docs/
- **Historical context**: twelve short curated entries, with event date, publication date, source
  type, direct links, caveats and related earlier events. Sources include UN documents, a joint
  India–Pakistan statement, India–China treaty texts, NASA, ICIMOD, AP, TIME and the Indian Express.
  Two older Siachen entries use secondary reference pages and are explicitly labeled as such.
  This is a retrospective chronology filtered on event date, not an as-known-at-the-time backtest.
  Territorial claims and source perspectives are not silently converted into map boundaries.

## How evidence connects

Region and time narrow the imagery, glacier records and context. Before/after controls independently
select two image dates; the historical cutoff continues to filter the context and inventory.
A notebook entry distinguishes observation, reported claim and hypothesis, and stores confidence
as the author's own judgment. An entry can link a scene, a historical event and a source URL.
Reported claims require a URL. Data are persisted locally in .observatory-data/notebook.sqlite3,
which is ignored by git. Set SWATH_NOTEBOOK_DIR to use a different local directory.
Dossier exports retain the active region, date cutoff and context filters, qualifying notes,
image manifests, glacier inventory provenance and limitations.

## Scenarios

The calculator starts a hypothetical glacier-area index at 100 and compounds a user-defined
annual rate: index(t) = 100 * (1 + rate/100)^t. Upper/lower curves vary the annual rate by the
user-selected number of percentage points. These curves are sensitivity bounds, not probabilities.
The model is not fitted to glacier observations and does not predict conflict, deployments or
operational readiness. Quantitative forecasts require a defined target, suitable longitudinal
data, validation against held-out periods, and calibrated uncertainty.

## Architecture

- src/swath_observatory/app.py: regional evidence APIs, temporal filtering, SQLite notes, scenario arithmetic, dossier export.
- src/swath_observatory/regions.py: fixed broad geographic windows and archive cutoff.
- src/swath_observatory/static/: plain HTML/CSS/JavaScript and vendored Leaflet 1.9.4.
- src/swath_observatory/data/: source manifests, dated previews, GLIMS geometry and curated context.
- scripts/refresh_observatory.py: manual public-data refresh; no scheduler, credentials or commercial tasking.

The app reads packaged evidence at runtime. No background news or image monitoring runs.
Refreshes retain existing assets on fetch failure and record errors in refresh-status.json.
Public metadata/API access was verified on 2026-09-14. No ICEYE credentials were used or modified.

## Verification

`python -m pytest -q` runs the original mock tests and the observatory tests. Tests cover event
filters, actual glacier dates, linked-note validation and persistence, forecast arithmetic and
bounds, export provenance, same-day mosaic consistency and image coverage.
Browser checks cover three regions, date cutoff, category/search empty states, comparison slider,
source expansion, note persistence across reload, scenario controls, export, and responsive layouts.

## Next research stages

1. Expand the curated chronology with balanced, independently corroborated reporting and exact
   publication timestamps; build a review queue before automatic ingestion.
2. Develop glacier-front tracking against a longer, consistent image series; validate against
   expert delineations and quantify snow/debris/registration uncertainty.
3. Validate broad historical land-cover and infrastructure change detection against labeled examples.
4. Evaluate environmental forecasts with held-out data. Keep political interpretation separate
   from image evidence and express uncertainty rather than inventing conflict probabilities.
5. Add ICEYE archive assets or commercial integration once suitable coverage and credentials are available.

## Limits

This is a working first release, not a complete intelligence platform. Included imagery is optical,
regional and historical. The glacier layer is an inventory, not measured glacier-front motion.
News is curated, not live. The scenario calculator is illustrative. The original ICAS remains a simulator.

## GitHub Pages edition

Build with `python3 scripts/build_pages.py`, then check with `node --test tests/test_pages.cjs`.
The dependency-free build places only the Observatory HTML, static assets and public evidence
in `dist/`. `.env`, the simulator, research corpus and `.observatory-data` are not published.
Project-relative URLs support hosting beneath a GitHub repository path.

`static/pages-api.js` provides filtering, latest-dated glacier selection, note validation,
scenario arithmetic and dossier generation in the browser. Notes use site/path-scoped
localStorage and are not uploaded or shared across devices. Clearing browser data removes
notes; visitors should export a dossier to retain them. Existing local SQLite notes are
never bundled. The Python application retains its original server-backed behavior.
