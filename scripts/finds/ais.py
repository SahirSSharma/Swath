"""AIS cross-check for the ship finds ("No AIS match"). Finds enricher B1; method, numbers and limits in docs/FINDS-AIS.md.

For each place with a private AIS cache, every published detection in data/ships/<site>-ships.json that lies in a tile
with AIS coverage gets one state:

  matched    an AIS vessel's hull centre, or the spot where the radar would show it if it is moving, is within the gate
             at the aperture time of the tile the detection lies in
  fixed      no vessel within the gate, but the detection is near the mapped shore, an islet or rock, a sea mark or AIS
             aid to navigation, a pier, platform or turbine, or a bridge, or near a detection in another image
  unmatched  neither
  (left out) the tile has no AIS coverage, or a vessel whose position at that time is uncertain could be there

AIS vessels on searched water (the detector's water mask, inside a covered tile) are counted per length band, with
how many of them a detection matched. The output, data/finds/ships/ais/<site>.json, is identity-free: MMSIs only group
reports into tracks here and are never written, and no vessel position is published.

Inputs, none in git: work/finds/ais/<site>-<date>.csv (private cache made by work/finds/ais/extract_ais.py),
work/finds/ais/grd/<product>.json (ICEYE GRD metadata) and work/finds/ais/osm-fixed-<site>.json (Overpass), both
fetched here when missing, and world.py's work/ships/sites/<site>/ (grid, water mask, per-tile rasters).

  .venv-ml/bin/python scripts/finds/ais.py [--site oresund] [--refresh-osm]
"""
from __future__ import annotations
import argparse, bisect, csv, json, math, subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / 'work/finds/ais'
SITES_WORK = ROOT / 'work/ships/sites'
DATA = ROOT / 'src/swath_observatory/data'
OUT = DATA / 'finds/ships/ais'

SOURCES = {
    'dma': {'title': 'Danish Maritime Authority, historical AIS data', 'credit': 'Danish Maritime Authority',
            'url': 'https://www.dma.dk/safety-at-sea/navigational-information/ais-data',
            'terms_url': 'https://www.dma.dk/safety-at-sea/navigational-information/ais-data/ais-data-management-policy-',
            'license': 'Free access under the Danish act on the re-use of public sector information (act no. 596 of 24 June '
                       '2005). Data must not be combined to identify persons; DMA does not guarantee its correctness. '
                       'Used here only for identity-free labels and counts.',
            'interpolate_s': 600, 'extrapolate_s': 300},
    'marinecadastre': {'title': 'NOAA Office for Coastal Management and BOEM, MarineCadastre.gov AIS (U.S. Coast Guard)',
                       'credit': 'NOAA and BOEM, MarineCadastre.gov',
                       'url': 'https://noaaocm.blob.core.windows.net/ais/csv2/csv2025/index.html',
                       'terms_url': 'https://coast.noaa.gov/data/marinecadastre/ais/faq.pdf',
                       'license': 'Generally considered public domain (U.S. Coast Guard NAIS, Level C historical data). Intended '
                                  'for coastal and ocean planning purposes only, not regulatory or enforcement use, and not '
                                  'for purposes other than those intended for the disclosure; no fee may be charged. Derived '
                                  'products may be released with the source cited. Used here, free of charge, only for '
                                  'identity-free labels and counts; no AIS report is redistributed.',
                       'interpolate_s': 900, 'extrapolate_s': 600},
}
SITES = {'oresund': 'dma', 'goldengate': 'marinecadastre'}

