"""Publish the slicks kind: data/finds/slicks/{index.json, <place>.json, <place>-<YYYY-MM-DDTHHMM>.webp}.

Reads work/slicks/sites/<id>.json and work/slicks/archive/<id>.json (written by sites.py and archive.py) and the
outside check work/slicks/eval/summary.json (evaluate.py). Places are chosen by hand review: a place is published only
when it holds at least one slick-shaped candidate on open water (see REVIEW and docs/FINDS-SLICKS.md).
Also writes tests/test_finds_slicks_mapped.json: the mapped shore and structures near each published patch, so the
tests can measure the 200 m rule from the outlines themselves instead of trusting shore_m.

  .venv-ml/bin/python scripts/slicks/publish.py
"""
from __future__ import annotations
import hashlib, json, math, shutil
from datetime import datetime, timezone

from PIL import Image
from shapely.geometry import Polygon
from shapely.ops import unary_union

from common import (BG_M, CELL_M, LOW_WIND_MS, MIN_KM2, MODE_NAME, OPEN_WATER_M, OUT, RAIN_MM, READABLE_MARGIN_DB, ROOT, THRESHOLD_DB,
                    UNCALIBRATED, WORK, mapped_features, score_terms, to3857)
from sites import to4326

MIN_SCORE = 0.3          # candidates below this are speckle-sized blobs; the slider starts here and only tightens
PREVIEW_MAX, PREVIEW_Q = 1200, 60
MAPPED = ROOT / 'tests/test_finds_slicks_mapped.json'
MAPPED_NEAR_M, MAPPED_SIMPLIFY_M = 1000.0, 2.0

PLACES = [
    {'id': 'tenerife', 'source': 'sites', 'name': 'Los Cristianos, Tenerife', 'country': 'Spain', 'pass_label': 'night',
     'blurb': "Open water off Tenerife's south coast, seen at 02:13 UTC on 19 nights in a row."},
]
FEATURED = 'tenerife'

# Hand review of every place with an open-water candidate at or above MIN_SCORE on a readable image (frozen 2026-10-08,
# re-checked the same day once every place was held to the same mapped-feature rule; docs/FINDS-SLICKS.md).
REVIEW = {
    'tenerife': 'kept: one-night open-water filaments (22 Feb, 1.9 km long; 20 Feb, 760 m)',
    'mississippi': 'left out: its 2.2 km² patch lies within 200 m of a mapped feature; the one open-water patch left is 0.04 km² '
                   'and 450 m long, shorter than the filaments kept at Tenerife',
    'sandiego': 'left out: the one open-water candidate is cut by the image edge in the lee of Point Loma',
    'panama': 'left out: no open-water candidate reaches the 0.3 floor',
    'singapore': 'left out: no open-water candidate reaches the 0.3 floor',
    'raslaffan': 'left out: the image is unreadable (sea within 6 dB of the noise floor)',
    'malacca': 'left out: both images unreadable',
}

LIMITATIONS = [   # short on purpose: the explorer's card shows them (the 20 m cell size is in its bubble)
    'Each outline is a slick-like patch of weaker radar return: a possible slick or look-alike, not an identified oil slick.',
    'Look-alikes: natural films, low wind, rain cells, wind shadows, current fronts and ship wakes look the same to radar.',
    'No source is named or implied.',   # the 200 m open-water rule is in the explorer's bubble (Shape.)
    f"Sea under {READABLE_MARGIN_DB:.0f} dB above the noise floor can't show a slick; those images are unreadable, not clean.",
    f'Wind and rain: ERA5 (0.25° grid), wind interpolated to the image time. Low wind: under {LOW_WIND_MS:.0f} m/s. Rain: {RAIN_MM:.0f} mm or more.',
    '≥: patch cut by the image edge, so larger than shown.',
    'No accuracy figure: no X-band slick reference data or incident report was checked.',
]
# ERA5's credit, disclaimer and catalogue citation are the CDS entry's own words (its layout JSON, block "citation":
# "users must cite the CDS catalogue entry; provide clear and visible attribution to the Copernicus programme"); the
# weather was fetched through Open-Meteo on 2026-10-08 (work/slicks/weather).
ATTRIBUTION = ('Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0. Shore and structures © OpenStreetMap contributors. '
               'Weather data by Open-Meteo.com (CC BY 4.0). '
               'Contains modified Copernicus Climate Change Service information 2026, CC BY 4.0. Neither the European Commission '
               'nor ECMWF is responsible for any use that may be made of the Copernicus information or data it contains. '
               'Copernicus Climate Change Service, Climate Data Store, (2023): ERA5 hourly data on single levels from 1940 to present. '
               'Copernicus Climate Change Service (C3S) Climate Data Store (CDS). DOI: 10.24381/cds.adbb2d47 (Accessed on 08-Oct-2026).')
