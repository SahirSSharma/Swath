"""Length and heading axis of every ship detection, measured on the cached ~2.5 m radar arrays (Finds enricher B2).

For each detection in data/ships/<site>-ships.json:
  1. crop its detector box plus 30 px from the cached north-up array (work/ships/sites/<site>/pass{k}.npy;
     Tenerife: work/ships/grid/<product>.npy) and smooth it (Gaussian, 1 px);
  2. background = median of the water pixels around the box (under 50: not measured), spread = 1.4826 x their
     median absolute deviation;
  3. keep pixels brighter than background + 5 and + 8 spreads that are on water (sea.npy) and inside the box grown
     by 4 px; close 5 x 5; drop blobs under 4 px;
  4. axis = principal axis weighted by log brightness; length = 2nd-98th percentile extent along it + 1 px;
  5. length = mean of the two thresholds, unless a gate below says it is not measurable (then null, with a reason).
Width is not published: on this grid the return is much wider than the hull (azimuth smear, sidelobes, layover).

Writes data/finds/ships/shape/<site>.json (schema in docs/FINDS.md, method and numbers in docs/FINDS-SHAPE.md) and
keeps the list of places in static/finds-ships-shape.js in step with the files written.

  python scripts/finds/shape.py                  every ships site whose arrays are cached
  python scripts/finds/shape.py --site oban      one site (repeatable); rerun after world.py republishes a site
  python scripts/finds/shape.py --validate       recompute the AIS length check from the private caches in
                                                 work/finds/ais (writes scripts/finds/shape-validation.json, aggregates only)

Runs in the ML environment (.venv-ml: numpy, opencv, shapely). Deterministic: same inputs, byte-identical files.
"""
from __future__ import annotations
import argparse, ast, csv, json, math, re, statistics, subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'work'
SHIPS = ROOT / 'src/swath_observatory/data/ships'
OUT = ROOT / 'src/swath_observatory/data/finds/ships/shape'
MODULE = ROOT / 'src/swath_observatory/static/finds-ships-shape.js'
VALIDATION = Path(__file__).with_name('shape-validation.json')
AIS = WORK / 'finds/ais'          # private AIS caches (contain MMSI; never published)
META = WORK / 'finds/shape/meta'  # ICEYE GRD metadata per product (viewing geometry for moving ships)

MARGIN = 30                   # chip margin around the detector box, px
GROW = 4                      # blob pixels may lie this far outside the box, px
K_SIGMA = (5, 8)              # thresholds: background + k spreads
MIN_PX = 4                    # shorter blobs are below the grid's resolution
MAX_SPREAD = 0.25             # the two thresholds' lengths may differ by this fraction of their mean
BOX_RATIO = (0.6, 1.5)        # allowed measured length / detector box extent
MAX_M = 400                   # the longest ships afloat are about 400 m; a longer return is not one hull
HULL_PX = 10                  # from this length (25 m) a return must be hull-shaped to be measured, and gets an axis
HULL_ELONG = 5.0              # hull-shaped: eigenvalue ratio of at least 5 (about 2.2 : 1)
HEADING_MAX_DIFF = 15         # an axis needs the two thresholds' axes to agree within this many degrees
CLASSES = ('under 25 m', '25–100 m', 'over 100 m')   # by length only; boundaries 25 m (10 px) and 100 m
REASONS = {'water': 'no open water around it', 'edge': 'at the image edge', 'faint': 'too faint to measure',
           'small': 'below the 2.5 m grid’s resolution', 'unstable': 'length depends on the threshold',
           'box': 'does not match its detector box', 'shore': 'ends at a shore or structure',
           'smeared': 'not hull-shaped (smeared by motion, sidelobes or merged returns)', 'long': 'longer than any ship'}
METHOD = ('Length along the principal axis of the bright pixels inside the detector box on the ~2.5 m grid, '
          '2nd–98th percentile, mean of two thresholds (background + 5 and + 8 robust spreads), water only.')
LIMITATIONS = [
    'A size is the extent of a vessel-like radar return on a 2.5 m grid, not a measured hull; it is not an identified vessel and says nothing of its type.',
    'Heading is an axis only (either direction), not a course.',
    'Moving ships are smeared and shifted by their motion during the exposure, so their length can be overstated.',
    'Ships against quays are cut by the water mask; their length is left out when the return ends at the shore.',
    'Under 25 m is at the resolution limit of the 2.5 m grid (10 pixels).',
    'Width is not given: on this grid the return is much wider than the hull (azimuth smear, sidelobes).',
]


