"""Run the trained detector over the 19 registered Tenerife acquisitions and publish the results.

Writes src/swath_observatory/data/ships/: one display PNG per acquisition on the registered
grid, and tenerife-ships.json with every detection in longitude/latitude, the daily counts,
persistence across nights, and the model's held-out metrics.
"""
from __future__ import annotations
import argparse, hashlib, json
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import torch
from affine import Affine
from pyproj import Transformer
from torchvision.ops import nms

from datasets import ROOT
from model import build, device, to_tensor

GRID = ROOT / 'work/ships/grid'
RAW = ROOT / 'work/ships/raw'
OUT = ROOT / 'src/swath_observatory/data/ships'
# Tenerife boats are 4–10 px. Tiles are upsampled 4x to 800 px; the model's own resize to
# 640 px makes the effective magnification 3.2x, close to the training ship sizes.
# Chosen on separate dev chips (other nights), never on the Tenerife test labels.
TILE, OVERLAP, UPSAMPLE = 200, 50, 4
PREVIEW_WIDTH = 1200
PERSIST_M = 25   # detections within this distance on different nights count as the same position
DEFAULT_SCORE = 0.6   # explorer default; recurrence is counted at the same confidence
to_lonlat = Transformer.from_crs(3857, 4326, always_xy=True).transform


def stretch(a, sea):
    lo = np.percentile(a[sea], 1); hi = np.percentile(a, 99.95)
    return (np.clip((a - lo) / (hi - lo), 0, 1) ** 0.5 * 255).astype(np.uint8)


@torch.no_grad()
def detect(model, dev, image, sea):
    h, w = image.shape; boxes, scores = [], []
    step = TILE - OVERLAP
    for y in range(0, max(1, h - OVERLAP), step):
        for x in range(0, max(1, w - OVERLAP), step):
            y0, x0 = min(y, h - TILE), min(x, w - TILE)
            if not sea[y0:y0 + TILE, x0:x0 + TILE].any(): continue
            tile = cv2.resize(image[y0:y0 + TILE, x0:x0 + TILE], None, fx=UPSAMPLE, fy=UPSAMPLE, interpolation=cv2.INTER_LINEAR)
            out = model([to_tensor(tile).to(dev)])[0]
            b = out['boxes'].cpu() / UPSAMPLE + torch.tensor([x0, y0, x0, y0]); boxes.append(b); scores.append(out['scores'].cpu())
    if not boxes: return np.zeros((0, 4)), np.zeros(0)
    b, s = torch.cat(boxes), torch.cat(scores); keep = nms(b, s, 0.3)
    b, s = b[keep].numpy(), s[keep].numpy()
    cx, cy = ((b[:, 0] + b[:, 2]) / 2).astype(int).clip(0, w - 1), ((b[:, 1] + b[:, 3]) / 2).astype(int).clip(0, h - 1)
    on_water = sea[cy, cx]
    return b[on_water], s[on_water]


