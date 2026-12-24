# Finds timeline: Oban Airport and Connel

The archive's deepest stack is one ICEYE spotlight target (scene `GFH1JM`) over the mouth of Loch Etive at
Connel Bridge, beside Oban Airport, Argyll. It is not a continuous series: two bursts 23 months apart, with
nothing in between. The Finds step shows it as the ships place `oban`, and the timeline enricher answers
"what changed" with per-image counts, a **New** chip and a card on viewing geometry.

| | |
|---|---|
| Products | 51 (32 SLED 0.5 m, 19 SLEDF 0.25 m), all VV, X-band |
| Images shown | 45: five pairs taken under 10 minutes apart are one image each (`world.py` mosaics), one image left out |
| Bursts | 4–11 May 2024: 27 images on 8 days · 16–20 April 2026: 18 images on 5 days |
| Gap | 705 days (11 May 2024 → 16 April 2026), drawn as "23 months later" |
| Box | `[-5.416, 56.4402, -5.3645, 56.4718]`, 3.2 × 3.5 km, 1267 × 1407 px at 2.5 m |
| Water | 2.88 km² mapped (26% of the box) in every image: 0.57 km² of it foreshore that the tide uncovers, 0.13 km² inland lochs and ponds. New compares 2.16 km²: the foreshore, the inland water and the 0.02 km² within 100 m of Connel Bridge are left out |
| Finds | 537 at ≥30%, 392 at ≥60% (the default); 31 of the 392 lie in a zone (26 foreshore, 3 bridge, 2 inland) |

## Method

1. **Box.** The earlier box was only ~65% inside each footprint and 45% inside all 51, so a third of every preview
   was no-data and each image counted a different patch of water. The box is now the largest north-up rectangle
   that all 51 warped footprints cover in full, less ~40 m. Every preview is fully covered.
2. **Scenes, warp, mask, detect, publish** are `scripts/ships/world.py` unchanged (see `docs/SHIPS.md`, *Ports and
   straits*): RPCs at the EGM96 geoid height, 2.5 m north-up grid, OSM water mask pulled 15 m off shore and 55 m
   off bridges, the two-scale detector, 1000 px WebP previews.
3. **Left out.** `2024-05-05T14:20` (ICEYE-X23, descending, right-looking, 25.8°): phase correlation against the
   stack and the OSM shoreline put it about 930 m south (210 m west) of every other image, so its water mask lay
   on the airport and its marks were on land. It is listed in `excluded_passes` with that reason.
4. **Fish farms and moorings.** OpenStreetMap has no `seamark:type=marine_farm`, `landuse=aquaculture` or mooring
   features in or near the box (Overpass, 2026-10-08), and none is visible in the previews. The densest cluster of
   finds is the mooring field off Connel's south shore; boats on moorings are vessel-like returns and stay in. Eight
   finds (2 at ≥60%, both in Loch Eck) fall in three lochans east of the airport, mapped water where vessels are
   unlikely; they are the *inland* zone (5).
