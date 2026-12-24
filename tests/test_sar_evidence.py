"""Verify source traceability and actual pixels in the packaged SAR evidence."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
from fastapi.testclient import TestClient
from swath_observatory.app import app, DATA


def test_evidence_entrypoint():
    response = TestClient(app).get('/evidence.html')
    assert response.status_code == 200
    assert 'static/evidence-core.js' in response.text
    assert 'Collection planner' in response.text


def verify_preview(record):
    path = DATA / Path(record['preview']).name
    assert hashlib.sha256(path.read_bytes()).hexdigest() == record['sha256']
    with Image.open(path) as image:
        pixels = np.asarray(image)
        assert image.mode == 'RGBA' and image.size == (900, 900)
        valid = pixels[:, :, 3] > 0
        assert valid.any() and pixels[:, :, :3][valid].std() > 5
        assert abs(valid.mean() - record['valid_fraction']) < 0.000002
    assert record['source_url'].startswith('https://iceye-open-data-catalog.s3.amazonaws.com/')
    assert record['preview_crs'] == 'EPSG:3857'


def test_site_pairs_share_grid_and_link_to_acquisitions():
    site = json.loads((DATA / 'evidence-site.json').read_text())
    assert len(site['timeline']) == 19 and len(site['pairs']) == 3
    ids = {i['id']: i for i in site['timeline']}
    assert site['license'] == 'CC-BY-4.0'
    for pair in site['pairs']:
        assert pair['before'] < pair['after']
        assert [ids[i]['datetime'] for i in pair['source_images']] == [pair['before'], pair['after']]
        assert set(pair['assets']) == {'before', 'after', 'change', 'coherence'}
        assert pair['bounds'] == [[site['bbox'][1], site['bbox'][0]], [site['bbox'][3], site['bbox'][2]]]
        for record in pair['assets'].values():
            verify_preview(record)
            assert record['valid_fraction'] > .98
        # A usable pair cannot be two copies of the same preview.
        assert pair['assets']['before']['sha256'] != pair['assets']['after']['sha256']


def test_himalayan_previews_preserve_partial_coverage():
    manifest = json.loads((DATA / 'evidence-cryosphere.json').read_text())
    assert {s['region'] for s in manifest['scenes']} == {'siachen', 'ladakh'}
    for scene in manifest['scenes']:
        verify_preview(scene)
        assert .4 < scene['valid_fraction'] < .95
        assert scene['datetime'].startswith('2025-11-09')
        assert scene['metadata_url'].endswith('.json')


def test_gcp_only_source_is_geographically_warped(tmp_path, monkeypatch):
    """Regression: treating GCP-only TIFFs as affine rasters produced blank previews."""
    import importlib.util
    import rasterio
    from rasterio.control import GroundControlPoint
    spec = importlib.util.spec_from_file_location('sar_preparation', Path(__file__).parents[1] / 'scripts/refresh_sar_evidence.py')
    pipeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipeline)
    monkeypatch.setattr(pipeline, 'BBOX', [0.1, 0.1, 0.9, 0.9])
    monkeypatch.setattr(pipeline, 'SIZE', 32)
    source = tmp_path / 'gcp-only.tif'
    gcps = [GroundControlPoint(row=0, col=0, x=0, y=1), GroundControlPoint(row=0, col=128, x=1, y=1),
            GroundControlPoint(row=128, col=0, x=0, y=0), GroundControlPoint(row=128, col=128, x=1, y=0)]
    with rasterio.open(source, 'w', driver='GTiff', width=128, height=128, count=1, dtype='uint8',
                       tiled=True, blockxsize=32, blockysize=32, gcps=gcps, crs='EPSG:4326') as raster:
        raster.write(np.tile(np.arange(128, dtype='uint8') + 20, (128, 1)), 1)
    target = tmp_path / 'preview.png'
    result = pipeline.render(str(source), target)
    pixels = np.asarray(Image.open(target))
    assert result['source_gcps'] == 4 and result['valid_fraction'] == 1
    assert pixels.shape == (32, 32, 4)
    assert pixels[16, 0, 0] < 40 and pixels[16, -1, 0] > 130
    assert pixels[0, 16, 0] == pixels[-1, 16, 0]


def test_strip_reader_preserves_crop_and_rejects_ignored_ranges(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location('sar_strips', Path(__file__).parents[1] / 'scripts/refresh_sar_evidence.py')
    pipeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipeline)
    pixels = (np.arange(72*10*3) % 255).astype('uint8').reshape(72,10,3)
    raw = b'header!!' + pixels.tobytes()
    class Source:
        width=10
        count=3
        profile={'tiled':False, 'interleave':'pixel'}
        compression=None
        dtypes=['uint8']
        block_shapes=[(1,10)]
        def get_tag_item(self, key, domain, bidx):
            return str(8 + int(key.split('_')[-1])*30)
    def fetch(args):
        start, end = map(int,args[args.index('--range')+1].split('-'))
        Path(args[args.index('--output')+1]).write_bytes(raw[start:end+1])
        return b'206'
    monkeypatch.setattr(pipeline.subprocess,'check_output',fetch)
    result = pipeline.read_window(Source(), 'https://fixture.test/source.tif', 2, 1, 8, 71)
    assert np.array_equal(result,np.moveaxis(pixels[1:71,2:8],-1,0))
    monkeypatch.setattr(pipeline.subprocess,'check_output',lambda args:b'200')
    import pytest
    with pytest.raises(ValueError,match='exact requested'):
        pipeline.read_window(Source(),'https://fixture.test/source.tif',2,1,8,71)
