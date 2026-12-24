"""Ship size and heading sidecars (data/finds/ships/shape/, scripts/finds/shape.py, docs/FINDS-SHAPE.md).

Generic sidecar invariants (join to the ships file, stale files) are in test_finds.py; these pin what a size may say.
"""
import copy
import importlib.util
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src/swath_observatory'
SIDECARS = sorted((SRC / 'data/finds/ships/shape').glob('*.json'))
VALIDATION = json.loads((ROOT / 'scripts/finds/shape-validation.json').read_text())
CLASSES = ('under 25 m', '25–100 m', 'over 100 m')
IDENTIFYING = {'mmsi', 'imo', 'name', 'callsign', 'call_sign', 'shipname', 'ship_name', 'vessel_name'}
SIDECAR_KEYS = {'schema_version', 'site', 'based_on', 'method', 'classes', 'reasons', 'validation', 'passes', 'limitations'}
ENTRY_KEYS = {'i', 'length_m', 'width_m', 'heading_deg', 'size_class'}   # plus `center` (with an axis) or `reason` (no length)

# measure() needs OpenCV: the project venv lacks it, the ML env (.venv-ml) has it, so those checks run there.
SYNTHETIC = """import importlib.util, sys
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
getattr(load('synthetic', 'tests/finds_shape_synthetic.py'), sys.argv[1])(load('shape', 'scripts/finds/shape.py'))"""


def opencv_python():
    """This interpreter when it has OpenCV, else the ML env's when it has it, else None."""
    if importlib.util.find_spec('cv2'): return sys.executable
    ml = ROOT / '.venv-ml/bin/python'
    return str(ml) if ml.exists() and subprocess.run([str(ml), '-c', 'import cv2'], capture_output=True).returncode == 0 else None


def with_opencv(check):
    """Runs a check of tests/finds_shape_synthetic.py with OpenCV, here or in the ML env; skipped only where neither has it."""
    python = opencv_python()
    if not python: pytest.skip('needs OpenCV (the ML env, .venv-ml)')
    run = subprocess.run([python, '-c', SYNTHETIC, check], cwd=ROOT, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-2000:]


spec = importlib.util.spec_from_file_location('shape', ROOT / 'scripts/finds/shape.py')
shape = importlib.util.module_from_spec(spec); spec.loader.exec_module(shape)
spec = importlib.util.spec_from_file_location('ais', ROOT / 'scripts/finds/ais.py')
AIS = importlib.util.module_from_spec(spec); spec.loader.exec_module(AIS)


def keys(value):
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict): yield from v; stack.extend(v.values())
        elif isinstance(v, list): stack.extend(v)


def values(value):
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict): stack.extend(v.values())
        elif isinstance(v, list): stack.extend(v)
        else: yield v


def no_identity(value):
    """No identity key, and no value shaped like an AIS identity: MMSI is 9 digits, IMO 7. Nothing published counts that high."""
    assert not {str(k).lower() for k in keys(value)} & IDENTIFYING
    for v in values(value):
        if isinstance(v, str): assert not re.search(r'\d{7,}', v), f'{v!r}: a 7-digit or longer number'
        elif isinstance(v, (int, float)) and not isinstance(v, bool): assert abs(v) < 1e6, f'{v}: a number of 7 digits or more'


def class_of(length):
    return 'under 25 m' if length < 25 else '25–100 m' if length <= 100 else 'over 100 m'


def forced_class(length, pixel_m):
    """The class a published length must have whatever its two thresholds were (None: either way). The thresholds' lengths
    differ by at most MAX_SPREAD of their mean, the band adds a pixel each side, and the length is rounded to 1 m."""
    gm, half = pixel_m * 1.02, shape.MAX_SPREAD / 2              # ground pixel at the place's own latitude, with 2% to spare
    lo, hi = (length - 0.5) * (1 - half) - gm, (length + 0.5) * (1 + half) + gm
    return shape.size_class(lo, hi)


ENDS_PX = 3   # outline ends may lie this far past the grown box: the +1 px and the two thresholds' axes (worst published 2.1 px)


def beyond_box(det, point, pixel_m):
    """How far (px) a [lon, lat] point lies outside the detector box (negative: inside)."""
    def local(lon, lat): return (lon - det['lon']) * 111320 * math.cos(math.radians(det['lat'])), (lat - det['lat']) * 110570
    xs, ys = zip(*[local(*q) for q in det['box']]); x, y = local(*point)
    return max(min(xs) - x, x - max(xs), min(ys) - y, y - max(ys)) / pixel_m


