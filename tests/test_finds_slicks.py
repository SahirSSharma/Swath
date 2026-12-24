"""Slicks kind (docs/FINDS-SLICKS.md): honesty, open water only, sea readability, the documented score, outline geometry
and the outside check.

The generic Finds invariants are in tests/test_finds.py; these are the slick-specific ones. The 200 m rule is measured
from each published outline to the mapped shore and structures in test_finds_slicks_mapped.json (written by
scripts/slicks/publish.py), not taken from the file's own shore_m. The mutation test at the end shows each check
rejecting the wrong data it exists for.
"""
import copy
import json
import math
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

SRC = Path(__file__).resolve().parents[1] / 'src/swath_observatory'
KIND = SRC / 'data/finds/slicks'
INDEX = json.loads((KIND / 'index.json').read_text()) if (KIND / 'index.json').exists() else None
PLACES = {s['id']: json.loads((SRC / s['data']).read_text()) for s in INDEX['sites']} if INDEX else {}
MAPPED = json.loads((Path(__file__).with_name('test_finds_slicks_mapped.json')).read_text())
# Word stems that would name a cause, a source or a verdict, or call anything "dark" ("darker" too): no published word may
# start with one. "rig" is matched as a whole word only (it starts "right"). "oil" may appear only in the honesty sentence
# ("not an identified oil slick") and in the outside check, whose classes are oil and not oil.
FORBIDDEN_STEMS = ('dark', 'spill', 'leak', 'pipeline', 'platform', 'pollut', 'discharg', 'culprit', 'operator', 'confirm', 'tanker')
FORBIDDEN_WORDS = ('rig', 'rigs')
# ERA5's licence terms, as the CDS catalogue entry states them (docs/FINDS-SLICKS.md, Sources): the Copernicus disclaimer and
# the catalogue citation with its DOI.
ERA5_CREDIT = ('Neither the European Commission nor ECMWF is responsible for any use that may be made of the Copernicus information '
               'or data it contains.', 'ERA5 hourly data on single levels from 1940 to present', 'DOI: 10.24381/cds.adbb2d47')
WEATHER = SRC.parents[1] / 'work/slicks/weather'
FORBIDDEN_KEYS = {'mmsi', 'imo', 'callsign', 'call_sign', 'shipname', 'ship_name', 'vessel_name', 'operator', 'name'}


def walk(value, key=None, path=()):
    yield key, value, path
    if isinstance(value, dict):
        for k, v in value.items(): yield from walk(v, k, path + (k,))
    elif isinstance(value, list):
        for i, v in enumerate(value): yield from walk(v, None, path + (i,))


def words(text):
    for ch in '-,.;:()"\'': text = text.replace(ch, ' ')
    return text.lower().split()


def metres(outline, lat0):
    kx = 111320 * math.cos(math.radians(lat0))
    return [(x * kx, y * 110570) for x, y in outline]


def mercator_m(points, lat0):
    """lon, lat to EPSG:3857 scaled to ground metres at lat0: the metric scripts/slicks/common.py mapped_m measures in."""
    p = np.radians(np.asarray(points, 'float64').reshape(-1, 2)); k = 6378137.0 * math.cos(math.radians(lat0))
    return np.stack([p[:, 0] * k, np.log(np.tan(np.pi / 4 + p[:, 1] / 2)) * k], 1)


def to_segments(p, a, b):
    """Distance from each point p to each segment a-b: (len(p), len(a))."""
    ab = b - a; t = (((p[:, None] - a[None]) * ab[None]).sum(-1) / np.maximum((ab * ab).sum(-1), 1e-12)[None]).clip(0, 1)
    return np.linalg.norm(p[:, None] - (a[None] + t[..., None] * ab[None]), axis=-1)


def crossing(a, b, c, d):
    """True where segment a[i]-b[i] properly crosses segment c[j]-d[j]."""
    def orient(p, q, r): return np.sign((q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0]))
    A, B, C, D = a[:, None], b[:, None], c[None], d[None]
    return ((orient(A, B, C) * orient(A, B, D)) < 0) & ((orient(C, D, A) * orient(C, D, B)) < 0)


def inside(ring, p):
    """Ray casting: True for each point p inside the polygon ring."""
    x0, y0 = ring[:, 0][None], ring[:, 1][None]; x1, y1 = np.roll(ring[:, 0], -1)[None], np.roll(ring[:, 1], -1)[None]
    x, y = p[:, :1], p[:, 1:]; dy = np.where(y1 == y0, 1e-12, y1 - y0)
    return (((y0 > y) != (y1 > y)) & (x < (x1 - x0) * (y - y0) / dy + x0)).sum(1) % 2 == 1


