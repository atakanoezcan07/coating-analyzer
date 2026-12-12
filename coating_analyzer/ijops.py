"""Image operations that behave like their ImageJ counterparts (kernels, rounding, ROI resizing)."""
import numpy as np
from scipy import ndimage as ndi
from skimage.filters import rank


def ij_round(x):
    """Java Math.round: half up."""
    return int(np.floor(x + 0.5))


def circle(r):
    """ImageJ RankFilters circular kernel: dx^2 + dy^2 <= r^2 + 1."""
    r = int(r)
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y <= r * r + 1).astype(np.uint8)


def median(img, r):
    """Median with a circular kernel, edge pixels repeated (as ImageJ)."""
    r = int(r)
    p = np.pad(img, r, mode="edge")
    return rank.median(p, circle(r))[r:-r, r:-r]


def minimum(mask, r):
    """Grey erosion with a circular kernel, edge pixels repeated."""
    return ndi.grey_erosion(mask, footprint=circle(r).astype(bool), mode="nearest")


def maximum(mask, r):
    """Grey dilation with a circular kernel, edge pixels repeated."""
    return ndi.grey_dilation(mask, footprint=circle(r).astype(bool), mode="nearest")


def binary_minimum(mask, r):
    """ImageJ Minimum on a 0/255 mask, exact via the distance transform (edge pixels repeated)."""
    r = int(r)
    if mask.all() or not mask.any():
        return mask.astype(bool).copy()
    p = np.pad(mask.astype(bool), r + 1, mode="edge")
    d2 = ndi.distance_transform_edt(p) ** 2
    return (d2 > r * r + 1 + 1e-9)[r + 1:-(r + 1), r + 1:-(r + 1)]


def binary_maximum(mask, r):
    """ImageJ Maximum on a 0/255 mask, exact via the distance transform (edge pixels repeated)."""
    r = int(r)
    if mask.all() or not mask.any():
        return mask.astype(bool).copy()
    p = np.pad(mask.astype(bool), r + 1, mode="edge")
    d2 = ndi.distance_transform_edt(~p) ** 2
    return (d2 <= r * r + 1 + 1e-9)[r + 1:-(r + 1), r + 1:-(r + 1)]


def shrink(mask, n):
    """RoiEnlarger.shrink: keep pixels at least n + 1 (rounded EDM) from the outside."""
    if n <= 0:
        return mask.copy()
    d = ndi.distance_transform_edt(np.pad(mask, 1))[1:-1, 1:-1]
    return d >= n + 0.5


def enlarge(mask, n):
    """RoiEnlarger.enlarge: add pixels within n (rounded EDM) of the region."""
    if n <= 0:
        return mask.copy()
    d = ndi.distance_transform_edt(~mask)
    return d < n + 0.5


def resize_nearest(img, w, h):
    """ImageProcessor.resize without interpolation."""
    H, W = img.shape
    xs = np.clip(((np.arange(w) - w / 2.0) * (W / w) + W / 2.0).astype(int), 0, W - 1)
    ys = np.clip(((np.arange(h) - h / 2.0) * (H / h) + H / 2.0).astype(int), 0, H - 1)
    return img[ys[:, None], xs[None, :]]


EIGHT = np.ones((3, 3), bool)


def regions(mask, fill_holes=True):
    """8-connected particles (as Analyze Particles); yields boolean masks cropped to bounding boxes."""
    lab, n = ndi.label(mask, structure=EIGHT)
    for i, sl in enumerate(ndi.find_objects(lab), start=1):
        if sl is None:
            continue
        m = lab[sl] == i
        if fill_holes:
            m = ndi.binary_fill_holes(m)
        yield sl, m


def histogram(img, mask):
    return np.bincount(img[mask], minlength=256).astype(np.int64)


def hist_median(h):
    """ImageJ ByteStatistics median: first grey level whose cumulative count exceeds half."""
    c = np.cumsum(h)
    return int(np.searchsorted(c, c[-1] / 2.0, side="right"))
