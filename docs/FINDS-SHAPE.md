# Ship size and heading axis (Finds enricher B2)

Every ship detection in the Finds step gets a length, a heading axis and a size class when its radar return
supports one, and nothing when it does not. The numbers are measured offline on the same cached ~2.5 m arrays the
detector ran on; visitors download only a small sidecar per place.

| | |
| --- | --- |
| Script | `scripts/finds/shape.py` (ML environment: numpy, OpenCV, shapely) |
| Data | `src/swath_observatory/data/finds/ships/shape/<place>.json`, one per ships place |
| Check numbers | `scripts/finds/shape-validation.json` (aggregates only) |
| Module | `src/swath_observatory/static/finds-ships-shape.js` |
| Tests | `tests/test_finds_shape.py` (with `tests/finds_shape_synthetic.py`), `tests/test_finds_shape.cjs` |

## Method

For each published detection (all scores at or above the file's `min_score`):

1. The detector box (from the published ring, inverted through the site's grid transform) plus 30 px is cut from
   the cached north-up array: `work/ships/sites/<id>/pass{k}.npy` (each tile scaled to its own median water,
   mosaicked), or `work/ships/grid/<product>.npy` for Tenerife. The chip is smoothed with a 1 px Gaussian.
2. Background is the median of the water pixels (`sea.npy`) around the box, and only those: land around a
   dock is brighter than the water, so it never stands in (under 50 water pixels, the length is left out). Spread
   is 1.4826 × their median absolute deviation. Thresholds are background + 5 and + 8 spreads, in the image's own units. (Multiples of the
   water level are not used: stripmap water values carry an offset, so ratios mean different things per mode.)
3. Pixels above a threshold, on water and inside the box grown by 4 px are closed (5 × 5) and blobs under 4 px
   dropped. The box limit is deliberate. Growing it to 8 px left 20% of the lengths at 60% out, most often (80 of
   153) at the `box` gate, and moved 5% of the rest by more than 10% (16 px: 46% and 9%).
4. The axis is the principal axis weighted by log brightness (bright superstructure does not dominate). Length is
   the 2nd to 98th percentile extent along it plus one pixel, in ground metres at the detection's latitude.
   A minimum-area rectangle is not used: it reaches out to the azimuth spikes at bow and stern.
5. Length = mean of the two thresholds, rounded to 1 m. Size class holds only when the whole band, from the
   shorter threshold's length minus one pixel to the longer one's plus one pixel, falls in one class:
   **under 25 m** (10 px, the resolution limit), **25–100 m**, **over 100 m**. Otherwise the class is null.
6. An axis (0–179°, either direction) is given only for lengths of 10 px (25 m) or more whose two thresholds'
   axes agree within 15°. The outline's centre is the middle of the measured length, in the same pixel convention
   as the detector box (pixel x covers [x, x + 1), so its centre is x + 0.5).

**Gates.** The first that applies leaves the length out, with a reason code (the sidecar's `reasons` map has the
words). Counts are detections at the explorer's default 60% confidence, all 13 places:

| Code | Rule | Left out |
| --- | --- | --- |
| `water` | under 50 water pixels around the box | 1 |
| `edge` | over 5% of the box has no image data | 7 |
| `faint` | nothing clears background + 8 spreads | 77 |
| `small` | shorter than 4 px (10 m) | 20 |
| `unstable` | the two thresholds' lengths differ by over 25% of their mean (under 25 m: the band reaches 30 m) | 198 |
| `box` | length under 0.6 or over 1.5 × the detector box extent | 112 |
| `long` | over 400 m, longer than the longest ships afloat | 7 |
| `shore` | land, a structure or no-data lies within 3 px beyond either end, on the axis (the mask cut the hull) | 169 |
| `smeared` | 25 m or longer but less than about 2.2 : 1 (eigenvalue ratio under 5): smeared by motion, sidelobes or merged returns | 241 |

Of 1,603 detections at 60%, **771 have a length** (48%) and 479 an axis; 253 are over 100 m, 177 are 25–100 m,
215 are under 25 m and 126 measured lengths straddle a class boundary. Run time: about 3 s for all places on an M4
CPU (about 10 s with `--validate`, most of it reading the AIS files).

Width is never published (`width_m` is always null). On this grid the return is much wider than the hull: the
scout measured 49–176 m across Panama anchorage ships whose beams are about 32–50 m.

**What the explorer shows.** The enricher joins each sidecar entry into its detection as
`d.shape = {length_m, heading_deg, size_class, center, text, axis}`:

- `text`: `~180 m`, rounded to 10 m, from 25 m up; `over 100 m` for a find of the `over 100 m` class that would round
  to `~100 m` (one at 60%: Los Angeles 104 m; Singapore's 104 m is at 57%). Below 25 m (10 px) there is no number, since one would claim more
  than 10 px can say: `under 25 m` for that class, or `under 30 m` when the length band reaches 25 m (67 detections at
  60%). The script leaves out as `unstable` any length under 25 m whose band reaches 30 m, so `under 30 m` always
  holds. The list rows and map tooltips print it; unmeasured detections print the detector box, `~X m box`.
- `axis`: both directions, `040° / 220°`.
- Size chips (`Over 100 m`, `25–100 m`, `Under 25 m`) only where the rows and tooltips print `text`: `filters()` asks
  the ships kind for a row and a tooltip of a probe detection and offers no chip unless both print its size. Rows
  that print the box would contradict a chip (`Over 100 m` above `~99 m box`): 32 of the 645 classed detections at
  60% have a box in another class. A chip's rows print sizes in its class: three `25–100 m` rows (95–97 m) read
  `~100 m`, within the 10 m rounding; the one `Over 100 m` row of 104 m reads `over 100 m`, not `~100 m`.
- Chips are offered for the classes found on every image of the place at the default 60%, only when there are two
  or more. Chip counts are per image, so a class missing from one image would read 0 there. Tenerife, Øresund and
  Oban therefore have no chips; Panama, Malacca and Rotterdam have no `Under 25 m`; Bosphorus and Golden Gate have no
  `Over 100 m`. The core ANDs active chips and disables an unpressed chip at 0 (it never removes one, so the chart
  below never moves), so pressing one size chip disables the others, and raising the slider can disable a chip, as it
  can any chip.
- A rotated outline replaces the box when there is an axis: the measured length along the axis, drawn a quarter as
  wide. The drawn width is not a measurement.
- Four card lines: what a size is (the return's length, not a measured hull; outline width not measured), the
  repeat check ("14 finds on two overlapping tiles of one image": detector finds, not identified ships) and the AIS
  length check, each naming the places it ran at (`validation.repeat.places`), and the AIS sources' credit. The AIS
  check is one check over Øresund and Golden Gate, shown at every place, since it is the only accuracy check of the
  method; its line names the places so it does not read as this place's own AIS count (B1's line at Øresund). The
  credit names each AIS source once per card, spelled as the AIS sidecars spell it: where the AIS card already
  credits this place's source (Golden Gate, Øresund, when one of its images has AIS coverage, since only then does the
  AIS card print), the line credits only the other place's ("AIS, Øresund strait: Danish Maritime Authority." at
  Golden Gate); elsewhere it reads "AIS lengths: Danish Maritime Authority; NOAA and BOEM, MarineCadastre.gov."

