"""Oban Airport and Connel timeline: the ships place file and its timeline sidecar (docs/FINDS-TIMELINE.md).

Zones, offsets and the 'new'/'seen' marks are recomputed here from the published detections and the published zone
geometry with the documented rule, independently of scripts/finds/timeline.py, so a sidecar built with a different
rule, radius, burst split, offset or zone fails. Viewing geometry is checked against the STAC fields copied below;
sources, limitations, every image's water-land contrast and the figures docs/FINDS-TIMELINE.md quotes are pinned, and
the contrast is recomputed from world.py's cached mosaics when the cache is present (skipped in CI).
"""
import copy
import json
import math
import re
import statistics
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

SRC = Path(__file__).resolve().parents[1] / 'src/swath_observatory'
DOC = Path(__file__).resolve().parents[1] / 'docs/FINDS-TIMELINE.md'
CACHE = Path(__file__).resolve().parents[1] / 'work/ships/sites/oban'   # world.py's cache; absent in CI
SHIPS = json.loads((SRC / 'data/ships/oban-ships.json').read_text())
SIDE = json.loads((SRC / 'data/finds/ships/timeline/oban.json').read_text())
INDEX = json.loads((SRC / 'data/ships/sites.json').read_text())

# sat:orbit_state, sar:observation_direction and view:incidence_angle of every published product, copied from the
# ICEYE STAC items (collection licence CC-BY-4.0) that world.py --stage scenes caches in work/ships/sites/oban/scenes.json.
STAC = {line.split()[0]: (line.split()[1], line.split()[2], float(line.split()[3])) for line in '''
    ICEYE_GFH1JM_20240504T154336Z_4057645_X13_SLED descending right 21.644783
    ICEYE_GFH1JM_20240504T162935Z_4057646_X11_SLED descending left 25.249662
    ICEYE_GFH1JM_20240504T212332Z_4057901_X2_SLED ascending right 33.870903
    ICEYE_GFH1JM_20240505T012421Z_4058088_X23_SLED ascending right 33.853118
    ICEYE_GFH1JM_20240505T114612Z_4058373_X31_SLED descending left 15.751411
    ICEYE_GFH1JM_20240506T025517Z_4059149_X11_SLED ascending right 22.619684
    ICEYE_GFH1JM_20240506T102612Z_4059688_X2_SLED descending right 10.955817
    ICEYE_GFH1JM_20240506T103108Z_4059717_X8_SLED descending left 23.183949
    ICEYE_GFH1JM_20240507T023540Z_4060992_X11_SLED ascending left 11.442729
    ICEYE_GFH1JM_20240507T102412Z_4061319_X2_SLED descending right 14.082972
    ICEYE_GFH1JM_20240507T161247Z_4061774_X13_SLED descending left 27.844156
    ICEYE_GFH1JM_20240507T211734Z_4061958_X2_SLED ascending right 26.169150
    ICEYE_GFH1JM_20240508T003452Z_4062174_X25_SLED ascending left 38.782301
    ICEYE_GFH1JM_20240508T003519Z_4062175_X25_SLED ascending left 38.672530
    ICEYE_GFH1JM_20240508T021602Z_4062452_X11_SLED ascending left 39.521170
    ICEYE_GFH1JM_20240508T211533Z_4063482_X2_SLED ascending right 23.348378
    ICEYE_GFH1JM_20240508T215510Z_4063547_X31_SLED ascending left 18.759213
    ICEYE_GFH1JM_20240509T103942Z_4064348_X8_SLED descending left 35.720055
    ICEYE_GFH1JM_20240509T162511Z_4064702_X11_SLED descending left 17.569045
    ICEYE_GFH1JM_20240510T012539Z_4065165_X23_SLED ascending right 36.812836
    ICEYE_GFH1JM_20240510T012606Z_4065166_X23_SLED ascending right 36.784564
    ICEYE_GFH1JM_20240510T013629Z_4065081_X19_SLED ascending right 32.080057
    ICEYE_GFH1JM_20240510T101130Z_4065672_X8_SLED descending right 13.137765
    ICEYE_GFH1JM_20240510T142705Z_4065750_X19_SLED descending right 37.651985
    ICEYE_GFH1JM_20240510T160528Z_4065958_X11_SLED descending right 17.368019
    ICEYE_GFH1JM_20240510T211130Z_4066324_X2_SLED ascending right 17.343265
    ICEYE_GFH1JM_20240511T011945Z_4066366_X25_SLED ascending right 33.929155
    ICEYE_GFH1JM_20240511T012013Z_4066367_X25_SLED ascending right 33.914224
    ICEYE_GFH1JM_20240511T025040Z_4066541_X11_SLED ascending right 14.188136
    ICEYE_GFH1JM_20240511T101606Z_4067281_X2_SLED descending right 25.920777
    ICEYE_GFH1JM_20240511T161957Z_4068088_X13_SLED descending left 36.784190
    ICEYE_GFH1JM_20260416T162219Z_9517115_X38_SLEDF descending left 27.614138
    ICEYE_GFH1JM_20260416T215517Z_9519609_X42_SLEDF ascending left 33.443795
    ICEYE_GFH1JM_20260416T221948Z_9519182_X31_SLEDF ascending right 22.864142
    ICEYE_GFH1JM_20260417T093903Z_9523321_X50_SLEDF ascending left 22.895238
    ICEYE_GFH1JM_20260417T144707Z_9525028_X55_SLEDF descending left 39.634060
    ICEYE_GFH1JM_20260417T215039Z_9527255_X31_SLEDF ascending left 29.599530
    ICEYE_GFH1JM_20260417T220357Z_9526677_X42_SLEDF ascending left 22.828582
    ICEYE_GFH1JM_20260417T222715Z_9526883_X61_SLEDF ascending right 38.971567
    ICEYE_GFH1JM_20260418T172225Z_9531593_X63_SLEDF ascending right 31.866811
    ICEYE_GFH1JM_20260418T225320Z_9532957_X50_SLEDF descending right 45.184701
    ICEYE_GFH1JM_20260419T001428Z_9533317_X55_SLEDF ascending left 38.539077
    ICEYE_GFH1JM_20260419T011547Z_9533591_X52_SLEDF ascending right 44.775034
    ICEYE_GFH1JM_20260419T121302Z_9535731_X44_SLEDF descending left 25.132452
    ICEYE_GFH1JM_20260419T225017Z_9537341_X35_SLEDF ascending right 26.858766
    ICEYE_GFH1JM_20260419T225856Z_9537645_X50_SLEDF descending right 39.720117
    ICEYE_GFH1JM_20260420T002015Z_9537755_X55_SLEDF ascending left 32.317855
    ICEYE_GFH1JM_20260420T113145Z_9539986_X42_SLEDF descending right 31.259183
    ICEYE_GFH1JM_20260420T121801Z_9540046_X44_SLEDF descending left 31.393079
    ICEYE_GFH1JM_20260420T135127Z_9540172_X56_SLEDF descending right 37.366579
'''.strip().splitlines()}