# Gate (metres) = BASE_M + LENGTH_K * max(AIS length, box extent) + SHIFT_K * predicted azimuth shift
#                 + DR_K * speed * dead-reckoned seconds.
# BASE_M covers the measured 5-25 m shoreline registration offsets, AIS GPS error and the 2.5 m grid; half the length
# or box covers a box centred on a wake or smear rather than on the hull.
BASE_M, LENGTH_K, DEFAULT_LENGTH_M, SHIFT_K, DR_K = 50, 0.5, 20, 0.25, 0.1
STATIONARY_KN, STATIONARY_S = 0.5, 900   # a vessel reporting under 0.5 kn keeps its position for up to 15 min,
HELD_M = 50                              # or for any gap between two such reports at most 50 m apart
EDGE_M = 500                             # a track that starts or ends this close to the cache area's edge left or entered it
UNCERTAIN_MIN_MS = 2.0                   # a vessel with no usable position could have moved this fast since its report
COURSE_KN = 1                            # with no heading, the course gives the hull direction at this speed or more
COVERAGE_VESSELS, COVERAGE_S = 5, 60     # coverage: >= 5 vessels reporting within 60 s of the tile time, in the cache area
FIXED_POINT_M, FIXED_AREA_M, REPEAT_M = 100, 150, 40
SMALL_ISLAND_KM2 = 1.0                   # closed coastline rings smaller than this count as islets
CONTROL_S = 600                          # chance-match control: AIS clock moved 10 minutes either way
KN = 0.514444
BANDS = [(0, 20, 'under 20 m'), (20, 50, '20-50 m'), (50, 100, '50-100 m'), (100, 200, '100-200 m'), (200, 1e9, '200 m and over')]
MARK_TYPES = ('buoy', 'beacon', 'light', 'pile', 'mooring', 'rock', 'wreck', 'obstruction', 'fog_signal', 'daymark', 'marine_farm')
STRUCTURE_TYPES = ('platform', 'landmark')   # seamark landmarks offshore are mostly wind turbines
WGS_A, WGS_E2 = 6378137.0, 6.69437999014e-3


def epoch(iso):
    return datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()


def length_band(length):
    if not length: return 'unknown'
    return next(label for lo, hi, label in BANDS if lo <= length < hi)


# --- AIS tracks -----------------------------------------------------------------------------------------------------
def num(s):
    return float(s) if s not in ('', None) else None


def load_ais(path):
    """Tracks of Class A/B vessels (reports sorted by time) and the positions of AIS aids to navigation.
    The MMSI only groups reports; the returned tracks carry no identity."""
    reports, statics, atons = {}, {}, set()
    for r in csv.DictReader(open(path)):
        if r['class'] == 'AtoN': atons.add((float(r['lon']), float(r['lat']))); continue
        if r['class'] not in ('A', 'B'): continue
        reports.setdefault(r['mmsi'], []).append((epoch(r['time_utc']), float(r['lat']), float(r['lon']), num(r['sog_kn']),
                                                  num(r['cog_deg']), num(r['heading_deg'])))
        st = statics.setdefault(r['mmsi'], {'class': r['class'], 'length': Counter(), 'dims': Counter()})
        if r['length_m']: st['length'][float(r['length_m'])] += 1
        if r['dim_a'] and r['dim_b']: st['dims'][(float(r['dim_a']), float(r['dim_b']))] += 1
    vessels = []
    for key in sorted(reports):
        rows, st = sorted(reports[key]), statics[key]
        vessels.append({'times': [x[0] for x in rows], 'rows': rows, 'class': st['class'],
                        'length': st['length'].most_common(1)[0][0] if st['length'] else None,
                        'dims': st['dims'].most_common(1)[0][0] if st['dims'] else None})
    return vessels, sorted(atons)


def position_at(v, t, interpolate_s, extrapolate_s):
    """{'lat', 'lon', 'sog', 'cog', 'heading', 'how', 'gap'} at time t: interpolated between the reports either side
    when they are at most interpolate_s apart, else dead-reckoned from the nearest report within extrapolate_s, else
    held for a stationary vessel (under 0.5 kn) within 15 min, else 'uncertain' at the nearest report."""
    times, rows = v['times'], v['rows']
    k = bisect.bisect_left(times, t)
    near = min(rows[max(0, k - 1):k + 1], key=lambda r: abs(r[0] - t))
    gap = abs(near[0] - t)
    out = {'sog': near[3], 'cog': near[4], 'heading': near[5], 'gap': gap}
    if 0 < k < len(rows):
        a, b = rows[k - 1], rows[k]
        if b[0] - a[0] <= interpolate_s:
            f = (t - a[0]) / (b[0] - a[0]) if b[0] > a[0] else 0
            return {**out, 'lat': a[1] + f * (b[1] - a[1]), 'lon': a[2] + f * (b[2] - a[2]), 'how': 'interpolated'}
        if all(r[3] is not None and r[3] < STATIONARY_KN for r in (a, b)) and \
                math.hypot((b[1] - a[1]) * 110570, (b[2] - a[2]) * 111320 * math.cos(math.radians(a[1]))) <= HELD_M:
            return {**out, 'lat': a[1], 'lon': a[2], 'how': 'stationary'}
    if k < len(rows) and rows[k][0] == t:
        return {**out, 'lat': rows[k][1], 'lon': rows[k][2], 'how': 'interpolated'}
    if gap <= extrapolate_s:
        lat, lon = near[1], near[2]
        if near[3] and near[4] is not None and near[3] > STATIONARY_KN:
            d = near[3] * KN * (t - near[0])
            lat += d * math.cos(math.radians(near[4])) / 110570
            lon += d * math.sin(math.radians(near[4])) / (111320 * math.cos(math.radians(lat)))
        return {**out, 'lat': lat, 'lon': lon, 'how': 'dead_reckoned'}
    if near[3] is not None and near[3] < STATIONARY_KN and gap <= STATIONARY_S:
        return {**out, 'lat': near[1], 'lon': near[2], 'how': 'stationary'}
    return {**out, 'lat': near[1], 'lon': near[2], 'how': 'uncertain'}


