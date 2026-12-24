# Global explorer

Investigation workflow: night globe → place → rectangular area → dated public imagery → layers → temporal comparison → saved investigation. Try it at [swath-observatory.vercel.app/explorer.html](https://swath-observatory.vercel.app/explorer.html); a learned change detector and arbitrary live SAR preparation remain to implement.

## Run and use

Install the existing `dev,observatory` extras, start the Observatory, and open `/explorer.html`. No commercial credentials are required. Choose **Tenerife example** for six real historical SAR crops, or enter coordinates and dates and choose **Find imagery**. A live search queries ICEYE and Sentinel-2 independently. Select prepared layers and adjust opacity. Compare opens on the first bundled before/after pair (where live rows and the bundled examples mix, the examples are tagged "· example") for the preview-difference baseline. Save in this browser or export the investigation.

The static Pages build includes the bundled example and links to the live Vercel explorer for discovery and analysis. It does not silently substitute sample results for a live query.

## What this milestone implements

| Requested behavior | Current implementation | Remaining work |
| --- | --- | --- |
| Dark globe, then map | Night Earth globe with rotation and coordinate picking; coordinate-entry alternative | Evaluate transition and accessibility with users |
| Point anywhere and highlight area | Global navigation and two-corner rectangle; areas limited to ±85° latitude and 4° per side | Polygon editing, polar display and date-line splitting |
| Find SAR if available | ICEYE public footprint index filtered before metadata requests; six bundled Tenerife crops | Render arbitrary live SAR products; support further SAR providers after access proof |
| Find optical if available | Earth Search Sentinel-2 metadata; selected real RGB COG crop | Cloud masks, mosaic coverage and usable-pixel metrics |
| Overlay sources | Geographic overlays, independent opacity, source dates and links | Swipe/blink, measured alignment, overlay-order control |
| Identify changes | Deterministic same-pair preview-difference screen for bundled Tenerife only | Calibrated same-sensor baselines and independently evaluated learned detector |
| Finds (vessels 2026-10-06, ports 2026-10-07, Finds step 2026-10-08, AIS, size, timeline and slicks 2026-10-08) | The **Finds** step shows one kind of find at a time from pure kind modules ([FINDS.md](FINDS.md)). Ships: a trained radar ship detector over the 19-night Tenerife stack, ten ports and straits (Panama, Ras Laffan, Malacca, Singapore, Rotterdam, Los Angeles/Long Beach, San Diego, Hong Kong, Bosphorus, Øresund), Oban Airport and Connel (45 images) and the Golden Gate, evaluated on held-out archives and Tenerife hand labels ([SHIPS.md](SHIPS.md)), with a collapsed *How we built this ship finder* bubble. Enrichers: AIS cross-check at Øresund and the Golden Gate ("No AIS match" chip, badge, amber ring; [FINDS-AIS.md](FINDS-AIS.md)), measured length and heading axis with size chips ([FINDS-SHAPE.md](FINDS-SHAPE.md)), Oban day bars with a New chip and amber zones ([FINDS-TIMELINE.md](FINDS-TIMELINE.md)). Slicks: possible slicks or look-alikes off Los Cristianos, Tenerife, with a 0–1 shape score ([FINDS-SLICKS.md](FINDS-SLICKS.md)) | Live detection on searched scenes; Planes; offset-corrected repeat counts at Oban |
| Identify when | Exact source acquisition times and the interval between them | Narrow intervals with additional usable scenes |
| Identify what matters | Strongest qualifying grid cells, evidence values in export, manual review | Validated phenomenon-specific ranking and grounded explanations |
| Keep the work | Browser-local investigation, selected layers, findings, review state, notes and JSON export | Durable server records and append-only review history |

## Interfaces and bounds

- `GET /api/explorer/demo`: real bundled Tenerife scenes with explicit bundled status.
- `GET /api/explorer/search?bbox=w,s,e,n&start=YYYY-MM-DD&end=YYYY-MM-DD`: normalized scenes, independent provider status, and limitations. Date window at most 366 days; each provider has a 25-second overall metadata deadline. At most 24 ICEYE item records and 20 optical records are requested. A provider is reported as partial when its match count is above what came back (Sentinel-2: Earth Search's `numberMatched`; it sends a next-page link on every page, so the link says nothing) or, with no count, when the page is full; this is not exhaustive pagination.
- `GET /api/explorer/preview/{id}`: hashed source/area ID with validated `source_id` and `bbox` query parameters. On a cold instance the service reconstructs the approved asset from the fixed Earth Search collection, checks the item identity, asset host, geographic overlap and matching hash; this is not an arbitrary-URL proxy. Raster display is 768×768 in EPSG:3857 with transparent missing coverage.
- `POST /api/explorer/analyze`: accepts `before_id` and `after_id`; only earlier/later members of the same prepared Tenerife pair are supported.

Metadata, source references and preview caches expire after 15 minutes and have entry limits. At most two preview renders run concurrently per instance, with a two-second slot wait. Each runs in a separate process with a 30-second deadline, termination, kill fallback and reaping. GDAL uses a 10-second per-request HTTP timeout.

The explorer modules are independent of the original SQLite notebook and existing browser evidence-review keys. Their histories remain intact.

## Analysis meaning

The baseline takes absolute differences between mean RGB display intensity in two 8-bit SAR previews. It evaluates 150×150-pixel cells with at least 90% jointly valid pixels and a mean difference of at least 30/255, returning the five largest qualifying values. These settings are reproducible engineering defaults, not validated scientific thresholds.

Display stretch, speckle, water, viewing geometry and imperfect registration can cause differences. The output is a prompt for visual review; it does not identify objects, causes, real-world change magnitude, or a probability. Cross-sensor subtraction, reversed time, identical scenes and unprepared pairs are rejected. Provider-produced amplitude-change imagery remains a separately labeled product.