# --- geometry -------------------------------------------------------------------------------------------
R_EARTH = 6378137.0


def merc(lon, lat):
    return math.radians(lon) * R_EARTH, math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R_EARTH


def unmerc(x, y):
    return math.degrees(x / R_EARTH), math.degrees(2 * math.atan(math.exp(y / R_EARTH)) - math.pi / 2)


def axial(deg):
    """Any bearing as an axis, 0 <= axis < 180."""
    return round(deg) % 180


def axis_diff(a, b):
    d = abs(a - b) % 180
    return min(d, 180 - d)


def size_class(lo, hi):
    """The class holding the whole length band [lo, hi] m, or None when the band crosses a boundary."""
    if hi < 25: return 'under 25 m'
    if lo >= 25 and hi <= 100: return '25–100 m'
    if lo > 100: return 'over 100 m'
    return None


def class_of(length):
    return size_class(length, length)


# --- inputs ---------------------------------------------------------------------------------------------
def site_inputs(site):
    """(published ships file, affine transform, sea mask path, {published pass datetime: array path})."""
    from affine import Affine
    pub = json.loads((SHIPS / f'{site}-ships.json').read_text())
    if site == 'tenerife':
        g = json.loads((WORK / 'ships/grid/grid.json').read_text())
        return pub, Affine(*g['true_transform']), WORK / 'ships/grid/sea.npy', \
            {p['datetime']: WORK / 'ships/grid' / f"{p['id']}.npy" for p in pub['passes']}
    d = WORK / 'ships/sites' / site; g = json.loads((d / 'grid.json').read_text())
    return pub, Affine(*g['transform']), d / 'sea.npy', {p['datetime']: d / f'pass{k}.npy' for k, p in enumerate(g['passes'])}


def pixel_box(det, T):
    inv = ~T; xs, ys = zip(*[inv * merc(lon, lat) for lon, lat in det['box']])
    return min(xs), min(ys), max(xs), max(ys)


# --- measurement ----------------------------------------------------------------------------------------
def principal(xs, ys, w):
    """Weighted principal axis of a blob: length (px), axis (deg clockwise from north), elongation (eigenvalue ratio),
    and the blob's frame (centre, unit vector, along/across extents) for the shore check."""
    mx, my = np.average(xs, weights=w), np.average(ys, weights=w)
    ev, evec = np.linalg.eigh(np.cov(np.vstack([xs - mx, ys - my]), aweights=w)); ux, uy = evec[:, 1]
    along = (xs - mx) * ux + (ys - my) * uy; across = -(xs - mx) * uy + (ys - my) * ux
    lo, hi = np.percentile(along, 2), np.percentile(along, 98)
    return {'L': float(hi - lo + 1), 'axis': (math.degrees(math.atan2(ux, -uy)) + 360) % 180,   # grid is north-up, y grows south
            'elong': float(ev[1] / max(ev[0], 1e-9)), 'frame': (mx, my, ux, uy, lo, hi, float(np.percentile(np.abs(across), 98)))}


def blocked_ends(frame, blocked):
    """True when land, a structure or no-data lies just beyond either end of the blob, on its axis: the water mask or
    the image edge cut the return, so its length is a lower bound. (A ship alongside a quay has the quay at its side.)"""
    mx, my, ux, uy, lo, hi, half = frame
    ys, xs = np.nonzero(blocked)
    along = (xs - mx) * ux + (ys - my) * uy; across = -(xs - mx) * uy + (ys - my) * ux
    lane = np.abs(across) <= max(1.0, half / 2)
    return bool((lane & (((along > hi) & (along <= hi + 3)) | ((along < lo) & (along >= lo - 3)))).any())


