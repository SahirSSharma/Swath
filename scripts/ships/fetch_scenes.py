"""Download native-resolution GRD windows of the public ICEYE Tenerife stack for ship detection.

Reads only the bounded window covering the explorer's Tenerife area from each public
Cloud Optimized GeoTIFF. Output stays in work/ (not committed): one uint16 array and
its ground control points per acquisition.
"""
from __future__ import annotations
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from rasterio.transform import GCPTransformer
from rasterio.windows import Window

from refresh_sar_evidence import CATALOG, BBOX, fetch_json

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'work/ships/raw'
PAD = 64


def fetch(item):
    stem = item['id']
    if (OUT / f'{stem}.json').exists():
        return stem, 'cached'
    url = item['assets']['grd-cog']['href']
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', GDAL_HTTP_TIMEOUT='120'):
        with rasterio.open('/vsicurl/' + url) as src:
            gcps, crs = src.gcps
            with GCPTransformer(gcps) as transformer:
                rows, cols = transformer.rowcol([BBOX[0], BBOX[2], BBOX[0], BBOX[2]], [BBOX[1], BBOX[1], BBOX[3], BBOX[3]])
            x0, y0 = max(0, min(cols) - PAD), max(0, min(rows) - PAD)
            x1, y1 = min(src.width, max(cols) + PAD), min(src.height, max(rows) + PAD)
            pixels = src.read(1, window=Window(x0, y0, x1 - x0, y1 - y0))
    np.save(OUT / f'{stem}.npy', pixels)
    meta = {'id': stem, 'datetime': item['properties']['datetime'], 'source_url': url,
            'metadata_url': next(l['href'] for l in item['links'] if l['rel'] == 'self'),
            'window': [int(x0), int(y0), int(x1), int(y1)], 'crs': crs.to_string(),
            'gcps': [[g.row - y0, g.col - x0, g.x, g.y] for g in gcps]}
    (OUT / f'{stem}.json').write_text(json.dumps(meta))
    return stem, pixels.shape


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    collection = fetch_json(CATALOG)
    with ThreadPoolExecutor(max_workers=4) as pool:
        items = list(pool.map(fetch_json, [l['href'] for l in collection['links'] if l['rel'] == 'item']))
    scenes = sorted([i for i in items if 'grd-cog' in i.get('assets', {})], key=lambda i: i['properties']['datetime'])
    with ThreadPoolExecutor(max_workers=4) as pool:
        for stem, shape in pool.map(fetch, scenes):
            print(stem, shape, flush=True)
