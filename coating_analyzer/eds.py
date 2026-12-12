"""Calibration of the oxide threshold with an EDS oxygen map (Phenom map export)."""
import re
from dataclasses import dataclass

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

from . import imageio
from .analysis import classify, oxide_percent, prepare

MAP_RGB = (33, 217, 217)      # Phenom EDS oxygen colour (#21D9D9)
EDS_SIGMA = 1.5               # smoothing in EDS points (~ X-ray generation size at 15 kV)


@dataclass
class EdsMap:
    signal: np.ndarray        # O signal 0-255 of the mapped area, image pixels
    x: int
    y: int
    w: int
    h: int
    point: int                # EDS point size in image pixels


def read_oxygen_map(path):
    """O signal of the mapped area inside the map frame. The Phenom map is the O colour blended on
    white with gamma 2: signal = 255 * ((255 - red) / (255 - red of the O colour))^2."""
    name = re.search(r"\((\d+)x(\d+) points\)", str(path))
    if not name:
        raise ValueError("Not a Phenom EDS map (file name must end in '(... points).tiff').")
    gw, gh = int(name.group(1)), int(name.group(2))
    with Image.open(path) as im:
        red = np.asarray(im.convert("RGB"))[..., 0]
    W = red.shape[1]
    ps = W // gw
    top = next((y for y in range(int(W * 9 / 16)) if red[y].min() < 255), 0)
    x, y, w, h = 2 * ps, top + ps, (gw - 4) * ps, (gh - 3) * ps
    r = red[y:y + h, x:x + w].astype(np.float64)
    sig = ((255.0 - r) / (255.0 - MAP_RGB[0])) ** 2 * 255.0
    return EdsMap(sig, x, y, w, h, ps)


def _block_mean(a, ps):
    h, w = a.shape[0] // ps, a.shape[1] // ps
    return a[:h * ps, :w * ps].reshape(h, ps, w, ps).mean(axis=(1, 3))


def _blur(a):
    return ndi.gaussian_filter(a, EDS_SIGMA, mode="nearest", truncate=3.6)


@dataclass
class Calibration:
    offsets: np.ndarray
    oxide_pct: np.ndarray
    r: np.ndarray
    best: int
    best_r: float
    plateau: tuple

    def r_at(self, off):
        return float(self.r[np.argmin(np.abs(self.offsets - off))])


def calibrate(bse_path, map_path=None, phase="auto", pore_off=108, px_um=None):
    """Load the mapping BSE image, crop it to the mapped area and find the oxide threshold whose
    oxide fraction correlates best with the smoothed O signal. Returns (prepared, map, calibration)."""
    map_path = map_path or imageio.find_eds_oxygen_map(bse_path)
    if map_path is None:
        raise FileNotFoundError("No EDS oxygen map next to this image.")
    img = imageio.load(bse_path, px_um)
    em = read_oxygen_map(map_path)
    with Image.open(map_path) as m:
        map_w = m.size[0]
    if map_w != img.gray.shape[1]:
        raise ValueError("The oxygen map does not belong to this image (different width).")
    img.gray = np.ascontiguousarray(img.gray[em.y:em.y + em.h, em.x:em.x + em.w])
    prep = prepare(img, phase)
    g, coat, ps = img.gray, prep.coat.eroded, em.point
    full = _block_mean(coat.astype(np.float64), ps)
    idx = full == 1.0
    o = _blur(_block_mean(em.signal, ps))[idx]
    offs, oxs, rs = [], [], []
    pt = prep.peak - pore_off
    for off in range(4, 81, 2):
        ind = ((g >= pt) & (g <= prep.peak - off - 1) & coat).astype(np.float64)
        f = _blur(_block_mean(ind, ps))[idx]
        r = np.corrcoef(f, o)[0, 1] if f.std() > 0 and o.std() > 0 else 0.0
        offs.append(off)
        oxs.append(oxide_percent(classify(prep.counts, prep.peak, pore_off, off)))
        rs.append(r)
    offs, oxs, rs = np.array(offs), np.array(oxs), np.array(rs)
    i = int(np.argmax(rs))
    near = offs[rs >= rs[i] - 0.005]
    return prep, em, Calibration(offs, oxs, rs, int(offs[i]), float(rs[i]), (int(near.min()), int(near.max())))