def measure(a, sea, box):
    """Raw measurement of one detection; px units. Keys k5, k8 hold None when nothing clears that threshold."""
    import cv2
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    H, W = a.shape
    cx0, cy0, cx1, cy1 = max(0, x0 - MARGIN), max(0, y0 - MARGIN), min(W, x1 + MARGIN), min(H, y1 + MARGIN)
    chip = np.asarray(a[cy0:cy1, cx0:cx1], dtype='float64'); s = np.asarray(sea[cy0:cy1, cx0:cx1]).astype(bool)
    inbox = np.zeros(s.shape, bool); inbox[max(0, y0 - cy0):y1 - cy0, max(0, x0 - cx0):x1 - cx0] = True
    finite = np.isfinite(chip); ref = finite & ~inbox & s                              # water around the box: the background
    out = {'nodata': float((~finite & inbox).sum() / max(inbox.sum(), 1)), 'ref_px': int(ref.sum()), 'k5': None, 'k8': None}
    if ref.sum() < 50: return out
    c = np.where(finite, chip, float(np.median(chip[ref])))
    cs = cv2.GaussianBlur(c, (0, 0), 1.0)
    bg = float(np.median(cs[ref])); spread = 1.4826 * float(np.median(np.abs(cs[ref] - bg)))
    out['peak_sigma'] = float((cs[inbox].max() - bg) / max(spread, 1e-12))
    grow = cv2.dilate(inbox.astype('uint8'), np.ones((2 * GROW + 1, 2 * GROW + 1), np.uint8)).astype(bool)
    for k in K_SIGMA:
        m = ((cs > bg + k * spread) & s & grow).astype('uint8')
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8)) & (grow & s).astype('uint8')
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        keep = np.isin(lab, [j for j in range(1, n) if st[j, cv2.CC_STAT_AREA] >= 4])
        if keep.sum() < 3: continue
        ys, xs = np.nonzero(keep)
        w = np.log10(np.maximum(cs[ys, xs] / bg, 1.0001)) if bg > 0 else np.ones(len(xs))
        blob = principal(xs.astype(float), ys.astype(float), w); mx, my, ux, uy, lo, hi, _ = blob['frame']
        mid = (lo + hi) / 2                                                            # middle of the measured length
        # Pixel (x, y) covers [x, x + 1) x [y, y + 1) on the grid, as the detector boxes do: its centre is at + 0.5.
        out[f'k{k}'] = {'L': blob['L'], 'axis': blob['axis'], 'elong': blob['elong'], 'blocked': blocked_ends(blob['frame'], ~s | ~finite),
                        'centre': (cx0 + mx + mid * ux + 0.5, cy0 + my + mid * uy + 0.5)}
    return out


def judge(raw, extent_m, gm):
    """Sidecar fields from a raw measurement: length_m, heading_deg, size_class (None when not measurable) and reason."""
    k5, k8 = raw['k5'], raw['k8']
    def no(reason): return {'length_m': None, 'width_m': None, 'heading_deg': None, 'size_class': None, 'reason': reason}
    if raw['ref_px'] < 50: return no('water')
    if raw['nodata'] > 0.05: return no('edge')
    if not (k5 and k8): return no('faint')
    L_px = (k5['L'] + k8['L']) / 2; length = L_px * gm
    if L_px < MIN_PX: return no('small')
    if abs(k5['L'] - k8['L']) / L_px > MAX_SPREAD: return no('unstable')
    if not BOX_RATIO[0] <= length / extent_m <= BOX_RATIO[1]: return no('box')
    if length > MAX_M: return no('long')
    if k5['blocked'] or k8['blocked']: return no('shore')
    if L_px >= HULL_PX and k8['elong'] < HULL_ELONG: return no('smeared')
    lo, hi = (min(k5['L'], k8['L']) - 1) * gm, (max(k5['L'], k8['L']) + 1) * gm   # threshold spread plus one pixel
    length = round(length)
    if length < 25 and hi >= 30: return no('unstable')   # below 10 px the explorer says only 'under 25 m' or 'under 30 m'
    out = {'length_m': length, 'width_m': None, 'heading_deg': None, 'size_class': size_class(min(lo, length), max(hi, length))}
    if L_px >= HULL_PX and axis_diff(k5['axis'], k8['axis']) <= HEADING_MAX_DIFF:
        out['heading_deg'] = axial(k8['axis'])
        out['centre_px'] = ((k5['centre'][0] + k8['centre'][0]) / 2, (k5['centre'][1] + k8['centre'][1]) / 2)
    return out


# --- publish --------------------------------------------------------------------------------------------
def shape_site(site, validation):
    pub, T, sea_path, arrays = site_inputs(site)
    sea = np.load(sea_path, mmap_mode='r'); passes = []
    for p in pub['passes']:
        a = np.load(arrays[p['datetime']], mmap_mode='r'); rows = []
        for i, d in enumerate(p['detections']):
            gm = abs(T.a) * math.cos(math.radians(d['lat']))
            row = {'i': i, **judge(measure(a, sea, pixel_box(d, T)), d['extent_m'], gm)}
            if 'centre_px' in row:   # middle of the measured length, for the outline drawn along the axis
                row['center'] = [round(v, 6) for v in unmerc(*(T * row.pop('centre_px')))]
            rows.append(row)
        passes.append({'datetime': p['datetime'], 'detections': rows})
    side = {'schema_version': 1, 'site': site, 'based_on': {'file': f'data/ships/{site}-ships.json', 'generated_at': pub['generated_at']},
            'method': METHOD, 'classes': list(CLASSES), 'reasons': REASONS, 'validation': validation,
            'passes': passes, 'limitations': LIMITATIONS}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{site}.json').write_text(json.dumps(side, ensure_ascii=False, separators=(',', ':')) + '\n')
    return side


