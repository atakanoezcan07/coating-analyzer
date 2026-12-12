"""Automatic coating detection and exclusion of foreign particles."""
from dataclasses import dataclass

import numpy as np
from scipy import ndimage as ndi

from . import ijops as ij

SMOOTH_UM = 5.0          # median window for coating detection
EDGE_UM = 1.5            # edge erosion of the coating for the oxide measurement
METAL_RANGE = 70         # a second metal phase (substrate) peaks within this many grey levels
RESIN_MIN = 0.02         # resin area fraction needed to pick the coating as the phase next to it

# Foreign particles: darker than the matrix (peak - DARK, median-smoothed), at least WIDTH_UM wide,
# at least MIN_UM2 large, smooth inside (grey SD <= MAX_SD) and at least LOCAL grey levels darker than
# a ring of RING_UM around it. Oxide stringer clusters are textured (SD ~17-26) and are kept.
PART_WIDTH_UM, PART_MIN_UM2, PART_MAX_SD, PART_DARK, PART_RIM_UM = 4, 20, 15, 8, 0.5
PART_LOCAL, PART_RING_UM = 8, 1.5


@dataclass
class Coating:
    full: np.ndarray          # coating region, holes filled (thickness)
    eroded: np.ndarray        # eroded by EDGE_UM, particles removed (oxide)
    phase: str                # which metal phase was taken
    note: str = ""


def _gauss_smooth(h, sigma):
    n = len(h)
    out = np.zeros(n)
    for i in range(n):
        j = np.arange(max(0, i - 4 * sigma), min(n - 1, i + 4 * sigma) + 1)
        g = np.exp(-(j - i) ** 2 / (2.0 * sigma * sigma))
        out[i] = (g * h[j]).sum() / g.sum()
    return out


def _lower_cut(p, q):
    if q < 0:
        return p - 15
    return max((p + q) / 2.0, p - 15)


def _largest_region(img, lo, hi):
    """Largest 8-connected region (holes included) with grey lo..hi: (pixels, x, y)."""
    best = (0, 0.0, 0.0)
    for sl, m in ij.regions((img >= lo) & (img <= hi)):
        n = int(m.sum())
        if n > best[0]:
            yy, xx = np.nonzero(m)
            best = (n, xx.mean() + sl[1].start + 0.5, yy.mean() + sl[0].start + 0.5)
    return best


def find_coating(gray, px, phase="auto"):
    """Coating = one metal phase of the grey-level histogram (smoothed image), largest region.

    With two metal phases (coating and substrate) the coating is the one whose largest region lies
    nearest the mounting resin, or the larger one if there is no resin; phase = auto | bright | dark.
    """
    H, W = gray.shape
    step = max(1, ij.ij_round(0.5 / px))
    small = ij.resize_nearest(gray, int(W / step), int(H / step)) if step > 1 else gray
    small = ij.median(small, max(1, ij.ij_round(SMOOTH_UM / (px * step) / 2)))
    h = np.bincount(small.ravel(), minlength=256).astype(float)
    hs = _gauss_smooth(h, 3)
    hmax = hs.max()
    peaks = [i for i in range(1, 256)
             if hs[i] >= hs[i - 1] and hs[i] >= (hs[i + 1] if i < 255 else 0) and hs[i] > 0.01 * hmax]
    hi_peak = peaks[-1]
    lo_peak, below = -1, -1
    for p in reversed(peaks[:-1]):
        if below >= 0:
            break
        if p >= hi_peak - 15:
            continue
        if lo_peak >= 0 and p >= lo_peak - 15:
            continue
        if lo_peak < 0 and p >= hi_peak - METAL_RANGE:
            lo_peak = p
        else:
            below = p
    note = ""
    if lo_peak < 0:
        lo, hi, which = _lower_cut(hi_peak, below), 255, "only metal phase"
        if phase == "dark":
            note = f"Only one metal phase found (peak {hi_peak}): darker phase ignored."
    else:
        mid = (lo_peak + hi_peak) / 2.0
        b_lo = max(mid, hi_peak - 15)
        d_lo = _lower_cut(lo_peak, below)
        which = phase
        if phase == "auto":
            rb = _largest_region(small, b_lo, 255)
            rd = _largest_region(small, d_lo, b_lo - 1)
            resin_mask = small <= d_lo - 1
            resin = resin_mask.mean()
            if resin >= RESIN_MIN:
                yy, xx = np.nonzero(resin_mask)
                rx, ry = xx.mean() + 0.5, yy.mean() + 0.5
                db = np.hypot(rb[1] - rx, rb[2] - ry)
                dd = np.hypot(rd[1] - rx, rd[2] - ry)
                which = "bright" if db <= dd else "dark"
                why = "nearest the mounting resin"
            else:
                which = "bright" if rb[0] >= rd[0] else "dark"
                why = "no resin in the image: the larger one"
            note = (f"Coating = {which}er metal phase ({why}); brighter peak {hi_peak}, darker peak {lo_peak}.")
        lo, hi = (d_lo, b_lo - 1) if which == "dark" else (b_lo, 255)
    mask_small = (small >= lo) & (small <= hi)
    mask = ij.resize_nearest(mask_small, W, H) if step > 1 else mask_small
    best, best_n = None, -1
    for sl, m in ij.regions(mask):
        n = int(m.sum())
        if n > best_n:
            best_n, best = n, (sl, m)
    full = np.zeros((H, W), bool)
    if best is not None:
        full[best[0]] |= best[1]
    eroded = ij.shrink(full, ij.ij_round(EDGE_UM / px))
    return Coating(full, eroded, which, note)


