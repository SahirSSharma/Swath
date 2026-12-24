# SAR evidence workspace

The Observatory's `/evidence.html` is a separate, static-compatible research workspace.
It runs with the existing `swath-observatory` server or the Pages build. No credential,
commercial task, account, or remote write is required. This is an independent project.

## Included workspaces

| Workspace | Evidence | What it does |
| --- | --- | --- |
| Tenerife | Real ICEYE Tenerife stack, February 2026 | Three before/after pairs, swipe, provider amplitude-change and coherence display layers, 19-acquisition timeline, manual review locations |
| AIS matching | Explicitly fictional fixture or user-imported observations and AIS reports | Distance/time candidate gates, stale-report counts, multiple/shared candidate warnings, per-observation review |
| Glaciers | Real November 2025 ICEYE quicklooks for Siachen and Ladakh study windows | Geographic previews and earlier GLIMS outlines with their own dates |
| Collection planner | User-entered hypothetical times, capacity, and delivery assumptions | Cutoff/capacity arithmetic and hypothetical delivery time; no orbit or tasking integration |

All review histories append in browser-local storage, scoped to the deployment path.
They do not use the original Observatory notebook's SQLite database and are not shared
between people, browsers, devices, or origins. Export before clearing browser data.
An imported maritime dataset is also browser-local; its normalized content hash scopes
reviews so reused observation IDs from different datasets do not collide.

## Source and processing provenance

Official catalog: <https://iceye-open-data-catalog.s3.amazonaws.com/catalog.json>.
Tenerife collection: <https://iceye-open-data-catalog.s3.amazonaws.com/collections/iceye-sar-stack-tenerife.json>.
These public products are licensed under CC BY 4.0. Previews carry modification and
attribution notices; each manifest retains original source links and preview SHA-256s.

The site manifest `data/evidence-site.json` contains three pairs from February 11–12,
18–19, and 25–26, 2026, plus the 19 dated acquisition records through March 1. Each pair
contains provider amplitude-before, amplitude-after, Colorized Change of Amplitude (CCA),
and coherence display products. This app does not derive CCA or coherence from raw SAR.

The common crop is longitude −16.74 to −16.67 and latitude 28.02 to 28.085 around
Los Cristianos, Tenerife. Geographic control points supplied with each TIFF are used
to warp a bounded native crop into the same 900 × 900 EPSG:3857 grid, with bilinear
resampling. Original zero/nodata values are respected. The reader supports the actual
public tiled and uncompressed strip layouts; it validates bounded, consecutive HTTP byte ranges
for the large stripped RGB products instead of making thousands of row requests.

The two Himalayan quicklooks have supplied GCPs and are warped to EPSG:3857 previews.
Their bounding rectangles are only partly covered by pixels: about 51.7% for Siachen
and 84.8% for Ladakh. Alpha preserves areas without data. The source metadata, acquisition
times, modes, footprint rectangles and coverage remain in `data/evidence-cryosphere.json`.
The GLIMS layer selects the latest inventory record per glacier through 2024 and shows
records whose bounding boxes intersect the SAR scene's bounding box. The full earlier
outline may extend beyond the scene and is not a 2025 glacier delineation.

Common-grid warping does not establish subpixel co-registration or absolute positional
accuracy. These 8-bit products are display values, not radiometrically calibrated
backscatter, displacement, glacier velocity, area change, or ground truth. Coherence
loss has many explanations, including water, vegetation, geometry and noise.

Manual refresh (can download several GB; no background refresh runs):

```bash
python scripts/refresh_sar_evidence.py
python scripts/refresh_cryosphere_sar.py
python scripts/build_pages.py
```

Run preparation in a working checkout, inspect the resulting manifests and images, and
run the verification gates before publishing. Data preparation is separate from page
loading and deployment; the website only serves the packaged previews.

## Maritime import and candidate rules

Download the example from the import panel to obtain a complete six-observation fixture.
All positions and vessel identifiers in that fixture are invented and were not detected
in the Tenerife images. To import a dataset, supply JSON with this shape:

```json
{
  "origin": "user-provided",
  "provenance": "Describe the source, access date, processing, and limitations.",
  "detections": [
    {"id":"observation-1","time":"2026-02-11T10:00:00Z","lat":28.032,"lon":-16.72}
  ],
  "ais": [
    {"id":"report-1","vessel":"your-source-identifier","time":"2026-02-11T09:58:00Z","lat":28.0325,"lon":-16.7195}
  ]
}
```

This example illustrates the schema; its coordinates are not a real ship observation.
Allowed origins are `synthetic`, `user-provided`, and `public`. Declaring an origin does
not verify it. Each record requires a unique ID within its array, valid UTC calendar
time, and numeric latitude/longitude. AIS requires a vessel identifier. Optional `note`
text is supported. At least one detection is required; AIS may be empty. Limit: 500
records per array and a 1 MB file. Rejected imports retain the current dataset.

- Distances are great-circle distances between reported positions. No vessel motion,
  AIS extrapolation, hull classification, RF fusion, or sensor error model is applied.
- Default gates are 500 m and ±15 minutes; editable ranges are 50–10,000 m and 1–120 minutes.
- Reports outside the time gate but inside the spatial gate are counted as stale nearby.
- Multiple passing reports for one vessel yield its closest-in-time report. Multiple
  vessel identities remain ambiguous. A vessel candidate shared by detections whose
  time windows overlap is also ambiguous. Separate-day observations do not compete.
- Later AIS reports are allowed and explicitly identified. This is retrospective
  comparison, not an as-known-at-the-time backtest.
- No passing candidate is not proof of deliberate AIS concealment, identity, or intent.
  No AIS input is shown as its own state. There is no fabricated confidence percentage.

## Review and export

Site reviews retain pair IDs, source image IDs, selected layer, coordinates, outcome,
reasoning, UTC save time, and stable record ID. Maritime reviews additionally freeze the
input provenance, gates, selected observation, and candidate evidence. Glacier reviews
retain the scene ID/date and source metadata URL. A single glacier scene cannot receive
a “meaningful change” outcome. Reviews are user interpretations, not validated labels.

The dossier `swath-evidence-dossier/v1` includes full source manifests, active selections,
normalized maritime inputs, gates and recomputed results, the evaluated plan, complete
review history, limitations, and export time. Changing planner inputs clears the old
result until re-evaluation. Invalid matching gates block export and maritime review saves.
Corrupt review storage is preserved and can be downloaded for recovery; storage failures
are shown rather than reported as successful saves.

## Planner sources and limits

<https://www.iceye.com/defense-and-intelligence/sar-data/tactical-access>

The default 40-minute cutoff and 15-scene capacity come from that public description.
The cloud/EDGE presets use 180/60 minutes as illustrative thresholds; actual advertised
wording is “under” three/one hours. Private-antenna delivery is described in minutes;
this app's 15-minute preset is an invented, editable scenario assumption. None is a
contractual promise. A passing calculation does not establish orbit coverage, imaging
feasibility, price, task acceptance, capacity reservation, or delivery guarantees.

The Antarctic research connection is linked in the glacier view:
<https://www.iceye.com/newsroom/press-releases/new-30-year-antarctic-study-reveals-massive-ice-loss-uncovered-by-commercial-satellite-radar>.
It motivates further research and does not validate Himalayan measurements in this app.

## Verification

```bash
python scripts/build_pages.py
python -m pytest -q
node --test tests/test_pages.cjs tests/test_evidence.cjs
```

Tests cover the original simulator and Observatory, packaged imagery hashes and nonempty
pixels, source dates and common grids, partial coverage, import boundaries, stale/shared
candidate cases, timestamp precision, planner boundaries, append-only reviews, corrupt/full
storage, reproducible exports, and Pages-relative resources.

## Remaining research

Automatic SAR vessel detection, a validated change detector, calibrated glacier measurements,
commercial ICEYE API access, live AIS feeds, orbital scheduling, shared review storage, and
validated environmental forecasts are not implemented. These need data access and validation
beyond this historical evidence workflow.
