"""Timeline sidecar for a deep image stack (Oban Airport and Connel). Method and numbers: docs/FINDS-TIMELINE.md.

Reads the published ships file (data/ships/<place>-ships.json: the only source of detection indices and
generated_at, since publish re-sorts detections) and world.py's cache (work/ships/sites/<place>/: the STAC items
in scenes.json, the per-image mosaics pass<k>.npy, the water mask sea.npy and the OpenStreetMap extract osm.json).
Writes data/finds/ships/timeline/<place>.json:

  per image  the viewing geometry of each product (satellite, orbit, look side, incidence, mode), its burst
             (images more than 30 days apart start a new one, the same rule as the chart's gap marker) and
             the median water brightness against the median land brightness, in dB, flagged when the sea is
             at least as bright as land
  zones      water where vessel-like marks are often not vessels: the Ordnance Survey foreshore (ground between
             low and high water, which the tide uncovers), water within 100 m of a named bridge (bright
             stripes from the deck reach that far at low incidence) and inland water (OpenStreetMap water areas
             that touch no coastline: lochans, where vessels are unlikely). All three are published, so membership
             can be recomputed from this file alone.
  per find   its zone, if any. Outside the zones: 'new' when no detection at any score lies within 25 m in an
             earlier image of the same burst, 'seen' otherwise (with how many earlier images), null in the first
             image of a burst. Finds in a zone are null and take no part in the comparison. Zones and comparison use
             positions with each image's own offset removed: the median (east, north) offset of its finds at the
             default score (zones included: a fixed mark still pins the image) from the nearest such find (within
             60 m) in every other image, find minus nearest. RPC biases of up to ~20 m between satellites would
             otherwise turn a boat that never moved into a 'new' one, or move a moored boat onto the foreshore.

Run after world.py --site <place> (any rerun of its publish stage makes this sidecar stale); the first run downloads
the OS OpenMap - Local tile (about 25 MB) into work/timeline/:
  .venv-ml/bin/python scripts/finds/timeline.py [--place oban]
"""
from __future__ import annotations
import argparse, hashlib, io, json, math, os, statistics, struct, subprocess, zipfile
from datetime import datetime
from pathlib import Path

os.environ.setdefault('PROJ_NETWORK', 'ON')   # OSTN15 grid for British National Grid, as world.py does for the geoid

import cv2
import numpy as np
from affine import Affine
from pyproj import Transformer
from rasterio.features import rasterize
from shapely import set_precision
from shapely.geometry import LinearRing, LineString, MultiLineString, MultiPolygon, Point, Polygon, box, mapping
from shapely.ops import transform, unary_union

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'src/swath_observatory/data'
WORK = ROOT / 'work/ships/sites'
CACHE = ROOT / 'work/timeline'
RADIUS_M = 25          # same radius as world.py's passes_seen (detect.PERSIST_M)
PAIR_M = 60            # offset estimate: nearest neighbours closer than this
MIN_FINDS, MIN_PAIRS = 3, 20   # fewer finds or pairs than this: offset left at 0
BURST_GAP_DAYS = 30    # same rule as finds-timeline.js layout()'s gap marker
SHORE_PX = 24          # land excludes 60 m (24 px on the 2.5 m grid) around mapped water
FLAG_DB = 0.0          # sea at least as bright as land: the detector loses ship-like returns in the clutter
BRIDGE_M = 100         # the deck's bright stripes reach ~100 m at 11-23 degrees incidence (docs/FINDS-TIMELINE.md)
ZONES = {'oban': {'os_tile': 'NM', 'bridge': 'Connel Bridge'}}
OS_API = 'https://api.os.uk/downloads/v1/products/OpenMapLocal'
UA = 'swath-observatory/1.0 (research; ship-detection)'


def xy(d, lat0):
    """Equirectangular metres, the formula world.persistence uses."""
    return d['lon'] * 111320 * math.cos(math.radians(lat0)), d['lat'] * 110570


