"""Manually prepare public ICEYE comparison previews; never tasks a satellite."""
from __future__ import annotations
import argparse
import hashlib
import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import rasterio
from PIL import Image
from rasterio.warp import reproject, transform_bounds
from rasterio.transform import from_bounds, GCPTransformer
from rasterio.control import GroundControlPoint
from rasterio.windows import Window

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'src/swath_observatory/data'
CATALOG = 'https://iceye-open-data-catalog.s3.amazonaws.com/collections/iceye-sar-stack-tenerife.json'
BBOX = [-16.74, 28.02, -16.67, 28.085]
SIZE = 900


def fetch_json(url):
    return json.loads(subprocess.check_output(['curl', '-L', '--fail', '--silent', '--show-error', '--max-time', '60', url]))


def read_window(src, url, x0, y0, x1, y1):
    """Fetch uncompressed strips in bounded parallel chunks instead of tiny row reads."""
    if src.profile.get('tiled'):
        return src.read(window=Window(x0, y0, x1-x0, y1-y0))
    if src.compression or src.dtypes[0] != 'uint8' or src.block_shapes[0] != (1, src.width):
        raise ValueError('Expected the public stack uncompressed uint8 strip layout')
    if src.count > 1 and src.profile['interleave'] != 'pixel':
        raise ValueError('Expected interleaved RGB strips')
    row_bytes = src.width * src.count
    start = int(src.get_tag_item(f'BLOCK_OFFSET_0_{y0}', 'TIFF', bidx=1))
    for row in range(y0, y1):
        if int(src.get_tag_item(f'BLOCK_OFFSET_0_{row}', 'TIFF', bidx=1)) != start + (row-y0)*row_bytes:
            raise ValueError('Source strips are not consecutive')
    def chunk(row):
        rows = min(64, y1-y0-row)
        offset, length = start + row*row_bytes, rows*row_bytes
        with tempfile.NamedTemporaryFile(suffix='.bin') as local:
            status = subprocess.check_output(['curl', '-L', '--fail', '--silent', '--show-error',
                      '--max-time', '120', '--range', f'{offset}-{offset+length-1}',
                      '--output', local.name, '--write-out', '%{http_code}', url]).decode()
            if status != '206' or Path(local.name).stat().st_size != length:
                raise ValueError('Server did not return the exact requested source bytes')
            strips = np.fromfile(local.name, dtype='uint8').reshape(rows, src.width, src.count)
            return row, np.moveaxis(strips[:, x0:x1, :], -1, 0).copy()
    native = np.empty((src.count, y1-y0, x1-x0), dtype='uint8')
    with ThreadPoolExecutor(max_workers=8) as pool:
        for row, pixels in pool.map(chunk, range(0, y1-y0, 64)):
            native[:, row:row+pixels.shape[1], :] = pixels
    return native


def render(url, target, correct=None):
    """correct: optional (lon, lat) -> (lon, lat) fix applied to the source GCPs before warping."""
    bounds = transform_bounds('EPSG:4326', 'EPSG:3857', *BBOX)
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif',
                      GDAL_HTTP_TIMEOUT='60', GDAL_CACHEMAX=64):
        with rasterio.open(url) as src:
            gcps, crs = src.gcps
            if correct and gcps:
                gcps = [GroundControlPoint(row=g.row, col=g.col, x=fixed[0], y=fixed[1], z=g.z)
                        for g, fixed in ((g, correct(g.x, g.y)) for g in gcps)]
            if not gcps or crs is None:
                raise ValueError(f'Expected geographic control points: {url}')
            # Read a bounded native window once before warping. Warping the remote,
            # non-COG pair directly causes repeated oversized range reads.
            with GCPTransformer(gcps) as transformer:
                rr, cc = transformer.rowcol([BBOX[0], BBOX[2], BBOX[0], BBOX[2]],
                                            [BBOX[1], BBOX[1], BBOX[3], BBOX[3]])
            x0, y0 = max(0, min(cc)-64), max(0, min(rr)-64)
            x1, y1 = min(src.width, max(cc)+64), min(src.height, max(rr)+64)
            if x1 <= x0 or y1 <= y0:
                raise ValueError('Requested crop is outside the source image')
            native = read_window(src, url, int(x0), int(y0), int(x1), int(y1))
            shifted = [GroundControlPoint(row=g.row-y0, col=g.col-x0, x=g.x, y=g.y, z=g.z) for g in gcps]
            result = np.full((src.count, SIZE, SIZE), -9999, dtype='float32')
            reproject(native, result, gcps=shifted, src_crs=crs,
                      src_nodata=src.nodata, dst_crs='EPSG:3857',
                      dst_transform=from_bounds(*bounds, SIZE, SIZE), dst_nodata=-9999,
                      resampling=rasterio.enums.Resampling.bilinear)
            valid = np.all(result != -9999, axis=0)
            rgb = result[:3] if src.count >= 3 else np.repeat(result[:1], 3, axis=0)
            rgba = np.concatenate([np.clip(rgb, 0, 255).astype('uint8'), (valid * 255).astype('uint8')[None]])
            Image.fromarray(np.moveaxis(rgba, 0, -1)).save(target)
            return {'source_url': url, 'preview': f'data/{target.name}', 'sha256': hashlib.sha256(target.read_bytes()).hexdigest(),
                    'valid_fraction': round(float(valid.mean()), 6), 'source_crs': crs.to_string(),
                    'source_gcps': len(gcps), 'width': SIZE, 'height': SIZE, 'preview_crs': 'EPSG:3857',
                    'source_dimensions': [src.width, src.height], 'source_dtype': src.dtypes[0]}