def hull_centre(lat, lon, dims, heading):
    """AIS positions are the GPS antenna's. Move along the hull by (A - B) / 2 when the bow and stern distances and a
    heading are known. The across-hull C/D shift is not applied: the DMA readme and ITU-R M.1371 disagree on which of C
    and D is port, and it is at most half the beam."""
    if not dims or heading is None: return lat, lon
    d = (dims[0] - dims[1]) / 2
    return (lat + d * math.cos(math.radians(heading)) / 110570,
            lon + d * math.sin(math.radians(heading)) / (111320 * math.cos(math.radians(lat))))


# --- radar geometry -------------------------------------------------------------------------------------------------
def ecef(lat, lon, h=0.0):
    p, l = math.radians(lat), math.radians(lon)
    n = WGS_A / math.sqrt(1 - WGS_E2 * math.sin(p) ** 2)
    return np.array([(n + h) * math.cos(p) * math.cos(l), (n + h) * math.cos(p) * math.sin(l), (n * (1 - WGS_E2) + h) * math.sin(p)])


def enu(lat, lon):
    p, l = math.radians(lat), math.radians(lon)
    return (np.array([-math.sin(l), math.cos(l), 0.0]),
            np.array([-math.sin(p) * math.cos(l), -math.sin(p) * math.sin(l), math.cos(p)]))


def orbit_at(states, t):
    """Satellite ECEF position and velocity at t, linear between the product's orbit states (about 0.2 s apart)."""
    ts = [epoch(s['time']) for s in states]
    k = min(max(1, bisect.bisect_left(ts, t)), len(ts) - 1); f = (t - ts[k - 1]) / (ts[k] - ts[k - 1])
    a, b = states[k - 1], states[k]
    return (np.array(a['position']) + f * (np.array(b['position']) - np.array(a['position'])),
            np.array(a['velocity']) + f * (np.array(b['velocity']) - np.array(a['velocity'])))


def azimuth_shift(lat, lon, h, v_east, v_north, sat_pos, sat_vel):
    """Where the radar shows a target moving at (v_east, v_north) m/s, as (east, north) metres from where it is.

    A SAR image places each return at the ground point whose range and range rate (Doppler) at the aperture centre
    match it. A moving target's own line-of-sight speed v_r adds to its range rate, so it appears at the point with the
    same range and a range rate off by v_r: about R / V_sat * v_r along the iso-range line (the azimuth direction,
    turned by the squint). Solved here exactly on the local tangent plane with two Newton steps."""
    p = ecef(lat, lon, h); e, n = enu(lat, lon)
    los = p - sat_pos; r0 = np.linalg.norm(los); u0 = los / r0
    rate = float(np.dot(v_east * e + v_north * n - sat_vel, u0))   # d(range)/dt of the moving target

    def f(x):
        q = p + x[0] * e + x[1] * n - sat_pos; r = np.linalg.norm(q)
        return np.array([r - r0, -np.dot(sat_vel, q / r) - rate])
    x = np.zeros(2)
    for _ in range(4):
        fx = f(x); jac = np.column_stack([(f(x + np.eye(2)[i]) - fx) for i in range(2)])
        x = x - np.linalg.solve(jac, fx)
    return float(x[0]), float(x[1])


def gate_m(length, extent, shift_m, how, sog_ms, gap):
    g = BASE_M + LENGTH_K * max(length or DEFAULT_LENGTH_M, extent) + SHIFT_K * shift_m
    return g + (DR_K * sog_ms * gap if how == 'dead_reckoned' else 0)


