"""Outside check of the slick score on labelled Sentinel-1 chips (C-band), published only as aggregate numbers.

Data: CSIRO Sentinel-1 SAR image dataset of oil- and non-oil features for machine learning (Blondeau-Patissier,
Schroeder, Diakogiannis and Li 2022, doi:10.25919/4v55-dn16), CC BY-SA 4.0. 5,630 grey JPEG chips, 400 x 400 px at the
10 m Sentinel-1 IW GRDH spacing; class 1 holds oil features, class 0 look-alikes or clean sea.

The chips are 8-bit images, not calibrated backscatter, so the detector cannot use its 3 dB threshold directly. Each
chip's 20 m cells are put on a dB-like scale by its own water median and robust spread, scaled to the median robust
spread of the ship sites' readable ICEYE images (sigma_ref): v = (grey - median) / spread * sigma_ref. The published detector and
score then run unchanged. The score was fixed before this check and was not tuned on it.

Nothing from the chips is kept or published except these counts and AUCs. The two zips are deleted after the run
unless --keep is given.

  .venv-ml/bin/python scripts/slicks/evaluate.py [--keep]
"""
from __future__ import annotations
import argparse, io, json, random, re, zipfile

import numpy as np
from PIL import Image

from common import CELL_M, WORK, block_mean, curl, patches_in_cells, score_terms

E = WORK / 'eval'
ZIPS = {1: 'https://data.csiro.au/dap/ws/v2/collections/57430/data/64496425',
        0: 'https://data.csiro.au/dap/ws/v2/collections/57430/data/64496426'}
SOURCE = {'short': 'CSIRO Sentinel-1 chips', 'title': 'CSIRO Sentinel-1 SAR image dataset of oil- and non-oil features for machine learning',
          'url': 'https://doi.org/10.25919/4v55-dn16', 'license': 'CC BY-SA 4.0',
          'credit': 'Blondeau-Patissier, Schroeder, Diakogiannis and Li (2022), CSIRO, doi:10.25919/4v55-dn16, CC BY-SA 4.0'}
PIXEL_M = 10.0


def sigma_ref():
    """Median robust spread (dB) of 20 m water cells over the readable images of the ship sites (sites.py)."""
    vals = []
    for f in sorted((WORK / 'sites').glob('*.json')):
        for p in json.loads(f.read_text())['passes']:
            if p['sea']['state'] == 'readable' and p.get('water_sd_db'): vals.append(p['water_sd_db'])
    return float(np.median(vals)), len(vals)


def chip(grey, sref):
    g = grey.astype('float32'); valid = g < 250                     # white is no data at scene edges
    b = round(CELL_M / PIXEL_M); num, den = block_mean(g, valid, b)
    w = (den / (b * b) > 0.9).astype('float32')
    if w.sum() < 100: return None
    cell = np.where(w > 0, num / np.maximum(den, 1), 0); med = np.median(cell[w > 0])
    spread = 1.4826 * np.median(np.abs(cell[w > 0] - med))
    if spread <= 0: return None
    v = ((cell - med) / spread * sref).astype('float32')
    foot = block_mean(valid.astype('float32'), np.ones(valid.shape, 'float32'), b)[0] / (b * b) > 0.5
    _, cands = patches_in_cells(v, w, foot, b * PIXEL_M)
    best = max(cands, key=lambda c: c['score'], default=None)
    return {'score': best['score'] if best else 0.0, 'n': len(cands), 'terms': score_terms(best) if best else None}