def offsets(passes, min_score, lat0):
    """Per image: median (east, north) offset of its finds at min_score or above from the nearest such find within
    PAIR_M in each other image; (0, 0) where fewer than MIN_FINDS finds or MIN_PAIRS pairs support it."""
    pts = [[xy(d, lat0) for d in p['detections'] if d['score'] >= min_score] for p in passes]
    out = []
    for a, mine in enumerate(pts):
        vec, used = [], set()
        for b, other in enumerate(pts):
            if b == a or not other: continue
            for n, (x, y) in enumerate(mine):
                dx, dy = min(((x - x2, y - y2) for x2, y2 in other), key=lambda v: math.hypot(*v))
                if math.hypot(dx, dy) <= PAIR_M: vec.append((dx, dy)); used.add(n)
        ok = len(used) >= MIN_FINDS and len(vec) >= MIN_PAIRS
        out.append([round(float(np.median([v[i] for v in vec])), 1) if ok else 0.0 for i in (0, 1)])
    return out


def when(t):
    return datetime.fromisoformat(t.replace('Z', '+00:00'))


def bursts_of(datetimes):
    out, b = [], 0
    for k, t in enumerate(datetimes):
        if k and (when(t) - when(datetimes[k - 1])).total_seconds() / 86400 > BURST_GAP_DAYS: b += 1
        out.append(b)
    return out


def status(passes, keep, bursts, shift, lat0):
    """Per detection outside the zones: (status, earlier images of the same burst with a detection outside the zones
    within RADIUS_M), on positions with each image's offset removed. Zone finds: (None, 0)."""
    pos = [[(x - shift[k][0], y - shift[k][1]) for x, y in (xy(d, lat0) for d in p['detections'])] for k, p in enumerate(passes)]
    kept = [[q for q, ok in zip(pos[k], keep[k]) if ok] for k in range(len(passes))]
    out = []
    for k in range(len(passes)):
        earlier = [kept[j] for j in range(k) if bursts[j] == bursts[k]]
        row = []
        for (x, y), ok in zip(pos[k], keep[k]):
            seen = sum(any(math.hypot(x - x2, y - y2) <= RADIUS_M for x2, y2 in q) for q in earlier) if ok else 0
            row.append((None if not earlier or not ok else 'seen' if seen else 'new', seen))
        out.append(row)
    return out


def geometry(item):
    p = item['properties']
    return {'id': item['id'], 'satellite': p['platform'], 'orbit': p['sat:orbit_state'], 'look': p['sar:observation_direction'],
            'incidence_deg': round(p['view:incidence_angle'], 1), 'mode': item['id'].rsplit('_', 1)[-1]}


def contrast_db(a, sea):
    """Median water amplitude over median land amplitude, in dB (GRD pixels are amplitudes: 20 log10)."""
    valid = np.isfinite(a)
    near = cv2.dilate(sea.astype('uint8'), np.ones((2 * SHORE_PX + 1, 2 * SHORE_PX + 1), np.uint8)).astype(bool)
    water, land = valid & sea, valid & ~near
    return round(20 * math.log10(float(np.median(a[water])) / float(np.median(a[land]))), 1)


# --- zones ------------------------------------------------------------------------------------
def curl(url):
    return subprocess.check_output(['curl', '-L', '--fail', '--silent', '--show-error', '--max-time', '300', '-A', UA, url])


def os_tile(tile):
    """The Foreshore layer and licence of one OS OpenMap - Local 100 km tile, downloaded once (md5 from the OS listing)."""
    d = CACHE / f'osoml_{tile.lower()}'; shp = d / f'{tile}_Foreshore.shp'
    if not shp.exists():
        item = next(x for x in json.loads(curl(f'{OS_API}/downloads?area={tile}')) if x['format'].startswith('ESRI'))
        blob = curl(item['url']); assert hashlib.md5(blob).hexdigest() == item['md5'], 'OS download corrupt'
        d.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            for n in z.namelist():
                if n.endswith('/licence.txt') or f'/{tile}_Foreshore.' in n: (d / Path(n).name).write_bytes(z.read(n))
        (d / 'version.txt').write_text(json.loads(curl(OS_API))['version'])
    return shp, (d / 'licence.txt').read_text(), (d / 'version.txt').read_text().strip()


def shp_polygons(path):
    """Polygon and PolygonZ records of an ESRI shapefile; outer rings run clockwise, holes anticlockwise."""
    b = path.read_bytes(); pos = 100; out = []
    while pos < len(b):
        n = struct.unpack('>i', b[pos + 4:pos + 8])[0] * 2; rec = b[pos + 8:pos + 8 + n]; pos += 8 + n
        if struct.unpack('<i', rec[:4])[0] not in (5, 15): continue
        parts, points = struct.unpack('<2i', rec[36:44]); idx = [*struct.unpack(f'<{parts}i', rec[44:44 + 4 * parts]), points]
        pts = np.frombuffer(rec[44 + 4 * parts:44 + 4 * parts + 16 * points], '<f8').reshape(-1, 2)
        rings = [LinearRing(pts[idx[j]:idx[j + 1]]) for j in range(parts)]
        outer = unary_union([Polygon(r).buffer(0) for r in rings if not r.is_ccw])
        holes = [Polygon(r).buffer(0) for r in rings if r.is_ccw]
        out.append(outer.difference(unary_union(holes)) if holes else outer)
    return unary_union(out)


