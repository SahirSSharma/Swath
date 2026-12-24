"""Print every number docs/FINDS-SLICKS.md quotes, from the cached runs (work/slicks) and the published files.

  .venv-ml/bin/python scripts/slicks/report.py
"""
from __future__ import annotations
import json
from collections import Counter

from common import OPEN_WATER_M, OUT, WORK
from publish import MIN_SCORE


def site_rows():
    rows = []
    for f in sorted((WORK / 'sites').glob('*.json')):
        r = json.loads(f.read_text())
        for p in r['passes']:
            c = p['candidates']; open_ = [x for x in c if not x['drop']]
            rows.append({'site': r['id'], 'when': p['datetime'][:16], 'mode': '/'.join(p['modes']), 'state': p['sea']['state'],
                         'water_db': p['sea']['water_db'], 'margin_db': p['sea']['margin_db'], 'wind_ms': p['weather']['wind_ms'],
                         'patches': len(c), 'near_shore': sum(x['drop'] == 'near shore or a structure' for x in c),
                         'near_ship': sum(x['drop'] == 'near a ship-like return' for x in c), 'open': len(open_),
                         'open_at_floor': sum(x['score'] >= MIN_SCORE for x in open_)})
    return rows


def sweep_rows():
    rows = []
    for f in sorted((WORK / 'archive/sweep').glob('*.json')):
        r = json.loads(f.read_text()); c = r['candidates']
        far = [x for x in c if x['score'] >= MIN_SCORE and (x['target_m'] is None or x['target_m'] >= OPEN_WATER_M)]
        rows.append({'id': r['id'], 'mode': r['id'].split('_')[-1], 'state': r['sea']['state'], 'water_db': r['sea']['water_db'],
                     'wind_ms': (r['weather'] or {}).get('wind_ms'), 'patches': len(c), 'at_floor': len(far),
                     'best': max((x['score'] for x in far), default=0)})
    return rows


def main():
    s = site_rows(); w = sweep_rows()
    print('SHIP SITES: images', len(s), Counter(r['state'] for r in s))
    for r in s: print('  ', r)
    print('  totals: patches', sum(r['patches'] for r in s), 'near shore', sum(r['near_shore'] for r in s),
          'near ship', sum(r['near_ship'] for r in s), 'open', sum(r['open'] for r in s), 'open >= floor', sum(r['open_at_floor'] for r in s))
    print('ARCHIVE SWEEP: scenes', len(w), Counter(r['mode'] for r in w), Counter(r['state'] for r in w))
    print('  readable scenes with an open-water patch at the floor:', sum(1 for r in w if r['state'] == 'readable' and r['at_floor']))
    for r in sorted(w, key=lambda r: -r['best']): print('  ', r)
    from archive import ARCHIVE_REVIEW
    short = json.loads((WORK / 'archive/shortlist.json').read_text()); scenes = Counter(x['id'] for x in short)
    print('SHORTLIST:', len(short), 'patches in', len(scenes), 'scenes; Tenerife stack scenes', sum(1 for r in w if r['id'][6:9] == 'ETH'))
    missing = [i for i in scenes if i.split('_')[1] not in ARCHIVE_REVIEW]
    assert not missing, f'shortlisted scenes without a review verdict: {missing}'
    verdicts = {}
    for i, n in sorted(scenes.items()): verdicts.setdefault(ARCHIVE_REVIEW[i.split('_')[1]], []).append(f"{i.split('_')[1]} ({n})")
    for v, ids in verdicts.items(): print(f'  | {", ".join(ids)} | {v} |')
    pub = json.loads((OUT / 'index.json').read_text())
    print('PUBLISHED:', [(x['id'], x['passes'], x['most']) for x in pub['sites']])
    for x in pub['sites']:
        d = json.loads((OUT.parents[2] / x['data']).read_text())
        print('  ', x['id'], 'images', len(d['passes']), 'excluded', len(d['excluded_passes']),
              'patches', sum(len(p['detections']) for p in d['passes']))
        for p in d['passes']:
            if p['detections']:
                top = max(p['detections'], key=lambda q: q['length_km'])
                print('     ', p['datetime'][:10], 'longest', top['length_km'], 'km,', top['area_km2'], 'km², shore', top['shore_m'], 'm')
    ev = WORK / 'eval/summary.json'
    if ev.exists(): print('EVALUATION:', json.dumps(json.loads(ev.read_text()), indent=1))
    (WORK / 'report.json').write_text(json.dumps({'sites': s, 'sweep': w}, indent=1))


if __name__ == '__main__':
    main()