# Figures quoted in docs/FINDS-TIMELINE.md (Numbers). A regenerated sidecar that changes any of them must come with
# a doc update.
SEA_BRIGHT_DB = {'2024-05-04T15:43': 1.2, '2024-05-06T10:26': 2.2, '2024-05-07T02:35': 4.4, '2024-05-07T10:24': 6.4,
                 '2024-05-09T16:25': 4.9, '2024-05-10T10:11': 4.7, '2024-05-10T16:05': 6.0}
CONTRAST_RANGE_DB = (-4.5, 6.4)
# water_minus_land_db of every image, flagged or not (recomputed from world.py's cache by the test at the end).
CONTRAST_DB = dict(zip([p['datetime'][:16] for p in SHIPS['passes']], [
    1.2, -2.9, -1.6, -4.2, -4.4, -4.5, 2.2, 4.4, 6.4, -2.1, -2.2, -2.6, -1.7, -2.5, -1.8, -3.3, 4.9, -3.0, -3.7, 4.7, -2.1, 6.0,
    -3.9, -3.7, -0.1, -2.4, -2.8,                                                                   # May 2024
    -4.0, -2.2, -1.3, -1.7, -1.5, -2.3, -1.0, -2.6, -1.3, -2.8, -1.6, -3.7, -3.1, -4.5, -2.9, -2.5, -3.1, -2.2]))  # April 2026
