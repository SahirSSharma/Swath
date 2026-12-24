"""Score the detector against the Tenerife chips labeled by eye before any model output existed."""
from __future__ import annotations
import argparse, glob, json
from pathlib import Path

import numpy as np
import torch

from datasets import ROOT
from detect import GRID, detect, stretch
from model import build, device

LABELS = Path(__file__).resolve().parent / 'labels/tenerife-labels.json'
MATCH_PX = 8   # 20 m on the 2.5 m grid; targets are a few pixels across, so IoU is not meaningful


def main():
    p = argparse.ArgumentParser(); p.add_argument('--weights', default=str(ROOT / 'work/ships/model/best.pt'))
    p.add_argument('--score', type=float, default=0.6); args = p.parse_args()
    labels = json.loads(LABELS.read_text()); size = labels['chip_size']; sea = np.load(GRID / 'sea.npy')
    dev = device(); model = build(pretrained=False); model.load_state_dict(torch.load(args.weights, map_location='cpu')); model.to(dev).eval()
    cache, tp, fp, fn, water_px = {}, 0, 0, 0, 0
    for key, chip in labels['chips'].items():
        if chip['date'] not in cache:
            a = np.load(glob.glob(str(GRID / f"ICEYE_*_{chip['date']}T*.npy"))[0]); cache[chip['date']] = detect(model, dev, stretch(a, sea), sea)
        boxes, scores = cache[chip['date']]; x0, y0 = chip['origin']
        centres = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b, s in zip(boxes, scores) if s >= args.score]
        centres = [c for c in centres if x0 <= c[0] < x0 + size and y0 <= c[1] < y0 + size]
        water_px += int(sea[y0:y0 + size, x0:x0 + size].sum())
        unmatched = list(chip['positives'])
        for c in centres:
            near = [q for q in unmatched if np.hypot(c[0] - q[0], c[1] - q[1]) <= MATCH_PX]
            if near: unmatched.remove(near[0]); tp += 1
            elif not any(np.hypot(c[0] - q[0], c[1] - q[1]) <= MATCH_PX for q in chip['ignore']): fp += 1
        fn += len(unmatched)
    km2 = water_px * 2.47 ** 2 / 1e6
    result = {'score_threshold': args.score, 'labeled_targets': tp + fn, 'found': tp, 'missed': fn, 'false_alarms': fp,
              'precision': round(tp / max(1, tp + fp), 3), 'recall': round(tp / max(1, tp + fn), 3),
              'false_alarms_per_km2': round(fp / km2, 2), 'water_km2': round(km2, 2), 'chips': len(labels['chips']),
              'method': labels['rules'] + f' A detection matches a label within {MATCH_PX} px (≈20 m).'}
    print(json.dumps(result, indent=1)); (ROOT / 'work/ships/model/tenerife-check.json').write_text(json.dumps(result, indent=1))


if __name__ == '__main__':
    main()
