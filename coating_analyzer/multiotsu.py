"""Oxide area fraction by 3-class multi-Otsu on the coating histogram (no thresholds chosen by eye)."""
import re
from dataclasses import dataclass, asdict

import numpy as np

from . import ijops as ij
from .analysis import WHITE_OFF, cell_rects

SENS = 5
Z_LIMIT, ROBUST_Z_LIMIT = 2.0, 3.5
LOW_PORE, SAT_PCT = 0.5, 0.5


def multiotsu3(c, weighting="log"):
    """Exhaustive 3-class Otsu: maximise sum_k w_k mu_k^2. Classes: v < t1, t1 <= v < t2, v >= t2."""
    hw = np.log1p(c) if weighting == "log" else np.asarray(c, float)
    nb = len(hw)
    P = np.cumsum(hw)
    S = np.cumsum(np.arange(nb) * hw)
    T, ST = P[-1], S[-1]
    best, b1, b2 = -1.0, 0, 0
    k2 = np.arange(nb - 1)
    for k1 in range(nb - 2):
        w0 = P[k1]
        if w0 <= 0:
            continue
        a0 = S[k1] ** 2 / w0
        kk = k2[k1 + 1:]
        w1 = P[kk] - P[k1]
        w2 = T - P[kk]
        ok = (w1 > 0) & (w2 > 0)
        if not ok.any():
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            v = a0 + (S[kk] - S[k1]) ** 2 / w1 + (ST - S[kk]) ** 2 / w2
        v[~ok] = -np.inf
        j = int(np.argmax(v))
        if v[j] > best:
            best, b1, b2 = float(v[j]), k1, int(kk[j])
    return b1, b2


def _sum(c, a, b):
    a, b = max(a, 0), min(b, 255)
    return int(c[a:b + 1].sum()) if b >= a else 0


@dataclass
class OtsuResult:
    weighting: str
    peak: int
    t1: int
    t2: int
    white: int
    coating_area_um2: float
    pore_pct: float
    oxide_pct: float
    matrix_pct: float
    white_pct: float
    oxide_pct_thr_min: float
    oxide_pct_thr_max: float
    oxide_pct_erode: float
    oxide_pct_dilate: float
    cells: list
    cells_mean: float
    cells_sd: float
    saturated_pct: float

    def as_dict(self):
        return asdict(self)


def measure(prep, weighting="log", columns=10, rows=1, skip=50.0):
    g, px, counts = prep.image.gray, prep.image.px_um, prep.counts
    mask = prep.coat.eroded
    peak = prep.peak
    wt = min(peak + WHITE_OFF, 255)
    h = np.zeros(256)
    h[1:wt] = counts[1:wt]
    t1, t2 = multiotsu3(h, weighting)
    pore, oxide = _sum(counts, 0, t1 - 1), _sum(counts, t1, t2 - 1)
    matrix, white = _sum(counts, t2, wt - 1), _sum(counts, wt, 255)
    total = pore + oxide + matrix + white
    pct = (lambda x: 100.0 * x / total) if total else (lambda x: 0.0)
    ox_min = pct(_sum(counts, t1 + SENS, t2 - SENS - 1))
    ox_max = pct(_sum(counts, max(t1 - SENS, 1), min(t2 + SENS, wt) - 1))
    oxm = (g >= t1) & (g < t2) & mask
    ero = ij.binary_minimum(oxm, 1) & mask
    dil = ij.binary_maximum(oxm, 1) & mask
    cells_raw = []
    for k, c, r, x0, y0, x1, y1, xf, xt in cell_rects(prep.bounds, columns, rows):
        m = mask[y0:y1, x0:x1]
        hc = np.bincount(g[y0:y1, x0:x1][m], minlength=256)
        cells_raw.append((k, c, r, xf, xt, _sum(hc, 0, t1 - 1), _sum(hc, t1, t2 - 1), int(hc.sum())))
    max_cell = max((t for *_, t in cells_raw), default=0)
    cells = []
    for k, c, r, xf, xt, cp, co, t in cells_raw:
        if t == 0 or t < skip / 100.0 * max_cell:
            continue
        cells.append(dict(cell=k + 1, column=c + 1, row=r + 1, x_from_um=xf * px, x_to_um=xt * px,
                          coating_area_um2=t * px * px, pore_pct=100.0 * cp / t, oxide_pct=100.0 * co / t))
    cox = np.array([c["oxide_pct"] for c in cells])
    return OtsuResult(weighting, peak, int(t1), int(t2), int(wt), total * px * px, pct(pore), pct(oxide),
                      pct(matrix), pct(white), ox_min, ox_max, pct(int(ero.sum())), pct(int(dil.sum())),
                      cells, float(cox.mean()) if cox.size else 0.0,
                      float(cox.std(ddof=1)) if cox.size > 1 else 0.0, pct(int(counts[255])))


def mag_group(name):
    m = re.match(r"^(\d+x)_", name)
    return m.group(1) if m else "all"


def flags(rows):
    """rows: dicts with image, t1, t2, pore_pct, saturated_pct, peak. Adds z / robust z / flag / reason
    by comparing images of the same magnification."""
    groups = {}
    for r in rows:
        groups.setdefault(mag_group(r["image"]), []).append(r)
    for g, rs in groups.items():
        a1 = np.array([r["t1"] for r in rs], float)
        a2 = np.array([r["t2"] for r in rs], float)
        n = len(rs)
        s1 = a1.std(ddof=1) if n > 1 else 0.0
        s2 = a2.std(ddof=1) if n > 1 else 0.0
        md1, md2 = np.median(a1), np.median(a2)
        mad1 = max(np.median(np.abs(a1 - md1)), 1)
        mad2 = max(np.median(np.abs(a2 - md2)), 1)
        for r in rs:
            z1 = (r["t1"] - a1.mean()) / s1 if s1 > 0 else 0.0
            z2 = (r["t2"] - a2.mean()) / s2 if s2 > 0 else 0.0
            q1 = 0.6745 * (r["t1"] - md1) / mad1
            q2 = 0.6745 * (r["t2"] - md2) / mad2
            reason, note = [], []
            if n < 6:
                note.append(f"only {n} images at {g} (z needs >= 6)")
            else:
                if abs(z1) > Z_LIMIT:
                    reason.append(f"t1 z={z1:.1f}")
                if abs(z2) > Z_LIMIT:
                    reason.append(f"t2 z={z2:.1f}")
                if abs(q1) > ROBUST_Z_LIMIT:
                    reason.append(f"t1 robust z={q1:.1f}")
                if abs(q2) > ROBUST_Z_LIMIT:
                    reason.append(f"t2 robust z={q2:.1f}")
            if r["saturated_pct"] > SAT_PCT:
                reason.append("saturated pixels - bright phase?")
            if r["peak"] < 200:
                reason.append("low matrix peak - scratches or resin?")
            if r["pore_pct"] < LOW_PORE:
                note.append("dense: class 0 = darkest pixels (pores or dark oxide)")
            r.update(z_t1=z1, z_t2=z2, robust_z_t1=q1, robust_z_t2=q2, flag=int(bool(reason)),
                     flag_reason="; ".join(reason + note) or "none")
    return rows
