"""Oxide, porosity and thickness of one coating image (threshold method)."""
from dataclasses import dataclass, field, asdict

import numpy as np

from . import ijops as ij
from .coating import Coating, exclude_particles, find_coating, user_region

PORE_OFF, OX_OFF, WHITE_OFF = 108, 31, 36     # grey levels below / above the matrix peak (Saaedi et al. 2008)
OX_FWHM = 2                                   # automatic oxide threshold = peak - OX_FWHM x FWHM
SENS = 10                                     # +/- grey levels on the oxide threshold (reported range)


@dataclass
class Params:
    oxide: int = OX_OFF           # grey levels below the matrix peak
    pore: int = PORE_OFF
    columns: int = 10
    rows: int = 1
    lines: int = 20
    skip: float = 50.0            # skip grid cells with less coating than this % of the fullest
    oxide_source: str = "fixed"


@dataclass
class Prepared:
    """Everything that does not depend on the thresholds."""
    image: object
    coat: Coating
    counts: np.ndarray            # grey-level histogram of the coating (eroded, particles removed)
    peak: int
    fwhm: float
    bounds: tuple                 # x, y, w, h of the eroded coating
    n_particles: int = 0
    particle_area: float = 0.0
    particles: np.ndarray = None
    notes: list = field(default_factory=list)

    @property
    def auto_oxide(self):
        return max(3, ij.ij_round(OX_FWHM * self.fwhm))


def peak_fwhm(h, peak):
    half = h[peak] / 2.0
    lo = peak
    while lo > 0 and h[lo - 1] >= half:
        lo -= 1
    hi = peak
    while hi < 255 and h[hi + 1] >= half:
        hi += 1
    left, right = float(lo), float(hi)
    if lo > 0:
        left = lo - (h[lo] - half) / (h[lo] - h[lo - 1])
    if hi < 255:
        right = hi + (h[hi] - half) / (h[hi] - h[hi + 1])
    return right - left


def matrix_peak(counts):
    return int(np.argmax(counts[1:255])) + 1          # first maximum, 0 and 255 skipped


def bounds(mask):
    ys, xs = np.nonzero(mask)
    if xs.size == 0:
        return 0, 0, mask.shape[1], mask.shape[0]
    return int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1)


def prepare(image, phase="auto", polygon=None, auto=True, particles=True):
    g = image.gray
    if auto and polygon is None:
        coat = find_coating(g, image.px_um, phase)
    else:
        coat = user_region(g.shape, polygon)
    notes = [coat.note] if coat.note else []
    counts = ij.histogram(g, coat.eroded)
    peak = matrix_peak(counts)
    fwhm = peak_fwhm(counts, peak)
    n_part, part_area, part = 0, 0.0, None
    if particles and auto and polygon is None:
        n_part, part_area, part = exclude_particles(g, coat, peak, image.px_um)
        counts = ij.histogram(g, coat.eroded)
    if peak < 200:
        notes.append(f"Low matrix peak ({peak}): check for scratches, resin or low contrast.")
    return Prepared(image, coat, counts, peak, fwhm, bounds(coat.eroded), n_part, part_area, part, notes)


def class_limits(peak, pore_off, ox_off):
    pt = peak - pore_off
    mt = peak - ox_off
    wt = peak + WHITE_OFF
    dt = ij.ij_round((pt + mt) / 2.0)
    return pt, dt, mt, wt


def classify(h, peak, pore_off, ox_off):
    """Pixel counts: pore, DGC, MGC, matrix, white."""
    pt, dt, mt, wt = class_limits(peak, pore_off, ox_off)
    c = np.concatenate([[0], np.cumsum(h)])

    def s(a, b):                       # sum of h[a:b], clipped to 0..256
        a, b = min(max(a, 0), 256), min(max(b, 0), 256)
        return int(c[b] - c[a]) if b > a else 0
    return np.array([s(0, pt), s(pt, dt), s(dt, mt), s(mt, wt), s(wt, 256)], dtype=np.int64)


def oxide_percent(n):
    t = n.sum()
    return 0.0 if t == 0 else 100.0 * (n[1] + n[2]) / t


def class_map(gray, mask, peak, pore_off, ox_off):
    """0 outside, 1 pore, 2 DGC, 3 MGC, 4 matrix, 5 white."""
    pt, dt, mt, wt = class_limits(peak, pore_off, ox_off)
    lut = np.zeros(256, np.uint8)
    v = np.arange(256)
    lut[:] = np.select([v < pt, v < dt, v < mt, v < wt], [1, 2, 3, 4], 5)
    out = lut[gray]
    out[~mask] = 0
    return out