def build(items):
    acquisitions = sorted([i for i in items if i['properties'].get('datetime')], key=lambda i:i['properties']['datetime'])
    by_number = {i['id'].split('_')[3]: i for i in acquisitions}
    pairs = [i for i in items if i['properties'].get('item_type') == 'pair']
    pairs.sort(key=lambda p:min(by_number[x]['properties']['datetime'] for x in p['properties']['source_images']))
    selected = [pairs[i] for i in (0, 7, 14)]
    prepared = []
    for pair in selected:
        source_ids = sorted(pair['properties']['source_images'], key=lambda x:by_number[x]['properties']['datetime'])
        before, after = [by_number[x] for x in source_ids]
        assets = {}
        for role, key in [('before', f'amplitude-{source_ids[0]}'), ('after', f'amplitude-{source_ids[1]}'), ('change', 'cca'), ('coherence', 'coherence')]:
            target = DATA / f'{pair["id"]}-{role}.png'
            print(f'Preparing {pair["id"]} {role}', flush=True)
            assets[role] = render(pair['assets'][key]['href'], target)
        prepared.append({'id': pair['id'], 'before': before['properties']['datetime'], 'after': after['properties']['datetime'],
                         'source_images': [before['id'], after['id']], 'source_metadata': pair['links'], 'assets': assets,
                         'bounds': [[BBOX[1], BBOX[0]], [BBOX[3], BBOX[2]]],
                         'quality': 'Common preview grid derived from provider ground control points; absolute accuracy and subpixel alignment not independently validated.'})
    result = {'id': 'tenerife-south-coast', 'name': 'Tenerife · Los Cristianos', 'bbox': BBOX,
              'license': 'CC-BY-4.0', 'attribution': 'Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0.',
              'catalog_url': CATALOG, 'license_url': 'https://creativecommons.org/licenses/by/4.0/',
              'retrieved_at': datetime.now(timezone.utc).isoformat(), 'pairs': prepared,
              'processing': 'ICEYE-provided 8-bit amplitude, Colorized Change of Amplitude and coherence display products; bounded native source window, then GCP warp to a shared EPSG:3857 grid with bilinear resampling and a 900 × 900 crop. No new change detector, radiometric calibration, or displacement estimate.',
              'timeline': [{'id': i['id'], 'datetime': i['properties']['datetime'], 'platform': i['properties']['platform'],
                            'mode': i['properties']['sar:instrument_mode'], 'metadata_url': next(l['href'] for l in i['links'] if l['rel']=='self')} for i in acquisitions],
              'limitations': ['Historical observations, not live monitoring.', 'Preview intensity and color are display values, not calibrated physical measurements.',
                             'Dark coherence may reflect water, vegetation, geometry, noise, or change; it does not identify a cause.',
                             'Common-grid resampling does not prove subpixel co-registration.', 'Review locations are manually selected, not automated detections.']}
    (DATA / 'evidence-site.json').write_text(json.dumps(result, indent=2))
    print(f'Prepared {len(prepared)} pairs from {len(acquisitions)} acquisitions', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--items', type=Path, help='Optional previously downloaded STAC item array')
    args = parser.parse_args()
    if args.items:
        items = json.loads(args.items.read_text())
    else:
        collection = fetch_json(CATALOG)
        with ThreadPoolExecutor(max_workers=4) as pool:
            items = list(pool.map(fetch_json, [l['href'] for l in collection['links'] if l['rel']=='item']))
    build(items)