SOURCES = [
    {'title': 'OS OpenMap - Local 2026-04 (Foreshore)', 'url': 'https://osdatahub.os.uk/downloads/open/OpenMapLocal',
     'license': 'Open Government Licence v3.0', 'attribution': 'Contains Ordnance Survey data © Crown copyright and database right 2026'},
    {'title': 'OpenStreetMap', 'url': 'https://www.openstreetmap.org/copyright', 'license': 'ODbL 1.0',
     'attribution': '© OpenStreetMap contributors'}]


def limitations(ships, side):
    """The sidecar's limitations, with its own zone figures and the gap between the bursts filled in."""
    gap = round((t(side['bursts'][1]['first']) - t(side['bursts'][0]['last'])).days / 30.44)
    bridge = side['zones']['bridge']
    return [
        "'New' means nothing was detected within 25 m in an earlier image of the same burst. It does not show that a vessel arrived: an earlier image may have missed it, and a boat swinging on a mooring can move more than 25 m.",
        "Positions are compared after removing each image's median offset from the other images (offset_m), estimated from the finds themselves.",
        'The first image of each burst has nothing earlier to compare with, so none of its finds is new or seen.',
        f"The mapped water includes {side['water_km2']['foreshore']} km² of foreshore, ground the tide uncovers; exposed flats can be marked as vessels. The tide height of each image is not known: finds there are counted in every image but never compared, so never new.",
        f"Bright stripes from {bridge['title']} reach about {bridge['within_m']} m across the water at low incidence. Finds within {bridge['within_m']} m of it are counted but never compared.",
        f"The mapped water includes {side['water_km2']['inland']} km² of inland lochs and ponds, where vessels are unlikely; finds there are counted in every image but never compared, so never new.",
        'Counts from different orbits, look sides and incidence angles are not strictly comparable.',
        'Where the sea is at least as bright as land (wind, low incidence), ship-like returns are lost in the clutter and counts are unreliable.',
        f'Nothing is observed between images, and nothing at all in the {gap} months between the bursts.']
WATER_KM2 = {'mapped': 2.88, 'foreshore': 0.57, 'bridge': 0.02, 'inland': 0.13, 'compared': 2.16}
ZONE_FINDS_AT_60 = {'foreshore': 26, 'bridge': 3, 'inland': 2}
NEW_AT_60_BY_BURST = [28, 6]
# The published offset rule, in the sign expected_offsets computes (find minus nearest, then subtracted).
OFFSET_METHOD = {'scores_at_or_above': 0.6, 'pair_within_m': 60, 'min_finds': 3, 'min_pairs': 20,
                 'rule': "median (east, north) metres of each find's offset from the nearest find in every other image "
                         "(find minus nearest); subtracted before zoning and matching"}


def t(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00'))


def scale(ships):
    lat0 = sum(ships['preview_bounds'][1::2]) / 2
    return 111320 * math.cos(math.radians(lat0)), 110570


def expected_offsets(ships, pair_m=60, min_finds=3, min_pairs=20):
    """Each image's median (east, north) offset from the nearest find in every other image, finds at the
    default score only, nearest neighbours within 60 m; 0 unless 3 finds and 20 pairs support it."""
    kx, ky = scale(ships)
    pts = [[(d['lon'] * kx, d['lat'] * ky) for d in p['detections'] if d['score'] >= ships['default_score']] for p in ships['passes']]
    out = []
    for a, mine in enumerate(pts):
        east, north, used = [], [], set()
        for b, other in enumerate(pts):
            if b == a or not other: continue
            for n, (x, y) in enumerate(mine):
                dx, dy = min(((x - u, y - v) for u, v in other), key=lambda w: w[0] ** 2 + w[1] ** 2)
                if math.hypot(dx, dy) <= pair_m: east.append(dx); north.append(dy); used.add(n)
        out.append((statistics.median(east), statistics.median(north)) if len(used) >= min_finds and len(east) >= min_pairs else (0, 0))
    return out


def inside(lon, lat, multipolygon):
    """Even-odd ray casting over every ring of a GeoJSON MultiPolygon (holes included)."""
    hit = False
    for polygon in multipolygon:
        for ring in polygon:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
                if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1): hit = not hit
    return hit


def to_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay; k = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - k * dx, py - ay - k * dy)