def outline_ends(e):
    lon, lat = e['center']; t = math.radians(e['heading_deg']); half = e['length_m'] / 2
    de, dn = half * math.sin(t) / (111320 * math.cos(math.radians(lat))), half * math.cos(t) / 110570
    return [lon + de, lat + dn], [lon - de, lat - dn]


def check_shape(side):
    ships = json.loads((SRC / side['based_on']['file']).read_text())
    assert side['site'] == ships['id'] and side['based_on']['generated_at'] == ships['generated_at']
    assert tuple(side['classes']) == CLASSES and side['validation'] == VALIDATION
    assert any('not an identified vessel' in t for t in side['limitations'])
    # every key and every sentence is the script's own: nothing else can ride along in a public file
    assert set(side) == SIDECAR_KEYS and set(side['based_on']) == {'file', 'generated_at'}
    assert (side['method'], side['reasons'], side['limitations']) == (shape.METHOD, shape.REASONS, shape.LIMITATIONS)
    no_identity(side)
    for sp, p in zip(side['passes'], ships['passes'], strict=True):
        assert sp['datetime'] == p['datetime'] and set(sp) == {'datetime', 'detections'}
        assert [e['i'] for e in sp['detections']] == list(range(len(p['detections']))), 'one entry per detection, in order'
        for e, det in zip(sp['detections'], p['detections']):
            assert set(e) - ENTRY_KEYS in (set(), {'center'}, {'reason'}) and ENTRY_KEYS <= set(e), sorted(e)
            assert e['width_m'] is None, 'width is not validated, so it is never published'
            if e['length_m'] is None:
                assert e['reason'] in side['reasons'] and e['heading_deg'] is None and e['size_class'] is None and 'center' not in e
                continue
            assert 'reason' not in e and isinstance(e['length_m'], int) and 2 < e['length_m'] <= shape.MAX_M
            assert e['size_class'] is None or e['size_class'] == class_of(e['length_m'])
            assert forced_class(e['length_m'], ships['pixel_m']) in (None, e['size_class']), f"{e['length_m']} m must be {forced_class(e['length_m'], ships['pixel_m'])}"
            lo, hi = shape.BOX_RATIO; assert lo * det['extent_m'] - 0.5 <= e['length_m'] <= hi * det['extent_m'] + 0.5, 'length fits its detector box'
            if e['heading_deg'] is None:
                assert 'center' not in e
            else:
                assert isinstance(e['heading_deg'], int) and 0 <= e['heading_deg'] < 180, 'heading is an axis: 0-179'
                assert e['length_m'] >= 25, 'an axis only for returns of 10 px or more'
                w, s, east, n = ships['preview_bounds']; lon, lat = e['center']
                assert w <= lon <= east and s <= lat <= n
                # measured pixels lie inside the detector box grown by GROW px, so the outline must too
                assert beyond_box(det, e['center'], ships['pixel_m']) <= shape.GROW, 'outline centre inside its detector box'
                assert max(beyond_box(det, q, ships['pixel_m']) for q in outline_ends(e)) <= shape.GROW + ENDS_PX, 'outline ends inside the box'


@pytest.mark.parametrize('path', SIDECARS, ids=lambda p: p.stem)
def test_every_shape_sidecar_says_only_what_was_measured(path):
    check_shape(json.loads(path.read_text()))


def published_outlines():
    """(place file, pass, detection, sidecar entry) for every published outline."""
    for path in SIDECARS:
        side = json.loads(path.read_text()); ships = json.loads((SRC / side['based_on']['file']).read_text())
        for sp, p in zip(side['passes'], ships['passes']):
            for e, det in zip(sp['detections'], p['detections']):
                if 'center' in e: yield ships, p, det, e


def test_outline_centres_sit_on_their_boxes_on_average():
    # An outline is drawn against its detector box, so both must use one pixel convention (pixel x covers [x, x + 1)).
    # Single ships sit off-centre in their box; a convention slip moves all of them, by half a pixel.
    east, north = [], []
    for ships, _, det, e in published_outlines():
        xs, ys = zip(*det['box']); k = 111320 * math.cos(math.radians(det['lat']))
        east.append((e['center'][0] - (min(xs) + max(xs)) / 2) * k / ships['pixel_m'])
        north.append((e['center'][1] - (min(ys) + max(ys)) / 2) * 110570 / ships['pixel_m'])
    assert len(east) > 300
    assert abs(np.mean(east)) < 0.25 and abs(np.mean(north)) < 0.25, f'mean offset {np.mean(east):+.2f} px east, {np.mean(north):+.2f} px north'