def summary(side):
    dets = [d for p in side['passes'] for d in p['detections']]
    measured = [d for d in dets if d['length_m'] is not None]
    by_class = {c: sum(d['size_class'] == c for d in dets) for c in side['classes']}
    reasons = defaultdict(int)
    for d in dets:
        if d['length_m'] is None: reasons[d['reason']] += 1
    return (f"{side['site']}: {len(dets)} detections, {len(measured)} measured, {sum(d['heading_deg'] is not None for d in dets)} with an axis; "
            f"classes {by_class}; not measured {dict(sorted(reasons.items()))}")


def sync_module():
    """The enricher names the places that have a sidecar, so the browser never asks for a missing file."""
    places = sorted(p.stem for p in OUT.glob('*.json'))
    js = MODULE.read_text(); line = f"  const PLACES = {json.dumps(places)};   // written by scripts/finds/shape.py"
    new = re.sub(r'^  const PLACES = .*$', line, js, count=1, flags=re.M)
    if new != js: MODULE.write_text(new)


# --- AIS length check -----------------------------------------------------------------------------------
STATIONARY_KN = 1.0
KNOT = 0.514444


def ts(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def num(text):
    try: return float(text)
    except (TypeError, ValueError): return None


def grd_meta(item):
    """GRD metadata of one product (cached): viewing geometry and orbit state vectors."""
    META.mkdir(parents=True, exist_ok=True); path = META / f"{item['id']}_GRD.json"
    if not path.exists():
        subprocess.run(['curl', '-L', '--fail', '--silent', '--max-time', '120', '-o', str(path), item['assets']['grd-json']['href']], check=True)
    return json.loads(path.read_text())['properties']


def flight_east_north(props, lat, lon):
    """Horizontal unit vector (east, north) of the satellite's motion over the target, from the orbit state nearest the image time."""
    t = ts(props['datetime'])
    state = min(props['iceye:orbit_states'], key=lambda s: abs(ts(s['time']) - t)); vx, vy, vz = state['velocity']
    la, lo = math.radians(lat), math.radians(lon)
    east = -math.sin(lo) * vx + math.cos(lo) * vy
    north = -math.sin(la) * math.cos(lo) * vx - math.sin(la) * math.sin(lo) * vy + math.cos(la) * vz
    n = math.hypot(east, north); return east / n, north / n, math.sqrt(vx * vx + vy * vy + vz * vz)


def image_offset(props, lat, lon, sog, cog, sign=1):
    """Where a moving ship appears relative to where it is (east, north, metres): its speed toward or away from the
    radar shifts it along the iso-range line by slant range x radial speed / satellite speed."""
    beta = math.radians(props['view:azimuth'] + 180)             # view:azimuth points from the target to the satellite
    u = (math.sin(beta), math.cos(beta))
    v = (sog * KNOT * math.sin(math.radians(cog)), sog * KNOT * math.cos(math.radians(cog)))
    v_r = (v[0] * u[0] + v[1] * u[1]) * math.sin(math.radians(props['view:incidence_angle']))   # > 0: moving away
    fe, fn, speed = flight_east_north(props, lat, lon)
    e = (u[1], -u[0]) if u[1] * fe - u[0] * fn > 0 else (-u[1], u[0])                       # iso-range, along the flight
    shift = -sign * props['iceye:range'] * v_r / speed                                       # approaching: forward
    return shift * e[0], shift * e[1]


def hull_centre(row, lat, lon):
    """The AIS position is the antenna; dim_a..d are its distances to bow, stern, port and starboard."""
    a, b, c, d = (num(row[k]) for k in ('dim_a', 'dim_b', 'dim_c', 'dim_d'))
    heading = num(row['heading_deg']); cog = num(row['cog_deg']); sog = num(row['sog_kn']) or 0
    theta = heading if heading is not None else cog if sog >= STATIONARY_KN else None
    if None in (a, b, c, d) or theta is None: return lat, lon
    t = math.radians(theta); fwd, stb = (a - b) / 2, (d - c) / 2
    east = fwd * math.sin(t) + stb * math.cos(t); north = fwd * math.cos(t) - stb * math.sin(t)
    return lat + north / 110570, lon + east / (111320 * math.cos(math.radians(lat)))


def vessels_at(tracks, t, max_gap):
    """Each vessel's state at time t: interpolated between reports at most 600 s apart, else the nearest within max_gap."""
    out = []
    for rows in tracks.values():
        times = [ts(r['time_utc']) for r in rows]; j = next((n for n, x in enumerate(times) if x >= t), len(times))
        if 0 < j < len(times) and times[j] - times[j - 1] <= 600:
            f = (t - times[j - 1]) / max(times[j] - times[j - 1], 1e-9); r0, r1 = rows[j - 1], rows[j]
            lat = float(r0['lat']) + f * (float(r1['lat']) - float(r0['lat'])); lon = float(r0['lon']) + f * (float(r1['lon']) - float(r0['lon']))
            row = r0 if f < 0.5 else r1
            sog = None if num(r0['sog_kn']) is None or num(r1['sog_kn']) is None else num(r0['sog_kn']) + f * (num(r1['sog_kn']) - num(r0['sog_kn']))
        else:
            k = min(range(len(times)), key=lambda n: abs(times[n] - t))
            if abs(times[k] - t) > max_gap: continue
            row = rows[k]; lat, lon, sog = float(row['lat']), float(row['lon']), num(row['sog_kn'])
        length = num(row['length_m'])
        if not length or length <= 0 or sog is None: continue
        out.append({'lat': lat, 'lon': lon, 'sog': sog, 'cog': num(row['cog_deg']), 'length': length, 'row': row})
    return out


def scene_detections(site, k, sea):
    """Detections of pass k from the detector cache, kept as stage_publish keeps them (box centre on water)."""
    H, W = sea.shape
    dets = json.loads((WORK / 'ships/sites' / site / 'detections.json').read_text())[k]
    return [x for x in dets if sea[min(H - 1, int((x[1] + x[3]) / 2)), min(W - 1, int((x[0] + x[2]) / 2))]]


MIN_REPORTED = 3      # fewer AIS-checked lengths than this would be one vessel's own error: counts only


def stats(errors):
    if len(errors) < MIN_REPORTED: return {'n': len(errors)}
    return {'n': len(errors), 'median_abs_error_m': round(statistics.median(abs(e) for e in errors)),
            'mae_m': round(statistics.mean(abs(e) for e in errors)), 'bias_m': round(statistics.mean(errors))}


AIS_SOURCES = {   # by the CSV's source column. Title, credit, URLs and the provider's terms exactly as the AIS sidecars state
                  # them (scripts/finds/ais.py SOURCES; tests/test_finds_shape.py checks it), then how this check uses them;
                  # `credit` is shown on the card, so the card names each source once
    'DMA': {'title': 'Danish Maritime Authority, historical AIS data', 'credit': 'Danish Maritime Authority',
            'url': 'https://www.dma.dk/safety-at-sea/navigational-information/ais-data',
            'terms_url': 'https://www.dma.dk/safety-at-sea/navigational-information/ais-data/ais-data-management-policy-',
            'license': 'Free access under the Danish act on the re-use of public sector information (act no. 596 of 24 June '
                       '2005). Data must not be combined to identify persons; DMA does not guarantee its correctness. '
                       'Used here only for an identity-free length check (counts and medians).'},
    'NOAA': {'title': 'NOAA Office for Coastal Management and BOEM, MarineCadastre.gov AIS (U.S. Coast Guard)',
             'credit': 'NOAA and BOEM, MarineCadastre.gov',
             'url': 'https://noaaocm.blob.core.windows.net/ais/csv2/csv2025/index.html',
             'terms_url': 'https://coast.noaa.gov/data/marinecadastre/ais/faq.pdf',
             'license': 'Generally considered public domain (U.S. Coast Guard NAIS, Level C historical data). Intended '
                        'for coastal and ocean planning purposes only, not regulatory or enforcement use, and not '
                        'for purposes other than those intended for the disclosure; no fee may be charged. Derived '
                        'products may be released with the source cited. Used here, free of charge, only for an '
                        'identity-free length check (counts and medians); no AIS report is redistributed.'},
}


def world_sites():
    """scripts/ships/world.py's SITES, read without importing it (torch, rasterio)."""
    tree = ast.parse((ROOT / 'scripts/ships/world.py').read_text())
    return next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], 'id', '') == 'SITES')


