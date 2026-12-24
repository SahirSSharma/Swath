"""Run the ship detector over well-known harbours and straits in the public ICEYE archive.

Each site gets its own data file for the explorer's Ships step. Stages, cached under
work/ships/sites/<id>/ (run all, or name one with --stage):

  scenes   pick GRD products whose footprint covers the site (spot and strip modes; scan
           modes at 15 m are too coarse for boats) and group them into passes
  warp     read each product's window from the COG overview nearest 2.5 m and place it on a
           north-up ~2.5 m grid with the product's RPCs at sea level (EGM96 geoid height);
           tiles of one pass are mosaicked
  mask     OpenStreetMap sea and inland water, minus piers, breakwaters, bridges and fixed
           marine structures, pulled back from shore
  detect   two scales, merged: 200 px tiles upsampled 4x (the Tenerife setting, small boats)
           and 640 px tiles at 1x for ships too long to fit a small tile
  publish  WebP previews with transparent no-data, <id>-ships.json and the sites.json index

Requires the trained weights (see docs/SHIPS.md) and network access to the ICEYE open-data
bucket, Overpass and the PROJ CDN (geoid grid).
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, subprocess, warnings
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault('PROJ_NETWORK', 'ON')   # EGM96 geoid grid from the PROJ CDN

import cv2
import numpy as np
import rasterio
import torch
from PIL import Image
from affine import Affine
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import RPCTransformer, from_bounds
from rasterio.windows import Window
from shapely.geometry import LineString, Point, Polygon, box, shape
from shapely.ops import polygonize, transform, unary_union
from torchvision.ops import nms

from datasets import ROOT
from detect import DEFAULT_SCORE, PERSIST_M, detect, stretch
from model import build, device, to_tensor

FOOTPRINTS = 'https://iceye-open-data-catalog.s3.amazonaws.com/stac-items/summary/footprint-summary-points.geojson'
WORK = ROOT / 'work/ships/sites'
OUT = ROOT / 'src/swath_observatory/data/ships'
GRID_M = 2.5            # ground metres per pixel, the scale the detector settings were chosen at
LARGE_TILE, LARGE_STEP, LARGE_MIN_M = 640, 480, 60
PREVIEW_MAX = 2000      # preview width in pixels; a site's 'preview_max' overrides it
SHORE_M = 15            # no detections closer than this to mapped shore or structures
COARSE_MODES = ('SC', 'SCW')
to3857 = Transformer.from_crs(4326, 3857, always_xy=True).transform
to4326 = Transformer.from_crs(3857, 4326, always_xy=True).transform

# Chosen from the archive's coverage (most passes over busy water) and how well known the place
# is. bbox is west, south, east, north; dates pin the passes so reruns are reproducible.
SITES = [
    {'id': 'panama', 'name': 'Panama Canal anchorage', 'country': 'Panama', 'bbox': [-79.63, 8.77, -79.46, 8.93],
     'dates': ['2025-11-07', '2026-08-17'],
     'blurb': 'Ships waiting their turn to enter the Panama Canal, anchored in the Bay of Panama.'},
    {'id': 'raslaffan', 'name': 'Ras Laffan LNG port', 'country': 'Qatar', 'bbox': [51.51, 25.84, 51.68, 25.96],
     'dates': ['2025-11-09'],
     'blurb': "The world's largest liquefied natural gas export port, with tankers at the berths."},
    {'id': 'malacca', 'name': 'Strait of Malacca', 'country': 'Malaysia', 'bbox': [101.22, 2.62, 101.40, 2.81],
     'dates': ['2026-02-04'],
     'exclude': {'2026-02-04T03:49': 'Stripmap pass left out: wind and rain cells on the sea produced many ship-like false marks on visual inspection.'},
     'blurb': 'One of the busiest shipping lanes on Earth, off Port Klang, in six radar tiles taken within a minute.'},
    {'id': 'singapore', 'name': 'Singapore Strait', 'country': 'Singapore', 'bbox': [103.62, 1.17, 103.80, 1.30],
     'dates': ['2026-08-27'],
     'blurb': 'Anchorages and lanes south of Singapore, the busiest transshipment hub in the world.'},
    {'id': 'rotterdam', 'name': 'Port of Rotterdam', 'country': 'Netherlands', 'bbox': [4.10, 51.921, 4.19, 51.978],
     'dates': ['2024-09-04', '2026-08-17'],
     'blurb': "Europoort, part of Europe's largest port, seen two years apart."},
    {'id': 'losangeles', 'name': 'Los Angeles and Long Beach', 'country': 'United States', 'bbox': [-118.29, 33.70, -118.14, 33.79],
     'dates': ['2026-08-27'],
     'blurb': 'The busiest container port complex in the United States. Two looks 17 minutes apart.'},
    {'id': 'sandiego', 'name': 'San Diego Bay', 'country': 'United States', 'bbox': [-117.25, 32.62, -117.10, 32.73],
     'dates': ['2026-08-26'],
     'blurb': 'Home of the US Pacific Fleet: Naval Base San Diego and Naval Air Station North Island.'},
    {'id': 'hongkong', 'name': 'Hong Kong, Ma Wan channel', 'country': 'China', 'bbox': [114.04, 22.319, 114.108, 22.383],
     'dates': ['2025-11-08'],
     'blurb': 'The western approach to Victoria Harbour and the Kwai Tsing container port, under the Tsing Ma bridge.'},
    {'id': 'bosphorus', 'name': 'Bosphorus, Istanbul', 'country': 'Türkiye', 'bbox': [29.022, 41.06, 29.101, 41.12],
     'dates': ['2026-04-21'],
     'blurb': 'The strait between Europe and Asia and the only sea route from the Black Sea.'},
    {'id': 'oresund', 'name': 'Øresund strait', 'country': 'Denmark / Sweden', 'bbox': [12.62, 55.53, 12.96, 55.67],
     'dates': ['2025-10-24', '2025-11-05'],
     'blurb': 'The Baltic gateway between Copenhagen and Malmö, crossed by the Øresund Bridge.'},
    # bbox: the largest north-up box that all 51 spotlight footprints cover in full (less ~40 m), so every image
    # counts the same water; the full footprints overlap only 45% of the earlier, wider box.
    {'id': 'oban', 'name': 'Oban Airport and Connel', 'country': 'United Kingdom', 'bbox': [-5.416, 56.4402, -5.3645, 56.4718], 'preview_max': 1000,
     'dates': ['2024-05-04', '2024-05-05', '2024-05-06', '2024-05-07', '2024-05-08', '2024-05-09', '2024-05-10', '2024-05-11',
               '2026-04-16', '2026-04-17', '2026-04-18', '2026-04-19', '2026-04-20'],
     'exclude': {'2024-05-05T14:20': 'Left out: its RPCs place it about 930 m south of the other 50 images and the OpenStreetMap shoreline, so its water mask fell on land.'},
     'blurb': 'The mouth of Loch Etive at Connel Bridge, beside Oban Airport, seen in May 2024 and April 2026.'},
    {'id': 'goldengate', 'name': 'Golden Gate, San Francisco', 'country': 'United States', 'bbox': [-122.515, 37.79, -122.442, 37.848],
     'dates': ['2025-11-11'],
     'blurb': 'The strait under the Golden Gate Bridge, the only sea entrance to San Francisco Bay.'},
]


def curl_json(url, data=None):
    cmd = ['curl', '-L', '--fail', '--silent', '--show-error', '--max-time', '180', '-A', 'swath-observatory/1.0 (research; ship-detection)', url]
    if data: cmd += ['--data-urlencode', f'data={data}']
    return json.loads(subprocess.check_output(cmd))


def site_dir(site):
    d = WORK / site['id']; d.mkdir(parents=True, exist_ok=True); return d


def grid_of(site):
    w, s, e, n = site['bbox']; lat0 = (s + n) / 2
    (x0, y0), (x1, y1) = to3857(w, s), to3857(e, n); px = GRID_M / math.cos(math.radians(lat0))
    W, H = round((x1 - x0) / px), round((y1 - y0) / px)
    return from_bounds(x0, y0, x1, y1, W, H), W, H, lat0


def geoid_height(lon, lat):
    """EGM96 undulation N: ellipsoidal height of mean sea level."""
    return -Transformer.from_crs('EPSG:4979', 'EPSG:4326+5773', always_xy=True).transform(lon, lat, 0)[2]


# --- scenes ---------------------------------------------------------------------------------
def stage_scenes(site):
    cache = WORK / 'footprints.geojson'
    if not cache.exists(): WORK.mkdir(parents=True, exist_ok=True); cache.write_text(json.dumps(curl_json(FOOTPRINTS)))
    aoi = box(*site['bbox']); items = []
    for f in json.loads(cache.read_text())['features']:
        p = f['properties']
        if not p.get('datetime') or p['id'].split('_')[-1] in COARSE_MODES or p['datetime'][:10] not in site['dates']: continue
        g = shape(f['geometry'])
        if g.intersection(aoi).area < 0.02 * aoi.area: continue
        item = curl_json(p['href'])
        if 'grd-cog' in item['assets']: items.append(item)
    items.sort(key=lambda i: i['properties']['start_datetime'])
    passes = []   # tiles collected within ten minutes of each other form one pass
    for item in items:
        t = datetime.fromisoformat(item['properties']['start_datetime'].replace('Z', '+00:00'))
        if passes and (t - passes[-1]['t']).total_seconds() < 600: passes[-1]['items'].append(item)
        else: passes.append({'t': t, 'items': [item]})
    out = [{'datetime': p['items'][0]['properties']['datetime'], 'items': p['items']} for p in passes]
    (site_dir(site) / 'scenes.json').write_text(json.dumps(out))
    print(site['id'], [(p['datetime'][:16], len(p['items'])) for p in out], flush=True)


# --- warp -----------------------------------------------------------------------------------
def warp_item(item, T, W, H, height):
    url = item['assets']['grd-cog']['href']
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='180', GDAL_HTTP_MAX_RETRY='4', GDAL_HTTP_RETRY_DELAY='2'):
        with rasterio.open('/vsicurl/' + url) as src:
            rpc = RPCTransformer(src.rpcs)
            # destination lattice every 16 px -> fractional source row/col at sea level
            gy, gx = np.mgrid[0:H + 16:16, 0:W + 16:16].astype('float64')
            X, Y = T * (gx, gy); lon, lat = to4326(X, Y)
            rows, cols = rpc.rowcol(lon.ravel(), lat.ravel(), zs=np.full(lon.size, height), op=lambda a: a)
            rows, cols = np.asarray(rows).reshape(gx.shape), np.asarray(cols).reshape(gx.shape)
            inside = (rows >= 0) & (rows < src.height) & (cols >= 0) & (cols < src.width)
            if not inside.any(): return None
            r0, r1 = int(max(0, rows[inside].min() - 32)), int(min(src.height, rows[inside].max() + 32))
            c0, c1 = int(max(0, cols[inside].min() - 32)), int(min(src.width, cols[inside].max() + 32))
            lon_c, lat_c = rpc.xy([src.height // 2] * 2, [src.width // 2, src.width // 2 + 100], zs=[height] * 2)
            spacing = math.hypot((lon_c[1] - lon_c[0]) * 111320 * math.cos(math.radians(lat_c[0])), (lat_c[1] - lat_c[0]) * 110570) / 100
            f = max([1] + [o for o in src.overviews(1) if spacing * o <= GRID_M])
            shape_ = (math.ceil((r1 - r0) / f), math.ceil((c1 - c0) / f))
            a = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), out_shape=shape_).astype('float32')
    nodata = (a == 0).astype('uint8')
    k = round(GRID_M / (f * spacing))
    if k >= 2: a = cv2.blur(a, (k, k))   # source finer than the grid: average down first, no aliasing speckle
    # cv2.resize maps lattice node i to output pixel (i + 0.5) * 16 - 0.5; shift to put it on pixel 16 i
    def upsample(m):
        big = cv2.resize(m.astype('float32'), None, fx=16, fy=16, interpolation=cv2.INTER_LINEAR)
        return cv2.warpAffine(big, np.float32([[1, 0, -7.5], [0, 1, -7.5]]), (big.shape[1], big.shape[0]), borderMode=cv2.BORDER_REPLICATE)[:H, :W]
    mr, mc = upsample((rows - r0) / f), upsample((cols - c0) / f)
    out = cv2.remap(a, mc, mr, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    empty = cv2.remap(nodata, mc, mr, cv2.INTER_NEAREST, borderMode=cv2.BORDER_CONSTANT, borderValue=1).astype(bool)
    out[empty] = np.nan
    return out, {'id': item['id'], 'source_url': url, 'overview': f, 'native_spacing_m': round(spacing, 2),
                 'metadata_url': next(l['href'] for l in item['links'] if l['rel'] == 'self')}


def stage_warp(site, height=None):
    d = site_dir(site); T, W, H, lat0 = grid_of(site); w, s, e, n = site['bbox']
    N = geoid_height((w + e) / 2, (s + n) / 2) if height is None else height
    passes = json.loads((d / 'scenes.json').read_text()); meta = []
    for k, p in enumerate(passes):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [r for r in pool.map(lambda it: warp_item(it, T, W, H, N), p['items']) if r]
        for j, r in enumerate(results): np.save(d / f'pass{k}-tile{j}.npy', r[0])
        meta.append({'datetime': p['datetime'], 'products': [r[1] for r in results]})
        print(site['id'], p['datetime'][:16], len(results), 'tiles', flush=True)
    (d / 'grid.json').write_text(json.dumps({'transform': list(T)[:6], 'width': W, 'height': H, 'lat0': lat0,
                                             'rpc_height_m': round(N, 2), 'passes': meta}))


# --- mask -----------------------------------------------------------------------------------
def overpass(site):
    w, s, e, n = site['bbox']; bb = f'({s - 0.02},{w - 0.02},{n + 0.02},{e + 0.02})'   # wider than the mask frame, so shore lines cross it
    q = ('[out:json][timeout:180];('
         f'way["natural"="coastline"]{bb};'
         f'way["natural"="water"]{bb};relation["natural"="water"]{bb};'
         f'way["waterway"="riverbank"]{bb};relation["waterway"="riverbank"]{bb};'
         f'way["man_made"~"^(pier|breakwater|groyne|quay|bridge|dyke)$"]{bb};'
         f'way["bridge"]{bb};'
         f'node["power"="generator"]{bb};node["man_made"~"^(offshore_platform|lighthouse|beacon|mast|tower|crane)$"]{bb};'
         f'way["man_made"="crane"]{bb};'
         f'node["seamark:type"~"buoy|beacon|light|platform"]{bb};'
         ');out geom;')
    for endpoint in ('https://overpass-api.de/api/interpreter', 'https://overpass.private.coffee/api/interpreter',
                     'https://overpass.kumi.systems/api/interpreter', 'https://maps.mail.ru/osm/tools/overpass/api/interpreter'):
        try: return curl_json(endpoint, q)
        except (subprocess.CalledProcessError, json.JSONDecodeError): continue
    raise SystemExit('No Overpass endpoint answered')


def line(geom): return transform(to3857, LineString([(p['lon'], p['lat']) for p in geom]))


def water_polygons(osm):
    polys = []
    for e in osm['elements']:
        t = e.get('tags', {})
        if not (t.get('natural') == 'water' or t.get('waterway') == 'riverbank'): continue
        if e['type'] == 'way' and len(e['geometry']) > 3 and e['geometry'][0] == e['geometry'][-1]:
            polys.append(Polygon(line(e['geometry']).coords))
        elif e['type'] == 'relation':
            outer = [line(m['geometry']) for m in e['members'] if m.get('role') == 'outer' and m.get('geometry')]
            inner = [line(m['geometry']) for m in e['members'] if m.get('role') == 'inner' and m.get('geometry')]
            o = unary_union(list(polygonize(unary_union(outer)))) if outer else None
            if o is None or o.is_empty: continue
            if inner: o = o.difference(unary_union(list(polygonize(unary_union(inner)))))
            polys.append(o)
    return polys


def sea_polygon(osm, frame):
    coast = [line(e['geometry']) for e in osm['elements'] if e.get('tags', {}).get('natural') == 'coastline']
    if not coast: return frame   # no mapped shore anywhere near: open water
    pieces = list(polygonize(unary_union(coast + [frame.exterior])))
    def right_point(l):   # coastline ways keep land on the left
        (x0, y0), (x1, y1) = l.coords[0], l.coords[1]; dx, dy = x1 - x0, y1 - y0; k = math.hypot(dx, dy)
        return Point((x0 + x1) / 2 + dy / k * 3, (y0 + y1) / 2 - dx / k * 3)
    probes = [right_point(LineString(l.coords[i:i + 2])) for l in coast for i in range(0, len(l.coords) - 1, 5)]
    land_probes = [Point(2 * a[0] - b.x, 2 * a[1] - b.y) for l in coast for i in range(0, len(l.coords) - 1, 5)
                   for a, b in [(((l.coords[i][0] + l.coords[i + 1][0]) / 2, (l.coords[i][1] + l.coords[i + 1][1]) / 2), right_point(LineString(l.coords[i:i + 2])))]]
    sea = [p for p in pieces if sum(p.contains(q) for q in probes) > sum(p.contains(q) for q in land_probes)]
    return unary_union(sea) if sea else Polygon()


def structures(osm, lat0):
    k = 1 / math.cos(math.radians(lat0)); out = []
    for e in osm['elements']:
        t = e.get('tags', {})
        if e['type'] == 'node':
            out.append(Point(to3857(e['lon'], e['lat'])).buffer(25 * k))
        elif e['type'] == 'way' and t.get('man_made') == 'crane':
            out.append(line(e['geometry']).buffer(15 * k))
        elif e['type'] == 'way' and (t.get('man_made') or t.get('bridge')) and t.get('natural') != 'coastline':
            g = line(e['geometry']); closed = len(e['geometry']) > 3 and e['geometry'][0] == e['geometry'][-1]
            # bridge decks and pylons throw bright layover and multipath echoes tens of metres to the side
            wide = 40 if t.get('bridge') or t.get('man_made') == 'bridge' else 10
            out.append(Polygon(g.coords).buffer(wide * k if t.get('man_made') == 'bridge' else 4 * k) if closed and t.get('man_made') in ('pier', 'quay', 'bridge') else g.buffer(wide * k))
    return unary_union(out) if out else Polygon()


def stage_mask(site):
    d = site_dir(site); g = json.loads((d / 'grid.json').read_text()); T = Affine(*g['transform']); W, H = g['width'], g['height']
    osm_path = d / 'osm.json'
    if not osm_path.exists(): osm_path.write_text(json.dumps(overpass(site)))
    osm = json.loads(osm_path.read_text())
    x0, y1 = T * (0, 0); x1, y0 = T * (W, H); frame = box(x0 - 500, y0 - 500, x1 + 500, y1 + 500)
    water = unary_union([sea_polygon(osm, frame)] + water_polygons(osm)).intersection(frame)
    k = 1 / math.cos(math.radians(g['lat0']))
    water = water.difference(structures(osm, g['lat0'])).buffer(-SHORE_M * k)
    sea = rasterize([(water, 1)], out_shape=(H, W), transform=T, fill=0, dtype='uint8').astype(bool) if not water.is_empty else np.zeros((H, W), bool)
    np.save(d / 'sea.npy', sea)
    print(site['id'], f'water {sea.mean():.0%} of the frame', flush=True)


# --- registration check ---------------------------------------------------------------------
def coastline_residual(site, k):
    """Measure (not apply) the offset between radar shoreline and OSM shoreline, in metres."""
    d = site_dir(site); g = json.loads((d / 'grid.json').read_text()); T = Affine(*g['transform']); W, H = g['width'], g['height']
    osm = json.loads((d / 'osm.json').read_text()); a = np.load(d / f'pass{k}.npy'); valid = np.isfinite(a)
    shore = [line(e['geometry']) for e in osm['elements'] if e.get('tags', {}).get('natural') == 'coastline' or e.get('tags', {}).get('man_made') in ('quay', 'breakwater', 'pier')]
    shore += [p.exterior for p in water_polygons(osm) if hasattr(p, 'exterior')]
    if not shore: return None
    P = 40; Tp = T * Affine.translation(-P, -P)
    ref = rasterize([(s.buffer(1.5 * GRID_M), 1) for s in shore], out_shape=(H + 2 * P, W + 2 * P), transform=Tp, fill=0, dtype='uint8').astype('float32')
    v = np.nan_to_num(a); lo, hi = np.percentile(v[valid], [2, 99]); n = np.clip((v - lo) / (hi - lo + 1e-9), 0, 1)
    n = cv2.GaussianBlur(n, (0, 0), 3); dark = (n < np.percentile(n[valid], 35)).astype('uint8')
    edge = cv2.morphologyEx(dark, cv2.MORPH_GRADIENT, np.ones((3, 3), np.uint8)).astype('float32')
    edge[~cv2.erode(valid.astype('uint8'), np.ones((15, 15), np.uint8)).astype(bool)] = 0
    if edge.sum() < 500 or ref[P:-P, P:-P].sum() < 500: return None
    r = cv2.matchTemplate(cv2.GaussianBlur(ref, (0, 0), 2), cv2.GaussianBlur(edge, (0, 0), 2), cv2.TM_CCORR_NORMED)
    _, score, _, (sx, sy) = cv2.minMaxLoc(r); dx, dy = sx - P, sy - P
    if score / max(1e-6, r.mean()) < 1.8: return None   # no distinct peak: nothing trustworthy to report
    return {'east_m': round(dx * GRID_M), 'north_m': round(-dy * GRID_M), 'score': round(float(score), 3),
            'peak_over_mean': round(float(score / max(1e-6, r.mean())), 2)}


# --- detect ---------------------------------------------------------------------------------
@torch.no_grad()
def detect_large(model, dev, image, sea):
    h, w = image.shape; boxes, scores = [], []
    for y in range(0, max(1, h - (LARGE_TILE - LARGE_STEP)), LARGE_STEP):
        for x in range(0, max(1, w - (LARGE_TILE - LARGE_STEP)), LARGE_STEP):
            y0, x0 = max(0, min(y, h - LARGE_TILE)), max(0, min(x, w - LARGE_TILE))
            if not sea[y0:y0 + LARGE_TILE, x0:x0 + LARGE_TILE].any(): continue
            out = model([to_tensor(np.ascontiguousarray(image[y0:y0 + LARGE_TILE, x0:x0 + LARGE_TILE])).to(dev)])[0]
            boxes.append(out['boxes'].cpu() + torch.tensor([x0, y0, x0, y0])); scores.append(out['scores'].cpu())
    if not boxes: return np.zeros((0, 4)), np.zeros(0)
    b, s = torch.cat(boxes), torch.cat(scores); keep = nms(b, s, 0.3); b, s = b[keep].numpy(), s[keep].numpy()
    big = np.maximum(b[:, 2] - b[:, 0], b[:, 3] - b[:, 1]) * GRID_M >= LARGE_MIN_M
    b, s = b[big], s[big]
    cx, cy = ((b[:, 0] + b[:, 2]) / 2).astype(int).clip(0, w - 1), ((b[:, 1] + b[:, 3]) / 2).astype(int).clip(0, h - 1)
    on = sea[cy, cx]; return b[on], s[on]


def merge(small, large, min_score, margin=8):
    """Large-scale boxes replace small-tile fragments of the same long ship and the sidelobe
    flecks around it; any box centred inside a stronger, larger box is dropped."""
    b, s = np.concatenate([small[0], large[0]]), np.concatenate([small[1], large[1]])
    keep_ = s >= min_score; b, s = b[keep_], s[keep_]
    if not len(b): return b, s, np.zeros(0, bool)
    is_large = np.r_[np.zeros(len(small[1]), bool), np.ones(len(large[1]), bool)][keep_]
    order = np.argsort(-(np.where(is_large, 1, 0) + s)); kept = []   # large boxes first, then by score
    area = (b[:, 2] - b[:, 0]) * (b[:, 3] - b[:, 1])
    for i in order:
        cx, cy = (b[i, 0] + b[i, 2]) / 2, (b[i, 1] + b[i, 3]) / 2
        if any(area[j] > 2 * area[i] and b[j, 0] - margin <= cx <= b[j, 2] + margin and b[j, 1] - margin <= cy <= b[j, 3] + margin for j in kept): continue
        kept.append(i)
    b, s, is_large = b[kept], s[kept], is_large[kept]
    keep = nms(torch.tensor(b, dtype=torch.float32), torch.tensor(s, dtype=torch.float32), 0.3).numpy()
    return b[keep], s[keep], is_large[keep]


def mosaic(d, k, tiles, sea):
    """Tiles of one pass are taken at different angles, so each is scaled to its own median
    water brightness before overlapping tiles are averaged."""
    scaled = []
    for j in range(tiles):
        t = np.load(d / f'pass{k}-tile{j}.npy'); valid = np.isfinite(t); water = valid & sea
        ref = np.median(t[water]) if water.sum() > 5000 else np.percentile(t[valid], 25)
        scaled.append(t / max(ref, 1e-6))
    with np.errstate(invalid='ignore'), warnings.catch_warnings():
        warnings.simplefilter('ignore'); a = np.nanmean(np.stack(scaled), axis=0).astype('float32')
    np.save(d / f'pass{k}.npy', a); return a


def stage_detect(site, model, dev, min_score):
    d = site_dir(site); g = json.loads((d / 'grid.json').read_text()); sea = np.load(d / 'sea.npy'); results = []
    for k in range(len(g['passes'])):
        a = mosaic(d, k, len(g['passes'][k]['products']), sea); valid = np.isfinite(a)
        if site.get('exclude', {}).get(g['passes'][k]['datetime'][:16]): results.append([]); continue
        usable = sea & cv2.erode(valid.astype('uint8'), np.ones((9, 9), np.uint8)).astype(bool)   # off tile edges
        if usable.sum() < 1000: results.append([]); continue
        filled = np.where(valid, a, np.nanmedian(a[usable]))
        image = stretch(filled, usable)
        small = detect(model, dev, image, usable); small = (small[0][small[1] >= min_score], small[1][small[1] >= min_score])
        b, s, large = merge(small, detect_large(model, dev, image, usable), min_score)
        results.append([[*map(float, bb), float(sc), int(lg)] for bb, sc, lg in zip(b, s, large)])
        np.save(d / f'view{k}.npy', np.where(valid, image, 0).astype('uint8'))
        print(site['id'], g['passes'][k]['datetime'][:16], len(s), 'detections', flush=True)
    (d / 'detections.json').write_text(json.dumps(results))


# --- publish --------------------------------------------------------------------------------
def preview(site, k, W, H):
    d = site_dir(site); v = np.load(d / f'view{k}.npy'); valid = np.isfinite(np.load(d / f'pass{k}.npy'))
    w = min(site.get('preview_max', PREVIEW_MAX), W); h = round(w * H / W)
    rgba = np.dstack([v, v, v, np.where(valid, 255, 0).astype('uint8')])
    img = Image.fromarray(rgba, 'RGBA').resize((w, h), Image.Resampling.BOX)
    path = OUT / f"{site['id']}-{json.loads((d / 'grid.json').read_text())['passes'][k]['datetime'][:16].replace(':', '')}.webp"
    img.save(path, 'WEBP', quality=78, method=6); return path


def stage_publish(site, model_card):
    d = site_dir(site); g = json.loads((d / 'grid.json').read_text()); T = Affine(*g['transform']); W, H = g['width'], g['height']
    dets = json.loads((d / 'detections.json').read_text()); ground_m = abs(T.a) * math.cos(math.radians(g['lat0']))
    sea = np.load(d / 'sea.npy')   # re-applied so a stricter mask needs no new detection run
    dets = [[x for x in pd if sea[min(H - 1, int((x[1] + x[3]) / 2)), min(W - 1, int((x[0] + x[2]) / 2))]] for pd in dets]
    (west, north), (east, south) = to4326(*(T * (0, 0))), to4326(*(T * (W, H)))
    passes, excluded = [], []
    for k, p in enumerate(g['passes']):
        reason = site.get('exclude', {}).get(p['datetime'][:16])
        if reason: excluded.append({'datetime': p['datetime'], 'products': [pr['id'] for pr in p['products']], 'reason': reason}); continue
        png = preview(site, k, W, H); detections = []
        for x0, y0, x1, y1, s, _ in sorted(dets[k], key=lambda t: -t[4]):
            ring = [to4326(*(T * xy)) for xy in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
            lon, lat = to4326(*(T * ((x0 + x1) / 2, (y0 + y1) / 2)))
            detections.append({'lon': round(lon, 6), 'lat': round(lat, 6), 'score': round(s, 3),
                               'box': [[round(x, 6), round(y, 6)] for x, y in ring], 'extent_m': round(max(x1 - x0, y1 - y0) * ground_m)})
        passes.append({'id': ' + '.join(pr['id'] for pr in p['products']) if len(p['products']) < 3 else f"{len(p['products'])} tiles",
                       'datetime': p['datetime'], 'preview': f'data/ships/{png.name}', 'preview_sha256': hashlib.sha256(png.read_bytes()).hexdigest(),
                       'products': [{k2: pr[k2] for k2 in ('id', 'source_url', 'metadata_url')} for pr in p['products']],
                       'detections': detections})
    persistence(passes, g['lat0'])
    residuals = [coastline_residual(site, k) for k, p in enumerate(g['passes']) if not site.get('exclude', {}).get(p['datetime'][:16])]
    result = {'schema_version': 2, 'id': site['id'], 'site': site['name'], 'country': site['country'], 'blurb': site['blurb'],
              'generated_at': datetime.now(timezone.utc).isoformat(), 'preview_bounds': [west, south, east, north],
              'pass_label': 'image', 'pixel_m': round(ground_m, 2), 'min_score': MIN_SCORE, 'default_score': DEFAULT_SCORE,
              'license': 'CC-BY-4.0', 'attribution': 'Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0. Water mask © OpenStreetMap contributors.',
              'model': model_card, 'site_check': None,
              'registration': {'method': f"product RPCs evaluated at sea level (EGM96 geoid, {g['rpc_height_m']} m above the ellipsoid)",
                               'coastline_residual_by_pass': residuals,
                               'residual_note': 'Offset of radar shoreline edges from the OpenStreetMap shoreline, measured only; null where the edge match has no distinct peak.'},
              'passes': passes, 'excluded_passes': excluded,
              # Short on purpose (the explorer's card shows them). Small boats and bridges are in the card's first line;
              # "not checked here by hand" follows from site_check None and is the card's second line.
              'limitations': [
                  'A find is a ship-like radar return, not an identified vessel: no type, flag, name or activity.',
                  'Snapshots only: nothing between images is seen.',
                  'Nothing within ~15 m of shore, piers, bridges or buoys, so moored ships are often missed.',
                  'Rough sea, quay cranes and streaks from moving targets also cause errors. Scores are model outputs, not probabilities.',
                  '"box" sizes are detector boxes, not measured lengths.',
                  'A repeat at one spot is not proof one vessel stayed.']}
    path = OUT / f"{site['id']}-ships.json"; path.write_text(json.dumps(result, separators=(',', ':')))
    print('wrote', path.name, [len(p['detections']) for p in passes], 'residuals', residuals, flush=True)
    return result


def persistence(passes, lat0):
    points = [(n, d['lon'] * 111320 * math.cos(math.radians(lat0)), d['lat'] * 110570, d) for n, p in enumerate(passes) for d in p['detections']]
    for n, x, y, d in points:
        d['passes_seen'] = len({m for m, x2, y2, d2 in points if d2['score'] >= DEFAULT_SCORE and math.hypot(x - x2, y - y2) <= PERSIST_M} | {n})


def write_index():
    sites = []
    for path in sorted(OUT.glob('*-ships.json')):
        r = json.loads(path.read_text()); passes = r['passes']
        counts = [sum(d['score'] >= r['default_score'] for d in p['detections']) for p in passes]
        sites.append({'id': r['id'], 'name': r['site'], 'country': r['country'],
                      'data': f'data/ships/{path.name}', 'bounds': r['preview_bounds'], 'passes': len(passes), 'pass_label': r['pass_label'],
                      'first': passes[0]['datetime'], 'last': passes[-1]['datetime'], 'most_vessels': max(counts)})
    order = ['tenerife'] + [s['id'] for s in SITES]
    sites.sort(key=lambda s: order.index(s['id']) if s['id'] in order else 99)
    (OUT / 'sites.json').write_text(json.dumps({'schema_version': 1, 'featured': 'panama', 'sites': sites}, indent=1))
    print('index:', [(s['id'], s['passes'], s['most_vessels']) for s in sites])


MIN_SCORE = 0.3

if __name__ == '__main__':
    p = argparse.ArgumentParser(); p.add_argument('--site', action='append', help='site id (repeatable); default all')
    p.add_argument('--stage', choices=['scenes', 'warp', 'mask', 'detect', 'publish', 'index'])
    p.add_argument('--weights', default=str(ROOT / 'work/ships/model/best.pt')); args = p.parse_args()
    chosen = [s for s in SITES if not args.site or s['id'] in args.site]
    stages = [args.stage] if args.stage else ['scenes', 'warp', 'mask', 'detect', 'publish', 'index']
    model = dev = None
    if {'detect'} & set(stages):
        dev = device(); model = build(pretrained=False); model.load_state_dict(torch.load(args.weights, map_location='cpu'))
        model.to(dev).eval(); model.roi_heads.score_thresh = MIN_SCORE
    card = None
    if 'publish' in stages:
        card = json.loads((OUT / 'tenerife-ships.json').read_text())['model']
        card = {k: card[k] for k in ('architecture', 'training_data', 'held_out', 'tenerife_check')}
    for site in chosen:
        for stage in stages:
            if stage == 'scenes': stage_scenes(site)
            elif stage == 'warp': stage_warp(site)
            elif stage == 'mask': stage_mask(site)
            elif stage == 'detect': stage_detect(site, model, dev, MIN_SCORE)
            elif stage == 'publish': stage_publish(site, card)
    if 'index' in stages: write_index()