def test_axes_agree_with_the_preview_image_they_are_drawn_on():
    # A detector box cannot tell an axis from its mirror image (040 from 140); the published preview can. For long
    # ships on a diagonal, the bright pixels in the box must run the same way as the outline (NE-SW: x grows as y,
    # counted down the image, shrinks).
    from PIL import Image
    R = shape.R_EARTH; mx = lambda lon: math.radians(lon) * R; my = lambda lat: math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * R
    agree, images = {}, {}
    for ships, p, det, e in published_outlines():
        h = e['heading_deg']
        if e['length_m'] < 100 or not (20 <= h <= 70 or 110 <= h <= 160): continue
        if p['preview'] not in images: images[p['preview']] = np.asarray(Image.open(SRC / p['preview']).convert('LA'), dtype=float)
        v, alpha = images[p['preview']][..., 0], images[p['preview']][..., 1]; (H, W), (w0, s0, e0, n0) = v.shape, ships['preview_bounds']
        px = [((mx(lon) - mx(w0)) / (mx(e0) - mx(w0)) * W, (my(n0) - my(lat)) / (my(n0) - my(s0)) * H) for lon, lat in det['box']]
        x0, y0 = (math.floor(min(c)) for c in zip(*px)); x1, y1 = (math.ceil(max(c)) for c in zip(*px))
        crop, valid = v[y0:y1, x0:x1], alpha[y0:y1, x0:x1] > 0
        if not crop.size or valid.mean() < 0.95: continue
        wgt = np.clip(crop - np.median(crop), 0, None) * valid; yy, xx = np.mgrid[y0:y1, x0:x1]
        cx, cy = (wgt * xx).sum() / wgt.sum(), (wgt * yy).sum() / wgt.sum()
        agree.setdefault(ships['id'], []).append(np.sign((wgt * (xx - cx) * (yy - cy)).sum()) == (-1 if h < 90 else 1))
    every = [x for v in agree.values() for x in v]
    assert len(every) >= 100 and np.mean(every) >= 0.95, f'{sum(every)} of {len(every)} axes run the way the image does'
    assert all(np.mean(v) >= 0.8 for v in agree.values() if len(v) >= 3), {k: f'{sum(v)} of {len(v)}' for k, v in agree.items()}


def test_every_ships_place_has_a_sidecar_and_the_enricher_names_exactly_those():
    places = sorted(p.name[:-len('-ships.json')] for p in (SRC / 'data/ships').glob('*-ships.json'))
    assert [p.stem for p in SIDECARS] == places
    js = (SRC / 'static/finds-ships-shape.js').read_text()
    assert f'const PLACES = {json.dumps(places)};' in js


def test_check_rejects_wrong_or_dishonest_sizes():
    side = json.loads((SRC / 'data/finds/ships/shape/panama.json').read_text()); check_shape(side)
    dets = json.loads((SRC / 'data/ships/panama-ships.json').read_text())['passes'][0]['detections']
    first = next(n for n, e in enumerate(side['passes'][0]['detections']) if e['heading_deg'] is not None)
    gated = next(n for n, e in enumerate(side['passes'][0]['detections']) if e['length_m'] is None)
    # A turned or lengthened outline shows against the box only when the box is elongated (a diagonal ship in a square
    # box fits either diagonal), so those two mutations use the measured ship in the most elongated box.
    def aspect(box): w, h = max(x for x, _ in box) - min(x for x, _ in box), max(y for _, y in box) - min(y for _, y in box); return max(w / h, h / w)
    long = max((n for n, e in enumerate(side['passes'][0]['detections']) if e['heading_deg'] is not None), key=lambda n: aspect(dets[n]['box']))
    def at(d, n=first): return d['passes'][0]['detections'][n]
    def lengthen(e, m): e.update(length_m=e['length_m'] + m, size_class=e['size_class'] and class_of(e['length_m'] + m))
    for mutate in (lambda d: at(d).update(center=[at(d)['center'][0] + 0.01, at(d)['center'][1]]),   # outline 1 km from its ship
                   lambda d: at(d, long).update(heading_deg=(at(d, long)['heading_deg'] + 90) % 180), # axis turned across the box
                   lambda d: lengthen(at(d, long), 30),                                 # 30 m longer than its box allows
                   lambda d: at(d).update(heading_deg=200),                           # not an axis
                   lambda d: at(d).update(size_class='under 25 m'),                    # class contradicts length
                   lambda d: at(d).update(width_m=40),                                 # width published
                   lambda d: at(d).update(length_m=520),                               # longer than any ship
                   lambda d: at(d).update(reason='faint'),                             # a length that also says it is not measured
                   lambda d: at(d, gated).update(length_m=120),                        # a gated detection with a length
                   lambda d: at(d).update(vessel={'MMSI': 219000000}),                 # an AIS identity
                   lambda d: at(d).update(vessel=219012345),                           # an identity under an innocent key
                   lambda d: d['limitations'].append('Matched AIS 219012345.'),         # ... or in a sentence
                   lambda d: d.update(method=d['method'] + ' Checked against vessel 9123456.'),
                   lambda d: [e.update(size_class=None) for p in d['passes'] for e in p['detections']],   # every class withheld
                   lambda d: d['passes'][0]['detections'].pop(),                       # a detection without an entry
                   lambda d: d['based_on'].update(generated_at='2020-01-01T00:00:00+00:00')):
        bad = copy.deepcopy(side); mutate(bad)
        with pytest.raises(AssertionError): check_shape(bad)


