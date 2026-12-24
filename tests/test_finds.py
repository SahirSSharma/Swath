"""Generic invariants for every Finds kind and sidecar under data/finds/ (layout and schemas in docs/FINDS.md).

Kind-specific checks (model cards, AIS match rules, size classes) belong in each builder's own tests.
"""
import copy
import hashlib
import json
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / 'src/swath_observatory'
FINDS = SRC / 'data/finds'
INDEXES = sorted(FINDS.glob('*/index.json'))                 # data/finds/<kind>/index.json
SIDECARS = sorted(FINDS.glob('*/*/*.json'))                  # data/finds/<kind>/<enricher>/<place>.json
PLACE_KEYS = ('schema_version', 'kind', 'id', 'site', 'country', 'blurb', 'generated_at', 'preview_bounds', 'pass_label',
              'min_score', 'default_score', 'license', 'attribution', 'passes', 'limitations')
IDENTIFYING = {'mmsi', 'imo', 'name', 'callsign', 'call_sign', 'shipname', 'ship_name', 'vessel_name'}


def load(rel):
    return json.loads((SRC / rel).read_text())


def walk(value):
    """Yield every (key, value) pair at any depth; keys are None for list items and the root."""
    stack = [(None, value)]
    while stack:
        key, v = stack.pop(); yield key, v
        if isinstance(v, dict): stack.extend(v.items())
        elif isinstance(v, list): stack.extend((None, x) for x in v)


def check_relative(doc):
    # The Pages build serves the site below a project path and rewrites "/data/" only in top-level data/*.json.
    assert not any(isinstance(v, str) and v.startswith('/data/') for _, v in walk(doc))


def check_place(doc, kind=None):
    for key in PLACE_KEYS:
        if key != 'kind' or kind: assert key in doc, key
    if kind: assert doc['kind'] == kind
    w, s, e, n = doc['preview_bounds']; assert w < e and s < n
    assert 0 <= doc['min_score'] <= doc['default_score'] <= 1
    assert doc['passes'] and doc['license'] and doc['attribution']
    for p in doc['passes']:
        assert p['preview'].startswith('data/')
        assert hashlib.sha256((SRC / p['preview']).read_bytes()).hexdigest() == p['preview_sha256']
        urls = [p['source_url']] if 'source_url' in p else [product['source_url'] for product in p['products']]
        assert urls and all(u.startswith('https://') for u in urls)
        for d in p['detections']:
            assert w <= d['lon'] <= e and s <= d['lat'] <= n
            assert doc['min_score'] <= d['score'] <= 1
            assert 1 <= d['passes_seen'] <= len(doc['passes'])
            assert d['extent_m'] > 0
            assert len(d['box']) == 4 if 'box' in d else len(d['outline']) >= 3
    assert any('-like' in text and 'not an identified' in text for text in doc['limitations'])
    check_relative(doc)


def check_index(doc, kind):
    assert doc['schema_version'] == 1 and doc['kind'] == kind
    ids = [site['id'] for site in doc['sites']]
    assert ids and len(set(ids)) == len(ids) and doc['featured'] in ids
    for site in doc['sites']:
        assert site['data'].startswith(f'data/finds/{kind}/')
        place = load(site['data']); check_place(place, kind)
        assert site['id'] == place['id'] and site['bounds'] == place['preview_bounds']
        assert site['passes'] == len(place['passes']) and site['pass_label'] == place['pass_label']
    check_relative(doc)


def check_sidecar(doc, ais=False):
    assert doc['schema_version'] == 1
    base = doc['based_on']; assert base['file'].startswith('data/')
    target = load(base['file'])
    assert target['id'] == doc['site']
    assert base['generated_at'] == target['generated_at'], 'sidecar made from another publish of its place file'
    assert len(doc['passes']) == len(target['passes'])
    for side, p in zip(doc['passes'], target['passes']):
        assert side['datetime'] == p['datetime']
        assert all(0 <= e['i'] < len(p['detections']) for e in side['detections'])
        if ais and not side['coverage']:   # no AIS data is never shown as a missing match
            assert not any(e.get('ais') == 'unmatched' for e in side['detections'])
    if ais: assert not {str(k).lower() for k, _ in walk(doc) if k is not None} & IDENTIFYING
    check_relative(doc)


@pytest.mark.parametrize('path', INDEXES, ids=lambda p: p.parent.name)
def test_every_kind_index_and_place_file(path):
    check_index(json.loads(path.read_text()), path.parent.name)


@pytest.mark.parametrize('path', SIDECARS, ids=lambda p: '/'.join(p.parts[-3:]))
def test_every_sidecar_matches_its_place_file(path):
    check_sidecar(json.loads(path.read_text()), ais=path.parent.name == 'ais')


# The checks above run on whatever data/finds/ holds; these prove they reject what they must, using a real ships file.
SHIPS = load('data/ships/panama-ships.json')


def ais_sidecar():
    return {'schema_version': 1, 'site': 'panama', 'based_on': {'file': 'data/ships/panama-ships.json', 'generated_at': SHIPS['generated_at']},
            'source': {'title': 'Test', 'url': 'https://example.org', 'license': 'test'}, 'match_rule': {'radius_m': 50, 'window_min': 10},
            'passes': [{'datetime': p['datetime'], 'coverage': k == 0, 'detections': [{'i': 0, 'ais': 'unmatched'}] if k == 0 else []}
                       for k, p in enumerate(SHIPS['passes'])], 'limitations': []}


def test_place_check_accepts_a_published_place_and_rejects_dishonest_or_broken_ones():
    check_place(SHIPS)
    for mutate in (lambda d: d.update(limitations=[t for t in d['limitations'] if 'not an identified' not in t]),
                   lambda d: d['passes'][0].update(preview='/' + d['passes'][0]['preview']),
                   lambda d: d['passes'][0].update(preview_sha256='0' * 64),
                   lambda d: d['passes'][0]['detections'][0].update(score=0.1),
                   lambda d: d['passes'][0]['detections'][0].update(lon=d['preview_bounds'][2] + 0.1)):
        bad = copy.deepcopy(SHIPS); mutate(bad)
        with pytest.raises(AssertionError): check_place(bad)


def test_sidecar_check_rejects_stale_identifying_or_dark_sidecars():
    check_sidecar(ais_sidecar(), ais=True)
    stale = ais_sidecar(); stale['based_on']['generated_at'] = '2020-01-01T00:00:00+00:00'
    named = ais_sidecar(); named['passes'][0]['detections'][0]['vessel'] = {'MMSI': 123456789}
    dark = ais_sidecar(); dark['passes'][1]['detections'] = [{'i': 0, 'ais': 'unmatched'}]
    for bad in (stale, named, dark):
        with pytest.raises(AssertionError): check_sidecar(bad, ais=True)