def place_names():
    """Short place names (before any comma) from world.py's SITES."""
    return {x['id']: x['name'].split(',')[0] for x in world_sites()}


def validate(sign=1, verbose=False):   # sign=-1 flips the predicted shift; +1 brought both Øresund cargo ships from ~280 m to ~60 m
    """Match measured lengths to AIS lengths at each tile's image time. Returns aggregates only: no identities,
    positions or per-vessel values leave this function (verbose prints anonymous lines to stdout for checking)."""
    from affine import Affine
    from shapely.geometry import Point, shape
    pairs, images, sources, in_view, names = [], [], set(), 0, place_names()
    for path in sorted(AIS.glob('*-????-??-??.csv')):
        site, day = path.stem[:-11], path.stem[-10:]
        d = WORK / 'ships/sites' / site
        if not (d / 'grid.json').exists(): continue
        grid = json.loads((d / 'grid.json').read_text()); T = Affine(*grid['transform']); sea = np.load(d / 'sea.npy', mmap_mode='r')
        scenes = {s['datetime']: s['items'] for s in json.loads((d / 'scenes.json').read_text())}
        tracks = defaultdict(list)
        with path.open() as f:
            for r in csv.DictReader(f):
                if r['class'] in ('A', 'B'): tracks[r['mmsi']].append(r)
        if not tracks: continue
        tracks = {m: sorted(rows, key=lambda r: r['time_utc']) for m, rows in sorted(tracks.items())}
        source = 'DMA' if 'DMA' in next(iter(tracks.values()))[0]['source'] else 'NOAA'
        max_gap = 300 if source == 'DMA' else 600       # as the private extract was made (work/finds/ais)
        for k, p in enumerate(grid['passes']):
            if not p['datetime'].startswith(day): continue
            a = np.load(d / f'pass{k}.npy', mmap_mode='r'); dets = []
            for x0, y0, x1, y1, score, _ in scene_detections(site, k, sea):
                lon, lat = unmerc(*(T * ((x0 + x1) / 2, (y0 + y1) / 2))); gm = abs(T.a) * math.cos(math.radians(lat))
                extent = round(max(x1 - x0, y1 - y0) * gm)
                dets.append({'lat': lat, 'lon': lon, **judge(measure(a, sea, (x0, y0, x1, y1)), extent, gm)})
            candidates, seen = [], set()
            for item in scenes[p['datetime']]:
                props = grd_meta(item); foot = shape(item['geometry']); t = ts(props['datetime'])
                for v in vessels_at(tracks, t, max_gap):
                    if not foot.contains(Point(v['lon'], v['lat'])): continue
                    seen.add(v['row']['mmsi'])
                    lat, lon = hull_centre(v['row'], v['lat'], v['lon']); moving = v['sog'] >= STATIONARY_KN
                    if moving and v['cog'] is not None:
                        de, dn = image_offset(props, lat, lon, v['sog'], v['cog'], sign)
                        lat, lon = lat + dn / 110570, lon + de / (111320 * math.cos(math.radians(lat)))
                    radius = (150 if moving else 50) + v['length'] / 2
                    for di, det in enumerate(dets):
                        if not foot.contains(Point(det['lon'], det['lat'])): continue
                        dist = math.hypot((det['lon'] - lon) * 111320 * math.cos(math.radians(lat)), (det['lat'] - lat) * 110570)
                        if dist <= radius: candidates.append((dist, v['row']['mmsi'], di, moving, v['length']))
            used_v, used_d, matched = set(), set(), len(pairs)
            for dist, vessel, di, moving, length in sorted(candidates):
                if vessel in used_v or di in used_d: continue
                used_v.add(vessel); used_d.add(di); det = dets[di]; pairs.append((moving, length, det))
                if verbose: print(f"  {site} {p['datetime'][:16]}: {'moving' if moving else 'still'}, {dist:.0f} m off, AIS {length:.0f} m, "
                                  f"measured {det['length_m']} {det.get('reason', '')}, class {det['size_class']}, at {det['lat']:.5f},{det['lon']:.5f}")
            in_view += len(seen); sources.add(source)
            images.append({'site': site, 'place': names[site], 'datetime': p['datetime'], 'detections': len(dets),
                           'vessels_in_view': len(seen), 'matched': len(pairs) - matched})
    result = {'sources': [AIS_SOURCES[x] for x in sorted(sources)], 'images': images, 'vessels_in_view': in_view,
              'rule': {'stationary_below_kn': STATIONARY_KN, 'radius_m': 'stationary 50, moving 150 (after the predicted azimuth shift), plus half the AIS length'}}
    for name, moving in (('stationary', False), ('moving', True)):
        group = [(length, det) for m, length, det in pairs if m == moving]
        measured = [(length, det) for length, det in group if det['length_m'] is not None]
        result[name] = {'matched': len(group), 'measured': len(measured),
                        **{k: v for k, v in stats([det['length_m'] - length for length, det in measured]).items() if k != 'n'},
                        'classed': sum(det['size_class'] is not None for length, det in measured),   # a band across a class boundary has none
                        'same_class': sum(det['size_class'] == class_of(length) for length, det in measured),
                        'longer': sum(det['length_m'] > length for length, det in measured)}
    return result


