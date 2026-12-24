"""COCO-style box AP for the ship detector on held-out sets."""
from __future__ import annotations
import argparse, contextlib, io, json

import numpy as np
import torch
from pycocotools.coco import COCO
from pycocotools.cocoeval import COCOeval

from model import ShipDataset, collate, build, device


@torch.no_grad()
def evaluate(model, samples, dev, batch=8):
    model.eval(); gt = {'images': [], 'annotations': [], 'categories': [{'id': 1, 'name': 'ship'}]}; dt = []
    loader = torch.utils.data.DataLoader(ShipDataset(samples), batch_size=batch, num_workers=4, collate_fn=collate)
    image_id = ann_id = 0
    for images, targets in loader:
        outputs = model([im.to(dev) for im in images])
        for im, t, o in zip(images, targets, outputs):
            image_id += 1; gt['images'].append({'id': image_id, 'height': im.shape[1], 'width': im.shape[2]})
            for b in t['boxes'].tolist():
                ann_id += 1; gt['annotations'].append({'id': ann_id, 'image_id': image_id, 'category_id': 1, 'iscrowd': 0,
                                                       'bbox': [b[0], b[1], b[2] - b[0], b[3] - b[1]], 'area': (b[2] - b[0]) * (b[3] - b[1])})
            for b, s in zip(o['boxes'].cpu().tolist(), o['scores'].cpu().tolist()):
                dt.append({'image_id': image_id, 'category_id': 1, 'bbox': [b[0], b[1], b[2] - b[0], b[3] - b[1]], 'score': s})
    with contextlib.redirect_stdout(io.StringIO()):
        coco = COCO(); coco.dataset = gt; coco.createIndex()
        if not dt: return {'AP': 0.0, 'AP50': 0.0, 'AP_small': 0.0, 'AR100': 0.0, 'images': image_id, 'ships': ann_id}
        e = COCOeval(coco, coco.loadRes(dt), 'bbox'); e.evaluate(); e.accumulate(); e.summarize()
    s = e.stats
    # Operating point used by the explorer: precision/recall at IoU 0.5 and score >= 0.6.
    return {'AP': round(float(s[0]), 4), 'AP50': round(float(s[1]), 4), 'AP_small': round(float(s[3]), 4),
            'AR100': round(float(s[8]), 4), 'images': image_id, 'ships': ann_id, **operating_point(gt, dt)}


def operating_point(gt, dt, score=0.6, iou=0.5):
    by_image = {}
    for a in gt['annotations']: by_image.setdefault(a['image_id'], []).append(a['bbox'])
    tp = fp = 0; matched = 0
    for image_id in {i['id'] for i in gt['images']}:
        gts = [np.array(b) for b in by_image.get(image_id, [])]; used = set()
        for d in sorted([d for d in dt if d['image_id'] == image_id and d['score'] >= score], key=lambda d: -d['score']):
            best, k = 0, -1
            for j, g in enumerate(gts):
                if j in used: continue
                ix = max(0, min(d['bbox'][0] + d['bbox'][2], g[0] + g[2]) - max(d['bbox'][0], g[0]))
                iy = max(0, min(d['bbox'][1] + d['bbox'][3], g[1] + g[3]) - max(d['bbox'][1], g[1]))
                inter = ix * iy; u = d['bbox'][2] * d['bbox'][3] + g[2] * g[3] - inter
                if u > 0 and inter / u > best: best, k = inter / u, j
            if best >= iou: tp += 1; used.add(k)
            else: fp += 1
        matched += len(used)
    total = len(gt['annotations'])
    return {'precision': round(tp / max(1, tp + fp), 4), 'recall': round(matched / max(1, total), 4)}


if __name__ == '__main__':
    from datasets import training_sets, ROOT
    p = argparse.ArgumentParser(); p.add_argument('--weights', default=str(ROOT / 'work/ships/model/best.pt')); args = p.parse_args()
    dev = device(); model = build(pretrained=False); model.load_state_dict(torch.load(args.weights, map_location='cpu')); model.to(dev)
    results = {name: evaluate(model, items, dev) for name, items in training_sets()['tests'].items()}
    print(json.dumps(results, indent=1)); (ROOT / 'work/ships/model/test-metrics.json').write_text(json.dumps(results, indent=1))
