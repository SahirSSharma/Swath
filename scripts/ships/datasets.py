"""Training/evaluation sample lists for the radar ship detector.

Training uses only permissively licensed data: iVision-MRSSD (CC0 1.0) and the official
SSDD release (Apache-2.0). HRSID (GPL-3.0) is used for evaluation only, so the trained
weights carry no GPL obligation. MRSSD's published split places chips from the same
scene in train and test, so it is regrouped here by scene (sensor + scene number).
"""
from __future__ import annotations
import json, random
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'work/datasets'
MRSSD = DATA / 'iVision-MRSSD'
SSDD = DATA / 'ssdd/Official-SSDD-OPEN/BBox_SSDD/coco_style'
HRSID = DATA / 'hrsid/HRSID_JPG'


def mrssd_by_scene():
    scenes = defaultdict(list)
    for split in ('train', 'val', 'test'):
        for image in sorted((MRSSD / 'images' / split).glob('*.jpg')):
            sensor, number = image.stem.split('_')[:2]
            boxes = []
            for line in (MRSSD / 'labels' / split / f'{image.stem}.txt').read_text().split('\n'):
                if line.strip():
                    _, x, y, w, h = map(float, line.split())
                    boxes.append([x - w / 2, y - h / 2, x + w / 2, y + h / 2])  # normalized; scaled on load
            scenes[(sensor, number)].append({'path': str(image), 'boxes': boxes, 'normalized': True, 'source': f'mrssd-{sensor}'})
    return scenes


def mrssd_split(seed=7, test=0.15, val=0.08):
    """Scene-grouped split, stratified by sensor."""
    scenes = mrssd_by_scene(); out = {'train': [], 'val': [], 'test': []}
    by_sensor = defaultdict(list)
    for key in scenes: by_sensor[key[0]].append(key)
    rng = random.Random(seed)
    for sensor, keys in sorted(by_sensor.items()):
        keys.sort(); rng.shuffle(keys)
        n_test, n_val = max(1, round(len(keys) * test)), max(1, round(len(keys) * val))
        for i, key in enumerate(keys):
            split = 'test' if i < n_test else 'val' if i < n_test + n_val else 'train'
            out[split] += scenes[key]
    return out


def coco(images_dir, annotation_file, source):
    data = json.loads(Path(annotation_file).read_text()); boxes = defaultdict(list)
    for a in data['annotations']:
        x, y, w, h = a['bbox']; boxes[a['image_id']].append([x, y, x + w, y + h])
    return [{'path': str(Path(images_dir) / i['file_name']), 'boxes': boxes[i['id']], 'normalized': False, 'source': source}
            for i in data['images']]


def ssdd(split):
    return coco(SSDD / 'images' / split, SSDD / 'annotations' / f'{split}.json', f'ssdd-{split}')


def hrsid_test():
    return coco(HRSID / 'JPEGImages', HRSID / 'annotations/test2017.json', 'hrsid-test')


def training_sets():
    m = mrssd_split()
    return {'train': m['train'] + ssdd('train'), 'val': m['val'],
            'tests': {'mrssd-scene-test': m['test'], 'mrssd-iceye-scene-test': [s for s in m['test'] if s['source'] == 'mrssd-Ice'],
                      'ssdd-test': ssdd('test'), 'ssdd-test-inshore': ssdd('test_inshore'), 'hrsid-test': hrsid_test()}}


if __name__ == '__main__':
    sets = training_sets()
    print('train', len(sets['train']), 'val', len(sets['val']))
    for name, items in sets['tests'].items():
        print(name, len(items), 'images', sum(len(i['boxes']) for i in items), 'ships')
