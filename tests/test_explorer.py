from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from swath_observatory.app import app
from swath_observatory import explorer

client = TestClient(app)


@pytest.mark.parametrize('bbox', ['nan,1,2,3', '0,0,5,1', '0,0,1,90', '170,0,-170,1', '1,2,3', '0,0,0,1'])
def test_rejects_unbounded_or_invalid_area(bbox):
    assert client.get('/api/explorer/search', params={'bbox': bbox, 'start': '2026-01-01', 'end': '2026-02-01'}).status_code == 422


def test_rejects_date_range():
    for start, end in [('2026-02-01', '2026-01-01'), ('2020-01-01', '2026-01-01')]:
        assert client.get('/api/explorer/search', params={'bbox': '0,0,1,1', 'start': start, 'end': end}).status_code == 422


def test_bundled_demo_and_analysis_are_traceable():
    demo = client.get('/api/explorer/demo').json()
    assert len(demo['sar']) == 6 and not demo['optical']
    assert all(s['origin'] == 'bundled' for s in demo['sar'])
    before, after = demo['sar'][:2]
    assert client.get(before['preview_url']).status_code == 200
    result = client.post('/api/explorer/analyze', json={'before_id': before['id'], 'after_id': after['id']})
    assert result.status_code == 200
    result = result.json()
    assert result['method'] == 'preview_difference_baseline'
    assert result['interval'] == {'start': before['datetime'], 'end': after['datetime']}
    assert 'not an AI model' in result['limitations'][0]
    assert client.get(result['overlay_url']).status_code == 200
    assert len(result['findings']) <= 5
    assert all(before['bbox'][0] <= f['bbox'][0] < f['bbox'][2] <= before['bbox'][2] for f in result['findings'])
    assert all(before['bbox'][1] - 1e-8 <= f['bbox'][1] < f['bbox'][3] <= before['bbox'][3] + 1e-8 for f in result['findings'])


def test_analysis_rejects_wrong_sensor_pair_and_order():
    sar = client.get('/api/explorer/demo').json()['sar']
    optical = next(s for s in explorer.bundled_scenes() if s['sensor'] == 'optical')
    for before, after in [(sar[0]['id'], optical['id']), (sar[1]['id'], sar[0]['id']), (sar[0]['id'], sar[3]['id']), ('unknown', sar[1]['id'])]:
        assert client.post('/api/explorer/analyze', json={'before_id': before, 'after_id': after}).status_code == 422


def test_independent_provider_failure_and_explicit_bundled_data(monkeypatch):
    async def broken(*args):
        raise httpx.ConnectError('offline')
    async def empty(*args):
        return [], {'name': 'Earth Search Sentinel-2', 'status': 'ok', 'message': 'No matches'}
    monkeypatch.setattr(explorer, 'search_sar', broken)
    monkeypatch.setattr(explorer, 'search_optical', empty)
    result = client.get('/api/explorer/search', params={'bbox': '-16.74,28.02,-16.67,28.085', 'start': '2026-02-01', 'end': '2026-02-28'}).json()
    assert [p['status'] for p in result['providers']] == ['unavailable', 'ok', 'bundled']
    assert len(result['sar']) == 6 and all(s['origin'] == 'bundled' for s in result['sar'])


@pytest.mark.asyncio
async def test_sar_footprints_filter_before_metadata_and_report_partial(monkeypatch):
    calls = []
    async def fake(client, url, **kwargs):
        calls.append(url)
        if url == explorer.FOOTPRINTS:
            return {'features': [
                {'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 0], [1, 1], [0, 1]]]},
                 'properties': {'datetime': '2026-01-02T00:00:00Z', 'href': f'https://{explorer.ICEYE_HOST}/good.json'}},
                {'geometry': {'type': 'Point', 'coordinates': [.3, .3]},
                 'properties': {'datetime': None, 'href': 'http://127.0.0.1/private'}},
                {'geometry': {'type': 'Point', 'coordinates': [50, 50]},
                 'properties': {'datetime': '2026-01-02T00:00:00Z', 'href': 'http://127.0.0.1/private'}}]}
        return {'id': 'good', 'bbox': [0, 0, 1, 1], 'assets': {}}
    monkeypatch.setattr(explorer, 'fetch_json', fake)
    scenes, status = await explorer.search_sar(None, [.2, .2, .5, .5], '2026-01-01', '2026-01-31')
    assert len(scenes) == 1 and status['status'] == 'ok'
    assert len(calls) == 2
    assert 'preview_url' not in scenes[0]