def polygons(g):
    return [g] if isinstance(g, Polygon) else [q for x in getattr(g, 'geoms', []) for q in polygons(x)]


def published(geom):
    """Rounded to 6 decimals (~0.1 m), the precision the sidecar stores; membership is computed on this geometry."""
    return set_precision(geom, 1e-6)


def foreshore(tile, bounds):
    w, s, e, n = bounds; to_bng = Transformer.from_crs(4326, 27700, always_xy=True).transform
    to_ll = Transformer.from_crs(27700, 4326, always_xy=True).transform
    shp, licence, version = os_tile(tile)
    frame = box(*to_bng(w - 0.01, s - 0.01), *to_bng(e + 0.01, n + 0.01))
    g = transform(to_ll, shp_polygons(shp).intersection(frame)).intersection(box(w, s, e, n)).simplify(1e-5)
    return MultiPolygon(polygons(published(g))), licence, version


def bridge_lines(osm, title):
    ways = [e for e in osm['elements'] if e['type'] == 'way' and e.get('tags', {}).get('name') == title]
    return published(MultiLineString([[(p['lon'], p['lat']) for p in e['geometry']] for e in ways]))


def metres(geom, lat0):
    kx = 111320 * math.cos(math.radians(lat0))
    return transform(lambda x, y, z=None: (x * kx, y * 110570), geom)


def inland_water(osm, bounds):
    """OpenStreetMap water areas (world.py's natural=water and waterway=riverbank) that touch no natural=coastline
    way, inside the box: lochs and ponds, not the sea."""
    tags = lambda e: e.get('tags', {})
    water = [e for e in osm['elements'] if tags(e).get('natural') == 'water' or tags(e).get('waterway') == 'riverbank']
    assert all(e['type'] == 'way' and e['geometry'][0] == e['geometry'][-1] for e in water), 'only closed ways are handled'
    coast = unary_union([LineString([(p['lon'], p['lat']) for p in e['geometry']]) for e in osm['elements'] if tags(e).get('natural') == 'coastline'])
    polys = [Polygon([(p['lon'], p['lat']) for p in e['geometry']]).buffer(0) for e in water]
    g = unary_union([q for q in polys if not q.intersects(coast)]).intersection(box(*bounds))
    return MultiPolygon(polygons(published(g)))


def zone_of(d, shift, fore, inland, bridge_m, lat0):
    """'bridge', 'foreshore', 'inland' or None for a find at its position less its image's offset."""
    x, y = xy(d, lat0); x, y = x - shift[0], y - shift[1]
    if Point(x, y).distance(bridge_m) <= BRIDGE_M: return 'bridge'
    at = Point(x / (111320 * math.cos(math.radians(lat0))), y / 110570)
    if fore.covers(at): return 'foreshore'
    if inland.covers(at): return 'inland'
    return None


def km2(mask):
    return round(float(mask.sum()) * 2.5 * 2.5 / 1e6, 2)