def expected_zones(ships, side):
    """'bridge' within within_m of the published bridge lines, else 'foreshore' inside the published foreshore
    polygons, else 'inland' inside the published inland water, else None; on positions less the image's published offset."""
    kx, ky = scale(ships); bridge = side['zones']['bridge']
    lines = [[(lon * kx, lat * ky) for lon, lat in line] for line in bridge['geometry']['coordinates']]
    fore = side['zones']['foreshore']['geometry']['coordinates']; inland = side['zones']['inland']['geometry']['coordinates']
    out = []
    for p, sp in zip(ships['passes'], side['passes']):
        e, n = sp['offset_m']; row = []
        for d in p['detections']:
            x, y = d['lon'] * kx - e, d['lat'] * ky - n
            near = min(to_segment(x, y, *a, *b) for line in lines for a, b in zip(line, line[1:]))
            row.append('bridge' if near <= bridge['within_m'] else 'foreshore' if inside(x / kx, y / ky, fore)
                       else 'inland' if inside(x / kx, y / ky, inland) else None)
        out.append(row)
    return out


def expected_marks(ships, offset, zones, radius_m=25, gap_days=30):
    """Burst = run of images with no gap over 30 days. Outside the zones a find is 'new' when no detection (any
    score, outside the zones) lies within 25 m in an earlier image of its burst, 'seen' otherwise; the first image of
    a burst has nothing to compare. Zone finds are (None, 0). Positions are compared with each image's offset removed."""
    passes = ships['passes']; kx, ky = scale(ships)
    burst = [0]
    for a, b in zip(passes, passes[1:]): burst.append(burst[-1] + ((t(b['datetime']) - t(a['datetime'])).days > gap_days))
    pos = [[(d['lon'] * kx - offset[k][0], d['lat'] * ky - offset[k][1]) for d in p['detections']] for k, p in enumerate(passes)]
    kept = [[q for q, z in zip(pos[k], zones[k]) if z is None] for k in range(len(passes))]
    out = []
    for k in range(len(passes)):
        earlier = [kept[j] for j in range(k) if burst[j] == burst[k]]
        marks = []
        for (x, y), z in zip(pos[k], zones[k]):
            n = sum(any(math.hypot(x - u, y - v) <= radius_m for u, v in q) for q in earlier) if z is None else 0
            marks.append((None if not earlier or z else 'new' if n == 0 else 'seen', n, z))
        out.append((burst[k], marks))
    return out