@pytest.mark.asyncio
async def test_optical_preview_registry_only_trusts_known_cog(monkeypatch):
    async def fake(client, url, **kwargs):
        return {'features': [{'id': 'S2B_28RCS_20260228_0_L2A', 'bbox': [0, 0, 1, 1], 'properties': {'datetime': '2026-01-01T00:00:00Z'},
                              'assets': {'visual': {'href': 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/test/TCI.tif'}}},
                             {'id': 'unsafe', 'bbox': [0, 0, 1, 1], 'properties': {'datetime': '2026-01-01T00:00:00Z'},
                              'assets': {'visual': {'href': 'http://127.0.0.1/private'}}}], 'links': [{'rel': 'next'}], 'numberMatched': 5}
    monkeypatch.setattr(explorer, 'fetch_json', fake)
    scenes, status = await explorer.search_optical(None, [0, 0, 1, 1], '2026-01-01', '2026-01-31')
    assert 'preview_url' in scenes[0] and 'preview_url' not in scenes[1]
    # a line names the shortfall and the way out; the credit carries the image's year, as the licensor prescribes
    assert status == {'name': 'Sentinel-2', 'status': 'partial', 'message': '2 newest of 5 shown. Narrow the dates.'}
    assert scenes[0]['attribution'].startswith('Contains modified Copernicus Sentinel data 2026;')
    assert client.get('/api/explorer/preview/unknown').status_code == 404


@pytest.mark.asyncio
async def test_optical_says_nothing_is_missing_when_every_match_came_back(monkeypatch):
    # Earth Search's reply for Tenerife, Feb 2026: a "next" link on the last page, 16 matched and 16 returned.
    item = lambda i: {'id': f'S2B_28RCS_202602{i:02d}_0_L2A', 'bbox': [0, 0, 1, 1], 'properties': {'datetime': f'2026-02-{i:02d}T12:00:00Z'}, 'assets': {}}
    reply = {'features': [item(i) for i in range(1, 17)], 'links': [{'rel': 'next'}, {'rel': 'root'}]}
    for counts, expected in [({'numberMatched': 16, 'context': {'matched': 16}}, ('ok', '16 tiles.')),
                             ({'context': {'matched': 16}}, ('ok', '16 tiles.')),
                             ({'context': {'matched': 40}}, ('partial', '16 newest of 40 shown. Narrow the dates.')),
                             ({}, ('ok', '16 tiles.'))]:   # no count and a page not full: nothing says more exist
        async def fake(client, url, **kwargs):
            return {**reply, **counts}
        monkeypatch.setattr(explorer, 'fetch_json', fake)
        scenes, status = await explorer.search_optical(None, [0, 0, 1, 1], '2026-02-01', '2026-03-01')
        assert len(scenes) == 16 and (status['status'], status['message']) == expected, counts
    async def full_page(client, url, **kwargs):
        return {'features': [item(i) for i in range(1, 21)], 'links': [{'rel': 'next'}]}
    monkeypatch.setattr(explorer, 'fetch_json', full_page)
    scenes, status = await explorer.search_optical(None, [0, 0, 1, 1], '2026-02-01', '2026-03-01')
    assert status == {'name': 'Sentinel-2', 'status': 'partial', 'message': '20 newest shown; more may exist. Narrow the dates.'}


def test_bundled_rows_keep_their_limits_and_credits():
    scenes = explorer.bundled_scenes()
    optical = [s for s in scenes if s['sensor'] == 'optical']
    assert optical and all(s['attribution'].startswith(f'Contains modified Copernicus Sentinel data {s["datetime"][:4]};') for s in optical)
    # the pair-quality limit keeps both halves: absolute position and date-to-date alignment
    assert all(s['limitations'][0].startswith('Position and alignment not independently checked.') for s in scenes if s['sensor'] == 'sar')


@pytest.mark.asyncio
async def test_sar_partial_says_what_is_missing_and_ok_says_only_the_count(monkeypatch):
    feature = lambda i: {'geometry': {'type': 'Polygon', 'coordinates': [[[0, 0], [1, 0], [1, 1], [0, 1]]]},
                         'properties': {'datetime': f'2026-01-{i % 28 + 1:02d}T00:00:00Z', 'href': f'https://{explorer.ICEYE_HOST}/{i}.json'}}
    async def many(client, url, **kwargs):
        if url == explorer.FOOTPRINTS:
            return {'features': [feature(i) for i in range(explorer.LIMIT + 6)]}
        return {'id': url.rsplit('/', 1)[1], 'assets': {}}
    monkeypatch.setattr(explorer, 'fetch_json', many)
    scenes, status = await explorer.search_sar(None, [.2, .2, .5, .5], '2026-01-01', '2026-01-31')
    assert status['message'] == f'{explorer.LIMIT} newest of {explorer.LIMIT + 6} shown. Narrow the dates.' and status['status'] == 'partial'
    async def some_fail(client, url, **kwargs):
        if url == explorer.FOOTPRINTS:
            return {'features': [feature(i) for i in range(3)]}
        if url.endswith('/1.json'):
            raise httpx.ConnectError('down')
        return {'id': url.rsplit('/', 1)[1], 'assets': {}}
    monkeypatch.setattr(explorer, 'fetch_json', some_fail)
    scenes, status = await explorer.search_sar(None, [.2, .2, .5, .5], '2026-01-01', '2026-01-31')
    assert len(scenes) == 2 and status == {'name': 'ICEYE', 'status': 'partial', 'message': '1 of 3 could not be read.'}


def test_a_search_with_nothing_found_carries_no_footprint_limit(monkeypatch):
    async def nothing_sar(*args):
        return [], {'name': 'ICEYE', 'status': 'ok', 'message': '0 images.'}
    async def nothing_optical(*args):
        return [], {'name': 'Sentinel-2', 'status': 'ok', 'message': '0 tiles.'}
    monkeypatch.setattr(explorer, 'search_sar', nothing_sar)
    monkeypatch.setattr(explorer, 'search_optical', nothing_optical)
    params = {'start': '2026-02-01', 'end': '2026-02-28'}
    empty = client.get('/api/explorer/search', params={'bbox': '-140,0,-139.9,0.1', **params}).json()
    assert empty['limitations'] == [] and [p['status'] for p in empty['providers']] == ['ok', 'ok']
    found = client.get('/api/explorer/search', params={'bbox': '-16.74,28.02,-16.67,28.085', **params}).json()
    assert found['limitations'] == ['Footprints may cover only part of the area.']
    assert found['providers'][-1] == {'name': 'Included', 'status': 'bundled', 'message': '6 example images.'}


def test_preview_failure_is_not_success(monkeypatch):
    explorer.bounded_put(explorer._scenes, 'failed-test', {'asset': 'unused', 'bbox': [0, 0, 1, 1]}, 256)
    async def failure(record):
        raise RuntimeError('unavailable')
    monkeypatch.setattr(explorer, 'render_optical_bounded', failure)
    assert client.get('/api/explorer/preview/failed-test').status_code == 503


def test_optical_warp_keeps_missing_coverage_transparent(tmp_path):
    import numpy as np
    import rasterio
    from PIL import Image
    from rasterio.transform import from_bounds
    import io
    path = tmp_path / 'source.tif'
    with rasterio.open(path, 'w', driver='GTiff', width=16, height=16, count=3, dtype='uint8',
                       crs='EPSG:4326', transform=from_bounds(0, 0, 1, 1, 16, 16), nodata=0) as source:
        source.write(np.full((3, 16, 16), 120, dtype='uint8'))
    rendered = explorer.render_optical({'asset': str(path), 'bbox': [0, 0, 2, 1]})
    rgba = np.asarray(Image.open(io.BytesIO(rendered)))
    assert rgba.shape == (768, 768, 4)
    assert rgba[384, 100, 3] == 255
    assert rgba[384, 650, 3] == 0


@pytest.mark.asyncio
async def test_metadata_budget_rejects_oversized_response():
    def response(request):
        return httpx.Response(200, content=b' ' * 4_000_001)
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as session:
        with pytest.raises(ValueError, match='budget'):
            await explorer.fetch_json(session, 'https://example.test/large')


@pytest.mark.asyncio
async def test_cold_preview_reconstructs_only_trusted_scene(monkeypatch):
    source_id = 'S2B_28RCS_20260228_0_L2A'
    box = [-16.74, 28.02, -16.67, 28.085]
    identifier = explorer.optical_identifier(source_id, box)
    explorer._scenes.clear()
    explorer._previews.clear()
    calls = []
    async def item(client, url, **kwargs):
        calls.append(url)
        return {'id': source_id, 'bbox': [-17, 27, -16, 29], 'assets': {'visual': {
            'href': 'https://sentinel-cogs.s3.us-west-2.amazonaws.com/sentinel-s2-l2a-cogs/test/TCI.tif'}}}
    async def render(record):
        assert record['bbox'] == box
        return b'PNG-result'
    monkeypatch.setattr(explorer, 'fetch_json', item)
    monkeypatch.setattr(explorer, 'render_optical_bounded', render)
    result = await explorer.preview(identifier, source_id, ','.join(map(str, box)))
    assert result.body == b'PNG-result'
    assert calls == [explorer.EARTH_SEARCH + '/collections/sentinel-2-l2a/items/' + source_id]


@pytest.mark.parametrize('source_id,bbox,identifier,status', [
    ('../../private', '0,0,1,1', 'unknown', 404),
    ('S2B_28RCS_20260228_0_L2A', '0,0,1,1', 'tampered', 404),
    ('S2B_28RCS_20260228_0_L2A', '0,0,20,1', 'unknown', 422),
    ('S2B_28RCS_20260228_0_L2A', 'nan,0,1,1', 'unknown', 422),
])
def test_cold_preview_rejects_tampering_and_unbounded_area(monkeypatch, source_id, bbox, identifier, status):
    async def unexpected(*args, **kwargs):
        pytest.fail('invalid input must not contact a provider')
    monkeypatch.setattr(explorer, 'fetch_json', unexpected)
    response = client.get('/api/explorer/preview/' + identifier, params={'source_id': source_id, 'bbox': bbox})
    assert response.status_code == status


@pytest.mark.asyncio
async def test_cold_preview_rejects_untrusted_asset(monkeypatch):
    source_id = 'S2B_28RCS_20260228_0_L2A'
    box = [0, 0, 1, 1]
    explorer._scenes.clear()
    async def item(*args, **kwargs):
        return {'id': source_id, 'bbox': box, 'assets': {'visual': {'href': 'http://127.0.0.1/TCI.tif'}}}
    monkeypatch.setattr(explorer, 'fetch_json', item)
    with pytest.raises(explorer.HTTPException) as error:
        await explorer.resolve_optical(explorer.optical_identifier(source_id, box), source_id, '0,0,1,1')
    assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_raster_timeout_kills_and_reaps_worker(monkeypatch):
    import asyncio
    class StalledWorker:
        returncode = None
        terminated = False
        killed = False
        waited = False
        async def communicate(self, data):
            await asyncio.sleep(5)
        def terminate(self):
            self.terminated = True
        def kill(self):
            self.killed = True
            self.returncode = -9
        async def wait(self):
            self.waited = True
            if not self.killed:
                raise TimeoutError
            return self.returncode
    worker = StalledWorker()
    async def spawn(*args, **kwargs):
        return worker
    monkeypatch.setattr(explorer.asyncio, 'create_subprocess_exec', spawn)
    monkeypatch.setattr(explorer, 'RENDER_TIMEOUT', .01)
    with pytest.raises(TimeoutError):
        await explorer.render_optical_bounded({'bbox': [0, 0, 1, 1], 'asset': 'unused'})
    assert worker.terminated and worker.killed and worker.waited


def test_preview_timeout_returns_504(monkeypatch):
    explorer.bounded_put(explorer._scenes, 'timeout-test', {'asset': 'unused', 'bbox': [0, 0, 1, 1]}, 256)
    async def timeout(record):
        raise TimeoutError
    monkeypatch.setattr(explorer, 'render_optical_bounded', timeout)
    assert client.get('/api/explorer/preview/timeout-test').status_code == 504


@pytest.mark.asyncio
async def test_raster_deadline_reaps_a_real_stalled_process(monkeypatch):
    import asyncio
    import sys
    spawn = asyncio.create_subprocess_exec
    workers = []
    async def stalled(*args, **kwargs):
        process = await spawn(sys.executable, '-c', 'import time;time.sleep(60)', **kwargs)
        workers.append(process)
        return process
    monkeypatch.setattr(explorer.asyncio, 'create_subprocess_exec', stalled)
    monkeypatch.setattr(explorer, 'RENDER_TIMEOUT', .05)
    with pytest.raises(TimeoutError):
        await explorer.render_optical_bounded({'asset': 'unused', 'bbox': [0, 0, 1, 1]})
    assert len(workers) == 1 and workers[0].returncode is not None


@pytest.mark.asyncio
async def test_worker_inherits_runtime_paths_and_logs_bounded_failure(monkeypatch, caplog):
    import json
    import logging
    import sys
    captured = {}
    class FailedWorker:
        returncode = 1
        async def communicate(self, data):
            return b'', b'x' * 2000 + b'\nImportError: runtime dependency missing'
    async def spawn(*args, **kwargs):
        captured['args'] = args
        captured['kwargs'] = kwargs
        return FailedWorker()
    monkeypatch.setattr(explorer.asyncio, 'create_subprocess_exec', spawn)
    monkeypatch.setattr(sys, 'path', ['/injected/runtime/dependencies', *sys.path])
    with caplog.at_level(logging.ERROR):
        with pytest.raises(ValueError, match='Raster worker failed'):
            await explorer.render_optical_bounded({'asset': 'PRIVATE_INPUT_MUST_NOT_BE_LOGGED', 'bbox': [0, 0, 1, 1]})
    paths = json.loads(captured['args'][3])
    assert '/injected/runtime/dependencies' in paths
    assert str(explorer.Path(explorer.__file__).resolve().parents[1]) in paths
    assert captured['kwargs']['stderr'] == explorer.asyncio.subprocess.PIPE
    assert 'ImportError: runtime dependency missing' in caplog.text
    assert 'PRIVATE_INPUT_MUST_NOT_BE_LOGGED' not in caplog.text
    assert len(caplog.records[-1].getMessage()) < 1600
