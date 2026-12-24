"""Shared pieces of the slick finder: calibration, sea readability, the patch detector, its score, mapped shore and
structures, and wind.

Everything here is classical image processing on calibrated radar backscatter; nothing is trained.
docs/FINDS-SLICKS.md explains each step and its limits.
"""
from __future__ import annotations
import json, math, subprocess, time, urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
from scipy import ndimage
from pyproj import Transformer
from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'work/slicks'
OUT = ROOT / 'src/swath_observatory/data/finds/slicks'

CELL_M = 20.0            # analysis cell: speckle averaged over 20 m x 20 m
BG_M = 1500.0            # local water background window
SMOOTH_CELLS = 3         # 60 m smoothing of the contrast map
THRESHOLD_DB = -3.0      # a cell is a candidate when it is at least 3 dB below its local water background
MIN_KM2 = 0.02           # smallest patch kept (50 cells)
CLIP_ABOVE_DB = 6.0      # bright returns are clipped to water median + 6 dB before the background is taken
READABLE_MARGIN_DB = 6.0 # water must sit this far above the mode's worst-case noise floor (NESZ)
OPEN_WATER_M = 200.0     # nothing kept within this distance of shore, structures or ship-like returns
LOW_WIND_MS = 3.0        # below this the whole sea is smooth and look-alikes dominate
RAIN_MM = 1.0            # ERA5 rain in the image hour at or above this: rain cells are a common look-alike

# Noise-equivalent sigma zero, worst (highest) value of each mode's scene-centre range, dB.
# ICEYE SAR Product Specification 6.0.5, sar.iceye.com/6.0.5/productspecification/imagingmodes/ (tables 2-3, 2-7, 2-11, 2-15, 2-19).
# Keyed by the product-id suffix. Spot Precise and Spot Fine 3-look products have no published value: readability unknown.
NESZ_HI = {'SM': -20.0, 'SC': -21.5, 'SCW': -20.0, 'SLH': -15.0, 'SLF': -11.0, 'SLF1L': -4.0, 'SLF2L': -7.0,
           'SLEA': -15.0, 'SLED': -15.0, 'SLEDF': -15.0, 'SLEDP': -12.0}
# Scan and Scan Wide GRD products are not radiometrically calibrated (same specification, table 2-20, and
# foundations/radiometric: "Scan mode products are not currently calibrated"), so their sea readability is unknown.
UNCALIBRATED = ('SC', 'SCW')
MODE_NAME = {'SM': 'Strip', 'SC': 'Scan', 'SCW': 'Scan Wide', 'SLH': 'Spot', 'SLF': 'Spot Fine', 'SLF1L': 'Spot Fine 1-look',
             'SLF2L': 'Spot Fine 2-looks', 'SLF3L': 'Spot Fine 3-looks', 'SLEA': 'Spot Extended Area', 'SLED': 'Dwell',
             'SLEDF': 'Dwell Fine', 'SLEDP': 'Dwell Precise', 'SLP3L': 'Spot Precise'}


def db(x):
    return 10 * np.log10(np.maximum(x, 1e-12))


def curl(url, timeout=120):
    for attempt in range(4):
        try:
            return subprocess.check_output(['curl', '-L', '--fail', '--silent', '--show-error', '--max-time', str(timeout),
                                            '-A', 'swath-observatory/1.0 (research; slick candidates)', url])
        except subprocess.CalledProcessError:
            if attempt == 3: raise
            time.sleep(2 + 3 * attempt)


# --- calibration ----------------------------------------------------------------------------
def suffix(pid):
    return pid.split('_')[-1]