def overlaps(P, Q):
    """Two outlines (metres) share a point, as shapely's intersects in scripts/slicks/publish.py recurrence(): a vertex
    inside or on the other outline, or two edges crossing."""
    if (P.min(0) > Q.max(0)).any() or (Q.min(0) > P.max(0)).any(): return False
    if inside(Q, P).any() or inside(P, Q).any(): return True
    a, b, c, d = P, np.roll(P, -1, 0), Q, np.roll(Q, -1, 0)
    return bool(crossing(a, b, c, d).any() or min(to_segments(P, c, d).min(), to_segments(Q, a, b).min()) < 1e-6)


def mapped_distance_m(outline, mapped, lat0):
    """Ground metres from a patch (its outline polygon) to the nearest mapped line, point or area; 0 when one touches or
    lies inside, or the patch lies inside an area (a fish farm)."""
    ring = mercator_m(outline, lat0); a, b = ring, np.roll(ring, -1, 0)
    areas = [mercator_m(area, lat0) for area in mapped.get('areas', [])]
    if any(inside(area, ring).any() for area in areas): return 0.0
    lines = [mercator_m(line, lat0) for line in mapped['lines']] + areas
    c = np.concatenate([q[:-1] for q in lines]) if lines else np.empty((0, 2)); d = np.concatenate([q[1:] for q in lines]) if lines else np.empty((0, 2))
    pts = np.concatenate([c, d, mercator_m(mapped['points'], lat0) if mapped['points'] else np.empty((0, 2))])
    if not len(pts): return math.inf
    if inside(ring, pts).any() or (len(c) and crossing(a, b, c, d).any()): return 0.0
    return float(min(to_segments(pts, a, b).min(), to_segments(ring, c, d).min() if len(c) else math.inf))


def max_extent_m(outline, lat0):
    """Longest distance between two vertices of an outline, ground metres."""
    q = mercator_m(outline, lat0)
    return float(np.linalg.norm(q[:, None] - q[None], axis=-1).max())


def centroid_area(points):
    """Signed area of a polygon (shoelace)."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1])) / 2


def centroid(points):
    """Area centroid of a polygon (shoelace)."""
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]):
        c = x0 * y1 - x1 * y0; a += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c
    return cx / (3 * a), cy / (3 * a)


def is_simple(points):
    """True when no two non-adjacent edges of the ring cross or touch (a valid polygon outline)."""
    def orient(a, b, c): return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    def on(a, b, c): return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])
    def meet(a, b, c, d):
        o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
        if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0) and o1 and o2 and o3 and o4: return True
        return (o1 == 0 and on(a, b, c)) or (o2 == 0 and on(a, b, d)) or (o3 == 0 and on(c, d, a)) or (o4 == 0 and on(c, d, b))
    n = len(points); edges = [(points[i], points[(i + 1) % n]) for i in range(n)]
    return not any(meet(*edges[i], *edges[j]) for i in range(n) for j in range(i + 2, n) if not (i == 0 and j == n - 1))


@lru_cache(maxsize=None)
def nodata_and_frame(preview):
    """The preview's no-data pixels (alpha below half; a fully opaque WebP is stored without alpha)."""
    im = Image.open(SRC / preview)
    alpha = np.asarray(im)[..., 3] if im.mode == 'RGBA' else np.full(im.size[::-1], 255, 'uint8')
    return alpha < 128