def assign(candidates):
    """One detection per vessel and one vessel per detection: candidate pairs (cost, distance, detection, vessel) are
    taken greedily from the lowest cost (distance / gate) up."""
    used_d, used_v, pairs = set(), set(), {}
    for cost, dist, d, v in sorted(candidates):
        if d in used_d or v in used_v: continue
        used_d.add(d); used_v.add(v); pairs[d] = (v, dist)
    return pairs


def pair_up(candidates, scores, at):
    """One-to-one pairs at any score, and among the finds scoring >= at only: a vessel counts as seen at that score when
    such a find is in its gate, even if a lower-scored find is nearer."""
    return assign(candidates), assign([c for c in candidates if scores[c[2]] >= at])


def best_per_pair(candidates):
    """The lowest-cost candidate for each (detection, vessel), the one assign() pairs: a detection in overlapping
    tiles is a candidate once per tile."""
    best = {}
    for c in candidates:
        key = (c[2], c[3])
        if key not in best or c[:2] < best[key][:2]: best[key] = c
    return best


def half_up(x):
    return math.floor(x + 0.5)


# --- fixed objects --------------------------------------------------------------------------------------------------
def overpass_fixed(bbox):
    w, s, e, n = bbox; bb = f'({s - 0.01},{w - 0.01},{n + 0.01},{e + 0.01})'
    q = ('[out:json][timeout:180];('
         f'node["seamark:type"]{bb};way["seamark:type"]{bb};'
         f'node["man_made"~"^(lighthouse|beacon|offshore_platform|pile|dolphin|mast|tower|windmill|mooring)$"]{bb};'
         f'way["man_made"~"^(offshore_platform|pile|dolphin|pier|breakwater|groyne)$"]{bb};'
         f'node["power"="generator"]{bb};node["mooring"]{bb};'
         f'node["natural"~"^(rock|bare_rock|stone|reef|shoal)$"]{bb};way["natural"~"^(rock|bare_rock|reef|shoal)$"]{bb};'
         f'node["place"="islet"]{bb};way["place"="islet"]{bb};relation["place"="islet"]{bb};'
         f'way["natural"="coastline"]{bb};way["bridge"]{bb};way["man_made"="bridge"]{bb};'
         ');out geom;')
    for endpoint in ('https://overpass-api.de/api/interpreter', 'https://maps.mail.ru/osm/tools/overpass/api/interpreter',
                     'https://overpass.private.coffee/api/interpreter', 'https://overpass.kumi.systems/api/interpreter'):
        cmd = ['curl', '-L', '--fail', '--silent', '--show-error', '--max-time', '180', '-A',
               'swath-observatory/1.0 (research; ship-detection)', endpoint, '--data-urlencode', f'data={q}']
        try: return json.loads(subprocess.check_output(cmd))
        except (subprocess.CalledProcessError, json.JSONDecodeError): continue
    raise SystemExit('No Overpass endpoint answered')


FIXED_KINDS = ('mark', 'structure', 'bridge', 'islet', 'shore')   # tie-break order


def fixed_objects(osm, atons, to_xy):
    """[(kind, shapely geometry in local metres, distance)] for every mapped object a detection should not be called
    unmatched near: sea marks and aids to navigation, turbines and platforms, bridges, islets and rocks, and the shore
    (rocks, reefs and boats moored close to shore cannot be told apart)."""
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import polygonize, unary_union
    out = [('mark', Point(to_xy(lon, lat)), FIXED_POINT_M) for lon, lat in atons]
    coast = [LineString([to_xy(p['lon'], p['lat']) for p in el['geometry']]) for el in osm['elements']
             if el['type'] == 'way' and el.get('tags', {}).get('natural') == 'coastline' and len(el['geometry']) > 1]
    out += [('shore', line, FIXED_AREA_M) for line in coast]
    out += [('islet', ring, FIXED_AREA_M) for ring in polygonize(unary_union(coast)) if ring.area < SMALL_ISLAND_KM2 * 1e6]
    for el in osm['elements']:
        t = el.get('tags', {}); sm = t.get('seamark:type', ''); mm = t.get('man_made', ''); nat = t.get('natural', '')
        if el['type'] == 'node':
            pt = Point(to_xy(el['lon'], el['lat']))
            if sm.startswith(MARK_TYPES) or mm in ('lighthouse', 'beacon', 'pile', 'dolphin', 'mooring', 'buoy') or t.get('mooring'):
                out.append(('mark', pt, FIXED_POINT_M))
            elif sm.startswith(STRUCTURE_TYPES) or mm in ('offshore_platform', 'windmill') or t.get('power') == 'generator':
                out.append(('structure', pt, FIXED_POINT_M))
            elif nat in ('rock', 'bare_rock', 'stone', 'reef', 'shoal') or t.get('place') == 'islet':
                out.append(('islet', pt, FIXED_AREA_M))
            continue
        lines = [el['geometry']] if el['type'] == 'way' else [m['geometry'] for m in el.get('members', []) if m.get('geometry')]
        for g in lines:
            xy = [to_xy(p['lon'], p['lat']) for p in g]
            if len(xy) < 2: continue
            shape = Polygon(xy) if len(xy) > 3 and xy[0] == xy[-1] else LineString(xy)
            if t.get('bridge') or mm == 'bridge':
                out.append(('bridge', LineString(xy), FIXED_AREA_M))
            elif t.get('place') == 'islet' or nat in ('rock', 'bare_rock', 'reef', 'shoal') or sm in ('rock', 'obstruction', 'wreck'):
                out.append(('islet', shape if shape.is_valid else LineString(xy), FIXED_AREA_M))
            elif mm in ('offshore_platform', 'pile', 'dolphin', 'pier', 'breakwater', 'groyne'):
                out.append(('structure', shape if shape.is_valid else LineString(xy), FIXED_POINT_M))
    return out