METHOD = {'cell_m': CELL_M, 'background_m': BG_M, 'threshold_db': THRESHOLD_DB, 'min_area_km2': MIN_KM2, 'open_water_m': OPEN_WATER_M,
          'readable_margin_db': READABLE_MARGIN_DB, 'low_wind_ms': LOW_WIND_MS, 'rain_mm': RAIN_MM,
          'score': 'mean of four terms clipped to 0-1: depth (3 to 8 dB below local water), edges (0.5 to 3 dB per 20 m), '
                   'elongation (1.5 to 6), size (0.02 to 2 km², log scale)'}


def stem(when): return when[:16].replace(':', '')


def cell_size(pixel_m):
    """The place's true cell: a whole number of pixels near CELL_M (common.find_patches), e.g. 8 x 2.47 = 19.76 m."""
    return round(max(1, round(CELL_M / pixel_m)) * pixel_m, 2)


def parts(g):
    """Points, lines and polygons inside any (multi-part or collection) geometry."""
    return [] if g is None or g.is_empty else [x for p in g.geoms for x in parts(p)] if hasattr(g, 'geoms') else [g]


def publish_preview(src, dst):
    im = Image.open(src); im.thumbnail((PREVIEW_MAX, PREVIEW_MAX), Image.Resampling.LANCZOS)
    im.save(dst, 'WEBP', quality=PREVIEW_Q, method=6)
    return hashlib.sha256(dst.read_bytes()).hexdigest()


def detection(c):
    return {'lon': c['lon'], 'lat': c['lat'], 'score': c['score'], 'outline': c['outline'], 'area_km2': round(c['area_km2'], 3),
            'extent_m': c['extent_m'], 'passes_seen': 1, 'length_km': c['length_km'], 'width_km': c['width_km'],
            'elongation': c['elongation'], 'contrast_db': c['contrast_db'], 'edge_db': c['edge_db'], 'shore_m': c['shore_m'],
            'wind_ms': c['wind']['wind_ms'], 'low_wind': c['wind']['wind_ms'] < LOW_WIND_MS,
            'rain_mm': c['wind']['precip_mm'], 'rain': c['wind']['precip_mm'] >= RAIN_MM, 'clipped': c['clipped'],
            'terms': {k: round(v, 2) for k, v in score_terms(c).items()}}


def recurrence(passes):
    """passes_seen: how many shown images have a published patch overlapping this one (itself included)."""
    polys = [[Polygon(d['outline']).buffer(0) for d in p['detections']] for p in passes]
    for n, p in enumerate(passes):
        for d, poly in zip(p['detections'], polys[n]):
            d['passes_seen'] = sum(1 for m, other in enumerate(polys) if m == n or any(poly.intersects(q) for q in other))


def place_file(place, run, evaluation, now):
    passes, excluded = [], []
    for p in run['passes']:
        sea = p['sea']; wind = p['weather']['wind_ms']; rain = p['weather']['precip_mm']
        products = [{k: q[k] for k in ('id', 'source_url', 'metadata_url')} for q in p['products']]
        mode = ' + '.join(MODE_NAME.get(m, m) for m in p['modes'])
        if sea['state'] != 'readable':
            why = ('Sea unreadable: within %.0f dB of the radar noise floor.' % READABLE_MARGIN_DB if sea['state'] == 'unreadable'
                   else 'Sea readability unknown: this mode is not radiometrically calibrated.' if set(p['modes']) & set(UNCALIBRATED)
                   else 'Sea readability unknown: no published noise floor for this mode.')
            excluded.append({'datetime': p['datetime'], 'products': [q['id'] for q in products], 'reason': why, 'mode': mode, 'sea': sea,
                             'wind_ms': wind, 'rain_mm': rain})
            continue
        name = f"{place['id']}-{stem(p['datetime'])}.webp"
        sha = publish_preview(WORK / place['source'] / p['preview'], OUT / name)
        dets = sorted((detection(c) for c in p['candidates'] if not c['drop'] and c['score'] >= MIN_SCORE), key=lambda d: -d['score'])
        passes.append({'id': ' + '.join(q['id'] for q in products) if len(products) < 3 else f'{len(products)} tiles',
                       'datetime': p['datetime'], 'preview': f'data/finds/slicks/{name}', 'preview_sha256': sha, 'products': products,
                       'mode': mode, 'sea': sea, 'wind_ms': wind, 'rain_mm': rain, 'detections': dets})
    recurrence(passes)
    return {'schema_version': 2, 'kind': 'slicks', 'id': place['id'], 'site': place['name'], 'country': place['country'],
            'blurb': place['blurb'], 'generated_at': now, 'preview_bounds': run['bounds'], 'pass_label': place['pass_label'],
            'pixel_m': run['pixel_m'], 'cell_m': cell_size(run['pixel_m']), 'min_score': MIN_SCORE, 'default_score': MIN_SCORE,
            'license': 'CC-BY-4.0', 'attribution': ATTRIBUTION, 'method': METHOD, 'evaluation': evaluation,
            'review': REVIEW.get(place['id'], 'kept: open-water patch with a slick-like shape'),
            'passes': passes, 'excluded_passes': excluded, 'limitations': LIMITATIONS}


