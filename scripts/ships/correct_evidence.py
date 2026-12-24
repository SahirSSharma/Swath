"""Re-georeference the bundled Tenerife pair previews against the registered GRD stack.

The stack's pair products carry four corner GCPs that place this crop about 5 km from its
true position (with a ~3.5% scale error). Each pair's 'before' preview is matched (SIFT +
RANSAC affine) to the coastline-registered 19-night median, and the resulting correction is
applied to the GCPs of all four of that pair's products before they are re-rendered.
Requires work/ships/grid from scripts/ships (fetch_scenes, register).
"""
from __future__ import annotations
import hashlib, json, sys
from pathlib import Path

import cv2
import numpy as np
from affine import Affine
from PIL import Image
from pyproj import Transformer
from rasterio.transform import from_bounds
from rasterio.warp import reproject, transform_bounds, Resampling

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from refresh_sar_evidence import BBOX, DATA, SIZE, fetch_json, render  # noqa: E402

GRID = ROOT / 'work/ships/grid'
to3857 = Transformer.from_crs(4326, 3857, always_xy=True).transform
to4326 = Transformer.from_crs(3857, 4326, always_xy=True).transform
MARGIN = 6000   # metres; the uncorrected previews sit ~5 km away


def reference():
    grid = json.loads((GRID / 'grid.json').read_text()); b = transform_bounds('EPSG:4326', 'EPSG:3857', *BBOX)
    size = 3600; frame = from_bounds(b[0] - MARGIN, b[1] - MARGIN, b[2] + MARGIN, b[3] + MARGIN, size, size)
    median = np.load(GRID / 'median.npy').astype('float32'); out = np.zeros((size, size), 'float32')
    reproject(median, out, src_transform=Affine(*grid['true_transform']), src_crs='EPSG:3857', dst_transform=frame,
              dst_crs='EPSG:3857', resampling=Resampling.bilinear, src_nodata=0, dst_nodata=0)
    lo, hi = np.percentile(out[out > 0], [1, 99.8])
    return (np.clip((out - lo) / (hi - lo), 0, 1) ** 0.6 * 255).astype('uint8'), frame, from_bounds(*b, SIZE, SIZE)


def correction(preview_png, ref, frame, preview_grid):
    sift = cv2.SIFT_create(4000); pv = np.array(Image.open(preview_png).convert('L'))
    k1, d1 = sift.detectAndCompute(pv, None); k2, d2 = sift.detectAndCompute(ref, None)
    good = [m for m, n in cv2.BFMatcher().knnMatch(d1, d2, k=2) if m.distance < .75 * n.distance]
    A, inliers = cv2.estimateAffine2D(np.float32([k1[m.queryIdx].pt for m in good]), np.float32([k2[m.trainIdx].pt for m in good]),
                                      ransacReprojThreshold=4, maxIters=5000)
    if A is None or inliers.sum() < 40: raise ValueError(f'Too few reliable matches for {preview_png.name}')
    to_true = frame * Affine(*A[0], *A[1]) * ~preview_grid    # wrong 3857 -> true 3857
    def correct(lon, lat):
        return to4326(*(to_true * to3857(lon, lat)))
    return correct, int(inliers.sum()), len(good)


def main():
    manifest_path = DATA / 'evidence-site.json'; manifest = json.loads(manifest_path.read_text())
    ref, frame, preview_grid = reference()
    for pair in manifest['pairs']:
        correct, inliers, matches = correction(DATA / f"{pair['id']}-before.png", ref, frame, preview_grid)
        for role, record in pair['assets'].items():
            target = DATA / f"{pair['id']}-{role}.png"; print('re-rendering', target.name, flush=True)
            record.update(render(record['source_url'], target, correct))
        pair['georegistration'] = {'method': 'SIFT + RANSAC affine match of the before preview to the 19-night GRD median registered to the OpenStreetMap coastline; correction applied to source GCPs',
                                   'inliers': inliers, 'matches': matches}
    manifest['processing'] += ' Pair GCPs are corrected against the coastline-registered GRD stack (the provider corner GCPs misplace this crop by about 5 km).'
    manifest_path.write_text(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