def auc(pos, neg):
    """Probability that a random oil chip scores above a random other chip (ties count half)."""
    pos, neg = np.asarray(pos), np.asarray(neg)
    if not len(pos) or not len(neg): return None
    allv = np.concatenate([pos, neg]); order = allv.argsort(kind='mergesort'); ranks = np.empty(len(allv))
    sv = allv[order]; i = 0
    while i < len(sv):
        j = i
        while j + 1 < len(sv) and sv[j + 1] == sv[i]: j += 1
        ranks[order[i:j + 1]] = (i + j) / 2 + 1; i = j + 1
    return float((ranks[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def grouped_ci(rows, key, n=1000, seed=7):
    """95% interval by resampling whole regions: chip names do not identify the source scene, and overlapping chips
    of one scene share a region, so regions are the smallest groups known to be independent."""
    rnd = random.Random(seed); scenes = sorted({r['region'] for r in rows}); by = {}
    for r in rows: by.setdefault(r['region'], []).append(r)
    vals = []
    for _ in range(n):
        pick = [r for s in (rnd.choice(scenes) for _ in scenes) for r in by[s]]
        a = auc([key(r) for r in pick if r['cls'] == 1], [key(r) for r in pick if r['cls'] == 0])
        if a is not None: vals.append(a)
    return [round(float(np.percentile(vals, 2.5)), 2), round(float(np.percentile(vals, 97.5)), 2)]


def main(keep):
    sref, n_images = sigma_ref(); d = E / 'csiro'; d.mkdir(parents=True, exist_ok=True); rows = []
    for cls, url in ZIPS.items():
        path = d / f'class{cls}.zip'
        if not path.exists(): path.write_bytes(curl(url, timeout=600))
        with zipfile.ZipFile(path) as zf:
            for name in sorted(n for n in zf.namelist() if n.endswith('.jpg')):
                r = chip(np.asarray(Image.open(io.BytesIO(zf.read(name))).convert('L')), sref)
                base = name.rsplit('/', 1)[-1]; m = re.match(r'(\d+)_\d+_\d+_img_\w+?_([A-Za-z]+)_cls_(\d)\.jpg$', base)
                if r is None: continue
                rows.append({'cls': cls, 'region': m.group(2) if m else 'unknown', **r})
    oil = [r for r in rows if r['cls'] == 1]; other = [r for r in rows if r['cls'] == 0]
    found = lambda rs: [r for r in rs if r['n']]
    table = [
        {'label': 'All chips', 'oil': len(oil), 'other': len(other), 'auc': round(auc([r['score'] for r in oil], [r['score'] for r in other]), 2),
         'ci95': grouped_ci(rows, lambda r: r['score'])},
        {'label': 'Chips with a patch', 'oil': len(found(oil)), 'other': len(found(other)),
         'auc': round(auc([r['score'] for r in found(oil)], [r['score'] for r in found(other)]), 2),
         'ci95': grouped_ci(found(rows), lambda r: r['score'])},
    ]
    regions = {}
    for reg in sorted({r['region'] for r in rows}):
        o = [r['score'] for r in oil if r['region'] == reg]; x = [r['score'] for r in other if r['region'] == reg]
        if len(o) >= 30 and len(x) >= 30: regions[reg] = {'oil': len(o), 'other': len(x), 'auc': round(auc(o, x), 2)}
    share = {f'{t:.1f}': {'oil': round(sum(r['score'] >= t for r in oil) / len(oil), 2), 'other': round(sum(r['score'] >= t for r in other) / len(other), 2)}
             for t in (0.3, 0.5)}
    terms = {t: round(auc([r['terms'][t] for r in found(oil)], [r['terms'][t] for r in found(other)]), 2)
             for t in ('depth', 'edges', 'elongation', 'size')}
    summary = {'source': SOURCE, 'band': 'C-band (Sentinel-1), 10 m chips; ours is X-band', 'sigma_ref_db': round(sref, 2),
               'sigma_ref_images': n_images, 'chips_used': len(rows), 'regions': len({r['region'] for r in rows}),
               'within_region': regions, 'share_at_or_above': share,
               'patch_found_share': {'oil': round(len(found(oil)) / len(oil), 2), 'other': round(len(found(other)) / len(other), 2)},
               'rows': table, 'term_auc_with_patch': terms,
               'note': 'Score fixed before this check. Chips are 8-bit images rescaled to a dB-like scale; '
                       'AUC 0.5 is chance. Intervals resample whole regions.'}
    (E / 'summary.json').write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))
    if not keep:
        for cls in ZIPS: (d / f'class{cls}.zip').unlink(missing_ok=True)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('--keep', action='store_true'); main(ap.parse_args().keep)
