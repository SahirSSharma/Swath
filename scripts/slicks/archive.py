"""Sweep the public ICEYE archive's marine stripmap scenes for slick-shaped open-water patches, then build a
place from a chosen scene. Nothing raw is kept: each scene is read once at a coarse overview and only its summary,
candidates and a small review thumbnail are cached.

  list    stripmap footprints at least 30% sea (Natural Earth 10 m land, public domain); Scan and Scan Wide are left
          out because their products are not radiometrically calibrated (common.UNCALIBRATED)
  sweep   per scene: the COG overview nearest 18 m, sigma0, a coarse land mask (Natural Earth, pulled 1 km back),
          readability, candidates -> work/slicks/archive/sweep/<product>.json and a review JPEG
  shortlist  readable scenes' larger slick-shaped patches well inside the sea, for hand review
          -> work/slicks/archive/shortlist.json
  place   one chosen scene, cropped to a place box, warped north-up at 10 m with its RPCs at sea level (EGM96),
          OpenStreetMap water mask, the same detector as the ship sites, the 200 m check against mapped shore and
          structures (every man-made, seamark, power or bridge feature, fish farm, wreck and communication line, on
          the surface or the sea floor)
          -> work/slicks/archive/<place>.json and preview

  .venv-ml/bin/python scripts/slicks/archive.py list
  .venv-ml/bin/python scripts/slicks/archive.py sweep [--workers 2]
  .venv-ml/bin/python scripts/slicks/archive.py shortlist
  .venv-ml/bin/python scripts/slicks/archive.py place --id mississippi
"""
from __future__ import annotations
import argparse, json, math, os, sys
from pathlib import Path

os.environ.setdefault('PROJ_NETWORK', 'ON')   # EGM96 geoid grid from the PROJ CDN

import cv2
import numpy as np
import rasterio
from PIL import Image, ImageDraw
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import RPCTransformer, from_bounds
from rasterio.windows import Window
from shapely.geometry import box, shape
from shapely.ops import unary_union

from common import (OPEN_WATER_M, ROOT, WORK, curl, db, fill_footprint, find_patches, mapped_features, mapped_m,
                    osm_around, product_meta, readability, sigma0, suffix, to3857, weather)
from sites import SHORE_PULLBACK_M, preview, stem

sys.path.insert(0, str(ROOT / 'scripts/ships'))
FOOTPRINTS = ROOT / 'work/ships/sites/footprints.geojson'      # cached by world.py (stage scenes)
FOOTPRINTS_URL = 'https://iceye-open-data-catalog.s3.amazonaws.com/stac-items/summary/footprint-summary-points.geojson'
NE_LAND = 'https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/ne_10m_land.geojson'
A = WORK / 'archive'
SWEEP_M = 18.0           # overview spacing for the sweep
COARSE_SHORE_M = 1000.0  # Natural Earth is coarse: the sweep keeps 1 km off its shoreline
PLACE_GRID_M = 10.0
MARINE_MODES = ('SM',)   # Scan and Scan Wide: not radiometrically calibrated, so sea readability is unknown
to4326 = Transformer.from_crs(3857, 4326, always_xy=True).transform

# Places built from the archive (bbox west, south, east, north), chosen from the sweep by hand review.
PLACES = {
    'mississippi': {'product': 'ICEYE_DJ0X82_20250813T103112Z_5743224_X13_SM', 'bbox': [-89.33, 29.42, -89.17, 29.54]},
}


# Hand review of every shortlisted scene (frozen 2026-10-08), by the product id's six-character code.
ARCHIVE_REVIEW = {
    'DJ0X82': 'closest look (south): the Breton Sound patch, built as a place and then left out because it lies within 200 m of '
              'a mapped feature; its other shortlisted patches are channels and ponds in the delta marsh',
    'DJ27J0': 'channels and ponds in the delta marsh',
    **{k: 'sea ice' for k in ('1F9EGD', '1F9EYF')},
    **{k: 'low wind (under 3 m/s): calm-sea look-alikes' for k in ('W22P0J', 'QZ1CJM', '9MWKXS', 'MHPX7F', 'QQY37H', 'SR4R1X', 'W21Z0X')},
    'GG54JS': 'fjords and wind shadows behind islands',
    **{k: 'wind shadows behind islands; one compact 1 km² open-water patch (25.68 E, 36.62 N) was the closest call' for k in ('SWD3T2', 'SWDHFU')},
    'U11K1P': 'ship-wake loops',
    **{k: 'whole Tenerife stack scenes: natural-film filaments and swell troughs around the island' for k in ('ETH0SK', 'ETH0SS', 'ETH0ST', 'ETH0SV')},
    'W4G6XX': 'a patch along the swath edge',
    **{k: 'islands, river mouths and their lee' for k in ('RRF26F', 'QZUTFE')},
    '9MUC0E': 'whole San Diego scene: a field of wind-variable patches',
    'D1X7HM': 'whole Panama scene: one small compact patch beside a ship',
}

