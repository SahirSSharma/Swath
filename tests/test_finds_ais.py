"""AIS cross-check (Finds enricher B1, docs/FINDS-AIS.md): published sidecars are honest, identity-free and consistent
with their ships files, the checks reject wrong data, and the matching geometry does what the doc says."""
import copy
import importlib.util
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / 'src/swath_observatory'
SIDECARS = sorted((SRC / 'data/finds/ships/ais').glob('*.json'))
STATES = {'matched', 'unmatched', 'fixed'}
NEAR = {'mark', 'structure', 'bridge', 'islet', 'shore', 'repeat'}
FORBIDDEN_KEYS = {'mmsi', 'imo', 'name', 'callsign', 'call_sign', 'shipname', 'ship_name', 'vessel_name',
                  'lat', 'lon', 'latitude', 'longitude', 'position', 'positions'}   # no identity and no vessel position
IDENTITY_VALUE = re.compile(r'(?<!\d)\d{9}(?!\d)|IMO\s?\d{7}')   # an MMSI or IMO number inside any text
spec = importlib.util.spec_from_file_location('ais', ROOT / 'scripts/finds/ais.py')
ais = importlib.util.module_from_spec(spec); spec.loader.exec_module(ais)
BAND_ORDER = [label for *_, label in ais.BANDS] + ['unknown']


def walk(value):
    stack = [(None, value)]
    while stack:
        key, v = stack.pop(); yield key, v
        if isinstance(v, dict): stack.extend(v.items())
        elif isinstance(v, list): stack.extend((None, x) for x in v)


def check_ais(doc, ships):
    """Everything a published AIS sidecar must satisfy, beyond tests/test_finds.py's generic sidecar checks."""
    assert doc['schema_version'] == 1 and doc['site'] == ships['id']
    assert doc['based_on'] == {'file': f"data/ships/{ships['id']}-ships.json", 'generated_at': ships['generated_at']}
    src = ais.SOURCES[ais.SITES[ships['id']]]   # source, terms and credit exactly as the script states them
    assert doc['source'] == {k: src[k] for k in ('title', 'url', 'terms_url', 'license')} and doc['credit'] == src['credit']
    assert doc['source']['url'].startswith('https://') and doc['source']['terms_url'].startswith('https://')
    # Every threshold the script matched with, written out here so a wrong key-to-constant mapping is caught too.
    assert doc['match_rule'] == {
        'radius_m': ais.BASE_M, 'per_length_m': ais.LENGTH_K, 'default_length_m': ais.DEFAULT_LENGTH_M,
        'per_shift_m': ais.SHIFT_K, 'per_dead_reckoned_m': ais.DR_K, 'window_min': src['extrapolate_s'] / 60,
        'interpolate_max_s': src['interpolate_s'], 'stationary_below_kn': ais.STATIONARY_KN,
        'stationary_max_s': ais.STATIONARY_S, 'stationary_apart_max_m': ais.HELD_M, 'track_edge_m': ais.EDGE_M,
        'uncertain_min_speed_ms': ais.UNCERTAIN_MIN_MS, 'course_as_heading_min_kn': ais.COURSE_KN,
        'coverage': {'vessels': ais.COVERAGE_VESSELS, 'within_s': ais.COVERAGE_S},
        'fixed': {'point_m': ais.FIXED_POINT_M, 'area_m': ais.FIXED_AREA_M, 'repeat_m': ais.REPEAT_M,
                  'islet_max_km2': ais.SMALL_ISLAND_KM2}}
    assert any('-like' in t and 'not an identified' in t for t in doc['limitations'])
    assert not {str(k).lower() for k, _ in walk(doc) if k is not None} & FORBIDDEN_KEYS
    assert not any(isinstance(v, str) and 'dark' in v.lower() for _, v in walk(doc))
    assert not any(isinstance(v, str) and IDENTITY_VALUE.search(v) for _, v in walk(doc)), 'an MMSI or IMO number in a value'
    s = doc['summary']; assert s['score'] == ships['default_score']
    states, near, matched_m = {x: 0 for x in STATES}, {}, []
    for side, p in zip(doc['passes'], ships['passes'], strict=True):
        assert side['datetime'] == p['datetime']
        assert [t['product'] for t in side['tiles']] == [pr['id'] for pr in p['products']]
        assert side['coverage'] == any(t['coverage'] for t in side['tiles'])
        assert all(t['coverage'] == (t['vessels_reporting'] >= doc['match_rule']['coverage']['vessels']) for t in side['tiles'])
        assert all(abs(ais.epoch(t['time']) - ais.epoch(p['datetime'])) <= 120 for t in side['tiles'])
        if not side['coverage']: assert side['detections'] == []   # no AIS data is never shown as a missing match
        assert len({e['i'] for e in side['detections']}) == len(side['detections'])
        for e in side['detections']:
            assert e['ais'] in STATES
            assert ('distance_m' in e) == (e['ais'] == 'matched') and ('near' in e) == (e['ais'] == 'fixed')
            if e['ais'] == 'matched': assert 0 <= e['distance_m'] <= 600
            if e['ais'] == 'fixed': assert e['near'] in NEAR
            if p['detections'][e['i']]['score'] >= s['score']:
                states[e['ais']] += 1
                if e['ais'] == 'fixed': near[e['near']] = near.get(e['near'], 0) + 1
                if e['ais'] == 'matched': matched_m.append(e['distance_m'])
    assert (s['matched'], s['unmatched'], s['fixed']) == (states['matched'], states['unmatched'], states['fixed'])
    assert s['detections'] == sum(states.values()) and s['fixed_near'] == near
    # The card's median is over the matched finds at the default score, from their published distances.
    assert s['match_distance_m'] == ({'median': ais.half_up(statistics.median(matched_m)), 'max': max(matched_m)} if matched_m
                                     else {'median': None, 'max': None})
    covered = [p for p in doc['passes'] if p['coverage']]
    per_band = {}
    for p in covered:
        names = [b['band'] for b in p['vessels']['by_length']]
        assert set(names) <= set(BAND_ORDER) and names == sorted(set(names), key=BAND_ORDER.index) and all(b['on_water'] > 0 for b in p['vessels']['by_length'])
        for key in ('on_water', 'seen', 'seen_any'):
            assert sum(b[key] for b in p['vessels']['by_length']) == p['vessels'][key]
            for b in p['vessels']['by_length']: per_band[b['band'], key] = per_band.get((b['band'], key), 0) + b[key]
    names = [b['band'] for b in s['by_length']]
    assert names == sorted({band for band, _ in per_band}, key=BAND_ORDER.index), 'length bands are the script\'s, in order'
    assert all(b[key] == per_band[b['band'], key] for b in s['by_length'] for key in ('on_water', 'seen', 'seen_any'))
    assert s['vessels_on_water'] == sum(b['on_water'] for b in s['by_length'])
    assert s['vessels_seen'] == sum(b['seen'] for b in s['by_length'])
    assert s['vessels_seen_any_score'] == sum(b['seen_any'] for b in s['by_length'])
    assert s['vessels_off_water'] == sum(p['vessels']['off_water'] for p in covered)
    assert all(0 <= b['seen'] <= b['seen_any'] <= b['on_water'] for b in s['by_length'])
    assert s['vessels_seen'] <= s['matched']   # every vessel seen at the default score is a matched find there
    assert all(n < max(1, s['matched']) for n in s['control']['matched']), 'matches no better than chance'