def near_fixed(xy, objects):
    from shapely.geometry import Point
    p = Point(xy)
    near = [(round(geom.distance(p)), FIXED_KINDS.index(kind), kind) for kind, geom, limit in objects if geom.distance(p) <= limit]
    return (min(near)[2], min(near)[0]) if near else None


# --- per-site cross-check -------------------------------------------------------------------------------------------
def grd_metadata(site, product_id):
    path = CACHE / 'grd' / f'{product_id}.json'
    if not path.exists():
        items = [it for p in json.loads((SITES_WORK / site / 'scenes.json').read_text()) for it in p['items']]
        href = next(it['assets']['grd-json']['href'] for it in items if it['id'] == product_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['curl', '-sSfL', '--max-time', '120', '-o', str(path), href], check=True)
    return json.loads(path.read_text())['properties']


class Frame:
    """world.py's north-up EPSG:3857 grid: lon/lat -> (row, col), and local metres around the site centre."""
    def __init__(self, grid):
        self.a, _, self.c, _, self.e, self.f = grid['transform']; self.w, self.h = grid['width'], grid['height']
        self.lat0 = grid['lat0']; self.lon0 = self.c + self.a * self.w / 2
        self.lon0 = math.degrees(self.lon0 / WGS_A); self.kx = 111320 * math.cos(math.radians(self.lat0))

    def pixel(self, lon, lat):
        x = WGS_A * math.radians(lon); y = WGS_A * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
        col, row = math.floor((x - self.c) / self.a), math.floor((y - self.f) / self.e)
        return (row, col) if 0 <= row < self.h and 0 <= col < self.w else None

    def xy(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * 110570)

    def lonlat(self, x, y):
        return self.lon0 + x / self.kx, self.lat0 + y / 110570


def one_sided(v, t):
    return v['times'][0] > t or v['times'][-1] < t


def edge_m(area, lon, lat):
    """Distance in metres from (lon, lat) to the nearest edge of the AIS cache area [w, s, e, n]."""
    w, s, e, n = area; k = 111320 * math.cos(math.radians(lat))
    return min((lon - w) * k, (e - lon) * k, (lat - s) * 110570, (n - lat) * 110570)


def cache_area(csv_path):
    manifest = json.loads((CACHE / 'manifest.json').read_text())
    return next(o['margin_bbox'] for o in manifest['outputs'] if Path(o['output']).name == csv_path.name)


def finite_at(raster, rc):
    return rc is not None and bool(np.isfinite(raster[rc]))