def check_timeline(side, ships):
    assert side['schema_version'] == 1 and side['site'] == ships['id'] == 'oban'
    assert side['based_on'] == {'file': 'data/ships/oban-ships.json', 'generated_at': ships['generated_at']}
    assert len(side['passes']) == len(ships['passes']) and side['method']['offset'] == OFFSET_METHOD
    for got, want in zip((sp['offset_m'] for sp in side['passes']), expected_offsets(ships)):
        assert abs(got[0] - want[0]) <= 0.06 and abs(got[1] - want[1]) <= 0.06, (got, want)
    zones = expected_zones(ships, side)
    for (burst, marks), sp, p in zip(expected_marks(ships, [sp['offset_m'] for sp in side['passes']], zones), side['passes'], ships['passes']):
        assert sp['datetime'] == p['datetime'] and sp['burst'] == burst
        assert [e['i'] for e in sp['detections']] == list(range(len(p['detections']))), 'one entry per detection, in order'
        assert [(e['status'], e['seen_before'], e.get('zone')) for e in sp['detections']] == marks, sp['datetime']
        assert [g['id'] for g in sp['products']] == [pr['id'] for pr in p['products']]
        for g in sp['products']:
            sat = re.search(r'_X(\d+)_', g['id']).group(1); orbit, look, incidence = STAC[g['id']]
            assert g['satellite'] == f'ICEYE-X{sat}' and g['mode'] == g['id'].rsplit('_', 1)[1] in ('SLED', 'SLEDF')
            assert (g['orbit'], g['look'], g['incidence_deg']) == (orbit, look, round(incidence, 1)), g['id']
        assert sp['mixed_geometry'] == (len({(g['orbit'], g['look']) for g in sp['products']}) > 1)
        assert sp['sea_bright'] == (sp['water_minus_land_db'] >= side['method']['sea_bright_at_db'])
    assert {sp['datetime'][:16]: sp['water_minus_land_db'] for sp in side['passes']} == CONTRAST_DB
    assert {sp['datetime'][:16]: sp['water_minus_land_db'] for sp in side['passes'] if sp['sea_bright']} == SEA_BRIGHT_DB
    dbs = [sp['water_minus_land_db'] for sp in side['passes']]; assert (min(dbs), max(dbs)) == CONTRAST_RANGE_DB
    runs = {}
    for sp in side['passes']: runs.setdefault(sp['burst'], []).append(sp['datetime'])
    assert side['bursts'] == [{'first': r[0], 'last': r[-1], 'images': len(r)} for _, r in sorted(runs.items())]
    assert side['water_km2'] == WATER_KM2 and side['zones']['bridge']['title'] == 'Connel Bridge'
    w, s, e, n = ships['preview_bounds']
    for z in ('foreshore', 'inland'):
        assert all(w - 1e-6 <= x <= e + 1e-6 and s - 1e-6 <= y <= n + 1e-6 for poly in side['zones'][z]['geometry']['coordinates'] for ring in poly for x, y in ring)
    assert side['zones']['inland']['title'] == 'OpenStreetMap water areas that touch no coastline'
    at60 = [(sp['detections'][i], d) for sp, p in zip(side['passes'], ships['passes']) for i, d in enumerate(p['detections']) if d['score'] >= ships['default_score']]
    assert {z: sum(e.get('zone') == z for e, _ in at60) for z in ZONE_FINDS_AT_60} == ZONE_FINDS_AT_60
    new = [sp['burst'] for sp, p in zip(side['passes'], ships['passes']) for e in sp['detections']
           if e['status'] == 'new' and p['detections'][e['i']]['score'] >= ships['default_score']]
    assert [new.count(b) for b in range(len(side['bursts']))] == NEW_AT_60_BY_BURST
    assert side['sources'] == SOURCES and side['zones']['foreshore']['title'] == 'OS OpenMap - Local 2026-04, Foreshore, tile NM'
    assert side['limitations'] == limitations(ships, side)
    text = json.dumps(side).lower()
    assert 'dark' not in text and not re.search(r'"(mmsi|imo|name|callsign|shipname|vessel_name)"', text)


def test_sidecar_matches_the_published_detections_and_the_documented_rule():
    check_timeline(SIDE, SHIPS)


def single(d):
    """The first image taken by one product (so a changed field cannot be caught by mixed_geometry)."""
    return next(sp for sp in d['passes'] if len(sp['products']) == 1)


MUTATIONS = {
    'new marked seen': lambda d: next(e for sp in d['passes'] for e in sp['detections'] if e['status'] == 'new').update(status='seen'),
    'first image marked': lambda d: d['passes'][0]['detections'][0].update(status='new'),
    'one burst': lambda d: [sp.update(burst=0) for sp in d['passes']],
    'stale': lambda d: d['based_on'].update(generated_at='2020-01-01T00:00:00+00:00'),
    'flag flipped': lambda d: (lambda sp: sp.update(sea_bright=not sp['sea_bright']))(max(d['passes'], key=lambda sp: sp['water_minus_land_db'])),
    'look and mixed': lambda d: (d['passes'][0]['products'][0].update(look='left'), d['passes'][0].update(mixed_geometry=True)),
    'look only': lambda d: (lambda g: g.update(look='left' if g['look'] == 'right' else 'right'))(single(d)['products'][0]),
    'orbit only': lambda d: (lambda g: g.update(orbit='ascending' if g['orbit'] == 'descending' else 'descending'))(single(d)['products'][0]),
    'incidence': lambda d: (lambda g: g.update(incidence_deg=g['incidence_deg'] + 0.5))(d['passes'][20]['products'][0]),
    'contrast and flag flipped': lambda d: (lambda sp: sp.update(water_minus_land_db=-sp['water_minus_land_db'], sea_bright=not sp['sea_bright']))(d['passes'][1]),
    'burst start': lambda d: d['bursts'][0].update(first=d['passes'][1]['datetime']),
    'offset sign flipped': lambda d: [sp.update(offset_m=[-sp['offset_m'][0], -sp['offset_m'][1]]) for sp in d['passes']],
    'offset rule reversed': lambda d: d['method']['offset'].update(rule='median (east, north) metres from each find to the nearest find in every other image; removed before zoning and matching'),
    'unshifted': lambda d: (lambda sp: sp.update(offset_m=[0.0, 0.0]))(max(d['passes'], key=lambda sp: abs(sp['offset_m'][1]))),
    'zone dropped': lambda d: next(e for sp in d['passes'] for e in sp['detections'] if e.get('zone')).pop('zone'),
    'no foreshore': lambda d: d['zones']['foreshore']['geometry'].update(coordinates=[]),
    'narrow bridge band': lambda d: d['zones']['bridge'].update(within_m=50),
    'no inland water': lambda d: d['zones']['inland']['geometry'].update(coordinates=[]),
    'inland area changed': lambda d: d['water_km2'].update(inland=0.2),
    'inland limitation dropped': lambda d: d['limitations'].pop(5),
    'no attribution': lambda d: d['sources'][0].update(attribution='OS'),
    'limitations emptied': lambda d: d.update(limitations=[]),
    'tide limitation dropped': lambda d: d['limitations'].pop(3),
    'OpenStreetMap source removed': lambda d: d['sources'].pop(1),
    'unflagged contrast changed': lambda d: next(sp for sp in d['passes'] if sp['water_minus_land_db'] == -4.5).update(water_minus_land_db=-1.0),
}


