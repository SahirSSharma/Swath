# Slicks: possible slicks or look-alikes

The **Slicks** kind of the Finds step outlines open-water patches that return less radar signal than the sea
around them. Each one is a *possible slick or a look-alike*, never identified oil: natural surface films, low wind,
rain cells, wind shadows, current fronts and ship wakes look the same to radar, and nothing here can tell them
apart. No source is named or implied. Every image carries a sea readability flag; an image whose sea is too calm
or too close to the radar noise floor is listed as unreadable, never shown as clean.

Published place (data/finds/slicks): **Los Cristianos, Tenerife** (15 readable nights of 19). Everything else was
checked and left out, including Breton Sound off the Mississippi Delta, which was published once and withdrawn (see
[Places](#places)).

## Method

All steps are classical image processing in `scripts/slicks/` (no trained model):

1. **Calibration.** σ0 = CF · (DN · scale + offset)², with CF the product's `iceye:calibration_factor`
   (`_GRD.json`) and scale/offset the COG band's GDAL scale and offset. ICEYE documents σ0 = CF·|DN|²; the open-data
   COGs store DN with a per-product scale and offset, and only with them do simultaneous tiles of one pass agree
   (within 2.1 dB, scout check). Absolute σ0 is not verified against a reference target. Scan and Scan Wide products
   are not radiometrically calibrated (ICEYE SAR Product Specification 6.0.5, table 2-20 "Radiometrically Calibrated:
   No"; foundations/radiometric: "Scan mode products are not currently calibrated"), so they are never read here.
2. **Grid.** Ship sites reuse the ship pipeline's cached 2.5 m grids and OpenStreetMap water masks
   (`work/ships/sites/<id>`, `work/ships/grid`); tiles of one pass are calibrated, then averaged in σ0. Pixels with
   DN 0 inside the footprint are kept as data (they are the faintest speckle on calm water). Archive places are
   warped north-up at 10 m with the product RPCs at sea level (EGM96), like `world.py`.
3. **Cells and background.** σ0 is averaged over 20 m cells (cells at least 90% water). The local water background
   is a 1.5 km normalised box mean of the cells in dB, with bright cells clipped at the water median + 6 dB so ships
   cannot lift it. It is taken twice: cells found low in the first pass are left out of the second, so a patch
   wider than the window keeps its contrast (the 2.2 km² patch in the Breton Sound scene, below).
4. **Patches.** Contrast = cell − background, smoothed over 60 m. Cells at least **3 dB** below their background,
   after a 3 × 3 morphological opening, are joined into patches; patches under **0.02 km²** are dropped.
5. **Open water only.** One rule for every place (`common.mapped_features`): a patch is dropped when any part of it
   is within **200 m** of anything mapped in OpenStreetMap as coastline or as a man-made, seamark, power or bridge
   feature, a fish farm (`landuse=aquaculture`, an area: a patch inside it is at 0 m), a wreck (`historic=wreck`)
   or a communication or telecom line (submarine cables), **on the surface or on the sea floor** (one Overpass query per place, cached in `work/slicks/osm/` and
   `work/slicks/archive/<id>/osm.json`), or of the edge of the analysed water mask, or of a ship-like return (the
   ship detector's boxes on the ship sites, plus small spots 10 dB above the water median anywhere). Seabed
   pipelines, cables, outfalls and wrecks count like piers and platforms: they have no signature on the sea
   surface, but a patch over one would imply a source. Patches touching the image edge are kept and marked: their
   area is a lower bound (`≥` in the list). Fish farms, wrecks and communication lines joined the rule on
   2026-10-08; re-run on every ship site and Breton Sound, they dropped no patch (9 of the 177 ship-site patches now
   measure a nearer feature, among them a 0.09 km² Tenerife patch of 22 Feb whose nearest is now a fish farm 626 m
   away; the 22 Feb filament's nearest is still the coastline, 242 m away). Every distance is measured from the
   patch's outline (step 6).
6. **Features.** Area; length, the longest end-to-end distance across the patch's 20 m cells (maximum caliper width
   of their squares; `extent_m` is the same in metres), and width, the narrowest strip that holds them; elongation,
   the ratio of the spreads along the two principal axes (second moments; a score term, so it is not length / width,
   and a 4σ length would overstate a straight filament by about 15%); mean and minimum contrast (dB), mean σ0, edge
   gradient (mean |∇σ0| in dB per 20 m on the
   ring of sea cells around the patch; a difference that reaches a non-sea cell is left out), distance to shore, distance to a ship-like return, edge clipping, and
   `passes_seen` (how many shown images of the place have an overlapping patch). The **outline** follows the outer
   edges of the patch's cells, simplified within 0.8 cell, holes filled and kept inside the image frame, so it is the
   patch the row describes: at Tenerife each published outline encloses 97–106% of `area_km2` and spans its length
   within 4 m. Until 2026-10-08 it ran through the edge cells' centres, half a cell inside, and enclosed 73–87% of the
   area (a review finding); re-run on every ship site and Breton Sound, the edge outline brought mapped features a
   median 13 m nearer (at most 29 m) and dropped no patch.
7. **Score** (0–1, not a probability), fixed before any outside data was looked at: the mean of four terms, each
   clipped to 0–1:

   | Term | 0 at | 1 at |
   | --- | --- | --- |
   | depth (mean contrast below local water) | 3 dB | 8 dB |
   | edges (gradient across the outline) | 0.5 dB / 20 m | 3 dB / 20 m |
   | elongation | 1.5 | 6 |
   | size (log scale) | 0.02 km² | 2 km² |

   Published patches have score ≥ 0.3 (`min_score` = `default_score`, so every published patch shows by default
   and the slider only tightens). Below 0.3 they are speckle-sized blobs.
8. **Sea readability.** Water median σ0 against the worst (highest) scene-centre NESZ of the product's mode
   (ICEYE SAR Product Specification 6.0.5, tables 2-3, 2-7, 2-11, 2-15, 2-19: Strip −20, Scan −21.5, Scan Wide −20,
   Spot and Spot Extended Area −15, Spot Fine −11, Spot Fine 2-looks −7, Dwell and Dwell Fine −15, Dwell Precise
   −12 dB). **Readable** when the water sits at least 6 dB above it, so that a patch 3 dB lower is still 3 dB above
   the noise. Spot Precise and Spot Fine 3-look products have no published NESZ, and Scan and Scan Wide products are
   not calibrated: **unknown**. Only readable images become chart bars; unreadable and unknown ones are listed in
   `excluded_passes` and in the card's table.
9. **Wind and rain.** ERA5 10 m wind at the image time (nearest 0.25° cell, linearly interpolated between hours)
   and ERA5 precipitation in the hour that contains the image, from the Open-Meteo archive API (`models=era5`,
   `wind_speed_unit=ms`; Open-Meteo stamps each hour's sum at its end). Under **3 m/s** a patch gets a *Low wind*
   badge, and with **1 mm** or more of rain a *Rain* badge; both turn its outline amber. ERA5 is coarse; at Tenerife
   wind barely tracks the radar sea brightness (scout: r = 0.2), so these flag look-alikes, they do not filter.
10. **Hand review.** Every place with an open-water patch at or above 0.3 on a readable image was looked at
    before publishing; the decision is in `publish.py` (`REVIEW`) and in each place file (`review`).

## Places

Ship sites (cached grids; `sites.py`), 34 images: 23 readable, 9 unreadable, 2 unknown. 177 patches over 3 dB
below their background, of which 110 were within 200 m of mapped shore or structures and 29 within 200 m of a
ship-like return; 38 open-water patches remained, 12 at or above 0.3 (9 on readable images: Tenerife 8, San Diego 1).

| Site | Decision |
| --- | --- |
| Tenerife | **kept**: one-night open-water filaments (22 Feb, 1.9 km long; 20 Feb, 760 m); every published patch is 242 m or more from anything mapped |
| San Diego | left out: the one open-water patch at the floor is cut by the image edge in the lee of Point Loma |
| Ras Laffan, Malacca | left out: images unreadable |
| Panama, Singapore, Rotterdam, Los Angeles, Hong Kong, Bosphorus, Øresund | no open-water patch at the floor |

Tenerife's 13 Feb filament (scout: 0.9 km, 300 m offshore) now joins the near-shore water it touches once the
background is taken in two passes, so it is dropped by the 200 m rule.

Archive sweep (`archive.py list`, `sweep`, `shortlist`): 54 stripmap footprints at least 30% sea by Natural Earth;
19 of them are the Tenerife stack's nightly scenes. The 15 Scan and Scan Wide footprints are not read (not
calibrated, step 1). All 54 were read, none failed, and all are readable at scene level. Each scene is read once at
the COG overview nearest 18 m (about 20 m per pixel), with a Natural Earth land mask pulled 1 km back from its coast;
nothing raw is kept. The shortlist keeps patches with score ≥ 0.5, area ≥ 0.1 km², not cut by the image edge, clear
of bright targets and at least 3 km inside Natural Earth's sea: 159 patches in 28 scenes. Every shortlisted scene was
looked at (work/slicks/archive/sweep/<product>.jpg):

| Scene (shortlisted patches) | Verdict (`ARCHIVE_REVIEW` in `archive.py`) |
| --- | --- |
| DJ0X82 (13) | closest look (south): the Breton Sound patch, built as a place and then left out (below); its other shortlisted patches are channels and ponds in the delta marsh |
| DJ27J0 (6) | channels and ponds in the delta marsh |
| 1F9EGD (5), 1F9EYF (1) | sea ice |
| 9MWKXS (9), MHPX7F (6), QQY37H (2), QZ1CJM (1), SR4R1X (1), W21Z0X (5), W22P0J (28) | low wind (under 3 m/s): calm-sea look-alikes |
| QZUTFE (6), RRF26F (3) | islands, river mouths and their lee |
| GG54JS (5) | fjords and wind shadows behind islands |
| SWD3T2 (3), SWDHFU (3) | wind shadows behind islands; one compact 1 km² open-water patch (25.68 E, 36.62 N) was the closest call |
| U11K1P (4) | ship-wake loops |
| W4G6XX (1) | a patch along the swath edge |
| ETH0SK, ETH0SS, ETH0ST, ETH0SV (8 scenes, 21) | whole Tenerife stack scenes: natural-film filaments and swell troughs around the island |
| 9MUC0E (35) | whole San Diego scene: a field of wind-variable patches |
| D1X7HM (1) | whole Panama scene: one small compact patch beside a ship |

`report.py` prints this table from `shortlist.json` and fails if a shortlisted scene has no verdict.

**Breton Sound, Mississippi Delta** (ICEYE_DJ0X82_20250813T103112Z_5743224_X13_SM, stripmap, 13 Aug 2025): left
out. Its 2.2 km² patch (5.1 dB below the sea around it, 2.4 km from the nearest mapped shore) was
published once. The archive check then skipped seabed features, an exception added in the same commit as the place,
while the ship sites never fetched them; an independent review found the patch lying on a feature mapped on the sea
floor. Every place is now held to the one rule in step 5: the patch is dropped (it splits into two pieces, 18 and
20 m from the mapped feature), and the one open-water patch left in the frame is 0.04 km² and 450 m long, shorter than the
filaments kept at Tenerife, so the place is not published. `archive.py place --id mississippi` still builds it and
prints each patch with its drop reason.

## Outside check (C-band)

There is no labelled X-band slick data, so no accuracy figure is given for our images. As an outside check of the
*score* only, `evaluate.py` runs the published detector and score unchanged on the **CSIRO Sentinel-1 SAR image
dataset of oil- and non-oil features** (Blondeau-Patissier, Schroeder, Diakogiannis and Li 2022, CSIRO,
doi:10.25919/4v55-dn16, **CC BY-SA 4.0**; licence read from the CSIRO DAP API on 2026-10-08): 5,630 grey JPEG
chips, 400 × 400 px at Sentinel-1 IW's 10 m spacing; class 1 holds oil features, class 0 look-alikes or clean sea.

The chips are 8-bit images, not calibrated σ0, so each chip's 20 m cells are put on a dB-like scale by its own
water median and robust spread, times σ_ref = 1.86 dB (median robust spread of 20 m water cells over our 23
readable images). Only aggregate numbers are kept; the zips are deleted after the run.

| Chips | Labelled oil | Labelled not oil | Score AUC (95% range) |
| --- | --- | --- | --- |
| All chips (no patch = score 0) | 1,903 | 3,694 | 0.91 (0.88–0.96) |
| Chips with a patch | 1,887 | 2,862 | 0.89 (0.87–0.95) |

- 33 chips were skipped (too little valid data or a flat image), 5,597 used.
- At the 0.3 floor: 99% of chips labelled oil and 47% of the other chips have a patch; at 0.5: 93% and 23%.
- Within single regions with at least 30 chips of each class: Gibraltar 1.00, Java Sea 0.97, Philippines 0.97,
  Egypt 0.94, Singapore 0.93, Great Barrier Reef 0.89.
- Per term, among chips with a patch: depth 0.92, size 0.84, elongation 0.68, edges 0.66.
- The 95% ranges resample whole regions (26): chip names do not identify the source scene and neighbouring chips
  overlap by half, so chips are not independent.

What this does and does not show: on C-band chips labelled by an analyst, the score ranks oil above look-alikes
and clean sea far better than chance, mostly through depth and size. It does not show how often an X-band patch
is oil; the band, resolution, pixel scale and the analysts' choice of chips all differ from ours. The score was not
tuned on this check. The Cantarell set (Zenodo 22728926, CC BY 4.0) holds only oil polygons, so it cannot measure
separation from look-alikes and was not used; other labelled sets are non-commercial, unlicensed or too large
(see the scout notes).

## On the page

- No method pill (the bubble "How we built this slick finder" names the method); the bubble has no closing note (the
  card says "No source is named or implied.").
- Rows: area and length, `0.08 km² · 760 m long` (metres to 10 m below 1 km, `1.9 km` above); `≥` marks a patch cut
  by the image edge. Badges are exceptions only: *Low wind*, *Rain*, *Same spot N nights*; any of them turns the
  outline amber, and the row shows the first that applies (the core shows one badge per row). Outlines are never
  dashed, so the list never shows the dashed-ring hint.
- Score: 0–1 with two decimals, never a percentage. The core shows the module's `scoreLabel` (`Minimum score`),
  `scoreNoun` (`score`) and `scoreText` (`0.30`) on the slider, the night line and the empty-list line; the card
  says `Score 0.30 or more`. At Tenerife the slider runs 0.30–0.55 (the top score is 0.595).
- Words: *possible slick*, *look-alike*. "Oil" appears only in the denial "not an identified oil slick" and as the
  outside dataset's labels, said as labels ("Labelled oil", "Labelled not oil", "chips labelled oil"); nothing is
  called "dark".
- Card dates as the core writes them (`Feb 22 02:13`; with the year when images span two years), with no-break
  spaces so a date never wraps; the core keeps every other cell on one line, so a number stays with its unit ("4.5
  m/s", "0.91 (0.88–0.96)"). The credits sit directly under the table of images, wind and rain, and card blocks carry
  `links: [{text, href}]` in reading order, which the core renders as links: Open-Meteo, CC BY 4.0, CC BY-SA 4.0, the
  CSIRO DOI, the ERA5 catalogue DOI, the OpenStreetMap copyright page.
- No status line: the heading ("Possible slicks"), the step summary and the intro already say what is shown and where.

## Data sources

| Source | Use | Licence (as stated by the provider) |
| --- | --- | --- |
| ICEYE SAR Open Data (`iceye-open-data-catalog` on AWS) | imagery, calibration metadata | CC BY 4.0 |
| OpenStreetMap via Overpass | water mask; shore and every mapped structure, surface or seabed, fish farms, wrecks and communication lines | ODbL 1.0 (© OpenStreetMap contributors) |
| Open-Meteo historical weather API (`models=era5`) | wind and precipitation at the image hour | CC BY 4.0 (open-meteo.com/en/licence, read 2026-10-08): "provide a link to the licence, and indicate if changes were made" and "You must include a link next to any location Open-Meteo data are displayed, for example: `<a href="https://open-meteo.com/">Weather data by Open-Meteo.com</a>`". The card's credits sit directly under its Wind and Rain columns, name the change (wind interpolated to the image time) and link both |
| ERA5 (Copernicus Climate Change Service, via Open-Meteo) | the reanalysis behind the weather values | CC BY 4.0: the Climate Data Store moved all its data from the Licence to use Copernicus Products to CC BY 4.0 on 2 July 2025 ([ECMWF announcement](https://forum.ecmwf.int/t/cc-by-licence-to-replace-licence-to-use-copernicus-products-on-02-july-2025/13464); the CDS catalogue entry `reanalysis-era5-single-levels` reads `"license": "CC-BY-4.0"`, checked 2026-10-08). Open-Meteo's licence page still links the old licence, and that link returns `NoSuchKey` (2026-10-08). The CDS entry adds terms of its own, readable without JavaScript (catalogue entry → its `layout` link → block `citation`, read 2026-10-08): "users **must**: cite the CDS catalogue entry; provide clear and visible attribution to the Copernicus programme", with a fixed attribution and disclaimer. The card gives all three: "Contains modified Copernicus Climate Change Service information 2026, CC BY 4.0." (modified: nearest cell, wind interpolated; licence linked), "Neither the European Commission nor ECMWF is responsible for any use that may be made of the Copernicus information or data it contains." and the catalogue citation "Copernicus Climate Change Service, Climate Data Store, (2023): ERA5 hourly data on single levels from 1940 to present. Copernicus Climate Change Service (C3S) Climate Data Store (CDS). DOI: 10.24381/cds.adbb2d47 (Accessed on 08-Oct-2026)." with the DOI linked (the weather cache was fetched on 8 Oct 2026) |
| Natural Earth 10 m land | sweep only: sea fraction of archive footprints, coarse land mask | public domain |
| ICEYE SAR Product Specification 6.0.5 | NESZ per imaging mode | reference values only |
| CSIRO Sentinel-1 oil / non-oil chips (doi:10.25919/4v55-dn16) | outside check, aggregate numbers only | CC BY-SA 4.0 |

## Files

```
scripts/slicks/common.py     calibration, readability, detector (find_patches, patches_in_cells), score,
                             mapped shore and structures (overpass, mapped_features, mapped_m), wind
scripts/slicks/sites.py      the 11 ship sites from cached grids    -> work/slicks/sites/<id>.json + previews
scripts/slicks/archive.py    list | sweep | shortlist | place       -> work/slicks/archive/...
scripts/slicks/evaluate.py   CSIRO outside check                    -> work/slicks/eval/summary.json
scripts/slicks/publish.py    hand-reviewed places                   -> src/swath_observatory/data/finds/slicks/
                                                                    + tests/test_finds_slicks_mapped.json
scripts/slicks/report.py     prints every number in this document
static/finds-slicks.js       the kind module
tests/test_finds_slicks.py   honesty, open water measured from each outline to the mapped features, length against the
                             outline's own extent, readability (each margin is water above the noise floor and the
                             state follows from it), score formula, outline geometry, clipped flag against the
                             preview edge, credits (ERA5 disclaimer and catalogue citation), every wind and rain value
                             re-derived from the weather cache (work/slicks/weather; skipped without it), mutation checks
tests/test_finds_slicks.cjs  row text, badges, marks, card (dates, credit links) and bubble on the published data
tests/test_finds_slicks_mapped.json   mapped shore and structures within 1 km of each published patch (written by
                             publish.py from the Overpass cache; © OpenStreetMap contributors, ODbL 1.0)
```

Place files follow docs/FINDS.md (schema 2, area detections) and add: `cell_m` (the true cell, a whole number of
pixels: 8 × 2.47 = 19.76 m at Tenerife; `method.cell_m` is the 20 m target); `method` (the thresholds above
and the score formula); `evaluation` (the outside check); `review`; per pass `mode`, `sea {state, water_db,
nesz_db, margin_db}` and `wind_ms`; per excluded pass the same plus `reason`; per detection `length_km`,
`width_km`, `elongation`, `contrast_db`, `edge_db`, `shore_m`, `wind_ms`, `low_wind`, `clipped` and the four score
`terms`. Previews are WebP (1200 px, quality 60) with a water-centred stretch: water median ± 10 dB, so calm water
is mid-grey and low patches show in deeper grey.

## Re-run

```
P=.venv-ml/bin/python                     # from the repository root; numpy, opencv, rasterio, shapely, pyproj, scipy, PIL
$P scripts/slicks/sites.py                # ~1 min from caches; first run also pulls Overpass once per site (~5 min)
$P scripts/slicks/archive.py list         # seconds
$P scripts/slicks/archive.py sweep --workers 1   # ~2 min for the 54 stripmap scenes; streams overviews, keeps a JSON + review JPEG per scene
                                          # (a scene with a JSON is skipped: delete work/slicks/archive/sweep/*.json after a detector change)
$P scripts/slicks/archive.py shortlist    # seconds; then look at the shortlisted patches before choosing a place
$P scripts/slicks/archive.py place --id mississippi   # ~15 s; Overpass once (cached in work/slicks/archive/<id>/osm.json)
$P scripts/slicks/evaluate.py             # ~1.5 min; downloads 68 MB, deletes it afterwards
$P scripts/slicks/publish.py && $P scripts/slicks/report.py
PYTHONPATH=src .venv/bin/python -m pytest -q tests/ && python3 scripts/build_pages.py && for f in tests/*.cjs; do node "$f"; done
```

Caches live in `work/slicks/` (about 65 MB: per-product calibration, weather, OpenStreetMap per place, sweep
summaries and review JPEGs). The ship sites need `work/ships/sites/<id>` and `work/ships/grid` from
`scripts/ships/world.py` and the Tenerife scripts; the detector never reruns the ship model.

## Limits

- A patch is a possible slick or a look-alike, not identified oil. No source is named; patches near shore,
  mapped structures (surface or seabed) or ship-like returns are not shown at all.
- No X-band reference data: the outside check is C-band, 8-bit and analyst-chosen, and measures ranking only.
- Absolute σ0 is unverified (CF on DN · scale + offset is inferred from tile agreement); NESZ values are scene-centre
  specification ranges, not per-product measurements, and the readability rule (6 dB) is a design choice.
- ERA5 wind and rain are 0.25° reanalysis: a rain cell or a calm patch smaller than the cell can be missed, and a
  flag can fire for weather elsewhere in the cell.
- 20 m cells, the 60 m smoothing and the 0.02 km² floor miss streaks narrower than about 40 m, and spotlight
  scenes are about 5 km across, so long slicks are cut by the image edge.
- The 200 m rule sees only what OpenStreetMap maps: an unmapped pipeline, outfall, platform or wreck is not
  excluded. Anything within 200 m of the coast is dropped, so slicks touching the shore are never shown.
- Scan and Scan Wide images are not calibrated and are not read, so the wide archive scenes are not searched.
- One published place; `passes_seen` is an overlap count across images, not evidence that one patch persisted.
- A *Low wind* or *Rain* badge in the list (none on the published nights) would show a flag derived from Open-Meteo
  data away from its credit, which is in the card.