def repeat_check(sites):
    """Repeatability: the same detection measured again on each overlapping tile of a multi-tile image (taken seconds
    apart from another angle). Aggregates of the pairwise differences and the places they came from; a consistency
    check, not accuracy."""
    dl, dax, where = [], [], []
    for site in sites:
        d = WORK / 'ships/sites' / site
        if site == 'tenerife' or not (d / 'grid.json').exists(): continue
        grid = json.loads((d / 'grid.json').read_text()); pub, T, sea_path, _ = site_inputs(site); sea = np.load(sea_path, mmap_mode='r')
        for k, gp in enumerate(grid['passes']):
            tiles = [d / f'pass{k}-tile{j}.npy' for j in range(len(gp['products']))]
            p = next((x for x in pub['passes'] if x['datetime'] == gp['datetime']), None)
            if len(tiles) < 2 or p is None or not all(t.exists() for t in tiles): continue
            arrays = [np.load(t, mmap_mode='r') for t in tiles]
            for det in p['detections']:
                if det['score'] < pub['default_score']: continue
                x0, y0, x1, y1 = [int(round(v)) for v in pixel_box(det, T)]
                gm = abs(T.a) * math.cos(math.radians(det['lat'])); found = []
                for a in arrays:
                    window = np.asarray(a[max(0, y0 - MARGIN):y1 + MARGIN, max(0, x0 - MARGIN):x1 + MARGIN])
                    if window.size and np.isfinite(window).all():
                        r = judge(measure(a, sea, (x0, y0, x1, y1)), det['extent_m'], gm)
                        if r['length_m'] is not None: found.append(r)
                for i in range(len(found)):
                    for j in range(i + 1, len(found)):
                        dl.append(abs(found[i]['length_m'] - found[j]['length_m'])); where.append(site)
                        if found[i]['heading_deg'] is not None and found[j]['heading_deg'] is not None:
                            dax.append(axis_diff(found[i]['heading_deg'], found[j]['heading_deg']))
    pct = lambda v, q: round(float(np.percentile(v, q))) if v else None
    order, names = [x['id'] for x in world_sites()], place_names()
    return {'pairs': len(dl), 'places': [names[x] for x in sorted(set(where), key=order.index)], 'median_abs_diff_m': pct(dl, 50), 'p90_abs_diff_m': pct(dl, 90),
            'axis_pairs': len(dax), 'median_axis_diff_deg': pct(dax, 50), 'p90_axis_diff_deg': pct(dax, 90)}