def geoid_height(lon, lat):
    return -Transformer.from_crs('EPSG:4979', 'EPSG:4326+5773', always_xy=True).transform(lon, lat, 0)[2]


def land():
    path = WORK / 'ne_10m_land.geojson'
    if not path.exists(): path.write_bytes(curl(NE_LAND, timeout=300))
    return [shape(f['geometry']) for f in json.loads(path.read_text())['features']]


# --- list -------------------------------------------------------------------------------------
def stage_list():
    if not FOOTPRINTS.exists(): FOOTPRINTS.parent.mkdir(parents=True, exist_ok=True); FOOTPRINTS.write_bytes(curl(FOOTPRINTS_URL))
    polys = land(); idx = __import__('shapely').STRtree(polys); rows = []
    for f in json.loads(FOOTPRINTS.read_text())['features']:
        p = f['properties']
        if not p.get('datetime') or suffix(p['id']) not in MARINE_MODES: continue
        g = shape(f['geometry']); hit = [polys[i] for i in idx.query(g)]
        lnd = unary_union([h.intersection(g) for h in hit]).area if hit else 0.0
        rows.append({'id': p['id'], 'datetime': p['datetime'], 'href': p['href'], 'sea_fraction': round(1 - lnd / g.area, 3),
                     'centre': [round(g.centroid.x, 3), round(g.centroid.y, 3)]})
    rows = sorted([r for r in rows if r['sea_fraction'] >= 0.3], key=lambda r: -r['sea_fraction'])
    A.mkdir(parents=True, exist_ok=True); (A / 'list.json').write_text(json.dumps(rows, indent=0))
    print(len(rows), 'stripmap scenes at least 30% sea')


# --- sweep ------------------------------------------------------------------------------------
def lattice_lonlat(rpc, shape_, f, height, step=16):
    """lon/lat of every overview pixel: RPCs at sea level on a coarse lattice, bilinear in between."""
    h, w = shape_; gy, gx = np.mgrid[0:h + step:step, 0:w + step:step].astype('float64')
    lon, lat = rpc.xy((gy * f).ravel(), (gx * f).ravel(), zs=np.full(gy.size, height))
    lon, lat = np.asarray(lon).reshape(gy.shape), np.asarray(lat).reshape(gy.shape)
    up = lambda a: cv2.resize(a.astype('float32'), (gx.shape[1] * step, gy.shape[0] * step), interpolation=cv2.INTER_LINEAR)[:h, :w]
    return up(lon), up(lat), (lon, lat)


def coarse_land(lon, lat, polys, bounds):
    w, s, e, n = bounds; res = 0.002; W, H = max(1, math.ceil((e - w) / res)), max(1, math.ceil((n - s) / res))
    T = from_bounds(w, s, e, n, W, H); frame = box(w, s, e, n)
    shapes = [(p.intersection(frame), 1) for p in polys if p.intersects(frame)]
    grid = rasterize(shapes, out_shape=(H, W), transform=T, fill=0, dtype='uint8') if shapes else np.zeros((H, W), 'uint8')
    c = np.clip(((lon - w) / res).astype(int), 0, W - 1); r = np.clip(((n - lat) / res).astype(int), 0, H - 1)
    return grid[r, c].astype(bool)