@pytest.mark.parametrize('name', MUTATIONS)
def test_check_rejects_a_sidecar_built_with_another_rule_or_from_another_publish(name):
    bad = copy.deepcopy(SIDE); MUTATIONS[name](bad)
    with pytest.raises(AssertionError): check_timeline(bad, SHIPS)


def test_the_documented_tide_bridge_and_lochan_cases_are_zoned_not_new():
    """The verifiers' cases (docs/FINDS-TIMELINE.md, Method 4 and 5): marks on flats the tide uncovers, on Connel
    Bridge's stripes and in Loch Eck (inland), which were 'new' or 'seen' before the zones existed."""
    at = {sp['datetime'][:16]: sp for sp in SIDE['passes']}
    for when, i, zone in [('2024-05-08T00:35', 7, 'foreshore'), ('2024-05-08T00:35', 10, 'foreshore'), ('2024-05-08T00:35', 11, 'foreshore'),
                          ('2024-05-05T01:24', 10, 'foreshore'), ('2024-05-10T21:11', 16, 'foreshore'), ('2024-05-11T16:20', 11, 'foreshore'),
                          ('2024-05-07T02:35', 0, 'bridge'), ('2024-05-11T02:50', 12, 'bridge'), ('2026-04-16T22:19', 1, 'bridge'),
                          ('2024-05-06T10:26', 0, 'inland'), ('2024-05-04T15:43', 6, 'inland')]:
        assert at[when]['detections'][i] == {'i': i, 'status': None, 'seen_before': 0, 'zone': zone}, (when, i)


def whole(x):
    """Round half up, as the card's Math.round does."""
    return math.floor(x + 0.5)


def geometry_groups(side, ships):
    """Images by orbit and look side ('two looks combined' when one image mixes them): image count, incidence range
    with each end rounded to a whole degree (as the card table shows it), median finds at the default score."""
    groups = {}
    for sp, p in zip(side['passes'], ships['passes']):
        g0 = sp['products'][0]
        g = groups.setdefault('two looks combined' if sp['mixed_geometry'] else f"{g0['orbit']} {g0['look']}-looking", {'n': 0, 'inc': [], 'finds': []})
        g['n'] += 1; g['inc'] += [g['incidence_deg'] for g in sp['products']]
        g['finds'].append(sum(d['score'] >= ships['default_score'] for d in p['detections']))
    return {k: (g['n'], whole(min(g['inc'])), whole(max(g['inc'])), statistics.median(g['finds'])) for k, g in groups.items()}


