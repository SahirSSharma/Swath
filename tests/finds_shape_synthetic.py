"""Synthetic checks of scripts/finds/shape.py measure(), which needs OpenCV.

Kept free of pytest so tests/test_finds_shape.py can run them in the ML env (.venv-ml has OpenCV, the project venv
does not): each takes the loaded shape module.
"""
import numpy as np


def background_is_water_only(shape):
    rng = np.random.default_rng(2)
    a = rng.gamma(4, 2.5, (100, 100)).astype('float32')                       # bright land, mean 10
    sea = np.zeros((100, 100), bool); sea[43:57, 30:70] = True                  # a dock: 160 water pixels around the box
    a[sea] = rng.gamma(4, 0.25, sea.sum()); a[48:52, 35:65] = 30                # dark water, mean 1; a 30 x 4 px hull
    r = shape.judge(shape.measure(a, sea, (30, 45, 70, 55)), 100, 2.5)
    assert abs(r['length_m'] - 75) <= 5, r                                     # against land as background it is too faint
    sea[55:57] = False                                                          # 80 water pixels: still enough
    assert shape.judge(shape.measure(a, sea, (30, 45, 70, 55)), 100, 2.5)['length_m']
    sea[43:45] = False                                                          # none: not measured, whatever the land
    assert shape.judge(shape.measure(a, sea, (30, 45, 70, 55)), 100, 2.5)['reason'] == 'water'


def synthetic_hull_and_its_axis(shape):
    a = np.random.default_rng(1).gamma(4, 0.25, (200, 200)).astype('float32')   # speckled water, mean 1
    yy, xx = np.mgrid[:200, :200]; t = np.radians(30)
    along = (xx - 100) * np.sin(t) - (yy - 100) * np.cos(t); across = (xx - 100) * np.cos(t) + (yy - 100) * np.sin(t)
    a[(np.abs(along) <= 20) & (np.abs(across) <= 2)] = 30                          # a 41 x 5 px hull at 030 deg
    r = shape.judge(shape.measure(a, np.ones_like(a, bool), (80, 80, 121, 121)), 41 * 2.5, 2.5)
    assert abs(r['length_m'] - 41 * 2.5) <= 2 * 2.5 and shape.axis_diff(r['heading_deg'], 30) <= 3
    # pixel index 100 covers [100, 101) on the grid, as the box (80-121) does: the hull's centre is at 100.5
    assert np.allclose(r['centre_px'], (100.5, 100.5), atol=0.2), r['centre_px']
