# Radar ship detection

The explorer's **Finds** step (Ships) shows vessel-like radar returns that a trained detector found on
19 nightly ICEYE passes over Los Cristianos, Tenerife (11 Feb – 1 Mar 2026, each at 02:13 UTC),
and in ten well-known ports and straits elsewhere in the public ICEYE archive
(see [Ports and straits](#ports-and-straits)).
Results are computed offline and shipped as data; visitors download no model and no server
runs inference.

## Pipeline

All steps are in `scripts/ships/` and run with the ML environment
(`python3 -m venv .venv-ml && .venv-ml/bin/pip install -r scripts/ships/requirements.txt`).
Working files go to `work/` (ignored by git). Run from anywhere, in this order:

```
fetch_scenes.py → fetch_osm.py → warp.py → coalign.py → register.py → osm_mask.py
→ train.py → evaluate.py → tenerife_check.py → detect.py      (correct_evidence.py after register.py)
world.py      (the ten ports and straits; needs only the trained weights)
```

`label_cands.py` renders the numbered chips used for hand labeling; the frozen labels are
`labels/tenerife-labels.json` (test, scored once) and `labels/dev-labels.json` (settings).
Datasets download to `work/datasets` (MRSSD from Harvard Dataverse, SSDD and HRSID from the
authors' Google Drive links). The trained weights (170 MB) are excluded from this repository. The original file had
SHA-256 `d9cf066965fc1a401249297d84cb03495795c1b15dccf863070d6e6508eab5f7`.

1. `fetch_scenes.py` reads only the Tenerife window of each public GRD Cloud Optimized GeoTIFF
   (uint16, ~2.5 m pixels) from the ICEYE open-data stack.
2. Each window is warped with its 646 provider GCPs to one north-up EPSG:3857 grid
   (2783 × 2928 px, ~2.5 m ground pixels), and every night is co-aligned to the stack median
   with sub-pixel phase correlation (shifts up to 60 px between nights).
3. **Registration.** The GRD GCPs share one 537 m reference height, so sea-level targets sit
   about 537 m / tan(25.9°) ≈ 1.1 km toward the far range. The grid is registered to the
   OpenStreetMap coastline by correlating coastline edges; the measured shift (1,006 m west,
   198 m south) matches the predicted geometry (≈1,080 m west, 230 m south).
4. **Water mask** from the OSM coastline with piers and breakwaters removed, pulled about 15 m
   off every shore. Nothing is reported outside it.
5. **Detector**: torchvision Faster R-CNN, ResNet-50 FPN v2 (BSD-3-Clause), COCO-pretrained,
   with anchors from 16 px for small targets. Fine-tuned on Apple MPS (`train.py`).
6. `detect.py` stretches each night (sea 1st percentile to scene 99.95th, square root), runs
   200 px tiles upsampled 4× to 800 px with 50 px overlap (the model's own resize to 640 px
   makes the effective magnification 3.2×), merges tiles with NMS, keeps detections on water,
   maps boxes to longitude/latitude and counts on how many nights a detection at ≥60%
   confidence recurs within 25 m. A recurring position is an observation, not evidence that
   one vessel stayed there.
7. Tile magnification and the 60% default were chosen on a separate dev set — 3 chips from
   other nights with only 4 labeled targets — so the choice is a reasonable process, not
   strong evidence. The Tenerife test labels were scored exactly once, on the final weights.

Re-running `scripts/refresh_sar_evidence.py` alone reintroduces the 5 km misplacement of the
pair previews; run `scripts/ships/correct_evidence.py` after it.

## Training and evaluation data

| Data | Use | License |
|---|---|---|
| iVision-MRSSD (6 sensors incl. ICEYE) | train + held-out test | CC0 1.0 |
| Official SSDD | train split + official test | Apache-2.0 |
| HRSID | **test only** | GPL-3.0 (no weights trained on it) |

MRSSD's published split places chips of the same scene in train and test (392 of 418 scenes),
so it is regrouped by scene (sensor + scene number), stratified by sensor. Chips of nearby
scene numbers may still come from one original acquisition; MRSSD does not publish that link.
HRSID and SSDD can share source satellites with MRSSD; overlap of exact scenes is unverified.

## Results

Final weights: epoch 3 of 3 (best validation AP50 0.916), ~8.5 h on an Apple M4.
Precision and recall are at IoU 0.5 and 60% confidence (the explorer default).

| Held-out set | Images | Ships | AP50 | AP (0.5:0.95) | Precision | Recall |
|---|---|---|---|---|---|---|
| MRSSD held-out ICEYE scenes | 480 | 929 | 92.8% | 54.5% | 86.2% | 88.5% |
| MRSSD held-out scenes, all sensors | 1,637 | 3,644 | 89.2% | 52.6% | 74.2% | 87.0% |
| SSDD official test | 232 | 546 | 93.7% | 61.6% | 63.1% | 95.2% |
| SSDD test, inshore only | 46 | 172 | 81.4% | 49.0% | 45.7% | 89.5% |
| HRSID test (never trained on) | 1,962 | 5,918 | 59.4% | 22.6% | 58.6% | 61.0% |

HRSID is the honest outside number: a different labeling team and mostly tiny targets
(small-object AP 7.7%). Inshore scenes produce most false alarms.

**Tenerife check** (scored once, final weights): found **5 of 11** hand-labeled vessels,
with **1 false alarm** over 15.1 km² of labeled water (0.07 per km²). The misses are the
faintest targets, a few pixels across. Archive benchmarks overstate performance on these
small harbour boats.

## Tenerife check

Before any model output existed, 18 chips (400 × 400 px) across six nights were labeled by eye:
a positive is a compact bright target on open water with a vessel-like signature, clear of shore
and structures; pier tips, streaks and faint returns are marked *ignore*. The commercial port
quays were excluded as too ambiguous. A detection matches a label within 8 px (≈20 m).
It is a small sanity check, not a benchmark.

## Fixed along the way

The bundled Tenerife pair previews (explorer layers, comparison inputs and the evidence
workspace) were placed about 5 km from their true position with a ~3.5% scale error: the
stack's four corner GCPs do not describe this crop. `correct_evidence.py` matches each pair to
the coastline-registered GRD stack (SIFT + RANSAC affine, 175 of 181 matches as inliers on the
first pair), corrects the GCPs of all four products, and re-renders them. Verified by
overlaying the OpenStreetMap coastline. The Himalayan SAR previews use a different source
and have **not** been checked the same way.

## Ports and straits

`scripts/ships/world.py` runs the same weights over ten places chosen from the public archive for
coverage over busy water and for how well known they are (stages: `scenes → warp → mask →
detect → publish → index`, cached in `work/ships/sites/<id>/`). Scan modes (15 m) are skipped as
too coarse for boats. Each site's dates are pinned in the script so reruns pick the same images.

- **Placement.** Each GRD product carries RPCs. They are evaluated at sea level, i.e. the EGM96
  geoid height above the ellipsoid (from the PROJ CDN), so ships and shorelines land where they
  are, not displaced like Tenerife's constant-height GCPs. Tested on Ras Laffan against the
  OpenStreetMap shoreline: the radar–OSM offset was 12 m at the geoid height, and grew to 50, 70
  and 95 m at 0 m, +40 m and −40 m, so the geoid convention is the right one. Each site's JSON
  records the measured shoreline offset per image where the edge match has a distinct peak, and
  `null` otherwise (open water, or busy shorelines whose edges match equally well at many shifts).
  Ras Laffan, Rotterdam and the Øresund measure 5–25 m, two to ten grid pixels.
- **Grid and mosaics.** Every image goes to a north-up ~2.5 m grid (the scale the detector settings
  were chosen at), read from the COG overview nearest that size and averaged down, never
  upsampled from the overview. Spotlight tiles taken within ten minutes of each other form one
  image; each tile is scaled to its own median water brightness before overlaps are averaged,
  so tile seams don't change what the model sees.
- **Water mask.** OSM coastline (sea side by the coastline's right-hand rule, voted over many
  segments), plus `natural=water` and riverbank polygons, minus piers, quays, breakwaters,
  bridges, cranes, wind turbines, platforms, lighthouses and buoys, then pulled 15 m back from
  every edge.
- **Two scales.** The Tenerife setting (200 px tiles upsampled 4×) finds small boats, but a
  300 m ship spans 120 px and is cut by its tiles. A second pass runs 640 px tiles at 1× and keeps
  only boxes 60 m or longer; those replace any smaller box centred inside them (fragments and
  sidelobe flecks). Checked by eye on Ras Laffan's berthed LNG carriers and Panama's anchorage.
- **Not checked by hand.** None of these sites has hand labels; each JSON says so and the
  explorer shows it under *How reliable is this?*. The Tenerife check is the only labeled one.
- **Left out.** Malacca's 03:49 UTC stripmap image was dropped after visual inspection: wind and
  rain cells on the sea gave dozens of confident ship-like marks. A contrast filter was tried and
  could not separate them from real ships without also removing real ones at Panama, so the
  image is listed in the JSON under `excluded_passes` instead. Rough sea can do the same elsewhere.

| Place | Images (UTC) | Vessels at ≥60% per image | Shoreline offset vs OSM |
|---|---|---|---|
| Panama Canal anchorage (Panama) | 2025-11-07 03:33 (8 tiles); 2026-08-17 08:50 | 134 / 91 | no distinct match |
| Ras Laffan LNG port (Qatar) | 2025-11-09 09:44 (6 tiles) | 70 | 12 m |
| Strait of Malacca (Malaysia) | 2026-02-04 04:17 (6 tiles) — 2026-02-04 03:49 left out | 17 | no distinct match |
| Singapore Strait (Singapore) | 2026-08-27 15:36 | 332 | no distinct match |
| Port of Rotterdam (Netherlands) | 2024-09-04 00:35; 2026-08-17 11:05 | 104 / 75 | 25 m, 25 m |
| Los Angeles and Long Beach (United States) | 2026-08-27 08:29; 2026-08-27 08:46 | 109 / 57 | no distinct match |
| San Diego Bay (United States) | 2026-08-26 22:07 | 32 | no distinct match |
| Hong Kong, Ma Wan channel (China) | 2025-11-08 20:41 | 56 | no distinct match |
| Bosphorus, Istanbul (Türkiye) | 2026-04-21 20:15 | 8 | no distinct match |
| Øresund strait (Denmark / Sweden) | 2025-10-24 22:41 (5 tiles); 2025-11-05 20:47 | 21 / 26 | 5 m, 22 m |

## Limits

- A detection is a vessel-like radar return, not an identified vessel. Type, flag, name and
  activity are not inferred.
- One 02:13 UTC snapshot per night.
- Vessels against quays and within ~15 m of shore are excluded by the water mask.
- Small boats, rough sea and azimuth streaks from moving targets lower reliability. Scores
  are model outputs, not calibrated probabilities.
- Box size is the box's extent on the 2.5 m grid, not a measured length.

## Next

Live detection on any searched place (the weights carry no GPL obligation, so a browser
ONNX build is possible), hand labels for a few chips at each port, and AIS cross-checks for vessels that are not broadcasting,
once a free historical AIS source is found.