def edge_distance_m(doc, pass_, d):
    """Ground metres from a patch outline to the image edge: the preview frame or its no-data pixels."""
    w, s, e, n = doc['preview_bounds']; nodata = nodata_and_frame(pass_['preview']); H, W = nodata.shape
    my = lambda lat: math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    px_m = (e - w) * 111320 * math.cos(math.radians(d['lat'])) / W
    ring = [((x - w) / (e - w) * W, (my(n) - my(y)) / (my(n) - my(s)) * H) for x, y in d['outline']]
    pts = np.array([(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
                    for a, b in zip(ring, ring[1:] + ring[:1]) for t in np.linspace(0, 1, 8, endpoint=False)])
    frame = min(pts[:, 0].min(), W - pts[:, 0].max(), pts[:, 1].min(), H - pts[:, 1].max())
    ys, xs = np.nonzero(nodata)
    gap = np.sqrt(((pts[:, None, 0] - xs[None] - 0.5) ** 2 + (pts[:, None, 1] - ys[None] - 0.5) ** 2).min()) if len(xs) else math.inf
    return min(frame, gap) * px_m


def terms(d):
    """The published score formula (scripts/slicks/common.py score_terms), recomputed from the published features."""
    clip = lambda v: min(1.0, max(0.0, v))
    return {'depth': clip((-d['contrast_db'] - 3) / 5), 'edges': clip((d['edge_db'] - 0.5) / 2.5),
            'elongation': clip((d['elongation'] - 1.5) / 4.5), 'size': clip(math.log10(max(d['area_km2'], 1e-6) / 0.02) / 2)}


def check_slicks(doc):
    method = doc['method']
    assert doc['kind'] == 'slicks' and doc['min_score'] == doc['default_score'] and abs(doc['min_score'] * 20 - round(doc['min_score'] * 20)) < 1e-9
    honesty = doc['limitations'][0]
    assert 'possible slick' in honesty and 'not an identified oil slick' in honesty and '-like' in honesty
    for credit in ('ICEYE', 'OpenStreetMap contributors', 'Weather data by Open-Meteo.com', 'Copernicus Climate Change Service information', *ERA5_CREDIT):
        assert credit in doc['attribution'], credit
    for key, value, path in walk(doc):
        assert str(key).lower() not in FORBIDDEN_KEYS, key
        if isinstance(value, str) and not value.startswith(('http', 'data/')) and key not in ('id', 'preview_sha256'):
            ws = words(value)
            assert not [x for x in ws if x.startswith(FORBIDDEN_STEMS) or x in FORBIDDEN_WORDS], value
            if 'oil' in ws: assert path == ('limitations', 0) or path[0] == 'evaluation', (path, value)
    # every image carries a readability flag; only readable images are shown, the rest are listed and never counted
    for p in doc['passes']:
        assert p['sea']['state'] == 'readable' and p['sea']['margin_db'] >= method['readable_margin_db']
    for p in doc['excluded_passes']:
        assert p['sea']['state'] in ('unreadable', 'unknown') and p['reason'] and 'detections' not in p
    # The card's "Sea above noise" and "Readable" columns: the margin is the water level above the mode's noise floor, and
    # the state follows from it (scripts/slicks/common.py readability); unknown has no margin.
    for p in doc['passes'] + doc['excluded_passes']:
        sea = p['sea']
        if sea['margin_db'] is None: assert sea['state'] in ('unknown', 'unreadable'), sea
        else:
            assert abs(sea['margin_db'] - (sea['water_db'] - sea['nesz_db'])) <= 0.051, ('margin is water above the noise floor', sea)
            assert (sea['state'] == 'readable') == (sea['margin_db'] >= method['readable_margin_db']), ('state follows the margin', sea)
    times = [p['datetime'] for p in doc['passes'] + doc['excluded_passes']]
    assert len(times) == len(set(times))
    w, s, e, n = doc['preview_bounds']; lat0 = (s + n) / 2
    mapped = MAPPED['places'][doc['id']]
    assert mapped['generated_at'] == doc['generated_at'], 'mapped features written with this place file'
    cell = doc['cell_m']
    for p in doc['passes']:
        assert [d['score'] for d in p['detections']] == sorted((d['score'] for d in p['detections']), reverse=True)
        for d in p['detections']:
            assert d['shore_m'] >= method['open_water_m'], 'open water only'
            # Measured, not reported: the outline is 200 m or more from every mapped shore and structure (features are
            # simplified within 2 m), and shore_m, the nearer of that and the sea mask's edge, is no larger.
            far = mapped_distance_m(d['outline'], mapped, lat0)
            assert far >= method['open_water_m'] - 3, ('mapped shore or structure within 200 m', round(far))
            assert d['shore_m'] <= far + 3, ('shore_m larger than the measured distance', d['shore_m'], round(far))
            # The outline follows the outer edges of the patch's cells (simplified within 0.8 cell, holes filled), so it is
            # the patch the row describes: its longest span is length_km (a 4-sigma length would overstate a straight
            # filament by about 15%) and it encloses area_km2. A ring through the edge cells' centres, half a cell inside,
            # spans 20-40 m less and encloses 73-87%.
            span = max_extent_m(d['outline'], lat0); length = d['length_km'] * 1000
            assert abs(span - length) <= 0.5 * cell + 6, ('length is the end-to-end extent', length, round(span))
            enclosed = abs(centroid_area(metres(d['outline'], d['lat']))) / 1e6
            assert 0.95 * d['area_km2'] <= enclosed <= 1.1 * d['area_km2'] + 0.0005, ('the outline encloses area_km2', d['area_km2'], enclosed)
            assert d['width_km'] <= d['length_km'] and d['area_km2'] <= (d['length_km'] + 0.005) * (d['width_km'] + 0.005)
            assert abs(d['extent_m'] - length) <= 6, 'extent_m is the same length in metres'
            assert d['area_km2'] >= method['min_area_km2'] and d['contrast_db'] <= method['threshold_db']
            assert d['low_wind'] == (d['wind_ms'] < method['low_wind_ms']) and d['rain'] == (d['rain_mm'] >= method['rain_mm'])
            assert len(d['outline']) >= 3 and all(w <= x <= e and s <= y <= n for x, y in d['outline'])
            ring = metres(d['outline'], d['lat'])
            assert is_simple(ring), 'outline crosses itself'
            cx, cy = centroid(ring); (x0, y0), = metres([[d['lon'], d['lat']]], d['lat'])
            assert math.hypot(cx - x0, cy - y0) <= doc['cell_m'], 'lon, lat is the centroid of the outline'
            # clipped: the patch reaches within 2 cells of the image edge; outlines follow the cells' outer edges and are
            # simplified within 0.8 cell, so a clipped patch is at most 4.5 cells from the edge and an unclipped one at
            # least 1.5 cells (docs/FINDS-SLICKS.md, step 5)
            gap = edge_distance_m(doc, p, d)
            assert gap <= 4.5 * doc['cell_m'] if d['clipped'] else gap >= 1.5 * doc['cell_m'], ('clipped', d['clipped'], gap)
            t = terms(d)
            assert all(abs(t[k] - d['terms'][k]) <= 0.01 for k in t), (t, d['terms'])
            assert abs(sum(t.values()) / 4 - d['score']) <= 0.01, 'score is the documented four-term mean'
    # passes_seen (the "Same spot N nights" badge and amber outline): how many shown images have a patch overlapping this
    # one, itself included, recomputed from the published outlines
    rings = [[mercator_m(d['outline'], lat0) for d in p['detections']] for p in doc['passes']]
    for n, p in enumerate(doc['passes']):
        for d, r in zip(p['detections'], rings[n]):
            seen = sum(1 for m, other in enumerate(rings) if m == n or any(overlaps(r, q) for q in other))
            assert d['passes_seen'] == seen, ('passes_seen is the overlap count', d['passes_seen'], seen)
    ev = doc['evaluation']
    assert ev and 'CC BY-SA 4.0' in ev['source']['credit'] and ev['source']['url'].startswith('https://doi.org/')
    for r in ev['rows']:
        assert 0 <= r['ci95'][0] <= r['auc'] <= r['ci95'][1] <= 1 and r['oil'] > 0 and r['other'] > 0


def era5(lon, lat, when):
    """scripts/slicks/common.py weather(), from its cache alone (never fetched here): ERA5 10 m wind on the nearest 0.25° cell,
    interpolated between the hours around the image, and the rain of the hour that holds it. None when not cached."""
    t = datetime.fromisoformat(when.replace('Z', '+00:00')).replace(tzinfo=None)
    glat, glon = round(lat * 4) / 4, round(lon * 4) / 4
    days = sorted({t.date().isoformat(), (t + timedelta(hours=1)).date().isoformat()})
    path = WEATHER / f'{glat:.2f}_{glon:.2f}_{days[0]}_{days[-1]}.json'
    if not path.exists(): return None
    h = json.loads(path.read_text())['hourly']; times = [datetime.fromisoformat(x) for x in h['time']]
    k = max(i for i, x in enumerate(times) if x <= t); f = (t - times[k]).total_seconds() / 3600
    wind = h['wind_speed_10m'][k] * (1 - f) + h['wind_speed_10m'][min(k + 1, len(times) - 1)] * f
    return round(wind, 1), h['precipitation'][min(k + 1 if f > 0 else k, len(times) - 1)]


def check_weather(doc):
    """The card's Wind and Rain columns and every patch's Low wind and Rain badges are the cached ERA5 values: each image's
    at the centre of its bounds (scripts/slicks/sites.py), each patch's at its own centroid."""
    w, s, e, n = doc['preview_bounds']
    for p in doc['passes'] + doc['excluded_passes']:
        at = [((w + e) / 2, (s + n) / 2, p)] + [(d['lon'], d['lat'], d) for d in p.get('detections', [])]
        for lon, lat, x in at:
            cached = era5(lon, lat, p['datetime'])
            assert cached is not None, ('not in the weather cache', p['datetime'], lon, lat)
            assert (x['wind_ms'], x['rain_mm']) == cached, ('wind and rain are the ERA5 values', p['datetime'], (x['wind_ms'], x['rain_mm']), cached)


@pytest.mark.parametrize('place', sorted(PLACES))
def test_wind_and_rain_are_the_cached_era5_values(place):
    if not WEATHER.is_dir(): pytest.skip('needs the private weather cache written by scripts/slicks (work/slicks/weather)')
    doc = PLACES[place]; check_weather(doc)
    for mutate in (lambda d: d['passes'][0].update(wind_ms=d['passes'][0]['wind_ms'] + 3),
                   lambda d: d['excluded_passes'][0].update(rain_mm=2.0),
                   lambda d: next(x for q in d['passes'] for x in q['detections']).update(wind_ms=1.0)):
        bad = copy.deepcopy(doc); mutate(bad)
        with pytest.raises(AssertionError, match='ERA5 values'): check_weather(bad)


def test_index_lists_the_reviewed_places():
    # Breton Sound (archive DJ0X82) is left out: its patch lies within 200 m of a mapped feature (docs/FINDS-SLICKS.md).
    assert INDEX and INDEX['kind'] == 'slicks' and set(PLACES) == {'tenerife'}
    assert INDEX['featured'] == 'tenerife'
    for site in INDEX['sites']:
        doc = PLACES[site['id']]
        assert site['most'] == max(sum(d['score'] >= doc['default_score'] for d in p['detections']) for p in doc['passes']) >= 1


@pytest.mark.parametrize('place', sorted(PLACES))
def test_every_place_is_honest_open_water_and_readable(place):
    check_slicks(PLACES[place])


def test_tenerife_lists_its_unreadable_nights_instead_of_showing_them_empty():
    ten = PLACES['tenerife']
    assert len(ten['passes']) + len(ten['excluded_passes']) == 19
    assert {p['datetime'][:10] for p in ten['excluded_passes']} == {'2026-02-17', '2026-02-18', '2026-02-23', '2026-02-24'}


def test_tenerife_keeps_the_reviewed_filaments():
    """The hand review kept Tenerife for one-night open-water filaments: 22 Feb 1.9 km long, 20 Feb 760 m; the review
    record quotes the published lengths."""
    ten = PLACES['tenerife']
    longest = {p['datetime'][:10]: max(d['length_km'] for d in p['detections']) for p in ten['passes'] if p['detections']}
    assert longest == {'2026-02-20': pytest.approx(0.76, abs=0.02), '2026-02-22': pytest.approx(1.9, abs=0.02)}
    assert f"22 Feb, {longest['2026-02-22']:.1f} km long; 20 Feb, {round(longest['2026-02-20'] * 1000, -1):.0f} m" in ten['review']


def shift_east(d, metres):
    k = metres / (111320 * math.cos(math.radians(d['lat'])))
    d.update(lon=d['lon'] + k, outline=[[x + k, y] for x, y in d['outline']])


def inset(d, metres):
    """Shrink the outline towards its centroid by about `metres` along its longest span (the old ring through the edge
    cells' centres sat half a 20 m cell inside the patch)."""
    k = 1 - 2 * metres / (d['length_km'] * 1000)
    d.update(outline=[[d['lon'] + (x - d['lon']) * k, d['lat'] + (y - d['lat']) * k] for x, y in d['outline']])


def move_to(d, lon, lat):
    dx, dy = lon - d['lon'], lat - d['lat']
    d.update(lon=lon, lat=lat, outline=[[x + dx, y + dy] for x, y in d['outline']])


def farm_centre(place):
    """A mapped fish farm's mean vertex inside the place's frame (the fixture's areas)."""
    w, s, e, n = PLACES[place]['preview_bounds']
    return next((sum(x for x, _ in a) / len(a), sum(y for _, y in a) / len(a)) for a in MAPPED['places'][place]['areas']
                if w < sum(x for x, _ in a) / len(a) < e and s < sum(y for _, y in a) / len(a) < n)


def test_checks_reject_wrong_data():
    good = PLACES['tenerife']; check_slicks(good)
    p = next(i for i, x in enumerate(good['passes']) if x['detections'])
    feb22 = next(i for i, x in enumerate(good['passes']) if x['datetime'].startswith('2026-02-22'))
    feb20 = next(i for i, x in enumerate(good['passes']) if x['datetime'].startswith('2026-02-20'))
    for mutate in (
        lambda d: d['limitations'].__setitem__(0, 'Each outline is a patch of sea.'),                       # honesty sentence gone
        lambda d: d['passes'][p]['detections'][0].update(shore_m=150),                                      # inside the 200 m band
        lambda d: d['passes'][p]['detections'][0].update(vessel_name='X'),                                  # an identity key
        lambda d: d['passes'][p]['detections'][0].update(score=0.99),                                       # score not the formula
        lambda d: d['passes'][p]['detections'][0].update(low_wind=not d['passes'][p]['detections'][0]['low_wind']),
        lambda d: d['passes'][p]['sea'].update(state='unreadable'),                                          # unreadable shown as an image
        lambda d: d['excluded_passes'][0].update(detections=[]),                                            # unreadable counted as zero
        lambda d: d.update(blurb=d['blurb'] + ' A dark patch.'),                                            # "dark"
        lambda d: d['limitations'].__setitem__(3, 'Darker water.'),                                         # "darker"
        lambda d: d.update(blurb='Oil here.'),                                                               # "oil" outside the honesty sentence
        lambda d: d.update(attribution='ICEYE'),                                                             # weather credit missing
        lambda d: d.update(attribution=d['attribution'].split(' Contains modified Copernicus')[0]),         # ERA5 credit missing
        lambda d: d.update(attribution=d['attribution'].replace(' Neither the European', ' The European')),  # ERA5 disclaimer missing
        lambda d: d.update(attribution=d['attribution'].split(' Copernicus Climate Change Service, Climate Data Store')[0]),  # no citation
        lambda d: d['excluded_passes'][0]['sea'].update(margin_db=9.9),                                     # unreadable with a readable margin
        lambda d: d['passes'][p]['sea'].update(margin_db=d['passes'][p]['sea']['margin_db'] + 3),           # a margin the levels do not give
        lambda d: d['passes'][p]['detections'][0].update(lon=d['preview_bounds'][0] + 1e-4),                # centroid off its outline
        lambda d: d['passes'][p]['detections'][0].update(clipped=not d['passes'][p]['detections'][0]['clipped']),
        lambda d: next(x for q in d['passes'] for x in q['detections'] if x['clipped']).update(clipped=False),
        lambda d: d['passes'][p]['detections'][0]['outline'].__setitem__(slice(0, 3), d['passes'][p]['detections'][0]['outline'][2::-1]),  # a fold
    ):
        bad = copy.deepcopy(good); mutate(bad)
        with pytest.raises(AssertionError): check_slicks(bad)
    # each of these is caught by the check written for it
    for mutate, why in (
        (lambda d: shift_east(d['passes'][feb22]['detections'][0], 300), 'mapped shore or structure within 200 m'),  # onto the coast, shore_m kept
        (lambda d: move_to(d['passes'][feb20]['detections'][0], *farm_centre('tenerife')), 'mapped shore or structure within 200 m'),  # into a fish farm
        (lambda d: d['passes'][feb22]['detections'][0].update(shore_m=5000), 'shore_m larger than the measured distance'),
        (lambda d: d['passes'][feb20]['detections'][0].update(length_km=0.9), 'length is the end-to-end extent'),          # the old 4-sigma length
        (lambda d: inset(d['passes'][feb22]['detections'][0], 10), 'length is the end-to-end extent'),                    # a ring through the edge cells' centres
        (lambda d: d['passes'][feb22]['detections'][0].update(passes_seen=3), 'passes_seen is the overlap count'),        # a "Same spot" badge with no repeat
        (lambda d: d['passes'][feb20]['detections'].insert(0, copy.deepcopy(d['passes'][feb22]['detections'][0])),
         'passes_seen is the overlap count'),                                                                             # the same patch on two nights, still 1
    ):
        bad = copy.deepcopy(good); mutate(bad)
        with pytest.raises(AssertionError, match=why): check_slicks(bad)