5. **Zones: tide, bridge and inland water.** The OSM water mask follows the high-water coastline, so it holds
   ground that dries at low tide. On low-tide images the flats in the bay west of the airport, the Ledaig flat
   included, are marked as vessels: on 2024-05-08 00:35 the finds with sidecar index `i` 7, 10 and 11 (0-based; the list shows only 6 rows)
   were all New, on light patches that are dark water on 2024-05-04 21:23
   and 2026-04-20 12:18. Connel Bridge throws bright stripes across the water beyond the 55 m `world.py` masks:
   the three finds at ≥60% 61–72 m from it (11–23° incidence) sit on them; the next nearest, at 114 m (39°), is a
   compact return in dark water. In Loch Eck (OSM name), a lochan east of the airport, a 94% find on
   2024-05-06 10:26 (`i` 0) was New; both finds there at ≥60% are on sea-bright images (4 May 15:43 `i` 6 is the
   other). Three zones are therefore left out of New:
   - *foreshore*: Ordnance Survey's Foreshore polygons (OS OpenMap - Local, "the part of the shore or beach which
     lies between the Low Water Mark and High Water Mark"), 0.57 km² of the mapped water;
   - *bridge*: water within 100 m of the OSM ways named Connel Bridge, 0.02 km²;
   - *inland*: OSM water areas (`natural=water`, `waterway=riverbank`, as `world.py` maps water) that touch no
     `natural=coastline` way: all 22 near the box, 10 inside it (Loch Eck, Lochan nan Rath and 8
     others), 0.13 km² of the mapped water.
   A find is in a zone by its position less its image's offset (10 May 14:27 is 19.6 m off; uncorrected, two of
   its mooring-field finds would land on the foreshore). Zone finds stay in every count, since the ships file is
   unchanged, get an amber ring (and a badge in the listed rows), and take no part in New: they are never new and never count as an earlier sighting.
   Of the 31 at ≥60%, 18 are on the flats west of the airport, 5 on the north shore east of the bridge, 3 near
   the south shore (1 at the edge of the Connel mooring field), 3 by the bridge and 2 in Loch Eck.
6. **Sidecar** (`scripts/finds/timeline.py` → `data/finds/ships/timeline/oban.json`, joined by `based_on`):
   - *Geometry per product*: satellite, orbit (ascending/descending), look side, incidence, mode, from the STAC
     item. Images from two directions in one mosaic are `mixed_geometry` (2 images).
   - *Bursts*: a gap over 30 days starts a new burst, the same rule as the chart's gap marker.
   - *Reliability*: `water_minus_land_db` = 20 log10(median water amplitude / median land amplitude), land
     excluding 60 m around mapped water. `sea_bright` when ≥ 0 dB.
   - *Offset per image*: the median (east, north) offset of each find at ≥60% (zones included: a fixed mark
     still pins the image) from the nearest find at ≥60% (within 60 m) in every other image, find minus nearest,
     subtracted from the image's positions; 0 where fewer than 3 finds or 20 pairs support it.
   - *Zones*: the foreshore polygons, bridge lines and inland polygons as published GeoJSON (6 decimals),
     `within_m`, the areas in `water_km2`; a detection's `zone` is `bridge`, else `foreshore`, else `inland`.
   - *New or seen* (outside the zones): positions with each image's offset removed; a find is `new` when no find
     outside the zones at any score lies within 25 m in an earlier image of the same burst, `seen` otherwise
     (`seen_before` = how many earlier images); `null` in the first image of each burst and for zone finds.
7. **Module** (`static/finds-timeline.js`): `layout()` draws one bar per UTC day whenever several images share a
   day across two days or more, so Oban shows 13 day bars and the "23 months later" marker at every panel width (on
   a chart 672 px or wider, phones 705–720 px wide, 45 bars of 12 px would fit and the gap would disappear). A gap
   marker counts whole months of 30.44 days, one in the singular ("1 month later" for 31–45 days); the
   enricher adds the **New** chip, the
   `attention` (amber) modifier on every zone find, an "Intertidal", "Inland water" or "Near Connel Bridge" badge on
   zone finds in the listed rows, the zone as a map tooltip suffix (`tooltip(d)`), `note(ds, n)` for the per-image
   sea-bright flag on the date line, and
   card blocks: one line on comparability, a table by orbit and look side, the flagged images by date and UTC time,
   what the amber rings mean with the zone count, the New rule, and the credits: the OS attribution with the Open
   Government Licence linked, and "© OpenStreetMap contributors" for the inland water and Connel Bridge with OSM's
   copyright page linked. The card and the date line both say "sea brighter than land": the flag is set at ≥ 0 dB,
   and every flagged image is above it (+1.2 to +6.4 dB; `tests/test_finds_timeline.cjs` fails if one is not). It
   adds no `steady` (dashed)
   modifier: `seen_before` counts earlier images of the burst on offset-corrected positions, while the row, the
   tooltip and the core's dashes count the whole stack on raw positions (`passes_seen`), so a sidecar dash
   contradicted its own row on 9 finds at ≥60% (10 May 2024 14:27 and 21:11, 11 May 16:20). Dashes are the core's
   alone, and `tests/test_finds_timeline.cjs` checks that every ring's style agrees with its row and tooltip.