def build(place):
    rel = f'data/ships/{place}-ships.json'; ships = json.loads((DATA.parent / rel).read_text())
    work = WORK / place; scenes = json.loads((work / 'scenes.json').read_text()); grid = json.loads((work / 'grid.json').read_text())
    items = {it['id']: it for s in scenes for it in s['items']}
    cached = {p['datetime']: k for k, p in enumerate(grid['passes'])}   # world.py's pass<k>.npy, excluded images included
    assert all(p['datetime'] in cached for p in ships['passes']), 'cache and published file differ: rerun world.py'
    sea = np.load(work / 'sea.npy'); lat0 = grid['lat0']; T = Affine(*grid['transform'])
    cfg = ZONES[place]; fore, licence, version = foreshore(cfg['os_tile'], ships['preview_bounds'])
    osm = json.loads((work / 'osm.json').read_text()); lines = bridge_lines(osm, cfg['bridge']); near_bridge = metres(lines, lat0)
    inland = inland_water(osm, ships['preview_bounds']); assert inland.intersection(fore).area == 0, 'inland water overlaps the foreshore'
    shift = offsets(ships['passes'], ships['default_score'], lat0)
    zones = [[zone_of(d, shift[k], fore, inland, near_bridge, lat0) for d in p['detections']] for k, p in enumerate(ships['passes'])]
    keep = [[z is None for z in row] for row in zones]
    times = [p['datetime'] for p in ships['passes']]; bursts = bursts_of(times); marks = status(ships['passes'], keep, bursts, shift, lat0)
    # zone areas inside the water mask, on world.py's grid (EPSG:3857, 2.5 m ground pixels)
    to3857 = Transformer.from_crs(4326, 3857, always_xy=True).transform; kx = 111320 * math.cos(math.radians(lat0))
    band = transform(lambda x, y, z=None: (x / kx, y / 110570), near_bridge.buffer(BRIDGE_M))
    raster = lambda g: rasterize([(transform(to3857, g), 1)], out_shape=sea.shape, transform=T, fill=0, dtype='uint8').astype(bool) if not g.is_empty else np.zeros(sea.shape, bool)
    in_bridge = raster(band) & sea; in_fore = raster(fore) & sea & ~in_bridge; in_inland = raster(inland) & sea & ~in_bridge & ~in_fore
    passes = []
    for k, p in enumerate(ships['passes']):
        products = [geometry(items[pr['id']]) for pr in p['products']]
        db = contrast_db(np.load(work / f"pass{cached[p['datetime']]}.npy"), sea)
        passes.append({'datetime': p['datetime'], 'burst': bursts[k], 'products': products,
                       'mixed_geometry': len({(g['orbit'], g['look']) for g in products}) > 1,
                       'water_minus_land_db': db, 'sea_bright': db >= FLAG_DB, 'offset_m': shift[k],
                       'detections': [{'i': i, 'status': s, 'seen_before': n, **({'zone': zones[k][i]} if zones[k][i] else {})}
                                      for i, (s, n) in enumerate(marks[k])]})
    span = [{'first': times[bursts.index(b)], 'last': times[len(bursts) - 1 - bursts[::-1].index(b)], 'images': bursts.count(b)} for b in sorted(set(bursts))]
    attribution = next(l for l in licence.splitlines() if l.startswith('Contains'))
    return {'schema_version': 1, 'site': place, 'based_on': {'file': rel, 'generated_at': ships['generated_at']},
            'method': {'match_radius_m': RADIUS_M, 'match_scores': f"any score at or above {ships['min_score']}",
                       'burst_gap_days': BURST_GAP_DAYS, 'distance': 'equirectangular, as world.py persistence',
                       'offset': {'scores_at_or_above': ships['default_score'], 'pair_within_m': PAIR_M, 'min_finds': MIN_FINDS, 'min_pairs': MIN_PAIRS,
                                  'rule': "median (east, north) metres of each find's offset from the nearest find in every other image (find minus nearest); subtracted before zoning and matching"},
                       'zones': 'on positions less offset_m: bridge when no more than within_m from the bridge lines, else foreshore when inside the foreshore polygons, else inland when inside the inland polygons; finds in a zone are neither compared nor compared with',
                       'contrast': f'20 log10(median water / median land) on the 2.5 m grid; land excludes {SHORE_PX * 2.5:g} m around mapped water',
                       'sea_bright_at_db': FLAG_DB},
            'water_km2': {'mapped': km2(sea), 'foreshore': km2(in_fore), 'bridge': km2(in_bridge), 'inland': km2(in_inland),
                          'compared': km2(sea & ~in_fore & ~in_bridge & ~in_inland)},
            'zones': {'foreshore': {'title': f'OS OpenMap - Local {version}, Foreshore, tile {cfg["os_tile"]}', 'geometry': mapping(fore)},
                      'bridge': {'title': cfg['bridge'], 'within_m': BRIDGE_M, 'geometry': mapping(lines)},
                      'inland': {'title': 'OpenStreetMap water areas that touch no coastline', 'geometry': mapping(inland)}},
            'sources': [{'title': f'OS OpenMap - Local {version} (Foreshore)', 'url': 'https://osdatahub.os.uk/downloads/open/OpenMapLocal',
                         'license': 'Open Government Licence v3.0', 'attribution': attribution},
                        {'title': 'OpenStreetMap', 'url': 'https://www.openstreetmap.org/copyright', 'license': 'ODbL 1.0',
                         'attribution': '© OpenStreetMap contributors'}],
            'bursts': span, 'passes': passes,
            'limitations': [
                "'New' means nothing was detected within 25 m in an earlier image of the same burst. It does not show that a vessel arrived: an earlier image may have missed it, and a boat swinging on a mooring can move more than 25 m.",
                'Positions are compared after removing each image\'s median offset from the other images (offset_m), estimated from the finds themselves.',
                'The first image of each burst has nothing earlier to compare with, so none of its finds is new or seen.',
                f"The mapped water includes {km2(in_fore)} km² of foreshore, ground the tide uncovers; exposed flats can be marked as vessels. The tide height of each image is not known: finds there are counted in every image but never compared, so never new.",
                f"Bright stripes from {cfg['bridge']} reach about {BRIDGE_M} m across the water at low incidence. Finds within {BRIDGE_M} m of it are counted but never compared.",
                f"The mapped water includes {km2(in_inland)} km² of inland lochs and ponds, where vessels are unlikely; finds there are counted in every image but never compared, so never new.",
                'Counts from different orbits, look sides and incidence angles are not strictly comparable.',
                'Where the sea is at least as bright as land (wind, low incidence), ship-like returns are lost in the clutter and counts are unreliable.',
                'Nothing is observed between images, and nothing at all in the 23 months between the bursts.']}


