"""Run the slick finder on the ship sites, reusing the grids, sea masks and ship detections cached by the ship pipeline.

Inputs (written by scripts/ships/world.py and the Tenerife scripts, never modified here):
  work/ships/sites/<id>/{grid.json, sea.npy, detections.json, pass<k>-tile<j>.npy}
  work/ships/grid/{grid.json, sea.npy, ICEYE_*.npy} and data/ships/tenerife-ships.json (Tenerife)
Also: OpenStreetMap around each site (common.overpass, cached in work/slicks/osm/<id>.json) for the 200 m check against
every mapped shore and structure, the same check as the archive places.
Output: work/slicks/sites/<id>.json (every image's readability and wind, every candidate with the reason it was kept
or dropped) and a preview per image, work/slicks/sites/<id>-<YYYY-MM-DDTHHMM>.webp.

  .venv-ml/bin/python scripts/slicks/sites.py [--site ID ...]
"""
from __future__ import annotations
import argparse, json, math, re
from pathlib import Path

import cv2
import numpy as np
from affine import Affine
from PIL import Image
from pyproj import Transformer

from common import (OPEN_WATER_M, ROOT, WORK, db, fill_footprint, find_patches, mapped_features, mapped_m,
                    osm_around, product_meta, readability, sigma0, suffix, weather)

SHIPS = ROOT / 'work/ships'
SHIP_DATA = ROOT / 'src/swath_observatory/data/ships'
SHORE_PULLBACK_M = 15        # world.py pulls the sea mask 15 m back from every shore and structure
SHIP_MARGIN_M = 60           # ship-like returns plus this margin are neither background nor candidate
PREVIEW_MAX = 1600
to4326 = Transformer.from_crs(3857, 4326, always_xy=True).transform
to3857 = Transformer.from_crs(4326, 3857, always_xy=True).transform
SITE_IDS = ['tenerife', 'panama', 'raslaffan', 'malacca', 'singapore', 'rotterdam', 'losangeles', 'sandiego', 'hongkong', 'bosphorus', 'oresund']


def stem(when): return when[:16].replace(':', '')


def load_site(site):
    """(transform, ground metres per pixel, sea mask, [pass: {datetime, products, tiles(), ships}])"""
    if site == 'tenerife':
        g = json.loads((SHIPS / 'grid/grid.json').read_text()); T = Affine(*g['true_transform'])
        sea = np.load(SHIPS / 'grid/sea.npy').astype(bool); ground = abs(T.a) * math.cos(math.radians(28.05))
        pub = json.loads((SHIP_DATA / 'tenerife-ships.json').read_text()); inv = ~T; passes = []
        for p in pub['passes']:
            pid = p['source_url'].rsplit('/', 1)[1].replace('_GRD.tif', '')
            boxes = []
            for d in p['detections']:
                xy = [inv * to3857(lon, lat) for lon, lat in d['box']]
                boxes.append([min(x for x, _ in xy), min(y for _, y in xy), max(x for x, _ in xy), max(y for _, y in xy)])
            passes.append({'datetime': p['datetime'], 'products': [{'id': pid, 'source_url': p['source_url'], 'metadata_url': p['metadata_url']}],
                           'tiles': (lambda pid=pid: [np.load(SHIPS / f'grid/{pid}.npy')]), 'ships': boxes})
        return T, ground, sea, passes
    d = SHIPS / 'sites' / site; g = json.loads((d / 'grid.json').read_text()); T = Affine(*g['transform'])
    ground = abs(T.a) * math.cos(math.radians(g['lat0'])); sea = np.load(d / 'sea.npy').astype(bool)
    dets = json.loads((d / 'detections.json').read_text()); passes = []
    for k, p in enumerate(g['passes']):
        n = len(p['products'])
        passes.append({'datetime': p['datetime'], 'products': [{x: q[x] for x in ('id', 'source_url', 'metadata_url')} for q in p['products']],
                       'tiles': (lambda k=k, n=n: [np.load(d / f'pass{k}-tile{j}.npy') for j in range(n)]),
                       'ships': [x[:4] for x in (dets[k] if k < len(dets) else [])]})
    return T, ground, sea, passes


def mosaic_sigma0(tiles, products):
    """Calibrate every tile, then average sigma0 where tiles overlap."""
    acc = cnt = valid = None
    for t, prod in zip(tiles, products):
        dn, hull = fill_footprint(t); s = sigma0(dn, product_meta(prod['id'], prod['source_url']))
        if acc is None: acc, cnt = np.zeros(s.shape, 'float32'), np.zeros(s.shape, 'uint8')
        acc += np.where(hull, s, 0); cnt += hull
    valid = cnt > 0
    return np.where(valid, acc / np.maximum(cnt, 1), 0), valid