def cross_check(site, refresh_osm=False, offset_s=0):
    """States, vessel counts and match details for one site. offset_s moves the AIS clock (the chance-match control)."""
    src = SOURCES[SITES[site]]; work = SITES_WORK / site
    ships = json.loads((DATA / f'ships/{site}-ships.json').read_text())
    grid = json.loads((work / 'grid.json').read_text()); frame = Frame(grid)
    sea = np.load(work / 'sea.npy', mmap_mode='r')
    osm_path = CACHE / f'osm-fixed-{site}.json'
    if refresh_osm or not osm_path.exists(): osm_path.write_text(json.dumps(overpass_fixed(ships['preview_bounds'])))
    osm = json.loads(osm_path.read_text())
    grid_pass = {p['datetime']: k for k, p in enumerate(grid['passes'])}
    whole = [np.load(work / f'pass{grid_pass[p["datetime"]]}.npy', mmap_mode='r') for p in ships['passes']]
    passes, shifts_used, shift_checks = [], Counter(), []
    for k, p in enumerate(ships['passes']):
        g = grid_pass[p['datetime']]; csv_path = CACHE / f"{site}-{p['datetime'][:10]}.csv"
        entry = {'datetime': p['datetime'], 'coverage': False, 'tiles': [], 'detections': []}
        passes.append(entry)
        if not csv_path.exists(): continue
        vessels, atons = load_ais(csv_path); area = cache_area(csv_path)
        fixed = fixed_objects(osm, atons, frame.xy)
        dets = p['detections']; det_rc = [frame.pixel(d['lon'], d['lat']) for d in dets]
        det_xy = [frame.xy(d['lon'], d['lat']) for d in dets]
        det_tiles = [[] for _ in dets]
        candidates, ambiguous, placed, uncertain = [], set(), {}, 0   # placed: vessel -> [on searched water, per tile it is in]
        for j, product in enumerate(grid['passes'][g]['products']):
            meta = grd_metadata(site, product['id']); t = epoch(meta['datetime'])
            tile = np.load(work / f'pass{g}-tile{j}.npy', mmap_mode='r')
            reporting = sum(bisect.bisect_right(v['times'], t + COVERAGE_S) > bisect.bisect_left(v['times'], t - COVERAGE_S) for v in vessels)
            covered = reporting >= COVERAGE_VESSELS
            entry['tiles'].append({'product': product['id'], 'time': meta['datetime'], 'coverage': covered, 'vessels_reporting': reporting})
            if not covered: continue
            sat_pos, sat_vel = orbit_at(meta['iceye:orbit_states'], t)
            inside = [i for i, rc in enumerate(det_rc) if finite_at(tile, rc)]
            for i in inside: det_tiles[i].append(j)
            for vi, v in enumerate(vessels):
                pos = position_at(v, t + offset_s, src['interpolate_s'], src['extrapolate_s'])
                length = v['length']; sog_ms = (pos['sog'] or 0) * KN
                if pos['how'] == 'uncertain' and one_sided(v, t + offset_s) and edge_m(area, pos['lon'], pos['lat']) <= EDGE_M:
                    continue   # outside the cache area at the image time: it left before or entered after
                if pos['how'] == 'uncertain':   # could be anywhere it could have reached since its nearest report
                    reach = BASE_M + LENGTH_K * (length or DEFAULT_LENGTH_M) + max(sog_ms, UNCERTAIN_MIN_MS) * pos['gap']
                    q = frame.xy(pos['lon'], pos['lat'])
                    hits = [i for i in inside if math.dist(det_xy[i], q) <= reach]
                    ambiguous.update(hits); uncertain += bool(hits)
                    continue
                heading = pos['heading'] if pos['heading'] is not None else (pos['cog'] if (pos['sog'] or 0) >= COURSE_KN else None)
                lat, lon = hull_centre(pos['lat'], pos['lon'], v['dims'], heading)
                shift = (0.0, 0.0)
                if (pos['sog'] or 0) > STATIONARY_KN and pos['cog'] is not None:
                    c = math.radians(pos['cog'])
                    shift = azimuth_shift(lat, lon, grid['rpc_height_m'], sog_ms * math.sin(c), sog_ms * math.cos(c), sat_pos, sat_vel)
                hull = frame.xy(lon, lat); seen_at = (hull[0] + shift[0], hull[1] + shift[1])
                shift_m = math.hypot(*shift)
                spots = [rc for rc in (frame.pixel(lon, lat), frame.pixel(*frame.lonlat(*seen_at))) if finite_at(tile, rc)]
                if spots: placed.setdefault(vi, []).append(any(bool(sea[rc]) for rc in spots))
                for i in inside:
                    d0, d1 = math.dist(det_xy[i], hull), math.dist(det_xy[i], seen_at)
                    dist = min(d0, d1); gate = gate_m(length, dets[i]['extent_m'], shift_m, pos['how'], sog_ms, pos['gap'])
                    if dist <= gate: candidates.append((dist / gate, dist, i, vi, 'shifted' if d1 < d0 else 'unshifted', d0, d1, shift_m))
        entry['coverage'] = any(t['coverage'] for t in entry['tiles'])
        pairs, strong = pair_up([c[:4] for c in candidates], [d['score'] for d in dets], ships['default_score'])
        which = best_per_pair(candidates)
        nearest = {}
        for _, dist, i, vi, *_ in candidates: nearest[i] = min(nearest.get(i, dist), dist)
        for i, d in enumerate(dets):
            if not det_tiles[i]: continue
            if i in pairs:
                on, d0, d1, shift_m = which[(i, pairs[i][0])][4:]
                shifts_used[on] += 1
                if shift_m >= 10: shift_checks.append({'shift_m': round(shift_m, -1), 'to_shifted_m': round(d1), 'to_unshifted_m': round(d0)})
            if i in nearest:   # within the gate of a vessel; the one-to-one pairs alone count vessels as seen
                entry['detections'].append({'i': i, 'ais': 'matched', 'distance_m': round(nearest[i])}); continue
            if i in ambiguous: continue
            reason = near_fixed(det_xy[i], fixed)
            if reason is None:
                for m, other in enumerate(ships['passes']):
                    if m == k or not finite_at(whole[m], det_rc[i]): continue
                    if any(math.dist(det_xy[i], frame.xy(o['lon'], o['lat'])) <= REPEAT_M for o in other['detections']):
                        reason = ('repeat', 0); break
            entry['detections'].append({'i': i, 'ais': 'fixed', 'near': reason[0]} if reason else {'i': i, 'ais': 'unmatched'})
        # AIS vessels on searched water (water mask, inside a covered tile), per length band.
        paired, paired_strong = {vi for vi, _ in pairs.values()}, {vi for vi, _ in strong.values()}
        bands = {label: {'band': label, 'on_water': 0, 'seen': 0, 'seen_any': 0} for *_, label in BANDS + [(0, 0, 'unknown')]}
        counts = Counter()
        for vi, where in placed.items():
            if any(where):
                b = bands[length_band(vessels[vi]['length'])]; b['on_water'] += 1; counts['on_water'] += 1
                if vi in paired or vi in paired_strong:   # seen at any score includes seen at the default score
                    b['seen_any'] += 1; counts['seen_any'] += 1
                if vi in paired_strong: b['seen'] += 1; counts['seen'] += 1
            else: counts['off_water'] += 1
        entry['vessels'] = {'on_water': counts['on_water'], 'seen': counts['seen'], 'seen_any': counts['seen_any'],
                            'off_water': counts['off_water'], 'uncertain_near_finds': uncertain,
                            'by_length': [b for b in bands.values() if b['on_water']]}
    return ships, src, passes, shifts_used, shift_checks