def report():
    """Numbers quoted in docs/FINDS-SHAPE.md, from the published sidecars and ships files."""
    tot = defaultdict(int); reasons = defaultdict(int); classes = defaultdict(int); plaus = {}; worst = [-1e9, -1e9]
    for path in sorted(OUT.glob('*.json')):
        side = json.loads(path.read_text()); pub = json.loads((ROOT / 'src/swath_observatory' / side['based_on']['file']).read_text())
        for n, (sp, pp) in enumerate(zip(side['passes'], pub['passes'])):
            for d, e in zip(pp['detections'], sp['detections']):
                if 'center' in e:   # outline against its detector box, px outside (as tests/test_finds_shape.* check it)
                    k = 111320 * math.cos(math.radians(d['lat'])); xs, ys = zip(*[((x - d['lon']) * k, (y - d['lat']) * 110570) for x, y in d['box']])
                    out = lambda x, y: max(min(xs) - x, x - max(xs), min(ys) - y, y - max(ys)) / pub['pixel_m']
                    cx, cy = (e['center'][0] - d['lon']) * k, (e['center'][1] - d['lat']) * 110570; t = math.radians(e['heading_deg'])
                    ux, uy = e['length_m'] / 2 * math.sin(t), e['length_m'] / 2 * math.cos(t)
                    worst = [max(worst[0], out(cx, cy)), max(worst[1], out(cx + ux, cy + uy), out(cx - ux, cy - uy))]
                if d['score'] < pub['default_score']: continue
                tot['shown'] += 1; tot['measured'] += e['length_m'] is not None; tot['axis'] += e['heading_deg'] is not None
                tot['under_30'] += e['length_m'] is not None and e['length_m'] < 25 and e['size_class'] is None   # shown as 'under 30 m'
                classes[e['size_class']] += 1
                if e['length_m'] is None: reasons[e['reason']] += 1
                if e['size_class'] == 'over 100 m': plaus.setdefault(f"{side['site']} {pp['datetime'][:10]}", []).append(e['length_m'])
    print(f"at the default {DEFAULT_SCORE:.0%}: {dict(tot)}; classes {dict(classes)}; not measured {dict(sorted(reasons.items()))}")
    print(f"all scores: outline centres at most {worst[0]:.1f} px outside their detector box, ends at most {worst[1] - GROW:.1f} px outside the box grown by {GROW} px")
    for key in ('panama 2025-11-07', 'raslaffan 2025-11-09'):
        v = sorted(plaus.get(key, []))
        if v: print(f"{key}: {len(v)} over 100 m, median {statistics.median(v):.0f} m, quartiles {np.percentile(v, 25):.0f}-{np.percentile(v, 75):.0f} m, "
                    f"{sum(200 <= x <= 260 for x in v)} at 200-260 m, {sum(x >= 280 for x in v)} at 280 m or more, longest {v[-1]} m")
    side = json.loads((OUT / 'panama.json').read_text()); pub = json.loads((SHIPS / 'panama-ships.json').read_text())
    axes = [e['heading_deg'] for d, e in zip(pub['passes'][0]['detections'], side['passes'][0]['detections'])
            if d['score'] >= DEFAULT_SCORE and e['size_class'] == 'over 100 m' and e['heading_deg'] is not None]
    twice = np.radians(2 * np.array(axes)); mean = math.degrees(math.atan2(np.sin(twice).mean(), np.cos(twice).mean())) / 2 % 180
    print(f"panama 2025-11-07 axes: {sum(axis_diff(a, mean) <= 20 for a in axes)} of {len(axes)} within 20 deg of the {mean:.0f} deg mean")
    for site in available_sites():
        r = repeat_check([site])
        if r['pairs']: print(f"repeat {site}: {r['pairs']} ships")