def product_meta(pid, tif_url):
    """Calibration factor from the product's _GRD.json and the COG band's scale and offset, cached per product.

    sigma0 = CF * (DN * scale + offset)^2. ICEYE documents sigma0 = CF * |DN_GRD|^2; the open-data COGs store DN with a
    per-product GDAL scale and offset, and only with them do simultaneous tiles of one pass agree (within 2.1 dB).
    """
    path = WORK / 'meta' / f'{pid}.json'
    if path.exists(): return json.loads(path.read_text())
    import rasterio
    props = json.loads(curl(tif_url.replace('_GRD.tif', '_GRD.json')))['properties']
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_MAX_RETRY='4', GDAL_HTTP_RETRY_DELAY='2'):
        with rasterio.open('/vsicurl/' + tif_url) as src:
            scale, offset = float(src.scales[0]), float(src.offsets[0])
            size, overviews = [src.width, src.height], src.overviews(1)
    meta = {'id': pid, 'cf': float(props['iceye:calibration_factor']), 'scale': scale, 'offset': offset,
            'incidence_deg': round(float(props['view:incidence_angle']), 2), 'datetime': props['datetime'],
            'size': size, 'overviews': overviews, 'mode': suffix(pid)}
    path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(meta))
    return meta


def sigma0(dn, meta):
    amp = np.clip(np.nan_to_num(dn).astype('float64') * meta['scale'] + meta['offset'], 0, None)
    return (meta['cf'] * amp * amp).astype('float32')