def user_region(shape, polygon=None):
    """Coating from a drawn polygon [(x, y), ...], else the whole image."""
    H, W = shape
    if polygon is None:
        m = np.ones((H, W), bool)
    else:
        from matplotlib.path import Path as MPath
        yy, xx = np.mgrid[0:H, 0:W]
        pts = np.column_stack([xx.ravel() + 0.5, yy.ravel() + 0.5])
        m = MPath(polygon).contains_points(pts).reshape(H, W)
    return Coating(m, m.copy(), "selection")


def exclude_particles(gray, coat, peak, px, pore_off=108):
    """Remove foreign particles from coat.eroded in place. Returns (n, area_um2, outline mask)."""
    if PART_WIDTH_UM <= 0:
        return 0, 0.0, None
    cand = ij.median(gray, max(1, ij.ij_round(0.4 / px))) <= peak - PART_DARK
    r = max(1, ij.ij_round(PART_WIDTH_UM / 2 / px))
    cand = ij.binary_maximum(ij.binary_minimum(cand, r), r)
    cand &= coat.eroded
    shrink_n = max(1, ij.ij_round(0.3 / px))
    ring_n = max(1, ij.ij_round(PART_RING_UM / px))
    H, W = gray.shape
    part = np.zeros((H, W), bool)
    n_part = 0
    lab, n = ndi.label(cand, structure=ij.EIGHT)
    for i, sl in enumerate(ndi.find_objects(lab), start=1):
        m = lab[sl] == i
        if m.sum() * px * px < PART_MIN_UM2:
            continue
        m = ndi.binary_fill_holes(m)
        pad = ring_n + 2
        y0, y1 = max(0, sl[0].start - pad), min(H, sl[0].stop + pad)
        x0, x1 = max(0, sl[1].start - pad), min(W, sl[1].stop + pad)
        reg = np.zeros((y1 - y0, x1 - x0), bool)
        reg[sl[0].start - y0:sl[0].stop - y0, sl[1].start - x0:sl[1].stop - x0] = m
        g = gray[y0:y1, x0:x1]
        inner = ij.shrink(reg, shrink_n)
        if not inner.any():
            continue
        v = g[inner].astype(float)
        sd = v.std(ddof=1) if v.size > 1 else 0.0
        med = ij.hist_median(np.bincount(g[inner], minlength=256))
        if sd > PART_MAX_SD or peak - med >= pore_off:
            continue
        big = ij.enlarge(reg, ring_n)
        a_in, a_big = reg.sum(), big.sum()
        if a_big <= a_in:
            continue
        m_in = g[reg].mean()
        m_ring = (g[big].sum() - g[reg].sum()) / (a_big - a_in)
        if m_ring - m_in < PART_LOCAL:
            continue
        n_part += 1
        part[y0:y1, x0:x1] |= reg
    if n_part == 0:
        return 0, 0.0, None
    part = ij.binary_maximum(part, max(1, ij.ij_round(PART_RIM_UM / px)))
    part &= coat.eroded
    coat.eroded &= ~part
    return n_part, float(part.sum() * px * px), part
