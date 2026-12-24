# No AIS match: ship finds cross-checked against AIS

The Finds step's Ships results at **Øresund** and the **Golden Gate** are checked against historical AIS, the radio
position reports that most larger ships broadcast. Each radar find in an image with AIS coverage gets one label:

| Label | Meaning | Shown as |
| --- | --- | --- |
| `matched` | an AIS-broadcasting vessel is within the match distance at that tile's image time | nothing (no positive badge) |
| `unmatched` | no AIS vessel within the match distance, and no mapped fixed object nearby | amber ring, amber "No AIS match" badge, counted by the "No AIS match" chip |
| `fixed` | no AIS vessel, but near the shore, an islet or rock, a sea mark, a structure or a bridge, or found again at the same spot in another image | plain badge: "Near shore", "Near islet or rock", "Near sea mark", "Near structure", "Near bridge", "Same spot both images" |
| *(none)* | the tile has no AIS coverage, or a vessel with an uncertain position could be there | nothing |

"No AIS match" is a label for a radar find, never a claim about a ship. Small boats need not carry AIS, Class B is
optional for leisure craft, shore receivers miss reports, and the detector makes false alarms on rocks, waves, buoys
and bridges. Nothing is called "dark".

The card under *How reliable is this?* adds, at the explorer's default 60% confidence: how many AIS-broadcasting
ships on the water the radar saw (by length band when there are two bands or more), the three label counts with the
median distance of the matched finds, and the credits: the AIS source, and "Shore and structures © OpenStreetMap
contributors" for the fixed objects behind the "Near shore", "Near islet or rock", "Near sea mark", "Near structure"
and "Near bridge" badges, with OSM's copyright page linked. The shape card credits each AIS source once more only
where its length check uses the other place's AIS, with this card's spelling ("AIS, Øresund strait: Danish Maritime
Authority." at Golden Gate).

## Method (`scripts/finds/ais.py`)

1. **Tile and time.** Each detection is assigned to the tile(s) of its image whose pixels are valid at its position
   (world.py's per-tile rasters `pass<k>-tile<j>.npy`). Every tile uses its own aperture-centre time, the ICEYE GRD
   metadata's `datetime`: the five Øresund 2025-10-24 tiles span 22:41:03.069–22:42:11.926 UTC, 69 s, so one time per
   image would put a 10 kn ship ~350 m off. A detection in an overlap is matched against every tile it is in.
2. **AIS at that time.** Reports are grouped per vessel (the MMSI is used only for this and is never written). A
   vessel's position is interpolated between the reports either side of the tile time when they are at most 600 s
   (DMA) or 900 s (MarineCadastre) apart, else dead-reckoned with speed and course from the nearest report within
   300 s / 600 s, else held for a stationary vessel (under 0.5 kn) within 15 min, or between two stationary reports at
   most 50 m apart. Otherwise the position is *uncertain*: a track that starts or ends within 500 m of the cache
   area's edge left or entered the area and is ignored; any other uncertain vessel makes every find it could have
   reached (match distance + max(speed, 2 m/s) × seconds since its nearest report) unlabelled.
3. **Hull centre.** AIS gives the GPS antenna's position. When the bow and stern distances (DMA `A`, `B`) and a
   heading (or the course at 1 kn or more) are known, the position moves (A − B) / 2 along the hull. The across-hull shift
   is not applied: DMA's readme says C is starboard and D port, ITU-R M.1371 the opposite; it is at most half the beam.
4. **Azimuth shift of moving ships.** A SAR image places a return at the ground point whose range and range rate
   (Doppler) at the aperture centre match it. A ship's own line-of-sight speed v_r adds to its range rate, so the radar
   shows it displaced by about R / V_sat × v_r along the satellite track (R slant range, V_sat satellite speed;
   R / V_sat = 92–100 s for these seven tiles, so ~90–100 m per m/s), turned by the squint (up to 37° on the
   Øresund tiles, which also lengthens the shift by about 1 / cos(squint)). `azimuth_shift` solves the range and range-rate equations exactly on the local tangent plane, with the
   satellite position and velocity interpolated from the product's ECEF orbit states at the tile time. A moving
   vessel is matched against both its hull position and the shifted position.
5. **Match distance (gate).** 50 m + ½ × max(AIS length, box extent) + ¼ × predicted shift + 0.1 × speed × seconds
   dead-reckoned. The 50 m covers the measured 5–25 m shoreline registration offsets, GPS error and the 2.5 m grid;
   half the length or box covers a box centred on a wake or smear rather than on the hull; missing lengths count as
   20 m. A find within the gate of any vessel is `matched` (distance to the nearest). To count vessels as seen,
   pairs are made one detection per vessel, greedily from the lowest distance / gate up: once among all finds and
   once among the finds at the default 60% only. A detection in two overlapping tiles is a candidate once per tile;
   its pair and the pair's details come from the tile with the lower distance / gate.
6. **Fixed objects.** For finds with no vessel in the gate, from OpenStreetMap (Overpass query in `overpass_fixed`,
   cached in `work/finds/ais/osm-fixed-<site>.json`) and the AIS file:
   - within **100 m**: sea marks (`seamark:type` buoys, beacons, lights, piles, moorings, rocks, wrecks,
     obstructions, fog signals, daymarks, marine farms), lighthouses, beacons, piles, dolphins, moorings and AIS aids
     to navigation (`mark`); platforms, landmarks, wind turbines, windmills, piers, breakwaters and groynes
     (`structure`);
   - within **150 m**: bridges (deck layover at these incidence angles reaches ~90 m), islets and rocks
     (`place=islet`, `natural=rock|bare_rock|stone|reef|shoal`, rock, obstruction and wreck areas, coastline rings
     under 1 km²), and any mapped coastline (`shore`: rocks, reefs and boats moored close to shore cannot be told
     apart);
   - within **40 m** of a find in another image of the place, where that image has valid pixels (`repeat`).
7. **Coverage.** A tile has AIS coverage when at least 5 different vessels report within 60 s of its time inside the
   cache area (site bounds + 0.05°): the receivers were hearing ships around the image, so an empty footprint is real.
   All six Øresund tiles (89–98 vessels) and the Golden Gate tile (48) qualify; a place without an AIS cache gets no
   sidecar at all.
8. **AIS vessels on the water.** A vessel counts when its hull or shifted position is on the detector's searched
   water (world.py's `sea.npy`, 15 m off mapped shore) inside a covered tile; it is *seen* when the pairing among
   the finds at the default 60% joins it to one, so a weaker find nearer the vessel does not hide a 60% find in its
   gate (`seen_any`: paired in either pairing). Vessels inside the tiles but off that water (moored at quays and in
   marinas) are counted as `off_water` only.
9. **Control.** The whole match is re-run with the AIS clock moved 10 minutes earlier and later; the matches found
   by chance are published under `summary.control`.

## Data sources and licences

| Source | Used for | Licence and terms |
| --- | --- | --- |
| Danish Maritime Authority, historical AIS (`aisdk-2025-10-24.zip`, `aisdk-2025-11-05.zip`). Data page <https://www.dma.dk/safety-at-sea/navigational-information/ais-data>; terms in the *AIS data management policy* <https://www.dma.dk/safety-at-sea/navigational-information/ais-data/ais-data-management-policy-> | Øresund | Data page: "You can get access to continuously updated historical AIS data for free." Policy: DMA "grants access to AIS data on the basis of act no. 596 of 24 June 2005 on the further use of public sector information (the PSI act)"; "Data must not be combined with other data in a manner that will create data from which persons are identifiable, without a permit to do so from the Danish Data Protection Agency."; DMA "does not guarantee the correctness of the AIS data transmitted and is not liable for any damages that may arise as a consequence of the use of AIS data". No named licence. |
| NOAA Office for Coastal Management and BOEM, MarineCadastre.gov AIS (U.S. Coast Guard NAIS), `ais-2025-11-11.csv.zst` (<https://noaaocm.blob.core.windows.net/ais/csv2/csv2025/index.html>); terms in the AIS FAQ, May 2026, "Appropriate Use" (<https://coast.noaa.gov/data/marinecadastre/ais/faq.pdf>) | Golden Gate | "Can I use these data for regulatory or enforcement purposes? These data are intended for coastal and ocean planning purposes only." "Can I use and redistribute these data on other websites? Yes, you may release derived products built from these data. Please cite your data source to promote transparency." Quoting the U.S. Coast Guard Navigation Center: "The historical data are generally considered public domain. All provided data may not be used for purposes other than those intended for the disclosure. Foreign governments, Federal, State, local and tribal government agencies, and non-governmental entities shall not retransmit or redistribute AIS information (real-time or stored) in any form other than those intended for the disclosure as approved, and shall not charge a fee for its usage." |
| OpenStreetMap (Overpass) | fixed objects | © OpenStreetMap contributors, ODbL 1.0 |
| ICEYE GRD metadata (`<product>_GRD.json`) | tile times, orbit states | ICEYE SAR Open Data, CC BY 4.0 |

Each sidecar's `source` carries the data page (`url`), the terms page (`terms_url`) and a one-paragraph summary of
these terms (`license`); `tests/test_finds_ais.py` checks that the summaries keep the restrictions above.

**What the published files contain.** The sidecars hold only labels per radar find, counts per length band,
distances in metres and tile-level counts. No MMSI, IMO, name, call sign, destination or vessel position is written
(`tests/test_finds_ais.py` rejects such keys and MMSI- or IMO-like numbers in any value), no AIS vessel is drawn on
the map, and the raw caches (`work/finds/ais/*.csv`, with MMSIs) stay private and out of git. Nothing is charged for
the explorer, and the card and `source` cite each provider.

- **DMA.** Nothing published links a number to a vessel or its crew, so the files do not create data from which
  persons are identifiable.
- **MarineCadastre.** The sidecar is a derived product with the source cited, which the FAQ allows on other
  websites, and no AIS report, raw or re-projected, is redistributed. The FAQ limits the data to "coastal and ocean
  planning purposes only", in answer to whether they can be used for regulatory or enforcement purposes, and
  forbids "purposes other than those intended for the disclosure". The explorer is neither regulatory nor
  enforcement: it compares radar finds with vessel traffic and accuses no one. Whether a public research explorer
  counts as coastal and ocean planning is this project's reading; NOAA and the Coast Guard have not been asked. If
  they read it more narrowly, withdraw `goldengate.json` (delete it and drop `goldengate` from `SITES` and the
  enricher's `PLACES`); the Øresund sidecar does not depend on it.

## Results

Counts at the default 60% confidence unless marked. Every number below is in the sidecars
(`src/swath_observatory/data/finds/ships/ais/<site>.json`, `summary` and `passes`).

| Image | Finds ≥60% (all) | Matched | No AIS match | Fixed (near …) | AIS vessels on the water: seen | Off the water |
| --- | --- | --- | --- | --- | --- | --- |
| Øresund 2025-10-24 22:41 (5 tiles) | 21 (30) | 3 (3) | 3 (5) | 15 (22: shore 17, islet 3, structure 2) | 2 of 2 | 21 |
| Øresund 2025-11-05 20:47 | 26 (39) | 0 (0) | 1 (3) | 25 (36: islet 22, shore 12, mark 1, bridge 1) | 0 of 0 | 0 |
| Golden Gate 2025-11-11 13:57 | 12 (22) | 1 (1) | 2 (6) | 9 (15: islet 8, shore 6, bridge 1) | 1 of 1 | 5 |

- **Matched fraction of finds:** 3 of 47 at Øresund, 1 of 12 at the Golden Gate. Of the finds not near shore or a
  fixed object, 3 of 7 and 1 of 3.
- **AIS vessels seen, by length band:** Øresund 50–100 m 1 of 1, 100–200 m 1 of 1; Golden Gate 20–50 m 1 of 1. Three
  vessels in total, all seen, so this says nothing about small-boat recall (Tenerife's hand check found 5 of 11).
- **Match distance** (matched finds at ≥60%, shown on the card): median 52 m at Øresund (23, 52 and 85 m; the 85 m
  find is a second find in the gate of the ship paired with the 52 m one), 74 m at the Golden Gate (a 30 m tug whose
  103 m box includes its wake). Per paired ship: 23 and 52 m at Øresund, 74 m at the Golden Gate.
- **Moving ships:** both Øresund matches are moving cargo ships. The predicted azimuth shifts were 320 m and 280 m;
  the finds lie 52 m and 23 m from the shifted positions and 332 m and 301 m from the AIS positions. Without the shift
  neither would match. The Golden Gate tug (3 kn) had a 10 m predicted shift.
- **Control:** with AIS moved 10 minutes either way, 0 finds match at either site.
- **Unmatched that became fixed:** 40 of 44 at Øresund and 9 of 11 at the Golden Gate. The 2025-11-05 Øresund image
  had **no AIS vessel at all** inside its footprint while the detector marked 26 finds at ≥60% among the stones and
  islets south-east of Saltholm (a field of small bright returns, many unmapped); 25 are labelled fixed, 1 remains
  "No AIS match".
- **What remains "No AIS match"** (by eye on the radar crops): at Øresund a bright point at the end of an unmapped
  breakwater, a small isolated return west of Saltholm, a streak off Kastrup and one return in the Saltholm stone
  field; at the Golden Gate two small returns with short streaks in open water. None has been checked against anything
  but AIS.

The numbers are small: three AIS vessels on open water across three images. They show that the matching works (two
moving ships matched only through the predicted shift, none by chance); they are not a recall measurement.

## Golden Gate site

`goldengate` in `scripts/ships/world.py` (ICEYE_9Q8ZHU_20251111T135712Z_7025759_X49_SLED, 2025-11-11 13:57:21 UTC).
The first frame, the largest axis-aligned box inside the footprint, held no AIS vessel on the water at the image time
(the nearest, a pleasure craft at 14 kn, was 660 m east of it). The frame is now the footprint's own bounds,
`[-122.515, 37.79, -122.442, 37.848]`, with transparent corners: 22 detections, 12 at ≥60%, shoreline residual
east −12 m, north −20 m. Visual check: one 0.53 find on the bridge deck's layover (labelled `fixed`, bridge), a row
of returns at the Presidio surf line among mapped reefs (labelled `fixed`), the tug off Baker Beach (matched), and
small wake-like returns in the strait.

## Limits

- One image per day at each place; AIS coverage only at these two places (no free historical AIS was found for the
  others; LA and San Diego wait for MarineCadastre's 2026 Q3 release).
- The DMA network is shore-based; MarineCadastre is down-sampled to one report per minute (median 180 s between a
  vessel's reports here), so its positions are interpolated over longer gaps and its gate is wider.
- Fixed objects are only as complete as OpenStreetMap: unmapped breakwaters, stones and islets stay "No AIS match".
  The shore rule hides boats close to shore without AIS.
- A find inside the gate of an AIS vessel is `matched` even if it is a second object beside it.
- AIS can be wrong (positions, sizes, spoofing) and is not checked here.

## Re-run

Set `WEIGHTS` to your local detector checkpoint.

```
.venv-ml/bin/python scripts/ships/world.py --site goldengate --weights "$WEIGHTS"
.venv-ml/bin/python scripts/ships/world.py --stage index
.venv-ml/bin/python scripts/finds/ais.py               # both sites; --site oresund, --refresh-osm
PYTHONPATH=src .venv/bin/python -m pytest -q tests/test_finds_ais.py tests/test_finds.py
node tests/test_finds_ais.cjs
```

Inputs, all outside git: `work/finds/ais/<site>-<date>.csv` and `manifest.json` (private AIS caches made by
`work/finds/ais/extract_ais.py`, which streams each whole day and keeps ±30 min around the image times inside the
site bounds + 0.05°), `work/finds/ais/grd/<product>.json` and `work/finds/ais/osm-fixed-<site>.json` (fetched by
`ais.py` when missing), and world.py's `work/ships/sites/<site>/` (`grid.json`, `sea.npy`, `pass*.npy`). A run takes
a few seconds. **Republishing a site's ships file stales its sidecar** (`based_on.generated_at`): the explorer then
ignores it and `tests/test_finds.py` fails until `ais.py` is run again. The enricher also refuses a sidecar whose
passes differ in number or time from the ships file's (`tests/test_finds_ais.cjs` checks both, and pins each badge's
words).

## Files

- `scripts/finds/ais.py`: the cross-check; writes `src/swath_observatory/data/finds/ships/ais/<site>.json`.
- `src/swath_observatory/static/finds-ships-ais.js`: the enricher (chip, amber ring, badges, card).
- `tests/test_finds_ais.py`, `tests/test_finds_ais.cjs`: data, privacy, consistency and geometry checks.

Sidecar keys beyond `docs/FINDS.md`: `credit`; `source.terms_url`; `summary` (counts at `score`, `fixed_near`,
`match_distance_m` over the matched finds at `score`, `matched_on`, `moving_matches`, vessel counts, `by_length`,
`control`); per pass `tiles` (product, time, coverage, vessels reporting) and `vessels`; per detection `near` on
`fixed`; `match_rule` holds every threshold of steps 2–7 except the cache area's 0.05° margin (set by
`extract_ais.py`); the default score is `summary.score` and the control's clock offset `summary.control.offset_s`.