## Numbers

All from `scripts/finds/timeline.py`'s summary (Re-run below) and pinned in `tests/test_finds_timeline.*`.

**Viewing geometry** (images; incidence range; median finds at ≥60%):
ascending right-looking 14 (14–45°, 11) · descending left-looking 10 (16–40°, 9) · ascending left-looking 10
(11–40°, 7.5) · descending right-looking 9 (13–45°, 9) · two looks combined 2 (11–40°, 6).

**Sea brighter than land: 7 of 45 images, all in May 2024**: 04 15:43 (+1.2 dB, 9 finds), 06 10:26 (+2.2, 5),
07 02:35 (+4.4, 10), 07 10:24 (+6.4, 1), 09 16:25 (+4.9, 2), 10 10:11 (+4.7, 9), 10 16:05 (+6.0, 2). Contrast spans
−4.5 to +6.4 dB. In May 2024 finds per image fall as contrast rises (Spearman ρ = −0.57, p = 0.002, n = 27); in
April 2026 no image is flagged and the relation is weak (ρ = −0.29, p = 0.24, n = 18). Over all 45 images count
against incidence is ρ = 0.12 (p = 0.42). Where the sheltered mooring field keeps low backscatter the finds there survive
(07 02:35, 10 10:11); where it is bright too they vanish (07 10:24, 10 16:05).

**Finds at ≥60% per image**: May 2024 median 11 (1–17), 13 on the 20 unflagged images (IQR 10.5–14);
April 2026 median 6.5 (1–11, IQR 5–7). May 2024 is SLED from 8 satellites, April 2026 SLEDF from 11; only
ICEYE-X31 imaged both. The difference is reported, not explained.

**New at ≥60%**: 28 in May 2024 and 6 in April 2026 (37 and 10 without the zones); 220 and 90 seen before; 8 and 9
outside the zones in the first image of each burst; 31 in a zone (75 at any score), all 31 amber on the map (28 + 6 +
220 + 90 + 8 + 9 + 31 = 392; the first image of May 2024 holds 9 finds, one of them an inland zone find in Loch Eck). The map dashes 337 rings at
≥60%, all by the core's rule (the spot holds a find in 3 or more of the 45 images). 7 of the 34 New finds are also on a spot the core counts as seen 3 or more times, so their
row reads "seen here in N of 45 images" with a dashed ring (open request below); the default view, 10 May 2024 21:11,
has 4 New, 2 of them like this (7 and 13 of 45).

**Offsets**: 40 of 45 images get one (5 have too few finds); median 4.5 m over those 40, 6 at 10 m or more,
largest 19.6 m (2024-05-10 14:27, ICEYE-X19). Without them that image showed 8 new finds of the 13 outside the
zones, with them 3; over all images 48 new without offsets, 34 with.

**Registration.** `world.py`'s `coastline_residual` reports `east_m` as the shift that carries the radar edges
onto the OSM shoreline (checked with a synthetic edge through its `matchTemplate` setup: OSM 10 px east of the radar
edge gives +25 m). On east-looking images (ascending right, descending left; 20 with a match) `east_m` is +18 to
+55, so the radar shoreline lies 18–55 m west of OSM; on west-looking images (13) it is −30 to −40, the radar
shoreline 30–40 m east of OSM; one two-look image gives +40 and 11 of 45 have no distinct match. Both are toward the
sensor: banks and buildings above sea level lean toward it when warped at sea level. Finds on the water do not:
the median image offset of east-looking images differs from that of west-looking ones by 1.8 m. At zoom 15 the
previews' water edges and Connel Bridge sit on the OSM map.