def preview(s0, valid, water_db, path):
    """Water-centred dB stretch: calm water mid-grey, patches below it in deeper grey, land and ships bright."""
    H, W = s0.shape; w = min(PREVIEW_MAX, W); h = round(w * H / W)
    lin = cv2.resize(np.where(valid, s0, 0).astype('float32'), (w, h), interpolation=cv2.INTER_AREA)
    cov = cv2.resize(valid.astype('float32'), (w, h), interpolation=cv2.INTER_AREA)
    v = db(lin / np.maximum(cov, 1e-6)); lo, hi = water_db - 10, water_db + 10
    g = (np.clip((v - lo) / (hi - lo), 0, 1) * 255).astype('uint8')
    Image.fromarray(np.dstack([g, g, g, np.where(cov > 0.5, 255, 0).astype('uint8')]), 'RGBA').save(path, 'WEBP', quality=72, method=6)


def run_site(site):
    T, ground, sea, passes = load_site(site)
    out_dir = WORK / 'sites'; out_dir.mkdir(parents=True, exist_ok=True)
    H, W = sea.shape
    shore_px = cv2.distanceTransform(sea.astype('uint8'), cv2.DIST_L2, 5)
    (west, north), (east, south) = to4326(*(T * (0, 0))), to4326(*(T * (W, H)))
    centre = ((west + east) / 2, (south + north) / 2)
    feats = mapped_features(osm_around(WORK / 'osm' / f'{site}.json', [west, south, east, north]))
    result = {'id': site, 'bounds': [west, south, east, north], 'pixel_m': round(ground, 2), 'passes': []}
    for k, p in enumerate(passes):
        s0, valid = mosaic_sigma0(p['tiles'](), p['products'])
        ships = np.zeros((H, W), bool); m = int(round(SHIP_MARGIN_M / ground))
        for x0, y0, x1, y1 in p['ships']:
            ships[max(0, int(y0) - m):min(H, int(y1) + m + 1), max(0, int(x0) - m):min(W, int(x1) + m + 1)] = True
        boxes = np.zeros((H, W), bool)
        for x0, y0, x1, y1 in p['ships']: boxes[max(0, int(y0)):min(H, int(y1) + 1), max(0, int(x0)):min(W, int(x1) + 1)] = True
        cells, cands = find_patches(s0, sea, valid, ground, exclude=ships, shore_px=shore_px, targets=boxes)
        modes = sorted({suffix(q['id']) for q in p['products']})
        sea_state = readability(cells['water_db'], modes[0] if len(modes) == 1 else None)
        wx = weather(*centre, p['datetime'])
        b = cells['block']
        for c in cands:
            c['shore_m'] = c['shore_m'] + SHORE_PULLBACK_M
            px = lambda x, y: to4326(*(T * (x * b, y * b)))
            c['lon'], c['lat'] = [round(v, 6) for v in px(*c.pop('centroid_cell'))]
            c['outline'] = [[round(v, 6) for v in px(x, y)] for x, y in c.pop('outline_cell')]
            c['mapped_m'] = mapped_m(c['outline'], feats, centre[1])
            if c['mapped_m'] is not None: c['shore_m'] = min(c['shore_m'], c['mapped_m'])   # anything mapped, in or beyond the mask
            c['wind'] = weather(c['lon'], c['lat'], p['datetime'])
            c['drop'] = ('near shore or a structure' if c['shore_m'] < OPEN_WATER_M else
                         'near a ship-like return' if c['target_m'] is not None and c['target_m'] < OPEN_WATER_M else None)
        img = out_dir / f'{site}-{stem(p["datetime"])}.webp'
        if cells['water_db'] is not None: preview(s0, valid, cells['water_db'], img)
        result['passes'].append({'datetime': p['datetime'], 'products': p['products'], 'modes': modes,
                                 'sea': sea_state, 'water_km2': cells['water_km2'], 'water_sd_db': cells['water_sd_db'], 'weather': wx,
                                 'preview': img.name if img.exists() else None, 'candidates': cands})
        kept = [c for c in cands if not c['drop']]
        print(f"{site:10s} {p['datetime'][:16]} {'/'.join(modes):6s} water {cells['water_km2']:6.1f} km2 "
              f"{sea_state['state']:10s} {sea_state['water_db']} dB margin {sea_state['margin_db']}  wind {wx['wind_ms']} m/s  "
              f"cands {len(cands)} open {len(kept)} best {max([c['score'] for c in kept], default=0):.2f}", flush=True)
    (out_dir / f'{site}.json').write_text(json.dumps(result))
    return result


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--site', action='append', choices=SITE_IDS); args = ap.parse_args()
    for s in args.site or SITE_IDS: run_site(s)