@pytest.mark.parametrize('path', SIDECARS, ids=lambda p: p.stem)
def test_published_sidecar_is_honest_and_matches_its_ships_file(path):
    doc = json.loads(path.read_text())
    check_ais(doc, json.loads((SRC / doc['based_on']['file']).read_text()))


def test_a_sidecar_exists_for_every_ais_site_and_the_enricher_asks_for_exactly_those():
    assert [p.stem for p in SIDECARS] == sorted(ais.SITES)
    js = (SRC / 'static/finds-ships-ais.js').read_text()
    assert sorted(re.findall(r"'(\w+)'", re.search(r'PLACES = new Set\(\[([^\]]*)\]\)', js).group(1))) == sorted(ais.SITES)


# Every find's state (matched, unmatched, fixed and its near) re-run from the private caches: the summary checks above
# pass a file whose states were swapped between two finds. cross_check needs shapely (the ML env has it); absent in CI.
RERUN = """import importlib.util, json, sys
spec = importlib.util.spec_from_file_location('ais', 'scripts/finds/ais.py'); ais = importlib.util.module_from_spec(spec); spec.loader.exec_module(ais)
print(json.dumps(ais.cross_check(sys.argv[1])[2]))"""


def shapely_python():
    try:
        import shapely  # noqa: F401
        return sys.executable
    except ImportError:
        ml = ROOT / '.venv-ml/bin/python'
        return str(ml) if ml.exists() else None