def summary(doc, ships):
    """Every figure docs/FINDS-TIMELINE.md quotes."""
    t = ships['default_score']; P = ships['passes']; D = doc['passes']; total = len(P)
    hi = lambda k, e: P[k]['detections'][e['i']]['score'] >= t
    counts = [sum(hi(k, e) for e in p['detections']) for k, p in enumerate(D)]
    print('images', total, 'bursts', [(b['first'][:16], b['last'][:16], b['images']) for b in doc['bursts']])
    print('water km2', doc['water_km2'])
    for z in ('foreshore', 'bridge', 'inland'):
        at = [(k, e) for k, p in enumerate(D) for e in p['detections'] if e.get('zone') == z]
        print(f'zone {z}: finds at >={t}', sum(hi(k, e) for k, e in at), 'at any score', len(at),
              'images', len({k for k, e in at if hi(k, e)}))
        if z == 'inland': print('  inland at >=', t, [(D[k]['datetime'][:16], e['i'], P[k]['detections'][e['i']]['score'], D[k]['sea_bright']) for k, e in at if hi(k, e)])
    print('finds at', t, sum(counts), 'at any score', sum(len(p['detections']) for p in D))
    for b in range(len(doc['bursts'])):
        st = [(e['status'], hi(k, e)) for k, p in enumerate(D) if p['burst'] == b for e in p['detections']]
        print(f'burst {b} at >={t}: new', sum(s == 'new' and h for s, h in st), 'seen', sum(s == 'seen' and h for s, h in st),
              'first image', sum(h for k, p in enumerate(D) if p['burst'] == b and k == min(j for j, q in enumerate(D) if q['burst'] == b) for e in p['detections'] for h in [hi(k, e)]),
              '| new at any score', sum(s == 'new' for s, h in st))
    new = [sum(e['status'] == 'new' and hi(k, e) for e in p['detections']) for k, p in enumerate(D)]
    print('new per image at', t, new)
    # the same rule without the zones, and without the offsets, for the comparisons docs/FINDS-TIMELINE.md quotes
    lat0 = sum(ships['preview_bounds'][1::2]) / 2; bursts = [p['burst'] for p in D]; shift = [p['offset_m'] for p in D]
    keep = [[not e.get('zone') for e in p['detections']] for p in D]
    new_at = lambda marks: [sum(m == 'new' and P[k]['detections'][i]['score'] >= t for i, (m, _) in enumerate(row)) for k, row in enumerate(marks)]
    no_zones = new_at(status(P, [[True] * len(p['detections']) for p in P], bursts, shift, lat0))
    no_offsets = new_at(status(P, keep, bursts, [[0.0, 0.0]] * len(P), lat0))
    k = max(range(total), key=lambda j: math.hypot(*D[j]['offset_m']))
    print(f'new at >={t} without zones by burst', [sum(n for n, p in zip(no_zones, D) if p['burst'] == b) for b in range(len(doc['bursts']))],
          '| all images without offsets', sum(no_offsets), 'with', sum(new),
          f"| {D[k]['datetime'][:16]} without offsets", no_offsets[k], 'with', new[k], 'of', sum(hi(k, e) and not e.get('zone') for e in D[k]['detections']), 'outside the zones')
    groups = {}
    for k, p in enumerate(D):
        g = 'Two looks combined' if p['mixed_geometry'] else f"{p['products'][0]['orbit']}, {p['products'][0]['look']}"
        x = groups.setdefault(g, {'n': 0, 'inc': [], 'c': []}); x['n'] += 1; x['inc'] += [q['incidence_deg'] for q in p['products']]; x['c'].append(counts[k])
    for g, x in sorted(groups.items(), key=lambda kv: -kv[1]['n']):
        print('geometry', g, x['n'], f"{round(min(x['inc']))}-{round(max(x['inc']))}", 'median', statistics.median(x['c']))
    print('sea bright', [(p['datetime'][:16], p['water_minus_land_db'], counts[k]) for k, p in enumerate(D) if p['sea_bright']])
    dbs = [p['water_minus_land_db'] for p in D]; print('contrast range', min(dbs), max(dbs))
    for b in range(len(doc['bursts'])):
        c = [counts[k] for k, p in enumerate(D) if p['burst'] == b]; u = [counts[k] for k, p in enumerate(D) if p['burst'] == b and not p['sea_bright']]
        q = np.percentile(u, [25, 75]).tolist()
        print(f'burst {b} counts median', statistics.median(c), 'range', min(c), max(c), '| unflagged median', statistics.median(u), 'n', len(u), 'IQR (linear)', q,
              'satellites', sorted({g['satellite'] for p in D if p['burst'] == b for g in p['products']}),
              'modes', sorted({g['mode'] for p in D if p['burst'] == b for g in p['products']}))
    off = [math.hypot(*p['offset_m']) for p in D]; got = [o for o in off if o > 0]
    print('offsets: images with one', len(got), 'median over those', round(statistics.median(got), 1), 'at >=10 m', sum(o >= 10 for o in got),
          'largest', round(max(got), 1), D[off.index(max(got))]['datetime'][:16], D[off.index(max(got))]['products'][0]['satellite'])
    dashed = sum(P[k]['detections'][e['i']]['passes_seen'] >= 3 and hi(k, e) for k, p in enumerate(D) for e in p['detections'])
    print(f'dashed at >={t} (core rule, passes_seen >= 3; the enricher adds none)', dashed,
          '| amber (zone)', sum(bool(e.get('zone')) and hi(k, e) for k, p in enumerate(D) for e in p['detections']))
    print('new with passes_seen >= 3', sum(e['status'] == 'new' and hi(k, e) and P[k]['detections'][e['i']]['passes_seen'] >= 3 for k, p in enumerate(D) for e in p['detections']))
    # world.persistence's passes_seen on positions with each image's offset removed (same 25 m, same >= default score):
    # how often the raw count the row and the dashed ring use differs, for the core request in docs/FINDS-TIMELINE.md.
    lat0 = sum(ships['preview_bounds'][1::2]) / 2
    pts = [(k, x - D[k]['offset_m'][0], y - D[k]['offset_m'][1], d) for k, p in enumerate(P) for d in p['detections'] for x, y in [xy(d, lat0)]]
    fixed = [(k, d, len({m for m, x2, y2, d2 in pts if d2['score'] >= t and math.hypot(x - x2, y - y2) <= RADIUS_M} | {k}))
             for k, x, y, d in pts if d['score'] >= t]
    cross = [(P[k]['datetime'][:16], P[k]['detections'].index(d), d['passes_seen'], n) for k, d, n in fixed if (n >= 3) != (d['passes_seen'] >= 3)]
    print(f'passes_seen at >={t} with offsets removed: differs on', sum(n != d['passes_seen'] for _, d, n in fixed), 'of', len(fixed),
          '| changes dashed or solid on', len(cross), '(image, i, raw, corrected):', cross)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--place', default='oban'); args = ap.parse_args()
    doc = build(args.place)
    out = DATA / f'finds/ships/timeline/{args.place}.json'; out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(doc, separators=(',', ':')))
    print('wrote', out.relative_to(ROOT), f'{out.stat().st_size / 1024:.0f} KB'); summary(doc, json.loads((DATA / f'ships/{args.place}-ships.json').read_text()))