def check_doc_incidence(text, side, ships):
    """Every incidence figure docs/FINDS-TIMELINE.md quotes, against the sidecar: the Numbers line per orbit and look
    side, the widest range inside one orbit and look side (Limits), and the whole stack's range (bridge band)."""
    text = ' '.join(text.split()); groups = geometry_groups(side, ships)
    line = re.search(r'\*\*Viewing geometry\*\* \(images; incidence range; median finds at ≥60%\): (.*?)\. \*\*', text)
    assert line, 'Numbers must quote the viewing geometry per orbit and look side'
    quoted = {}
    for item in line.group(1).split(' · '):
        m = re.fullmatch(r'(.+) (\d+) \((\d+)–(\d+)°, ([\d.]+)\)', item); assert m, item
        quoted[m[1]] = (int(m[2]), int(m[3]), int(m[4]), float(m[5]))
    assert quoted == groups
    single = {k: g for k, g in groups.items() if k != 'two looks combined'}
    widest = max(single, key=lambda k: single[k][2] - single[k][1]); _, lo, hi, _ = single[widest]
    m = re.search(r'incidence spans up to (\d+)° \((\d+)–(\d+)°, ([a-z -]+)\) within one orbit and look side', text)
    assert m, 'Limits must give the widest incidence range inside one orbit and look side'
    assert (int(m[1]), int(m[2]), int(m[3]), m[4]) == (hi - lo, lo, hi, widest)
    every = [g['incidence_deg'] for sp in side['passes'] for g in sp['products']]
    assert re.search(r'set from these (\d+) images \(incidence (\d+)–(\d+)°\)', text).groups() == \
        (str(len(side['passes'])), str(whole(min(every))), str(whole(max(every))))


def test_the_doc_quotes_the_incidence_ranges_the_sidecar_has():
    check_doc_incidence(DOC.read_text(), SIDE, SHIPS)


DOC_MUTATIONS = {
    'stack range given as one orbit and look side': ('up to 32° (13–45°, descending right-looking) within one orbit and look side',
                                                     '11–45° inside a single orbit and look side'),
    'a narrower group given as the widest': ('up to 32° (13–45°, descending right-looking)', 'up to 31° (14–45°, ascending right-looking)'),
    'a group range changed': ('descending left-looking 10 (16–40°, 9)', 'descending left-looking 10 (15–40°, 9)'),
    'bridge band range changed': ('(incidence 11–45°)', '(incidence 13–45°)'),
}


@pytest.mark.parametrize('name', DOC_MUTATIONS)
def test_doc_check_rejects_a_wrong_incidence_figure(name):
    old, new = DOC_MUTATIONS[name]; text = ' '.join(DOC.read_text().split())
    assert old in text
    with pytest.raises(AssertionError): check_doc_incidence(text.replace(old, new), SIDE, SHIPS)


def test_oban_is_two_bursts_of_13_days_23_months_apart_in_one_box_every_image_covers():
    times = [p['datetime'] for p in SHIPS['passes']]
    assert SHIPS['site'] == 'Oban Airport and Connel' and 'harbour' not in json.dumps(SHIPS).lower()
    assert len(times) == 45 and len({x[:10] for x in times}) == 13 and len(SIDE['bursts']) == 2
    gap = t(SIDE['bursts'][1]['first']) - t(SIDE['bursts'][0]['last'])
    assert round(gap.days / 30.44) == 23
    # 51 products: five pairs under 10 minutes apart are one image each, one misplaced image is left out with its reason
    assert sum(len(p['products']) for p in SHIPS['passes']) == 50 and len(SHIPS['excluded_passes']) == 1
    assert '930 m' in SHIPS['excluded_passes'][0]['reason']
    w, s, e, n = SHIPS['preview_bounds']; assert -5.42 < w < e < -5.36 and 56.44 < s < n < 56.48
    site = next(x for x in INDEX['sites'] if x['id'] == 'oban'); assert site['passes'] == len(times)
    residuals = SHIPS['registration']['coastline_residual_by_pass']
    assert len(residuals) == len(times)