@pytest.mark.parametrize('site', sorted(ais.SITES))
def test_every_find_state_is_rerun_from_the_private_caches(site):
    caches = [ais.SITES_WORK / site / 'grid.json', ais.SITES_WORK / site / 'sea.npy', ais.CACHE / f'osm-fixed-{site}.json']
    if not all(p.exists() for p in caches): pytest.skip(f'needs the private AIS and world.py caches for {site} (work/)')
    python = shapely_python()
    if not python: pytest.skip('needs shapely (the ML env)')
    run = subprocess.run([python, '-c', RERUN, site], cwd=ROOT, capture_output=True, text=True, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    published = json.loads((SRC / f'data/finds/ships/ais/{site}.json').read_text())['passes']
    assert json.loads(run.stdout) == published


@pytest.mark.parametrize('path', SIDECARS, ids=lambda p: p.stem)
def test_moving_ships_are_matched_where_the_radar_shows_them(path):
    # A moving ship's return is displaced along the track; where the model predicts a large shift, the find must sit
    # nearer the predicted spot than the AIS position (Øresund: 52 m vs 332 m and 23 m vs 301 m).
    for m in json.loads(path.read_text())['summary']['moving_matches']:
        if m['shift_m'] >= 100: assert m['to_shifted_m'] < m['to_unshifted_m'] / 3


def test_check_rejects_wrong_data():
    doc = json.loads(SIDECARS[0].read_text()); ships = json.loads((SRC / doc['based_on']['file']).read_text())
    check_ais(doc, ships)
    k = next(n for n, p in enumerate(doc['passes']) if any(e['ais'] == 'unmatched' for e in p['detections']))

    def uncovered(d):
        d['passes'][k]['coverage'] = False; d['passes'][k]['tiles'] = [dict(t, coverage=False) for t in d['passes'][k]['tiles']]
    mutations = [
        uncovered,                                                                    # unmatched without coverage
        lambda d: d['passes'][k]['detections'][0].update(vessel={'MMSI': 219000000}),  # an identity
        lambda d: d['passes'][k]['vessels'].update(lat=55.6),                          # a vessel position
        lambda d: d['summary'].update(unmatched=d['summary']['unmatched'] + 1),        # a count the data does not give
        lambda d: d['limitations'].append('Possible dark ship.'),                      # the word never used
        lambda d: next(e for e in d['passes'][k]['detections'] if e['ais'] == 'unmatched').update(ais='hidden'),
        lambda d: d['based_on'].update(generated_at='2020-01-01T00:00:00+00:00'),     # stale
        lambda d: d['summary']['match_distance_m'].update(median=9999),                # a median the finds do not give
        lambda d: d['summary']['by_length'][0].update(band='large ships'),             # a length band the script never makes
        lambda d: d['passes'][k]['tiles'][0].update(product='MAERSK 219123456'),       # an identity in a value
        lambda d: d['limitations'].append('Seen near IMO 9321483.'),                   # an identity in free text
        lambda d: d['source'].update(license='Public domain.'),                        # terms other than the source's
        lambda d: d['match_rule'].update(radius_m=5),                                  # a gate the script did not use
        lambda d: d['match_rule']['fixed'].update(islet_max_km2=10),                   # a threshold the script did not use
        lambda d: d['match_rule'].pop('track_edge_m'),                                 # a threshold left out
        lambda d: next(t for t in d['passes'][k]['tiles'] if t['coverage']).update(vessels_reporting=ais.COVERAGE_VESSELS - 1),
        lambda d: d['summary'].update(vessels_seen_any_score=0),                       # a count the bands do not give
        lambda d: d['summary'].update(vessels_off_water=d['summary']['vessels_off_water'] + 1),
    ]
    for mutate in mutations:
        bad = copy.deepcopy(doc); mutate(bad)
        with pytest.raises(AssertionError): check_ais(bad, ships)


def test_licence_states_the_sources_restrictions():
    # NOAA FAQ (May 2026), "Appropriate Use"; DMA AIS data management policy, "conditions".
    noaa, dma = ais.SOURCES['marinecadastre'], ais.SOURCES['dma']
    for phrase in ('coastal and ocean planning purposes only', 'not regulatory or enforcement use',
                   'intended for the disclosure', 'no fee', 'source cited'):
        assert phrase in noaa['license'], phrase
    assert noaa['terms_url'] == 'https://coast.noaa.gov/data/marinecadastre/ais/faq.pdf'
    assert '596' in dma['license'] and 'identify persons' in dma['license'] and dma['terms_url'].endswith('ais-data-management-policy-')
    doc = (ROOT / 'docs/FINDS-AIS.md').read_text()
    for quote in ('These data are intended for coastal and ocean planning purposes only.',
                  'All provided data may not be used for purposes other than those intended for the disclosure.',
                  noaa['terms_url'], dma['terms_url']):
        assert quote in doc, quote


# --- matching geometry ----------------------------------------------------------------------------------------------
def test_azimuth_shift_moves_an_approaching_target_forward_by_range_over_speed():
    lat, lon = 55.6, 12.8; e, n = ais.enu(lat, lon); p = ais.ecef(lat, lon)
    up = p / math.dist(p, (0, 0, 0))
    sat = p + 600e3 * up - 400e3 * e          # west of the target, looking east
    vel = 7600.0 * n                          # flying north
    los = (p - sat) / math.dist(p, sat); r = math.dist(p, sat)
    assert ais.azimuth_shift(lat, lon, 0, 0, 0, sat, vel) == pytest.approx((0, 0), abs=0.01)
    v_east = -5.0                             # 5 m/s west, toward the radar
    de, dn = ais.azimuth_shift(lat, lon, 0, v_east, 0, sat, vel)
    v_r = float((v_east * e) @ los)           # negative: range shrinking
    assert dn == pytest.approx(-r / 7600 * v_r, rel=0.03) and dn > 0 and abs(de) < 0.05 * dn
    # Moving along the track changes the range rate only a little: the shift is a small fraction.
    de2, dn2 = ais.azimuth_shift(lat, lon, 0, 0, 5.0, sat, vel)
    assert math.hypot(de2, dn2) < 0.05 * dn


def test_position_hull_gate_and_assignment():
    t0 = 1_700_000_000
    v = {'times': [t0, t0 + 100], 'rows': [(t0, 55.0, 12.0, 10.0, 0.0, None), (t0 + 100, 55.001, 12.0, 10.0, 0.0, None)]}
    mid = ais.position_at(v, t0 + 50, 600, 300)
    assert mid['how'] == 'interpolated' and mid['lat'] == pytest.approx(55.0005)
    still = {'times': [t0, t0 + 3000], 'rows': [(t0, 55.0, 12.0, 0.0, None, None), (t0 + 3000, 55.0, 12.0, 0.1, None, None)]}
    assert ais.position_at(still, t0 + 1500, 600, 300)['how'] == 'stationary'
    gone = {'times': [t0], 'rows': [(t0, 55.0, 12.0, 12.0, 90.0, None)]}
    assert ais.position_at(gone, t0 + 1200, 600, 300)['how'] == 'uncertain'
    lat, lon = ais.hull_centre(55.0, 12.0, (100, 20), 0.0)   # antenna 100 m from the bow, 20 m from the stern
    assert (lat - 55.0) * 110570 == pytest.approx(40, abs=0.5) and lon == 12.0
    assert ais.hull_centre(55.0, 12.0, (100, 20), None) == (55.0, 12.0)
    assert ais.gate_m(None, 15, 0, 'interpolated', 0, 0) == ais.BASE_M + ais.LENGTH_K * ais.DEFAULT_LENGTH_M
    assert ais.gate_m(200, 15, 400, 'interpolated', 0, 0) == ais.BASE_M + 100 + 100
    pairs = ais.assign([(0.9, 90, 'd1', 'v1'), (0.2, 20, 'd2', 'v1'), (0.5, 50, 'd1', 'v2')])
    assert pairs == {'d2': ('v1', 20), 'd1': ('v2', 50)}
    assert ais.length_band(None) == 'unknown' and ais.length_band(19.9) == 'under 20 m' and ais.length_band(250) == '200 m and over'


def test_a_vessel_is_seen_at_the_default_score_even_when_a_weaker_find_is_nearer():
    # V's nearest find scores 0.4; the 0.9 find in its gate is the one that counts at 60%.
    cands = [(0.1, 10, 'weak', 'V'), (0.3, 30, 'strong', 'V')]
    pairs, strong = ais.pair_up(cands, {'weak': 0.4, 'strong': 0.9}, 0.6)
    assert pairs == {'weak': ('V', 10)} and strong == {'strong': ('V', 30)}


def test_a_find_in_two_tiles_is_described_by_the_tile_it_was_paired_in():
    # Same find and vessel, once per overlapping tile: the pair and its details come from the lower-cost tile.
    cands = [(0.5, 50, 'd', 'v', 'unshifted', 50, 300, 250), (0.2, 20, 'd', 'v', 'shifted', 280, 20, 260)]
    for order in (cands, cands[::-1]):
        assert ais.assign([c[:4] for c in order]) == {'d': ('v', 20)}
        assert ais.best_per_pair(order)[('d', 'v')][4] == 'shifted'


def test_points_just_outside_the_grid_have_no_pixel():
    a = 2.5; c, f = 1_000_000.0, 7_000_000.0   # EPSG:3857 origin of a 4 x 4 grid of 2.5 m pixels, north-up
    frame = ais.Frame({'transform': [a, 0, c, 0, -a, f], 'width': 4, 'height': 4, 'lat0': 53.0})
    lon = lambda x: math.degrees(x / ais.WGS_A)
    lat = lambda y: math.degrees(2 * math.atan(math.exp(y / ais.WGS_A)) - math.pi / 2)
    assert frame.pixel(lon(c + 0.1), lat(f - 0.1)) == (0, 0)
    assert frame.pixel(lon(c - 0.5), lat(f - 0.1)) is None                  # half a pixel west of the grid
    assert frame.pixel(lon(c + 0.1), lat(f + 0.5)) is None                  # half a pixel north of it
    assert frame.pixel(lon(c + 4 * a - 0.1), lat(f - 4 * a + 0.1)) == (3, 3)