def fill_footprint(dn):
    """Pixels with DN 0 are the faintest speckle on calm water, not missing data: keep them inside the footprint."""
    fin = np.isfinite(dn)
    closed = cv2.morphologyEx(fin.astype('uint8'), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    hull = ndimage.binary_fill_holes(closed.astype(bool))
    return np.where(hull & ~fin, 0.0, dn), hull


# --- sea readability ------------------------------------------------------------------------
def readability(water_db, mode):
    """'readable' when calm-water texture sits clearly above the noise floor, so a patch 3 dB lower is still above it."""
    nesz = NESZ_HI.get(mode)
    if water_db is None: return {'state': 'unreadable', 'water_db': None, 'nesz_db': nesz, 'margin_db': None}
    if nesz is None or mode in UNCALIBRATED: return {'state': 'unknown', 'water_db': round(water_db, 1), 'nesz_db': nesz, 'margin_db': None}
    margin = round(water_db - nesz, 1)   # rounded before the test, so the shown margin and the state always agree
    return {'state': 'readable' if margin >= READABLE_MARGIN_DB else 'unreadable', 'water_db': round(water_db, 1),
            'nesz_db': nesz, 'margin_db': margin}


# --- detector -------------------------------------------------------------------------------
def block_mean(a, w, b):
    H, W = (a.shape[0] // b) * b, (a.shape[1] // b) * b
    a, w = a[:H, :W], w[:H, :W].astype('float64')
    num = (np.nan_to_num(a) * w).reshape(H // b, b, W // b, b).sum((1, 3))
    den = w.reshape(H // b, b, W // b, b).sum((1, 3))
    return num, den


def block_min(a, b):
    H, W = (a.shape[0] // b) * b, (a.shape[1] // b) * b
    return a[:H, :W].reshape(H // b, b, W // b, b).min((1, 3))


def norm_box(x, w, k):
    num = cv2.boxFilter(x * w, -1, (k, k), normalize=False, borderType=cv2.BORDER_CONSTANT)
    den = cv2.boxFilter(w, -1, (k, k), normalize=False, borderType=cv2.BORDER_CONSTANT)
    return num / np.maximum(den, 1e-9), den


def score_of(c):
    """Slick-shape score, 0-1: the plain mean of four terms, each clipped to 0-1.

    depth      contrast below local water, 3 dB -> 0, 8 dB -> 1
    edges      mean backscatter gradient across the outline, 0.5 -> 0, 3 dB per 20 m -> 1
    elongation ratio of the spreads along the two principal axes (second moments), 1.5 -> 0, 6 -> 1
    size       area, 0.02 km2 -> 0, 2 km2 -> 1 (log scale)
    Fixed from radar reasoning before any outside data was looked at; not a probability.
    """
    terms = score_terms(c)
    return round(float(np.mean(list(terms.values()))), 3)


def score_terms(c):
    clip = lambda v: float(min(1.0, max(0.0, v)))
    return {'depth': clip((-c['contrast_db'] - 3) / 5), 'edges': clip((c['edge_db'] - 0.5) / 2.5),
            'elongation': clip((c['elongation'] - 1.5) / 4.5), 'size': clip(math.log10(max(c['area_km2'], 1e-6) / 0.02) / 2)}


def find_patches(s0, water, valid, grid_m, exclude=None, shore_px=None, targets=None):
    """Connected areas of sea clearly below their local water background.

    s0       linear sigma0 on a grid of grid_m metres
    water    bool, sea pixels (land, structures and their margins removed)
    valid    bool, inside the image footprint
    exclude  bool or None, pixels that are neither background nor candidate (ship-like returns plus a margin)
    shore_px float or None, distance of each pixel to the nearest non-sea pixel, in pixels
    targets  bool or None, known ship-like returns; with the small bright spots found here they give target_m
    Returns (cells, candidates); candidates carry cell-index outlines, features and the score.
    """
    b = max(1, round(CELL_M / grid_m)); cell_m = b * grid_m
    usable = water & cv2.erode(valid.astype('uint8'), np.ones((5, 5), np.uint8)).astype(bool)
    if exclude is not None: usable &= ~exclude
    num, den = block_mean(s0, usable, b)
    w = (den / (b * b) > 0.9).astype('float32')
    v = db(np.maximum(np.where(w > 0, num / np.maximum(den, 1), 0), 1e-9)).astype('float32'); del num, den
    foot = block_mean(valid.astype('float32'), np.ones(valid.shape, 'float32'), b)[0] / (b * b) > 0.5
    shore = block_min(shore_px, b) * grid_m if shore_px is not None else None
    tcells = block_mean(targets.astype('float32'), np.ones(targets.shape, 'float32'), b)[0] > 0 if targets is not None else None
    cells, out = patches_in_cells(v, w, foot, cell_m, shore, tcells)
    cells['block'] = b
    return cells, out


def patches_in_cells(v, w, foot, cell_m, shore=None, targets=None):
    """The detector on a grid of cells: v backscatter in dB, w 1 where the cell is usable sea, foot True inside the
    image, shore metres to the nearest non-sea cell, targets known ship-like returns. Also used by evaluate.py."""
    if not (w > 0).any(): return {'water_db': None, 'water_sd_db': None, 'water_km2': 0.0, 'cell_m': cell_m}, []
    med = float(np.median(v[w > 0]))
    bgk = int(round(BG_M / cell_m)) | 1
    clipped = np.where(w > 0, np.minimum(v, med + CLIP_ABOVE_DB), 0).astype('float32')
    # Two passes: patches found in the first are left out of the background in the second, so a patch wider
    # than the window does not pull its own background down and fall apart.
    wb = w
    for _ in range(2):
        bg, support = norm_box(clipped, wb, bgk)
        contrast = np.where(w > 0, v - bg, 0).astype('float32')
        smooth, _ = norm_box(contrast, w, SMOOTH_CELLS)
        low = (smooth < THRESHOLD_DB) & (w > 0) & (support > 0.3 * bgk * bgk)
        wb = w * (1 - cv2.dilate(low.astype('uint8'), np.ones((5, 5), np.uint8)))
    del bg, support, contrast, clipped, wb
    low = cv2.morphologyEx(low.astype('uint8'), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, lab, st, _ = cv2.connectedComponentsWithStats(low, connectivity=8)
    sd = float(1.4826 * np.median(np.abs(v[w > 0] - med)))
    cells = {'water_db': med, 'water_sd_db': round(sd, 2), 'water_km2': round(float(w.sum()) * cell_m * cell_m * 1e-6, 1), 'cell_m': cell_m}
    big = [i for i in range(1, n) if st[i, cv2.CC_STAT_AREA] * cell_m * cell_m * 1e-6 >= MIN_KM2]
    if not big: return cells, []
    hot = bright_targets(v, w, cell_m)
    if targets is not None: hot |= targets
    near = distance_to(hot, cell_m)
    H, W = lab.shape; cell_km2 = cell_m * cell_m * 1e-6; out = []
    for i in big:
        x0, y0, ww, hh = st[i, :4]
        sl = (slice(max(0, y0 - 3), min(H, y0 + hh + 3)), slice(max(0, x0 - 3), min(W, x0 + ww + 3)))
        oy, ox = sl[0].start, sl[1].start
        m = lab[sl] == i; ys, xs = np.nonzero(m)
        cov = np.cov(np.vstack([xs, ys])) if len(xs) > 2 else np.eye(2)
        ev = np.sort(np.linalg.eigvalsh(cov))[::-1]
        ring = cv2.dilate(m.astype('uint8'), np.ones((3, 3), np.uint8)).astype(bool) & ~m & (w[sl] > 0)
        # Gradient on sea cells only: a difference that reaches a non-sea cell (land, image edge, ship margin) is left out.
        gy, gx = np.gradient(np.where(w[sl] > 0, v[sl], np.nan)); grad = np.hypot(gx, gy) * (CELL_M / cell_m)   # dB per 20 m
        edge = grad[ring]; edge = edge[np.isfinite(edge)]
        poly = outline(m, (-ox, -oy, W - ox, H - oy)) + [ox, oy]
        touches = bool((cv2.dilate(m.astype('uint8'), np.ones((5, 5), np.uint8)).astype(bool) & ~foot[sl]).any()) or \
            y0 <= 1 or x0 <= 1 or y0 + hh >= H - 1 or x0 + ww >= W - 1
        length, width = extent(m)
        c = {'area_km2': round(float(st[i, cv2.CC_STAT_AREA] * cell_km2), 4),
             'length_km': round(length * cell_m / 1000, 2), 'width_km': round(width * cell_m / 1000, 2),
             'extent_m': round(length * cell_m),
             'elongation': round(float(math.sqrt(ev[0] / max(ev[1], 1e-9))), 1),
             'contrast_db': round(float(smooth[sl][m].mean()), 1), 'min_contrast_db': round(float(smooth[sl][m].min()), 1),
             'sigma0_db': round(float(db((10 ** (v[sl][m] / 10)).mean())), 1),
             'edge_db': round(float(edge.mean()) if edge.size else 0.0, 2),
             'clipped': bool(touches),
             'shore_m': None if shore is None else round(float(shore[sl][m].min())),
             'target_m': None if not np.isfinite(near[sl][m].min()) else round(float(near[sl][m].min())),
             'centroid_cell': [float(xs.mean() + ox + 0.5), float(ys.mean() + oy + 0.5)],
             'outline_cell': poly.tolist(), 'cells': [int(x0), int(y0), int(x0 + ww), int(y0 + hh)]}
        c['score'] = score_of(c)
        out.append(c)
    return cells, out


def extent(m):
    """Length and width of a cell mask's squares, in cells: the longest end-to-end distance across the patch and the
    narrowest strip that holds it (maximum and minimum caliper widths of the convex hull). Elongation, a score term,
    is the second-moment ratio instead; a 4-sigma length would overstate a straight filament by about 15%."""
    ys, xs = np.nonzero(m)
    corners = np.concatenate([np.stack([xs + dx, ys + dy], 1) for dx in (0, 1) for dy in (0, 1)]).astype('float32')
    hull = cv2.convexHull(corners)[:, 0, :].astype('float64')
    length = float(np.linalg.norm(hull[:, None] - hull[None], axis=2).max())
    edges = np.roll(hull, -1, axis=0) - hull; normals = np.stack([-edges[:, 1], edges[:, 0]], 1) / np.linalg.norm(edges, axis=1)[:, None]
    across = hull @ normals.T
    return length, float((across.max(0) - across.min(0)).min())


def outline(m, frame):
    """Outer ring of a cell mask along the cells' outer edges, simplified to within 0.8 cell and kept inside frame
    (x0, y0, x1, y1: the cell grid), as a simple polygon (cell x, y; cell (i, j) spans i..i+1, j..j+1), so it encloses
    the cells that area_km2 and length_km count. A ring through the edge cells' centres would sit half a cell inside
    them and enclose about 80% of the area."""
    ys, xs = np.nonzero(m)
    # Cells that only touch at a corner belong to one patch (8-connected): a 0.01-cell mitre buffer joins them.
    g = unary_union([box(x, y, x + 1, y + 1) for x, y in zip(xs.tolist(), ys.tolist())]).buffer(0.01, join_style=2)
    g = Polygon(max(getattr(g, 'geoms', [g]), key=lambda q: q.area).exterior).simplify(0.8, preserve_topology=True)
    # Kept a hundredth of a cell inside the frame, so lon, lat rounded to 6 decimals stay inside the preview bounds.
    x0, y0, x1, y1 = frame; g = g.intersection(box(x0 + 0.01, y0 + 0.01, x1 - 0.01, y1 - 0.01))
    g = max(getattr(g, 'geoms', [g]), key=lambda q: q.area)
    return np.asarray(g.exterior.coords[:-1], 'float64')


def bright_targets(v, w, cell_m, rise_db=10.0, max_km2=0.02):
    """Small, very bright spots on the sea (ship-like returns, buoys, unmapped platforms), as a cell mask."""
    med = np.median(v[w > 0]); hot = ((v > med + rise_db) & (w > 0)).astype('uint8')
    n, lab, st, _ = cv2.connectedComponentsWithStats(hot, connectivity=8)
    keep = np.zeros(n, bool); keep[1:] = st[1:, cv2.CC_STAT_AREA] * cell_m * cell_m * 1e-6 <= max_km2
    return keep[lab]


def distance_to(mask, cell_m):
    """Distance of every cell to the nearest True cell of mask, in metres (inf when there is none)."""
    if not mask.any(): return np.full(mask.shape, np.inf)
    return cv2.distanceTransform((~mask).astype('uint8'), cv2.DIST_L2, 5) * cell_m


# --- mapped shore and structures --------------------------------------------------------------
OVERPASS = ('https://overpass-api.de/api/interpreter', 'https://z.overpass-api.de/api/interpreter',
            'https://lz4.overpass-api.de/api/interpreter')
to3857 = Transformer.from_crs(4326, 3857, always_xy=True).transform


def overpass(bbox, rounds=5):
    """OpenStreetMap around bbox (w, s, e, n) plus 0.02 degrees: coastline, every man-made, seamark, power and bridge
    feature, fish farms (landuse=aquaculture), wrecks, communication and telecom lines (submarine cables), and water
    areas (for the archive places' water mask)."""
    w, s, e, n = bbox; bb = f'({s - 0.02},{w - 0.02},{n + 0.02},{e + 0.02})'
    q = (f'[out:json][timeout:180];(way["natural"="coastline"]{bb};nwr["man_made"]{bb};nwr["seamark:type"]{bb};'
         f'nwr["power"]{bb};way["bridge"]{bb};nwr["landuse"="aquaculture"]{bb};nwr["historic"="wreck"]{bb};'
         f'nwr["communication"="line"]{bb};nwr["telecom"="line"]{bb};way["natural"="water"]{bb};relation["natural"="water"]{bb};'
         f'way["waterway"="riverbank"]{bb};relation["waterway"="riverbank"]{bb};);out geom;')
    for attempt in range(rounds):
        for endpoint in OVERPASS:
            try: osm = json.loads(curl(f'{endpoint}?data={urllib.parse.quote(q)}', timeout=200))
            except (subprocess.CalledProcessError, json.JSONDecodeError): continue
            if not osm.get('remark'): return osm   # a remark means the server stopped early and the answer is partial
        time.sleep(15 * (attempt + 1))   # public servers answer 504 when busy: back off and try again
    raise SystemExit('No Overpass endpoint answered')


def osm_around(path, bbox):
    """The overpass() response for bbox, cached at path."""
    if not path.exists(): path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(overpass(bbox)))
    return json.loads(path.read_text())


def mapped(t):
    """The tags of a feature a patch must keep OPEN_WATER_M from (mapped_features)."""
    return (t.get('natural') == 'coastline' or 'man_made' in t or 'seamark:type' in t or 'power' in t or 'bridge' in t
            or t.get('landuse') == 'aquaculture' or t.get('historic') == 'wreck' or t.get('communication') == 'line'
            or t.get('telecom') == 'line')


def mapped_features(osm):
    """Everything mapped that a patch must keep OPEN_WATER_M from, in EPSG:3857: coastline and every man-made, seamark,
    power or bridge feature, fish farm, wreck and communication or telecom line, on the surface or on the sea floor. A
    patch over a mapped pipeline, cable, outfall, wreck, fish farm or buoy would imply a source, so seabed features
    count as much as piers and platforms. A closed fish-farm way is an area, so a patch inside it is at 0 m."""
    geoms = []
    for e in osm['elements']:
        t = e.get('tags', {})
        if not mapped(t): continue
        if e['type'] == 'node': geoms.append(Point(to3857(e['lon'], e['lat'])))
        elif e['type'] == 'way' and e.get('geometry'):
            ring = [to3857(p['lon'], p['lat']) for p in e['geometry']]
            area = t.get('landuse') == 'aquaculture' and len(ring) >= 4 and ring[0] == ring[-1]
            geoms.append(Polygon(ring).buffer(0) if area else LineString(ring))
        elif e['type'] == 'relation':
            for m in e.get('members', []):
                if m.get('geometry'): geoms.append(LineString([to3857(p['lon'], p['lat']) for p in m['geometry']]))
    return unary_union(geoms) if geoms else None


def mapped_m(outline_lonlat, feats, lat0):
    """Ground metres from a patch outline to the nearest mapped feature (None when nothing is mapped)."""
    if feats is None: return None
    return round(Polygon([to3857(*q) for q in outline_lonlat]).buffer(0).distance(feats) * math.cos(math.radians(lat0)))


# --- wind -----------------------------------------------------------------------------------
def weather(lon, lat, when):
    """ERA5 10 m wind (m/s) and precipitation at the image time, from the Open-Meteo archive API.

    precip_mm is the ERA5 total for the hour that contains the image (Open-Meteo stamps each hour's sum at its end).

    Nearest 0.25 degree ERA5 cell; wind linearly interpolated between the two hours around the image.
    Weather data by Open-Meteo.com (CC BY 4.0); ERA5 by the Copernicus Climate Change Service.
    """
    t = datetime.fromisoformat(when.replace('Z', '+00:00')).replace(tzinfo=None)
    glat, glon = round(lat * 4) / 4, round(lon * 4) / 4
    days = sorted({t.date().isoformat(), (t + timedelta(hours=1)).date().isoformat()})
    path = WORK / 'weather' / f'{glat:.2f}_{glon:.2f}_{days[0]}_{days[-1]}.json'
    if not path.exists():
        url = (f'https://archive-api.open-meteo.com/v1/archive?latitude={glat}&longitude={glon}&start_date={days[0]}&end_date={days[-1]}'
               '&hourly=wind_speed_10m,wind_direction_10m,precipitation&wind_speed_unit=ms&models=era5&timezone=GMT')
        data = json.loads(curl(url)); assert data['hourly_units']['wind_speed_10m'] == 'm/s'
        path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(data))
    h = json.loads(path.read_text())['hourly']
    times = [datetime.fromisoformat(x) for x in h['time']]
    k = max(i for i, x in enumerate(times) if x <= t); f = (t - times[k]).total_seconds() / 3600
    wind = h['wind_speed_10m'][k] * (1 - f) + h['wind_speed_10m'][min(k + 1, len(times) - 1)] * f
    end = min(k + 1 if f > 0 else k, len(times) - 1)
    return {'wind_ms': round(wind, 1), 'precip_mm': h['precipitation'][end], 'hour': h['time'][k], 'cell': [glon, glat]}