def test_validation_is_aggregate_only_and_states_its_size():
    no_identity(VALIDATION)
    ais = VALIDATION['ais']
    assert set(VALIDATION) == {'ais', 'repeat'} and set(ais) == {'sources', 'images', 'vessels_in_view', 'rule', 'stationary', 'moving'}
    assert ais['sources'] and all(set(s) == {'title', 'credit', 'url', 'terms_url', 'license'} and s['credit'] and s['license'] and s['url'].startswith('https://')
                                  for s in ais['sources']), 'every AIS source is credited on the card'
    # The provider's terms exactly as the AIS sidecars state them (scripts/finds/ais.py): title, URLs and every use
    # restriction; only the closing "Used here ..." sentence says how this check uses the data.
    by_credit = {s['credit']: s for s in AIS.SOURCES.values()}
    for s in ais['sources']:
        src = by_credit[s['credit']]
        assert {k: s[k] for k in ('title', 'url', 'terms_url')} == {k: src[k] for k in ('title', 'url', 'terms_url')}, s['credit']
        assert s['license'].split(' Used here')[0] == src['license'].split(' Used here')[0], ('provider terms as the AIS sidecar states them', s['credit'])
    for path in SIDECARS:
        assert json.loads(path.read_text())['validation'] == VALIDATION, (path.name, 'validation copied from shape-validation.json')
    names = shape.place_names()
    for i in ais['images']:
        assert set(i) == {'site', 'place', 'datetime', 'detections', 'vessels_in_view', 'matched'} and i['place'] == names[i['site']]
    for group in (ais['stationary'], ais['moving']):
        assert group['measured'] <= group['matched'] <= ais['vessels_in_view']
        assert all(isinstance(v, (int, float)) for v in group.values()), 'counts and summary numbers only, no per-vessel lists'
        assert group['same_class'] <= group['classed'] <= group['measured'] and group['longer'] <= group['measured']
        figures = {'median_abs_error_m', 'mae_m', 'bias_m'}
        assert set(group) == {'matched', 'measured', 'classed', 'same_class', 'longer'} | (figures if group['measured'] >= 3 else set()), \
            'an error figure of one or two ships is per-vessel'
    assert sum(i['vessels_in_view'] for i in ais['images']) == ais['vessels_in_view']
    assert sum(i['matched'] for i in ais['images']) == ais['stationary']['matched'] + ais['moving']['matched']
    rep = VALIDATION['repeat']
    assert rep['pairs'] >= 10 and 0 <= rep['median_abs_diff_m'] <= rep['p90_abs_diff_m']
    assert rep['places'] and set(rep['places']) <= set(names.values()), 'the repeat check names the places it ran at'
    assert rep['median_abs_diff_m'] <= 10, 'shown lengths are rounded to 10 m; a wider repeat spread needs coarser rounding'


def test_size_classes_hold_the_whole_band():
    assert shape.size_class(18, 23) == 'under 25 m' and shape.size_class(23, 27) is None
    assert shape.size_class(25, 100) == '25–100 m' and shape.size_class(95, 105) is None
    assert shape.size_class(101, 300) == 'over 100 m'
    assert shape.axial(-40) == 140 and shape.axial(220) == 40 and shape.axial(179.6) == 0
    assert shape.axis_diff(5, 175) == 10
    lon, lat = shape.unmerc(*shape.merc(12.7, 55.6)); assert abs(lon - 12.7) < 1e-9 and abs(lat - 55.6) < 1e-9