def summarise(ships, passes, shifts_used, shift_checks):
    at = ships['default_score']; dets = {k: p['detections'] for k, p in enumerate(ships['passes'])}
    states = Counter(); near = Counter(); labelled = 0; matched_m = []
    for k, p in enumerate(passes):
        for e in p['detections']:
            if dets[k][e['i']]['score'] < at: continue
            labelled += 1; states[e['ais']] += 1
            if e['ais'] == 'fixed': near[e['near']] += 1
            if e['ais'] == 'matched': matched_m.append(e['distance_m'])
    covered = [p for p in passes if p['coverage']]
    bands = {}
    for p in covered:
        for b in p['vessels']['by_length']:
            t = bands.setdefault(b['band'], {'band': b['band'], 'on_water': 0, 'seen': 0, 'seen_any': 0})
            for key in ('on_water', 'seen', 'seen_any'): t[key] += b[key]
    order = [label for *_, label in BANDS] + ['unknown']
    return {'score': at,
            'detections': labelled, 'matched': states['matched'], 'unmatched': states['unmatched'], 'fixed': states['fixed'],
            'fixed_near': dict(sorted(near.items())),
            'match_distance_m': {'median': half_up(float(np.median(matched_m))) if matched_m else None,   # matched finds
                                 'max': max(matched_m) if matched_m else None},
            'matched_on': dict(sorted(shifts_used.items())),
            'moving_matches': shift_checks,
            'vessels_on_water': sum(p['vessels']['on_water'] for p in covered),
            'vessels_seen': sum(p['vessels']['seen'] for p in covered),
            'vessels_seen_any_score': sum(p['vessels']['seen_any'] for p in covered),
            'vessels_off_water': sum(p['vessels']['off_water'] for p in covered),
            'by_length': sorted(bands.values(), key=lambda b: order.index(b['band']))}