def contrast_db(a, sea, shore_px=24):
    """20 log10(median water amplitude / median land amplitude); land is every valid pixel farther than shore_px
    (60 m on the 2.5 m grid) from mapped water, by a square window: a box sum over zero padding, not cv2.dilate."""
    k = 2 * shore_px + 1
    c = np.pad(np.pad(sea.astype(np.int32), shore_px).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    near = (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) > 0
    valid = np.isfinite(a)
    return round(20 * math.log10(float(np.median(a[valid & sea])) / float(np.median(a[valid & ~near]))), 1)


@pytest.mark.skipif(not (CACHE / 'sea.npy').exists(), reason="needs world.py's cache for oban (work/ships/sites/oban)")
def test_contrast_and_mapped_water_recomputed_from_the_mosaics():
    grid = json.loads((CACHE / 'grid.json').read_text())
    cached = {p['datetime']: k for k, p in enumerate(grid['passes'])}   # the excluded image keeps its cache index
    sea = np.load(CACHE / 'sea.npy').astype(bool)
    assert round(float(sea.sum()) * 2.5 * 2.5 / 1e6, 2) == SIDE['water_km2']['mapped']
    got = {p['datetime'][:16]: contrast_db(np.load(CACHE / f"pass{cached[p['datetime']]}.npy"), sea) for p in SHIPS['passes']}
    assert got == {sp['datetime'][:16]: sp['water_minus_land_db'] for sp in SIDE['passes']} == CONTRAST_DB


def ring_inside(lon, lat, ring):
    hit = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1): hit = not hit
    return hit


def crosses(a, b, c, d):
    """Segments ab and cd intersect (touching counts)."""
    cross = lambda o, p, q: (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if ((d1 > 0) != (d2 > 0) or d1 == 0 or d2 == 0) and ((d3 > 0) != (d4 > 0) or d3 == 0 or d4 == 0):
        return min(a[0], b[0]) <= max(c[0], d[0]) and min(c[0], d[0]) <= max(a[0], b[0]) and min(a[1], b[1]) <= max(c[1], d[1]) and min(c[1], d[1]) <= max(a[1], b[1])
    return False


@pytest.mark.skipif(not (CACHE / 'osm.json').exists(), reason="needs world.py's OpenStreetMap extract for oban")
def test_inland_zone_recomputed_from_the_openstreetmap_extract():
    """Inland water = world.py's water areas (natural=water, waterway=riverbank) that touch no natural=coastline way.
    Built here from the raw OSM ways by ray casting and segment tests, then every find's zone is compared."""
    osm = json.loads((CACHE / 'osm.json').read_text()); tags = lambda e: e.get('tags', {})
    ring = lambda e: [(p['lon'], p['lat']) for p in e['geometry']]
    coast = [ring(e) for e in osm['elements'] if tags(e).get('natural') == 'coastline']
    water = [ring(e) for e in osm['elements'] if tags(e).get('natural') == 'water' or tags(e).get('waterway') == 'riverbank']
    touches = lambda r: any(crosses(a, b, c, d) for line in coast for c, d in zip(line, line[1:]) for a, b in zip(r, r[1:])) \
        or any(ring_inside(x, y, r) for line in coast for x, y in line)
    inland = [r for r in water if not touches(r)]
    assert len(water) == 22 and len(inland) == 22, 'every water area near Oban is a lochan or pond'
    kx, ky = scale(SHIPS); w, s, e, n = SHIPS['preview_bounds']; got = []
    for sp, p in zip(SIDE['passes'], SHIPS['passes']):
        for x in sp['detections']:
            d = p['detections'][x['i']]; lon, lat = d['lon'] - sp['offset_m'][0] / kx, d['lat'] - sp['offset_m'][1] / ky
            if x.get('zone') in (None, 'inland'):
                assert (x.get('zone') == 'inland') == (w <= lon <= e and s <= lat <= n and any(ring_inside(lon, lat, r) for r in inland)), (sp['datetime'], x['i'])
            if x.get('zone') == 'inland': got.append((sp['datetime'][:16], x['i']))
    assert len(got) == 8


@pytest.mark.skipif(not (CACHE / 'sea.npy').exists(), reason="needs world.py's cache for oban (work/ships/sites/oban)")
def test_inland_water_area_recomputed_on_the_grid():
    from affine import Affine
    from rasterio.features import rasterize
    from rasterio.warp import transform_geom
    grid = json.loads((CACHE / 'grid.json').read_text()); sea = np.load(CACHE / 'sea.npy').astype(bool)
    geom = transform_geom('EPSG:4326', 'EPSG:3857', SIDE['zones']['inland']['geometry'])
    mask = rasterize([(geom, 1)], out_shape=sea.shape, transform=Affine(*grid['transform'][:6]), fill=0, dtype='uint8').astype(bool)
    assert round(float((mask & sea).sum()) * 2.5 * 2.5 / 1e6, 2) == SIDE['water_km2']['inland'] == WATER_KM2['inland']