## Data sources

| Source | Use | Licence (as published) |
|---|---|---|
| ICEYE Open SAR Data, scene GFH1JM, GRD COGs and STAC items | imagery, geometry | `"license": "CC-BY-4.0"` in the collection JSON; credit "Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0" |
| OpenStreetMap via Overpass | water mask, Connel Bridge ways, inland water zone, farm and mooring check | ODbL, "© OpenStreetMap contributors" |
| OS OpenMap - Local 2026-04, Foreshore layer, tile NM (OS Data Hub download API) | foreshore zone | OS terms: OS OpenData products are under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/); the download's `licence.txt`: "Contains Ordnance Survey data © Crown copyright and database right 2026" |
| EGM96 geoid (`us_nga_egm96_15.tif`, PROJ CDN) | RPC height at sea level | PROJ-data `us_nga` README: "License: Public Domain" |
| Ship detector weights (`docs/SHIPS.md`) | finds | trained only on CC0 1.0 and Apache-2.0 data |

## Limits

- A find is a vessel-like radar return, not an identified vessel; "new" is not proof of an arrival. An earlier
  image may have missed the boat, and a boat swinging on a mooring can move more than 25 m.
- Two bursts, 8 and 5 days long; nothing is observed between images or in the 23 months between bursts.
- Counts from different orbits, look sides and incidence angles are not strictly comparable; incidence spans
  up to 32° (13–45°, descending right-looking) within one orbit and look side.
- Counts on the 7 sea-bright images are unreliable. The flag uses the median over all water; a sheltered corner
  can stay calm while the open bay is bright.
- Per-image counts include the 31 zone finds at ≥60%, some of them exposed flats, bridge stripes or returns in
  lochans. The tide height of each image is not known and no tide model is used: the foreshore is left out of New
  whether it was covered or not, so a boat moored there at high tide is never New.
- Inland water: 8 finds (2 at ≥60%, both on sea-bright images) lie in lochans where vessels are unlikely.
  Counted, amber, badged "Inland water", never New. The zone is OSM's water areas that touch no coastline, so a
  pond OSM does not map is not in it.
- The 100 m bridge band is set from these 45 images (incidence 11–45°), not from the bridge's height; an image at
  lower incidence could put stripes further out.
- OS OpenMap - Local is generalised for a nominal 1:10 000 viewing scale, and the flats change between surveys.
- Offsets are estimated from the finds themselves (mostly the mooring field), not from fixed ground control.
- Land in the previews is displaced toward the sensor by up to ~55 m, so it shifts when the look direction
  changes. Water targets are not.
- Amber means a zone only here: the AIS enricher uses it for "No AIS match" at Øresund and Golden Gate, which have
  no timeline. Where both apply to one find, the row's one badge is "No AIS match" (`docs/FINDS.md`).
- Nobody has checked this place by hand.

## Core hooks (integration owner)

Landed at integration (2026-10-08), in `explorer.js`, `finds-ships.js` and `docs/FINDS.md`:

- **Highlighted day bar** shows the image on screen when the bar holds it, otherwise its busiest image (`lead()`,
  which Play still uses). Before: on 10 May 2024 16:05 the date line, list, map rings and badge said 2 and the bar 17;
  31 of 45 images disagreed with their bar (28 with New on).