**Core changes** (landed at integration): `static/finds-ships.js` prints `d.shape.text` in the row and
`d.shape.text` plus the axis in the tooltip where it printed the box; `static/explorer.js` leaves out an unpressed
chip whose count is 0 (since the review fixes of 2026-10-08 it disables it instead). They landed together, so the
size chips never showed with the 0-chip symptom.

## Checks

**AIS (accuracy).** `--validate` reads the private AIS caches in `work/finds/ais` (see the AIS extraction notes;
they hold MMSI and are never published) and matches lengths at each tile's own aperture time:

- AIS positions are interpolated between reports at most 600 s apart (or the nearest report within 300 s for the
  Danish data, 600 s for MarineCadastre), and moved from the antenna to the hull centre with the AIS dimensions.
- A moving ship (1 kn or more) is not imaged where it is: its speed toward or away from the radar shifts it along
  the iso-range line by slant range × radial speed / satellite speed, from each tile's GRD metadata (`view:azimuth`,
  incidence, slant range, orbit state). The sign was fixed on the two Øresund cargo ships: the prediction moved
  them from about 280 m off their detections to 56 and 67 m.
- Match radius: 50 m (stationary) or 150 m (moving) plus half the AIS length; one-to-one, nearest first.
  Only stationary ships may enter an error figure; moving ships are smeared.