DEFAULT_SCORE = 0.6   # the explorer's default confidence (scripts/ships/detect.py)


# --- main -----------------------------------------------------------------------------------------------
def available_sites():
    sites = []
    for path in sorted(SHIPS.glob('*-ships.json')):
        site = path.name[:-len('-ships.json')]
        cached = (WORK / 'ships/grid/grid.json') if site == 'tenerife' else (WORK / 'ships/sites' / site / 'grid.json')
        if cached.exists(): sites.append(site)
    return sites


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--site', action='append', help='ships site id (repeatable); default every site with cached arrays')
    ap.add_argument('--validate', action='store_true', help='recompute the AIS length check (needs the private caches in work/finds/ais)')
    ap.add_argument('--verbose', action='store_true', help='print each AIS match (private: anonymous, stdout only)')
    ap.add_argument('--report', action='store_true', help='print the numbers quoted in docs/FINDS-SHAPE.md and stop')
    args = ap.parse_args()
    if args.report: report(); raise SystemExit
    if args.validate:
        check = {'ais': validate(verbose=args.verbose), 'repeat': repeat_check(available_sites())}
        VALIDATION.write_text(json.dumps(check, ensure_ascii=False, indent=1) + '\n'); print(json.dumps(check, ensure_ascii=False, indent=1))
    validation = json.loads(VALIDATION.read_text()) if VALIDATION.exists() else None
    sites = args.site or available_sites()
    missing = sorted(set(sites) - set(available_sites()))
    if missing: raise SystemExit(f"no published ships file with cached arrays for {', '.join(missing)}: run scripts/ships/world.py for it first")
    for site in sites: print(summary(shape_site(site, validation)), flush=True)
    sync_module()