def mapped_near(place, doc):
    """Every mapped feature the 200 m rule uses (common.mapped_features) within MAPPED_NEAR_M of a published patch, simplified
    within MAPPED_SIMPLIFY_M, in lon, lat: lines, points and areas (fish farms, as outer rings). Anything farther cannot be
    within 200 m of a patch."""
    osm = WORK / 'osm' / f"{place['id']}.json" if place['source'] == 'sites' else WORK / 'archive' / place['id'] / 'osm.json'
    feats = mapped_features(json.loads(osm.read_text()))
    w, s, e, n = doc['preview_bounds']; k = 1 / math.cos(math.radians((s + n) / 2))   # ground metres -> EPSG:3857 units
    patches = unary_union([Polygon([to3857(*q) for q in d['outline']]).buffer(0) for p in doc['passes'] for d in p['detections']])
    near = feats.intersection(patches.buffer(MAPPED_NEAR_M * k)).simplify(MAPPED_SIMPLIFY_M * k) if feats is not None and not patches.is_empty else None
    lines, points, areas = [], [], []
    for g in parts(near):
        coords = [[round(v, 6) for v in to4326(*q)] for q in (g.exterior.coords if g.geom_type == 'Polygon' else g.coords)]
        if g.geom_type == 'Point': points.append(coords[0])
        else: (areas if g.geom_type == 'Polygon' else lines).append(coords)
    return {'generated_at': doc['generated_at'], 'lines': lines, 'points': points, 'areas': areas}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for f in [*OUT.glob('*.json'), *OUT.glob('*.webp')]: f.unlink()   # a place left out leaves no stale file behind
    ev_path = WORK / 'eval/summary.json'
    evaluation = json.loads(ev_path.read_text()) if ev_path.exists() else None
    now = datetime.now(timezone.utc).isoformat(); sites = []; mapped = {}
    for place in PLACES:
        path = WORK / place['source'] / f"{place['id']}.json"
        if not path.exists(): print('not run yet:', place['id']); continue
        run = json.loads(path.read_text())
        doc = place_file(place, run, evaluation, now)
        (OUT / f"{place['id']}.json").write_text(json.dumps(doc, separators=(',', ':'), ensure_ascii=False))
        mapped[place['id']] = mapped_near(place, doc)
        counts = [sum(d['score'] >= doc['default_score'] for d in p['detections']) for p in doc['passes']]
        sites.append({'id': doc['id'], 'name': doc['site'], 'country': doc['country'], 'data': f"data/finds/slicks/{doc['id']}.json",
                      'bounds': doc['preview_bounds'], 'passes': len(doc['passes']), 'pass_label': doc['pass_label'],
                      'first': doc['passes'][0]['datetime'], 'last': doc['passes'][-1]['datetime'], 'most': max(counts)})
        print(doc['id'], 'images', len(doc['passes']), 'excluded', len(doc['excluded_passes']), 'patches', counts)
    MAPPED.write_text(json.dumps({
        'source': 'OpenStreetMap via Overpass: coastline and every man-made, seamark, power or bridge feature, fish farm, wreck '
                  'and communication or telecom line '
                  f'(scripts/slicks/common.py mapped_features) within {MAPPED_NEAR_M:.0f} m of a published patch, '
                  f'simplified within {MAPPED_SIMPLIFY_M:.0f} m; written by scripts/slicks/publish.py for tests/test_finds_slicks.py',
        'license': '© OpenStreetMap contributors, ODbL 1.0', 'places': mapped}, separators=(',', ':'), ensure_ascii=False))
    (OUT / 'index.json').write_text(json.dumps({'schema_version': 1, 'kind': 'slicks', 'featured': FEATURED if any(s['id'] == FEATURED for s in sites) else sites[0]['id'], 'sites': sites}, indent=1, ensure_ascii=False))


if __name__ == '__main__':
    main()