def chance_matches(site, ships):
    """Control: finds at the default score that match AIS moved CONTROL_S before and after the image time."""
    out = []
    for offset in (-CONTROL_S, CONTROL_S):
        passes = cross_check(site, offset_s=offset)[2]
        out.append(sum(e['ais'] == 'matched' and ships['passes'][k]['detections'][e['i']]['score'] >= ships['default_score']
                       for k, p in enumerate(passes) for e in p['detections']))
    return {'offset_s': CONTROL_S, 'matched': out}


def publish(site, refresh_osm=False):
    ships, src, passes, shifts_used, shift_checks = cross_check(site, refresh_osm)
    doc = {'schema_version': 1, 'site': site,
           'based_on': {'file': f'data/ships/{site}-ships.json', 'generated_at': ships['generated_at']},
           'source': {'title': src['title'], 'url': src['url'], 'terms_url': src['terms_url'], 'license': src['license']},
           'credit': src['credit'],
           'match_rule': {'radius_m': BASE_M, 'per_length_m': LENGTH_K, 'default_length_m': DEFAULT_LENGTH_M,
                          'per_shift_m': SHIFT_K, 'per_dead_reckoned_m': DR_K, 'window_min': src['extrapolate_s'] / 60,
                          'interpolate_max_s': src['interpolate_s'], 'stationary_below_kn': STATIONARY_KN,
                          'stationary_max_s': STATIONARY_S, 'stationary_apart_max_m': HELD_M,
                          'track_edge_m': EDGE_M, 'uncertain_min_speed_ms': UNCERTAIN_MIN_MS,
                          'course_as_heading_min_kn': COURSE_KN,
                          'coverage': {'vessels': COVERAGE_VESSELS, 'within_s': COVERAGE_S},
                          'fixed': {'point_m': FIXED_POINT_M, 'area_m': FIXED_AREA_M, 'repeat_m': REPEAT_M,
                                    'islet_max_km2': SMALL_ISLAND_KM2}},
           'summary': {**summarise(ships, passes, shifts_used, shift_checks), 'control': chance_matches(site, ships)},
           'passes': passes,
           'limitations': [
               'A detection is a vessel-like radar return, not an identified vessel. "No AIS match" means no vessel '
               'broadcasting AIS was within the match distance at the image time; it is not evidence that a ship '
               'switched AIS off.',
               'Small boats need not carry AIS, Class B is optional for leisure craft, shore receivers miss reports, and '
               'the detector makes false alarms on rocks, buoys, bridges and waves.',
               '"Fixed" means near the mapped shore, an islet or rock, a sea mark or AIS aid to navigation, a pier, '
               'platform or turbine, or a bridge, or found at the same spot in another image; nobody has checked what '
               'the object is.',
               "AIS positions are interpolated to each radar tile's aperture time. Moving ships are also matched where "
               'the radar would show them, shifted along the satellite track by about slant range / satellite speed '
               'x line-of-sight speed.',
               'Vessel counts are AIS vessels on the searched water (the water mask, 15 m off shore, inside a tile with '
               'coverage). Vessels moored at quays are outside it.',
               'Only identity-free labels and counts are published: no MMSI, IMO, ship name, call sign or vessel '
               'position.']}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'{site}.json'; path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + '\n')
    s = doc['summary']
    print(f"{site}: {s['detections']} detections at >= {s['score']:.0%}: {s['matched']} matched, {s['unmatched']} unmatched, "
          f"{s['fixed']} fixed {s['fixed_near']}; AIS vessels on water {s['vessels_on_water']}, seen {s['vessels_seen']} "
          f"(any score {s['vessels_seen_any_score']}); median match {s['match_distance_m']['median']} m; on {s['matched_on']}")
    for p in passes:
        print(' ', p['datetime'], 'coverage', p['coverage'], [(t['product'][6:12], t['vessels_reporting'], t['coverage']) for t in p['tiles']],
              Counter(e['ais'] for e in p['detections']), p.get('vessels'))
    return doc


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--site', action='append', choices=sorted(SITES), help='default: every site')
    ap.add_argument('--refresh-osm', action='store_true', help='query Overpass again for the fixed objects')
    args = ap.parse_args()
    for site in args.site or sorted(SITES): publish(site, args.refresh_osm)
