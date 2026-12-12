"""Tests on a synthetic cross-section with known oxide fraction and thickness."""
import numpy as np
import pytest

from coating_analyzer import analysis, export, multiotsu
from coating_analyzer.imageio import SemImage

PX = 0.1          # um per pixel
W, H = 1200, 700
TOP, BOT = 200, 500   # coating rows: 300 px = 30 um


def make_image(tmp_path, oxide_rects, particle=None, seed=0):
    rng = np.random.default_rng(seed)
    g = np.full((H, W), 60.0)                      # resin
    g[TOP:BOT] = 232                              # coating matrix
    g[BOT:] = 195                                 # substrate
    for x0, y0, w, h in oxide_rects:
        g[y0:y0 + h, x0:x0 + w] = 180             # oxide: peak - 52
    if particle:
        x0, y0, w, h = particle
        g[y0:y0 + h, x0:x0 + w] = 205             # smooth foreign particle: peak - 27
    g += rng.normal(0, 1.5, g.shape)
    g = np.clip(np.round(g), 0, 255).astype(np.uint8)
    d = tmp_path / "S1"
    d.mkdir(exist_ok=True)
    return SemImage(d / "img.tif", g, PX, "test")


RECTS = [(100 + 100 * i, 280 + 15 * (i % 4), 60, 8) for i in range(10)]   # 10 x 480 px


def test_oxide_and_thickness(tmp_path):
    img = make_image(tmp_path, RECTS)
    prep = analysis.prepare(img)
    assert abs(prep.peak - 232) <= 1
    res = analysis.measure(prep, analysis.Params(oxide=31))
    expected = 100 * 10 * 480 / prep.coat.eroded.sum()
    assert res.oxide_pct == pytest.approx(expected, abs=0.05)
    assert res.thickness_mean == pytest.approx(30.0, abs=0.3)
    assert res.pore_pct < 0.01
    assert len(res.cells) == 10


def test_particle_excluded(tmp_path):
    img = make_image(tmp_path, RECTS, particle=(600, 380, 80, 80))
    prep = analysis.prepare(img)
    assert prep.n_particles == 1
    res = analysis.measure(prep, analysis.Params(oxide=20))   # particle would count as oxide at peak-20
    expected = 100 * 10 * 480 / prep.coat.eroded.sum()
    assert res.oxide_pct == pytest.approx(expected, abs=0.1)


def test_multiotsu_and_export(tmp_path):
    img = make_image(tmp_path, RECTS)
    for i in range(8):                            # pores, so that there are three classes
        img.gray[300 + 20 * (i % 3):310 + 20 * (i % 3), 120 + 130 * i:132 + 130 * i] = 30
    prep = analysis.prepare(img)
    r = multiotsu.measure(prep)
    assert r.t1 < 180 < r.t2 <= 232
    p = analysis.Params()
    export.save_threshold(tmp_path / "out", prep, analysis.measure(prep, p), p)
    export.save_otsu(tmp_path / "out", prep, r)
    export.save_threshold(tmp_path / "out", prep, analysis.measure(prep, p), p)   # re-run replaces the row
    rows = (tmp_path / "out" / "summary.csv").read_text().strip().splitlines()
    assert len(rows) == 2
    assert (tmp_path / "out" / "S1" / "S1_img_oxide.png").exists()


def test_multiotsu3_two_level_histogram():
    h = np.zeros(256)
    h[50], h[120], h[220] = 100, 100, 1000
    t1, t2 = multiotsu.multiotsu3(h, "linear")
    assert 50 <= t1 < 120 <= t2 < 220           # class 0: v < t1 (as skimage)