def sweep_one(row, polys):
    out = A / 'sweep' / f"{row['id']}.json"
    if out.exists(): return json.loads(out.read_text())
    item = json.loads(curl(row['href'])); url = item['assets']['grd-cog']['href']; meta = product_meta(row['id'], url)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='180', GDAL_HTTP_MAX_RETRY='4', GDAL_HTTP_RETRY_DELAY='2'):
        with rasterio.open('/vsicurl/' + url) as src:
            rpc = RPCTransformer(src.rpcs); c0 = rpc.xy(src.height // 2, src.width // 2, zs=0)
            h0 = geoid_height(*c0)
            (lo1, la1), (lo2, la2) = [rpc.xy(src.height // 2, src.width // 2 + d, zs=h0) for d in (0, 100)]
            spacing = math.hypot((lo2 - lo1) * 111320 * math.cos(math.radians(la1)), (la2 - la1) * 110570) / 100
            f = max([1] + [o for o in src.overviews(1) if spacing * o <= SWEEP_M * 1.2])
            dn = src.read(1, out_shape=(math.ceil(src.height / f), math.ceil(src.width / f))).astype('float32')
    dn[dn == 0] = np.nan
    dn, valid = fill_footprint(dn); s0 = sigma0(dn, meta); grid_m = spacing * f
    lon, lat, (llon, llat) = lattice_lonlat(rpc, s0.shape, f, h0)
    bounds = [float(np.nanmin(llon)), float(np.nanmin(llat)), float(np.nanmax(llon)), float(np.nanmax(llat))]
    lnd = coarse_land(lon, lat, polys, bounds)
    k = int(round(COARSE_SHORE_M / grid_m)) * 2 + 1
    water = ~cv2.dilate(lnd.astype('uint8'), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))).astype(bool) & valid
    cells, cands = find_patches(s0, water, valid, grid_m, shore_px=cv2.distanceTransform(water.astype('uint8'), cv2.DIST_L2, 5))
    sea = readability(cells['water_db'], suffix(row['id']))
    b = cells['block']; keep = []
    for c in cands:
        x, y = c.pop('centroid_cell'); r_, c_ = int(min(y * b, lon.shape[0] - 1)), int(min(x * b, lon.shape[1] - 1))
        c['lon'], c['lat'] = round(float(lon[r_, c_]), 5), round(float(lat[r_, c_]), 5)
        c['coarse_shore_m'] = c.pop('shore_m') + COARSE_SHORE_M
        c['outline_px'] = [[x_ * b, y_ * b] for x_, y_ in c.pop('outline_cell')]; c.pop('cells')
        keep.append(c)
    wx = weather(row['centre'][0], row['centre'][1], row['datetime']) if cells['water_db'] is not None else None
    res = {'id': row['id'], 'datetime': row['datetime'], 'url': url, 'overview': f, 'grid_m': round(grid_m, 1), 'shape': list(s0.shape),
           'bounds': bounds, 'sea_fraction': row['sea_fraction'], 'sea': sea, 'water_km2': cells['water_km2'], 'weather': wx,
           'incidence_deg': meta['incidence_deg'], 'candidates': keep}
    review(res, s0, valid, cells['water_db'])
    out.parent.mkdir(parents=True, exist_ok=True); out.write_text(json.dumps(res))
    best = max([c['score'] for c in keep if not c['target_m'] or c['target_m'] >= OPEN_WATER_M], default=0)
    print(f"{row['id'][:40]:40s} {row['sea_fraction']:.2f} {sea['state']:10s} {sea['water_db']} dB  cands {len(keep):3d}  best {best:.2f}", flush=True)
    return res


def review(res, s0, valid, water_db):
    """A small JPEG of the scene with candidate outlines, for hand review only (never published)."""
    if water_db is None: return
    H, W = s0.shape; k = max(1, math.ceil(max(H, W) / 1400))
    small = cv2.resize(np.where(valid, s0, 0).astype('float32'), (W // k, H // k), interpolation=cv2.INTER_AREA)
    g = (np.clip((db(small) - (water_db - 10)) / 20, 0, 1) * 255).astype('uint8')
    im = Image.fromarray(g).convert('RGB'); dr = ImageDraw.Draw(im)
    for c in res['candidates']:
        if c['score'] < 0.3: continue
        pts = [(x / k, y / k) for x, y in c['outline_px']]
        dr.line(pts + [pts[0]], fill=(255, 60, 60) if (c['target_m'] or 1e9) < OPEN_WATER_M else (60, 255, 60), width=2)
        dr.text(pts[0], f"{c['score']:.2f}", fill=(255, 255, 0))
    im.save(A / 'sweep' / f"{res['id']}.jpg", quality=70)


_POLYS = None


def _sweep_safe(row):
    global _POLYS
    if _POLYS is None: _POLYS = land()
    try: sweep_one(row, _POLYS)
    except Exception as e: print('failed', row['id'], repr(e)[:200], flush=True)


def stage_sweep(workers):
    """One process per worker (GDAL handles are not shared across threads)."""
    from concurrent.futures import ProcessPoolExecutor
    rows = json.loads((A / 'list.json').read_text()); (A / 'sweep').mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(max_workers=workers) as pool: list(pool.map(_sweep_safe, rows))


# --- shortlist --------------------------------------------------------------------------------
SHORT_SCORE, SHORT_KM2, SHORT_COAST_M = 0.5, 0.1, 3000.0


def stage_shortlist():
    """Readable scenes' patches with score >= 0.5, area >= 0.1 km², not cut by the image edge, clear of bright targets
    and at least 3 km inside the sea as Natural Earth draws it (2 km beyond its 1 km pull-back, and 2 km from the
    footprint edge). Natural Earth still misses small islands, marsh and some fjords, so every survivor is looked at
    by hand, and a chosen one is checked against OpenStreetMap by the place stage."""
    out = []
    for f in sorted((A / 'sweep').glob('*.json')):
        r = json.loads(f.read_text())
        if r['sea']['state'] != 'readable': continue
        for c in r['candidates']:
            if (c['score'] >= SHORT_SCORE and c['area_km2'] >= SHORT_KM2 and not c['clipped'] and c['coarse_shore_m'] >= SHORT_COAST_M
                    and (c['target_m'] is None or c['target_m'] >= OPEN_WATER_M)):
                out.append({'id': r['id'], 'score': c['score'], 'area_km2': c['area_km2'], 'length_km': c['length_km'],
                            'elongation': c['elongation'], 'contrast_db': c['contrast_db'], 'lon': c['lon'], 'lat': c['lat'],
                            'coarse_shore_m': c['coarse_shore_m'], 'wind_ms': (r['weather'] or {}).get('wind_ms'),
                            'rain_mm': (r['weather'] or {}).get('precip_mm')})
    (A / 'shortlist.json').write_text(json.dumps(out, indent=0))
    print(len(out), 'patches in', len({o['id'] for o in out}), 'scenes')
    for o in sorted(out, key=lambda o: -o['score']): print(' ', o['id'], o['score'], o['area_km2'], o['length_km'], o['elongation'],
                                                          o['contrast_db'], o['coarse_shore_m'], o['wind_ms'], o['rain_mm'], o['lon'], o['lat'])


# --- place ------------------------------------------------------------------------------------
def warp(url, T, W, H, height):
    """Product window on a north-up grid at the place's spacing; DN 0 inside the footprint stays data."""
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='180', GDAL_HTTP_MAX_RETRY='4', GDAL_HTTP_RETRY_DELAY='2'):
        with rasterio.open('/vsicurl/' + url) as src:
            rpc = RPCTransformer(src.rpcs)
            gy, gx = np.mgrid[0:H + 16:16, 0:W + 16:16].astype('float64')
            X, Y = T * (gx, gy); lon, lat = to4326(X, Y)
            rows, cols = rpc.rowcol(lon.ravel(), lat.ravel(), zs=np.full(lon.size, height), op=lambda a: a)
            rows, cols = np.asarray(rows).reshape(gx.shape), np.asarray(cols).reshape(gx.shape)
            inside = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
            r0, r1 = int(max(0, rows[inside].min() - 32)), int(min(src.height, rows[inside].max() + 32))
            c0, c1 = int(max(0, cols[inside].min() - 32)), int(min(src.width, cols[inside].max() + 32))
            lon_c, lat_c = rpc.xy([src.height // 2] * 2, [src.width // 2, src.width // 2 + 100], zs=[height] * 2)
            spacing = math.hypot((lon_c[1] - lon_c[0]) * 111320 * math.cos(math.radians(lat_c[0])), (lat_c[1] - lat_c[0]) * 110570) / 100
            f = max([1] + [o for o in src.overviews(1) if spacing * o <= PLACE_GRID_M])
            a = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), out_shape=(math.ceil((r1 - r0) / f), math.ceil((c1 - c0) / f))).astype('float32')
    footprint = (a > 0).astype('uint8')
    footprint = cv2.morphologyEx(footprint, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    k = round(PLACE_GRID_M / (f * spacing))
    if k >= 2: a = cv2.blur(a, (k, k))
    def up(m):
        big = cv2.resize(m.astype('float32'), None, fx=16, fy=16, interpolation=cv2.INTER_LINEAR)
        return cv2.warpAffine(big, np.float32([[1, 0, -7.5], [0, 1, -7.5]]), (big.shape[1], big.shape[0]), borderMode=cv2.BORDER_REPLICATE)[:H, :W]
    mr, mc = up((rows - r0) / f), up((cols - c0) / f)
    out = cv2.remap(a, mc, mr, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    valid = cv2.remap(footprint, mc, mr, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=0).astype(bool)
    return out, valid, {'overview': f, 'native_spacing_m': round(spacing, 2)}


def stage_place(pid_place):
    import world
    spec = PLACES[pid_place]; pid = spec['product']; d = A / pid_place; d.mkdir(parents=True, exist_ok=True)
    sw = json.loads((A / 'sweep' / f'{pid}.json').read_text())
    w, s, e, n = spec['bbox']; lat0 = (s + n) / 2; N = geoid_height((w + e) / 2, lat0)
    (gx0, gy0), (gx1, gy1) = to3857(w, s), to3857(e, n); px = PLACE_GRID_M / math.cos(math.radians(lat0))
    W, H = round((gx1 - gx0) / px), round((gy1 - gy0) / px); T = from_bounds(gx0, gy0, gx1, gy1, W, H)
    dn, valid, info = warp(sw['url'], T, W, H, N)
    meta = product_meta(pid, sw['url']); s0 = sigma0(dn, meta)
    osm = osm_around(d / 'osm.json', spec['bbox'])
    x0, y1 = T * (0, 0); x1, y0 = T * (W, H); frame = box(x0 - 500, y0 - 500, x1 + 500, y1 + 500)
    water = unary_union([world.sea_polygon(osm, frame)] + world.water_polygons(osm)).intersection(frame)
    kk = 1 / math.cos(math.radians(lat0))
    water = water.difference(world.structures(osm, lat0)).buffer(-SHORE_PULLBACK_M * kk)
    sea = rasterize([(water, 1)], out_shape=(H, W), transform=T, fill=0, dtype='uint8').astype(bool) if not water.is_empty else np.zeros((H, W), bool)
    ground = abs(T.a) * math.cos(math.radians(lat0))   # metres per pixel on the ground
    cells, cands = find_patches(s0, sea, valid, ground, shore_px=cv2.distanceTransform(sea.astype('uint8'), cv2.DIST_L2, 5))
    sea_state = readability(cells['water_db'], suffix(pid))
    feats = mapped_features(osm); b = cells['block']
    for c in cands:
        c['shore_m'] = c['shore_m'] + SHORE_PULLBACK_M
        px = lambda x, y: to4326(*(T * (x * b, y * b)))
        c['lon'], c['lat'] = [round(v, 6) for v in px(*c.pop('centroid_cell'))]
        c['outline'] = [[round(v, 6) for v in px(x, y)] for x, y in c.pop('outline_cell')]
        c['mapped_m'] = mapped_m(c['outline'], feats, lat0)
        if c['mapped_m'] is not None: c['shore_m'] = min(c['shore_m'], c['mapped_m'])   # mapped shore beyond the frame counts too
        c['wind'] = weather(c['lon'], c['lat'], sw['datetime'])
        c['drop'] = ('near shore or a structure' if c['shore_m'] < OPEN_WATER_M else
                     'near a ship-like return' if c['target_m'] is not None and c['target_m'] < OPEN_WATER_M else None)
    img = A / f'{pid_place}-{stem(sw["datetime"])}.webp'; preview(s0, valid, cells['water_db'], img)
    (west, north), (east, south) = to4326(*(T * (0, 0))), to4326(*(T * (W, H)))
    item = json.loads(curl(next(r for r in json.loads((A / 'list.json').read_text()) if r['id'] == pid)['href']))
    meta_url = next(l['href'] for l in item['links'] if l['rel'] == 'self')
    result = {'id': pid_place, 'bounds': [west, south, east, north], 'pixel_m': round(ground, 2), 'warp': info,
              'passes': [{'datetime': sw['datetime'], 'products': [{'id': pid, 'source_url': sw['url'], 'metadata_url': meta_url}],
                          'modes': [suffix(pid)], 'sea': sea_state, 'water_km2': cells['water_km2'], 'water_sd_db': cells['water_sd_db'],
                          'weather': weather((w + e) / 2, (s + n) / 2, sw['datetime']), 'preview': img.name, 'candidates': cands}]}
    (A / f'{pid_place}.json').write_text(json.dumps(result))
    for c in sorted(cands, key=lambda c: -c['score'])[:12]:
        print(pid_place, c['score'], c['area_km2'], c['length_km'], c['elongation'], c['contrast_db'], c['edge_db'], 'shore', c['shore_m'],
              'mapped', c['mapped_m'], 'target', c['target_m'], c['wind']['wind_ms'], c['drop'], c['lon'], c['lat'])
    print(pid_place, sea_state, 'water', cells['water_km2'], 'km2')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('stage', choices=['list', 'sweep', 'shortlist', 'place'])
    ap.add_argument('--workers', type=int, default=2); ap.add_argument('--id', action='append'); args = ap.parse_args()
    if args.stage == 'list': stage_list()
    elif args.stage == 'sweep': stage_sweep(args.workers)
    elif args.stage == 'shortlist': stage_shortlist()
    else:
        for i in args.id or list(PLACES): stage_place(i)