def main():
    p = argparse.ArgumentParser(); p.add_argument('--weights', default=str(ROOT / 'work/ships/model/best.pt'))
    p.add_argument('--min-score', type=float, default=0.3); args = p.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    grid = json.loads((GRID / 'grid.json').read_text()); T = Affine(*grid['true_transform']); sea = np.load(GRID / 'sea.npy')
    h, w = sea.shape; ground_m = abs(T.a) * np.cos(np.radians(28.05))
    dev = device(); model = build(pretrained=False); model.load_state_dict(torch.load(args.weights, map_location='cpu')); model.to(dev).eval()
    model.roi_heads.score_thresh = args.min_score
    corners = [to_lonlat(*(T * xy)) for xy in [(0, 0), (w, h)]]
    bounds = [corners[0][0], corners[1][1], corners[1][0], corners[0][1]]   # W, S, E, N of the preview image
    passes = []
    for meta_path in sorted(RAW.glob('*.json'), key=lambda p: json.loads(p.read_text())['datetime']):
        meta = json.loads(meta_path.read_text()); a = np.load(GRID / f"{meta['id']}.npy"); image = stretch(a, sea)
        boxes, scores = detect(model, dev, image, sea)
        day = meta['datetime'][:10]; png = OUT / f'tenerife-{day}.jpg'
        preview = cv2.resize(image, (PREVIEW_WIDTH, round(PREVIEW_WIDTH * h / w)), interpolation=cv2.INTER_AREA)
        cv2.imwrite(str(png), preview, [cv2.IMWRITE_JPEG_QUALITY, 82])
        detections = []
        for (x0, y0, x1, y1), s in sorted(zip(boxes.tolist(), scores.tolist()), key=lambda t: -t[1]):
            ring = [to_lonlat(*(T * xy)) for xy in [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
            lon, lat = to_lonlat(*(T * ((x0 + x1) / 2, (y0 + y1) / 2)))
            detections.append({'lon': round(lon, 6), 'lat': round(lat, 6), 'score': round(s, 3),
                               'box': [[round(x, 6), round(y, 6)] for x, y in ring],
                               'extent_m': round(max(x1 - x0, y1 - y0) * ground_m)})
        passes.append({'id': meta['id'], 'datetime': meta['datetime'], 'preview': f'data/ships/{png.name}',
                       'preview_sha256': hashlib.sha256(png.read_bytes()).hexdigest(),
                       'source_url': meta['source_url'], 'metadata_url': meta['metadata_url'], 'detections': detections})
        print(day, len(detections), 'detections ≥', args.min_score, flush=True)
    persistence(passes)
    metrics = json.loads((ROOT / 'work/ships/model/test-metrics.json').read_text())
    tenerife = json.loads((ROOT / 'work/ships/model/tenerife-check.json').read_text())
    result = {'schema_version': 2, 'id': 'tenerife', 'site': 'Los Cristianos, Tenerife', 'country': 'Spain',
              'blurb': 'A harbour on Tenerife, seen by radar at 02:13 UTC on 19 nights in a row.', 'pass_label': 'night', 'generated_at': datetime.now(timezone.utc).isoformat(),
              'preview_bounds': bounds, 'pixel_m': round(ground_m, 2), 'min_score': args.min_score, 'default_score': DEFAULT_SCORE,
              'license': 'CC-BY-4.0', 'attribution': 'Contains modified ICEYE SAR Open Data, © ICEYE, CC BY 4.0. Coastline © OpenStreetMap contributors.',
              'model': {'architecture': 'Faster R-CNN, ResNet-50 FPN v2 (torchvision, BSD-3-Clause), COCO-pretrained',
                        'training_data': ['iVision-MRSSD (CC0 1.0), regrouped by scene', 'Official SSDD train split (Apache-2.0)'],
                        'held_out': metrics, 'tenerife_check': tenerife},
              'site_check': tenerife, 'registration': grid['registration'], 'passes': passes,
              'limitations': ['A find is a ship-like radar return, not an identified vessel: no type, flag, name or activity.',
                              'One 02:13 UTC snapshot a night: nothing between is seen.',
                              'Nothing within ~15 m of shore, piers or breakwaters, so moored vessels are missed.',
                              'Rough sea and streaks from moving targets also cause errors. Scores are model outputs, not probabilities.',
                              '"box" sizes are detector boxes, not measured lengths.',
                              'A repeat at one spot is not proof one vessel stayed.',
                              'Positions roughly 2.5–10 m off (registered to the OpenStreetMap coastline).']}
    (OUT / 'tenerife-ships.json').write_text(json.dumps(result, separators=(',', ':')))
    print('wrote', OUT / 'tenerife-ships.json')


def persistence(passes):
    """Label each detection with the number of passes a detection appears within PERSIST_M of it."""
    lat0 = np.radians(28.05); points = []
    for n, p in enumerate(passes):
        for d in p['detections']:
            points.append((n, d['lon'] * 111320 * np.cos(lat0), d['lat'] * 110570, d))
    for n, x, y, d in points:
        seen = {m for m, x2, y2, d2 in points if d2['score'] >= DEFAULT_SCORE and np.hypot(x - x2, y - y2) <= PERSIST_M}
        d['passes_seen'] = len(seen | {n})


if __name__ == '__main__':
    main()