def test_principal_axis_is_a_bearing_on_the_north_up_grid():
    # The detector box cannot tell an axis from its mirror image (040 from 140), so the convention is pinned here.
    for bearing in (30, 120):
        t = np.radians(bearing); s = np.arange(-20, 21, dtype=float)
        xs, ys = 100 + s * np.sin(t), 100 - s * np.cos(t)                                # y grows south
        xs, ys = np.concatenate([xs, xs + np.cos(t)]), np.concatenate([ys, ys + np.sin(t)])   # 2 px wide
        b = shape.principal(xs, ys, np.ones(len(xs)))
        assert shape.axis_diff(b['axis'], bearing) <= 1 and abs(b['L'] - 41) <= 3 and b['elong'] > 100


def blob(L, elong=12.0, axis=40.0, blocked=False):
    return {'L': L, 'axis': axis, 'elong': elong, 'blocked': blocked, 'centre': (0.0, 0.0)}


def test_background_is_water_only():
    with_opencv('background_is_water_only')


def test_gates_leave_out_what_the_grid_cannot_support():
    ok = {'ref_px': 500, 'nodata': 0.0, 'k5': blob(81), 'k8': blob(79)}
    r = shape.judge(ok, 200, 2.5); assert (r['length_m'], r['heading_deg'], r['size_class']) == (200, 40, 'over 100 m')
    cases = {'water': {**ok, 'ref_px': 10}, 'edge': {**ok, 'nodata': 0.2}, 'faint': {**ok, 'k8': None},
             'small': {**ok, 'k5': blob(3), 'k8': blob(3)}, 'unstable': {**ok, 'k5': blob(100), 'k8': blob(60)},
             'box': {**ok, 'k5': blob(30), 'k8': blob(30)}, 'shore': {**ok, 'k8': blob(79, blocked=True)},
             'smeared': {**ok, 'k5': blob(80, elong=2), 'k8': blob(80, elong=2)},
             'long': {**ok, 'k5': blob(200), 'k8': blob(200)}}
    for reason, raw in cases.items():
        extent = 480 if reason == 'long' else 200
        assert shape.judge(raw, extent, 2.5)['reason'] == reason, reason
    small = shape.judge({**ok, 'k5': blob(6, elong=2), 'k8': blob(6, elong=2)}, 15, 2.5)
    assert small['length_m'] == 15 and small['heading_deg'] is None and small['size_class'] == 'under 25 m'
    edge = shape.judge({**ok, 'k5': blob(10.9, elong=2), 'k8': blob(8.7, elong=2)}, 25, 2.5)    # 24 m, band to 29.75 m
    assert (edge['length_m'], edge['size_class']) == (24, None)                               # the explorer says 'under 30 m'
    assert shape.judge({**ok, 'k5': blob(11.0, elong=2), 'k8': blob(8.6, elong=2)}, 25, 2.5)['reason'] == 'unstable'   # band to 30 m
    near = shape.judge({**ok, 'k5': blob(81, axis=10), 'k8': blob(79, axis=175)}, 200, 2.5)
    apart = shape.judge({**ok, 'k5': blob(81, axis=10), 'k8': blob(79, axis=170)}, 200, 2.5)
    assert near['heading_deg'] == 175 and apart['heading_deg'] is None and apart['length_m'] == 200   # axes 15 and 20 deg apart


def test_measure_finds_a_synthetic_hull_and_its_axis():
    with_opencv('synthetic_hull_and_its_axis')


# Every length, axis, class and outline centre re-measured from the cached radar arrays (work/ships): the checks above
# accept a sidecar whose lengths were scaled within their class bands. shape.py writes byte-identical files from the same
# inputs, so the re-measurement must equal the published file. Needs OpenCV (the ML env) and the private arrays.
REMEASURE = """import importlib.util, json, sys, tempfile
from pathlib import Path
spec = importlib.util.spec_from_file_location('shape', 'scripts/finds/shape.py'); shape = importlib.util.module_from_spec(spec); spec.loader.exec_module(shape)
shape.OUT = Path(tempfile.mkdtemp())
shape.shape_site(sys.argv[1], json.loads(shape.VALIDATION.read_text()))
sys.stdout.write((shape.OUT / f'{sys.argv[1]}.json').read_text())"""


@pytest.mark.parametrize('path', SIDECARS, ids=lambda p: p.stem)
def test_every_size_and_axis_is_remeasured_from_the_cached_arrays(path):
    site = path.stem
    grid = ROOT / ('work/ships/grid/grid.json' if site == 'tenerife' else f'work/ships/sites/{site}/grid.json')
    if not grid.exists(): pytest.skip(f'needs the private radar arrays for {site} (work/ships)')
    python = opencv_python()
    if not python: pytest.skip('needs OpenCV (the ML env, .venv-ml)')
    run = subprocess.run([python, '-c', REMEASURE, site], cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    assert run.stdout == path.read_text(), f'{site}: the published sizes are not what shape.py measures'