def cell_rects(b, cols, rows):
    bx, by, bw, bh = b
    cw, ch = bw / cols, bh / rows
    for k in range(cols * rows):
        c, r = k % cols, k // cols
        x0, y0 = ij.ij_round(bx + c * cw), ij.ij_round(by + r * ch)
        x1, y1 = ij.ij_round(bx + (c + 1) * cw), ij.ij_round(by + (r + 1) * ch)
        yield k, c, r, x0, y0, x1, y1, bx + c * cw, bx + (c + 1) * cw


def thickness_lines(full, b, n):
    """x, top, bottom (-1 if no coating) of n evenly spaced vertical lines."""
    bx, by, bw, bh = b
    out = []
    for i in range(n):
        x = ij.ij_round(bx + (i + 0.5) * bw / n)
        col = np.nonzero(full[:, min(x, full.shape[1] - 1)])[0]
        out.append((x, int(col[0]), int(col[-1])) if col.size else (x, -1, -1))
    return out


@dataclass
class Result:
    peak: int
    fwhm: float
    oxide_off: int
    pore_off: int
    oxide_source: str
    coating_area_um2: float
    pore_pct: float
    dgc_pct: float
    mgc_pct: float
    oxide_pct: float
    oxide_pct_min: float
    oxide_pct_max: float
    cells: list
    cells_mean: float
    cells_sd: float
    lines: list
    thickness_mean: float
    thickness_sd: float
    thickness_min: float
    thickness_max: float
    edge_lines: int
    n_particles: int
    particle_area_um2: float

    def as_dict(self):
        return asdict(self)


def measure(prep, p: Params):
    g, px, peak = prep.image.gray, prep.image.px_um, prep.peak
    n = classify(prep.counts, peak, p.pore, p.oxide)
    total = int(n.sum())
    ox = oxide_percent(n)
    ox_min = oxide_percent(classify(prep.counts, peak, p.pore, p.oxide + SENS))
    ox_max = oxide_percent(classify(prep.counts, peak, p.pore, max(1, p.oxide - SENS)))

    cells_raw = []
    for k, c, r, x0, y0, x1, y1, xf, xt in cell_rects(prep.bounds, p.columns, p.rows):
        m = prep.coat.eroded[y0:y1, x0:x1]
        h = np.bincount(g[y0:y1, x0:x1][m], minlength=256)
        cn = classify(h, peak, p.pore, p.oxide)
        cells_raw.append((k, c, r, xf, xt, cn))
    max_cell = max((cn.sum() for *_, cn in cells_raw), default=0)
    cells = []
    for k, c, r, xf, xt, cn in cells_raw:
        t = cn.sum()
        if t == 0 or t < p.skip / 100.0 * max_cell:
            continue
        cells.append(dict(cell=k + 1, column=c + 1, row=r + 1, x_from_um=xf * px, x_to_um=xt * px,
                          coating_area_um2=t * px * px, pore_pct=100.0 * cn[0] / t, oxide_pct=oxide_percent(cn)))
    cox = np.array([c["oxide_pct"] for c in cells])
    cmean = float(cox.mean()) if cox.size else 0.0
    csd = float(cox.std(ddof=1)) if cox.size > 1 else 0.0

    H = g.shape[0]
    lines, thick, edge = [], [], 0
    for i, (x, top, bot) in enumerate(thickness_lines(prep.coat.full, prep.bounds, p.lines)):
        if top < 0:
            continue
        t = (bot - top + 1) * px
        note = ""
        if top == 0 or bot == H - 1:
            note, edge = "coating reaches image edge", edge + 1
        thick.append(t)
        lines.append(dict(line=i + 1, x=x, top=top, bottom=bot, x_um=x * px, thickness_um=t, note=note))
    th = np.array(thick)
    return Result(
        peak, prep.fwhm, p.oxide, p.pore, p.oxide_source, total * px * px,
        100.0 * n[0] / total if total else 0, 100.0 * n[1] / total if total else 0,
        100.0 * n[2] / total if total else 0, ox, ox_min, ox_max,
        cells, cmean, csd, lines,
        float(th.mean()) if th.size else 0.0, float(th.std(ddof=1)) if th.size > 1 else 0.0,
        float(th.min()) if th.size else 0.0, float(th.max()) if th.size else 0.0, edge,
        prep.n_particles, prep.particle_area)