- **Play label** counted what Play steps through ("▶ Play 13 days" at Oban, "Play 2 images" elsewhere) until the
  2026-10-08 declutter: the button now reads "▶ Play", since the place button and the chart already give the count.
  (The intro's "Press Play to step through the 13 days" repeated the button and was cut in review.)
- **Per-image note**: `note(ds, n)` is appended to the date line, so the 7 sea-bright images read "… · sea brighter
  than land" (no-break spaces: it wraps as one piece at 390 px).
- **Empty list with a chip on** names the chip: 4 May 2024 15:43 with New on reads "New: 0 of 9 vessels at ≥60% in
  this image." (27 of 45 images read "No vessels above this confidence" before). An unpressed chip at 0 is disabled,
  not removed: hiding it (the first integration) moved the chart and ‹ › 38.5 px on 18 of 44 steps, so a second tap
  on › landed on the last day bar.
- **Zone in the tooltip**: enrichers may return a `tooltip(d)` suffix; a zone find's tooltip ends "· Intertidal",
  "· Near Connel Bridge" or "· Inland water", like its badge.
- `docs/FINDS.md`: the B4 ownership row, `ships/timeline/<place>.json`, `note` and `tooltip` in the enricher table,
  the day-bar rule and the empty-list wording.

Kept as is: with New on and no New find, the date line and the map badge read "0 vessels at ≥60%" and "0 vessels
found". They use the one visible count every readout shares, and the pressed "New" chip sits beside them.

Still open (each needs more than a core edit):

- **New vs "seen here".** 7 New finds at ≥60% read "seen here in N of 45 images" with a dashed ring: New looks only
  at earlier images of its burst, the row and the core's `steady` at the whole stack. The row text and the core's
  `steady` are in `finds-ships.js`.
- **`passes_seen` misses repeats on images with a large offset.** `world.py`'s `persistence()` compares raw
  positions. With each image's sidecar `offset_m` removed, the count changes on 246 of the 392 finds at ≥60% (by 1
  or 2 on 155) and 16 would switch between dashed and solid: 13 on 10 May 2024 14:27 (19.6 m off) and 21:11
  (18.5 m off), e.g. 21:11 `i` 0 reads "this image only" and would read "seen here in 7 of 45 images" with offsets
  removed. Fix: compute `passes_seen` on offset-corrected positions (an offset stage in `world.py`, or let an
  enricher supply the count the row, tooltip and `steady` use). `timeline.py`'s summary prints the 16.
- **`data/ships/sites.json` on merge.** When another branch also adds a ships place, git reports a content conflict
  in `sites.json`. Do not resolve it by hand: run `.venv-ml/bin/python scripts/ships/world.py --stage index`, which
  sorts by `SITES` (…, oresund, oban, goldengate).

## Re-run

From the repository root, set `WEIGHTS` to your local detector checkpoint.

```
".venv-ml/bin/python" scripts/ships/world.py --site oban --weights "$WEIGHTS"
".venv-ml/bin/python" scripts/finds/timeline.py --place oban   # after every publish: a new generated_at makes the sidecar stale
PYTHONPATH=src ".venv/bin/python" -m pytest -q tests/test_finds_timeline.py tests/test_finds.py
node tests/test_finds_timeline.cjs
```

Runtime on an M4 shared with other jobs: warp 75 s for 51 products, detection ~14 s per image (11 min for 46),
publish and sidecar under a minute. Cache: `work/ships/sites/oban/`, 393 MB after a run (the `pass*-tile*.npy`
warps, ~360 MB, were deleted, so a rerun of `detect` needs `warp` first), and `work/timeline/osoml_nm/`, 13 MB: the
first `timeline.py` run downloads the OS tile (25 MB zip, md5 checked against the OS listing) and keeps the
Foreshore layer and `licence.txt`. A new OS release changes the polygons and the pinned numbers.
`world.py` does not delete previews of images that are no longer published; check `git status`.
`tests/test_finds_timeline.py` recomputes offsets, zones and New/seen from the published detections and zone
geometry independently of the script, checks the viewing geometry against the STAC fields, pins the sources,
the limitations, every image's water-land contrast and the figures above, and recomputes the contrast and the
mapped water from the cached mosaics, and the inland zone from the raw OSM ways and its area on the grid, when
`work/ships/sites/oban/` is present (skipped in CI); it fails on a
sidecar built with another rule, radius, burst split, offset, zone, geometry, contrast, source or limitation, and on an
incidence range in this doc (Numbers, Limits) that the sidecar does not give.
