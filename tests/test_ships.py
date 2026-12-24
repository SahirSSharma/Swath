import hashlib
import json
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parents[1] / 'src/swath_observatory/data'
INDEX = json.loads((DATA / 'ships/sites.json').read_text())
SITES = {site['id']: json.loads((DATA.parent / site['data']).read_text()) for site in INDEX['sites']}


def test_index_lists_tenerife_and_a_featured_place():
    assert 'tenerife' in SITES and INDEX['featured'] in SITES
    for site in INDEX['sites']:
        result = SITES[site['id']]
        assert site['passes'] == len(result['passes']) and site['bounds'] == result['preview_bounds']
        assert site['pass_label'] == result['pass_label']


@pytest.mark.parametrize('site', sorted(SITES))
def test_every_pass_has_a_verified_preview_and_public_sources(site):
    result = SITES[site]
    assert result['passes']
    for p in result['passes']:
        path = DATA.parent / p['preview']
        assert hashlib.sha256(path.read_bytes()).hexdigest() == p['preview_sha256']
        urls = [p['source_url']] if 'source_url' in p else [product['source_url'] for product in p['products']]
        assert urls and all(u.startswith('https://iceye-open-data-catalog.s3.amazonaws.com/') for u in urls)


@pytest.mark.parametrize('site', sorted(SITES))
def test_detections_lie_inside_the_preview_and_carry_bounded_scores(site):
    result = SITES[site]; w, s, e, n = result['preview_bounds']
    for p in result['passes']:
        for d in p['detections']:
            assert w <= d['lon'] <= e and s <= d['lat'] <= n
            assert result['min_score'] <= d['score'] <= 1
            assert 1 <= d['passes_seen'] <= len(result['passes'])
            assert len(d['box']) == 4 and d['extent_m'] > 0


@pytest.mark.parametrize('site', sorted(SITES))
def test_model_card_and_honest_limits_travel_with_every_site(site):
    result = SITES[site]; model = result['model']
    for name in ('hrsid-test', 'ssdd-test', 'mrssd-scene-test', 'mrssd-iceye-scene-test'):
        assert 0 <= model['held_out'][name]['AP50'] <= 1
    assert not any('GPL' in source or 'HRSID' in source for source in model['training_data'])
    assert any('not an identified vessel' in text for text in result['limitations'])
    check = result['site_check']
    if check is None:   # only Tenerife was labeled by hand; every other site says so ("Not checked here", tests/test_finds.cjs)
        assert site != 'tenerife'
        tenerife = model['tenerife_check']   # the card gives Tenerife's numbers in that line
        assert tenerife['found'] + tenerife['missed'] == tenerife['labeled_targets'] > 0
    else:
        assert check['found'] + check['missed'] == check['labeled_targets'] > 0


def test_no_published_limit_states_a_bound_nobody_checked():
    # "±" reads as a checked accuracy bound. Tenerife's position error is an estimate (its registration stores one
    # coastline shift and no measured residual), so its limit hedges; no ships or finds limitation may use "±".
    files = [*(DATA / 'ships').glob('*-ships.json'), *(DATA / 'finds').rglob('*.json')]
    docs = [json.loads(f.read_text()) for f in files]
    texts = [t for d in docs if isinstance(d, dict) for t in d.get('limitations', [])]
    assert len(texts) > 50 and not [t for t in texts if '±' in t]
    assert SITES['tenerife']['limitations'][-1] == 'Positions roughly 2.5–10 m off (registered to the OpenStreetMap coastline).'


def test_tenerife_keeps_its_19_nights():
    assert len(SITES['tenerife']['passes']) == 19 and SITES['tenerife']['pass_label'] == 'night'
