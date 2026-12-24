"""Prepare two public SAR quicklooks overlapping the Himalayan study windows."""
import json
import hashlib
from datetime import datetime, timezone
import numpy as np
import rasterio
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds
from PIL import Image
from refresh_sar_evidence import DATA, fetch_json

SOURCES = {
    'siachen': 'https://iceye-open-data-catalog.s3.amazonaws.com/stac-items/2025/11/ICEYE_TWR46H_20251109T082956Z_6982525_X55_SLP3L.json',
    'ladakh': 'https://iceye-open-data-catalog.s3.amazonaws.com/stac-items/2025/11/ICEYE_TWPTFB_20251109T083031Z_6982526_X55_SLEDP.json',
}


def build():
    scenes = []
    for region, url in SOURCES.items():
        item = fetch_json(url)
        source = item['assets']['qlk-cog']['href']
        bbox = item['bbox']
        dest = np.full((900, 900), -9999, dtype='float32')
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif', GDAL_HTTP_TIMEOUT='60'):
            with rasterio.open(source) as src:
                gcps, crs = src.gcps
                reproject(rasterio.band(src, 1), dest, gcps=gcps, src_crs=crs,
                          dst_crs='EPSG:3857', dst_transform=from_bounds(*transform_bounds('EPSG:4326', 'EPSG:3857', *bbox), 900, 900),
                          dst_nodata=-9999, resampling=rasterio.enums.Resampling.bilinear)
        valid = dest != -9999
        intensity = np.clip(dest, 0, 255).astype('uint8')
        rgba = np.dstack([intensity, intensity, intensity, (valid*255).astype('uint8')])
        target = DATA / f'evidence-{region}-sar.png'
        Image.fromarray(rgba).save(target)
        scenes.append({'id': item['id'], 'region': region, 'datetime': item['properties']['datetime'],
                       'mode': item['properties']['sar:instrument_mode'], 'platform': item['properties']['platform'],
                       'bbox': bbox, 'bounds': [[bbox[1], bbox[0]], [bbox[3], bbox[2]]],
                       'metadata_url': url, 'source_url': source, 'preview': f'data/{target.name}',
                       'sha256': hashlib.sha256(target.read_bytes()).hexdigest(), 'valid_fraction': round(float(valid.mean()), 6),
                       'source_gcps': len(gcps), 'preview_crs': 'EPSG:3857', 'width': 900, 'height': 900})
        print(f'Prepared {region}: coverage {valid.mean():.1%}', flush=True)
    (DATA / 'evidence-cryosphere.json').write_text(json.dumps({'scenes': scenes, 'retrieved_at': datetime.now(timezone.utc).isoformat(),
        'attribution': 'Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0.', 'license_url': 'https://creativecommons.org/licenses/by/4.0/',
        'processing': 'Provider quicklooks warped using supplied geographic control points to EPSG:3857, bilinear resampling, 900 × 900 previews.',
        'limitations': ['One 2025 SAR observation per area, not a time series or glacier-motion estimate.',
                       'GLIMS outlines retain their own earlier dates; they do not delineate the glacier on the SAR acquisition date.',
                       'Radar layover, shadow, snow and debris can complicate interpretation. No glacier-front measurements or validated forecasts.']}, indent=2))


if __name__ == '__main__':
    build()