| Images | AIS ships in view (Class A/B, with a length) |
| --- | --- |
| Øresund, 2025-10-24 22:41 UTC (5 tiles) | 22 |
| Øresund, 2025-11-05 20:47 UTC | 0 |
| Golden Gate, 2025-11-11 13:57 UTC (B1's detections, 22 at the time of the run) | 6 |

Result: **0 stationary ships matched** (the anchored and moored ones in view lie in marinas and at piers, inside
the 15 m shore pullback where nothing is detected), **3 moving ships matched** (2 Øresund, 1 Golden Gate, as B1's
matches there), **1 measurable**. The two Øresund cargo ships look like stacks of parallel streaks in the 17 s
spotlight exposure and are left out as `smeared`; the `smeared` gate was added after looking at them, so they are
not an independent test of it. **The one measurable match disagrees:** the Golden Gate ship was measured at more
than three times its AIS length (`longer` 1), as expected for a moving ship smeared during the exposure. Its band
crossed 100 m, so it has no class (`classed` 0); it is not counted as a wrong class. With fewer than 3 the check
keeps counts only, since a figure would be one vessel's own error. **This is far too few to state an accuracy.**
The card shows the check only once it has an error figure (at least 10 stationary ships measured), with the AIS
credits behind it. Until then it shows neither (declutter review, 2026-10-08: "1 measurable, 1 of 1 longer than AIS; too
few for an error figure" gave no usable number, and the card's first line already says sizes are not measured hulls).

**Repeat (consistency).** Ships inside the overlap of two tiles of one multi-tile image (taken seconds apart from
another angle) are measured again on each tile: **14 finds (11 Panama, 2 Ras Laffan, 1 Malacca),
lengths 8 m apart (median, 90th percentile 20 m), axes 2° apart (median, 90th percentile 14°).** Shown lengths are rounded to 10 m on
this basis; `tests/test_finds_shape.py` fails if the median grows past 10 m. This measures repeatability, not
accuracy.

**Plausibility (not validation).** Panama anchorage, 7 Nov 2025: 54 detections over 100 m, median 196 m
(quartiles 132–231 m), 23 at 200–260 m, longest 364 m, inside the 366 m that the canal's largest locks take.
Ras Laffan: 6 over 100 m, median 290 m, four at 288–350 m. Ships over 100 m in the Panama anchorage share an
axis, as anchored ships swinging to one current do: 37 of 54 within 20° of the 40° mean.

## Data sources

| Source | Use | Licence |
| --- | --- | --- |
| ICEYE SAR Open Data (GRD COGs and STAC metadata) | the arrays measured, viewing geometry for moving ships | CC BY 4.0 (`collections/iceye-sar.json`: `"license": "CC-BY-4.0"`) |
| OpenStreetMap water mask (via `world.py`) | water only, shore check | ODbL, © OpenStreetMap contributors |
| Danish Maritime Authority, historical AIS data, [dma.dk](https://www.dma.dk/safety-at-sea/navigational-information/ais-data); terms in its [AIS data management policy](https://www.dma.dk/safety-at-sea/navigational-information/ais-data/ais-data-management-policy-) | check only, private | No named licence. Access "on the basis of act no. 596 of 24 June 2005 on the further use of public sector information (the PSI act)"; "Data must not be combined with other data in a manner that will create data from which persons are identifiable, without a permit to do so from the Danish Data Protection Agency"; DMA does not guarantee the data's correctness. Only identity-free aggregates are published. |
| NOAA Office for Coastal Management and BOEM, MarineCadastre.gov AIS (U.S. Coast Guard NAIS), [csv2025](https://noaaocm.blob.core.windows.net/ais/csv2/csv2025/index.html); terms in the [AIS FAQ](https://coast.noaa.gov/data/marinecadastre/ais/faq.pdf), "Appropriate Use" | check only, private | "The historical data are generally considered public domain"; "intended for coastal and ocean planning purposes only" (not regulatory or enforcement use); "may not be used for purposes other than those intended for the disclosure"; no fee may be charged; "you may release derived products built from these data. Please cite your data source". Used free of charge; raw AIS is not redistributed. |

Nothing published carries an MMSI, IMO number, name, call sign, position or time of an individual AIS report; the
tests reject such keys, any other key, and any number of 7 digits or more. Each sidecar's `validation.ais.sources` carries the title, URLs and provider terms exactly as the AIS sidecars state them (`scripts/finds/ais.py`; the tests compare them), then one sentence on how this check uses the data. The card credits both AIS sources by
name ("AIS lengths: Danish Maritime Authority; NOAA and BOEM, MarineCadastre.gov."), as NOAA asks. The GRD metadata JSONs are cached in `work/finds/shape/meta` (6 Øresund products and the
Golden Gate product, about 130 kB).

## Sidecar

`{schema_version: 1, site, based_on: {file, generated_at}, method, classes, reasons, validation, passes: [{datetime,
detections: [{i, length_m, width_m: null, heading_deg, size_class, center?, reason?}]}], limitations}`

- One entry per detection, in order. `length_m` null ⇒ `reason`, and `heading_deg`, `size_class` null.
- `center` ([lon, lat], the middle of the measured length) only with an axis; it places the outline.
- `validation` is `scripts/finds/shape-validation.json`, copied into every sidecar so the card needs no other file.
  Per image: `site`, `place` (world.py's name up to any comma), `detections`, `vessels_in_view`, `matched`. Per AIS
  group: `matched`, `measured`, `classed` (measured lengths with a class), `same_class` (of those, in the AIS
  length's class), `longer` (measured longer than AIS); a median, mean and bias only from 3 measured ships. Each
  source has a `credit` for the card.
- The tests check each entry against its own detection: length within 0.6–1.5 × the detector box extent, outline
  centre inside the box grown by 4 px (`GROW`; worst published 1.4 px outside the box itself), outline ends within
  3 px more (worst published 2.1 px; both from `--report`). A class is required wherever the length forces one
  whatever the thresholds were (for example 118 m and up: `over 100 m`). Over all 585 outlines, the centres sit
  0.06 px or less from their box centres on average (the tests allow 0.25; a half-pixel slip gave 0.51). A box cannot tell
  an axis from its mirror image (040° from 140°); the published preview can: for all 195 measured ships of 100 m
  or more on a diagonal, the bright pixels in the box run the way the outline does (mirrored: 0 of 195; the tests
  require 95%, and 80% at each place). The convention is also pinned on a synthetic hull.
- Those checks accept a length scaled within its class band, so the tests also re-measure every place from the cached
  radar arrays (`work/ships`, private) in the ML env and require the published file byte for byte (a Panama length ×1.3
  fails); they skip only where the arrays or OpenCV are missing. The synthetic checks of `measure()` (water-only
  background, a hull and its axis) live in `tests/finds_shape_synthetic.py`, free of pytest, and run in the ML env too,
  since the project venv has no OpenCV.
- No run timestamp: the same inputs give byte-identical files. `based_on.generated_at` is the ships file's.

## Limits

- A size is the extent of a vessel-like radar return on a 2.5 m grid, not a measured hull, and not an identified
  vessel or type. False detections (a jetty trestle, a rain cell) can still get a length.
- Accuracy against ship records is unknown: no stationary ship could be matched.
- Moving ships are smeared and displaced during the exposure (up to hundreds of metres in a 17 s spotlight); a
  multi-tile mosaic can show a moving ship once per tile. Long smears are mostly left out as `smeared`; shorter
  ones can overstate length.
- The length cannot exceed the detector box by more than 4 px at each side; a box around part of a ship caps it.
- Ships against quays lose the part inside the 15 m shore pullback; a cut end leaves the length out, a cut side
  does not.
- Under 25 m is at the resolution limit (10 px); such lengths show no number, only `under 25 m` or `under 30 m`.
- The axis is an axis, not a course; it is not checked against AIS headings (no stationary matches).

## Re-run

```
.venv-ml/bin/python scripts/finds/shape.py                  # every ships place with cached arrays
.venv-ml/bin/python scripts/finds/shape.py --site goldengate --site oban   # after world.py publishes them
.venv-ml/bin/python scripts/finds/shape.py --validate       # AIS and repeat checks (needs work/finds/ais)
.venv-ml/bin/python scripts/finds/shape.py --report         # the numbers in this file
```

A sidecar goes stale whenever `world.py` (or `detect.py` for Tenerife) republishes its ships file; rerun
`--site <id>` then. The script rewrites the `PLACES` line of `finds-ships-shape.js`, so the browser only asks for
sidecars that exist (no 404s); `tests/test_finds_shape.*` fail until every ships place has one.
Then: `PYTHONPATH=src .venv/bin/python -m pytest -q tests/`, `scripts/build_pages.py`,
`for f in tests/*.cjs; do node "$f"; done`.
