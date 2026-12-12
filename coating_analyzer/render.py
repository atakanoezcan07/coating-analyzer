"""Overlay images: classes, coating outline, grid, thickness lines, scale bar."""
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage as ndi

from .analysis import class_limits, cell_rects

COLOURS = {"pore": (0, 120, 255), "dgc": (200, 0, 0), "mgc": (255, 150, 0), "white": (0, 220, 220),
           "outline": (0, 255, 0), "grid": (255, 255, 0), "line": (255, 0, 255), "particle": (255, 0, 255)}
OXIDE_MAP_RGB = (33, 217, 217)


def outline(mask, width):
    return mask & ~ndi.binary_erosion(mask, iterations=max(1, width), border_value=0)


def _font(size):
    try:
        import matplotlib
        return ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts/ttf/DejaVuSans-Bold.ttf"), size)
    except Exception:                                            # noqa: BLE001
        return ImageFont.load_default(size=size)


def add_scale_bar(img, px_um):
    """Scale bar of about 1/6 of the width, rounded to 1, 2 or 5 x 10^n um, lower right."""
    W, H = img.size
    target = W * px_um / 6
    e = 10 ** math.floor(math.log10(target))
    w_um = 5 * e if target >= 5 * e else 2 * e if target >= 2 * e else e
    w_px = int(round(w_um / px_um))
    t = max(4, round(H / 120))
    fs = max(14, round(H / 25))
    label = f"{w_um:g} µm"
    d = ImageDraw.Draw(img)
    f = _font(fs)
    tw = d.textlength(label, font=f)
    m = max(8, W // 100)
    box_w = max(w_px, tw) + 2 * m
    box_h = t + fs + 3 * m
    x0, y0 = W - box_w - m, H - box_h - m
    d.rectangle([x0, y0, x0 + box_w, y0 + box_h], fill=(0, 0, 0))
    d.rectangle([x0 + (box_w - w_px) / 2, y0 + m, x0 + (box_w + w_px) / 2, y0 + m + t], fill=(255, 255, 255))
    d.text((x0 + (box_w - tw) / 2, y0 + 2 * m + t), label, fill=(255, 255, 255), font=f)
    return img


def class_overlay(prep, pore_off, ox_off, white=True):
    g = prep.image.gray
    rgb = np.repeat(g[..., None], 3, axis=2).copy()
    m = prep.coat.eroded
    pt, dt, mt, wt = class_limits(prep.peak, pore_off, ox_off)
    rgb[m & (g < pt)] = COLOURS["pore"]
    rgb[m & (g >= pt) & (g < dt)] = COLOURS["dgc"]
    rgb[m & (g >= dt) & (g < mt)] = COLOURS["mgc"]
    if white:
        rgb[m & (g >= wt)] = COLOURS["white"]
    return rgb


def otsu_overlay(prep, t1, t2, wt):
    g = prep.image.gray
    rgb = np.repeat(g[..., None], 3, axis=2).copy()
    m = prep.coat.eroded
    rgb[m & (g < t1)] = COLOURS["pore"]
    rgb[m & (g >= t1) & (g < t2)] = COLOURS["mgc"]
    rgb[m & (g >= wt)] = COLOURS["white"]
    return rgb


def decorate(rgb, prep, columns=0, rows=1, lines=None, cells=None, thickness=False):
    H = rgb.shape[0]
    lw = max(2, round(H / 700))
    rgb = rgb.copy()
    if thickness:
        rgb[outline(prep.coat.full, lw + 1)] = COLOURS["outline"]
    else:
        rgb[outline(prep.coat.eroded, lw + 1)] = COLOURS["outline"]
        if prep.particles is not None:
            rgb[outline(prep.particles, lw + 1)] = COLOURS["particle"]
    img = Image.fromarray(rgb)
    d = ImageDraw.Draw(img)
    if columns:
        bx, by, bw, bh = prep.bounds
        for c in range(columns + 1):
            x = min(round(bx + c * bw / columns), bx + bw - 1)
            col = np.nonzero(prep.coat.eroded[:, x])[0]
            if col.size:
                d.line([(x, col[0]), (x, col[-1])], fill=COLOURS["grid"], width=lw)
        for r in range(1, rows):
            y = round(by + r * bh / rows)
            d.line([(bx, y), (bx + bw, y)], fill=COLOURS["grid"], width=lw)
        if cells is not None:
            f = _font(max(12, round(H / 40)))
            kept = {c["cell"] for c in cells}
            for k, c, r, x0, y0, *_ in cell_rects(prep.bounds, columns, rows):
                if k + 1 in kept:
                    d.text((x0 + 8, y0 + 4), str(k + 1), fill=COLOURS["grid"], font=f)
    if lines:
        f = _font(max(12, round(H / 50)))
        for ln in lines:
            d.line([(ln["x"], ln["top"]), (ln["x"], ln["bottom"])], fill=COLOURS["line"], width=lw)
            if thickness:
                d.text((ln["x"] + 4, max(ln["top"] - 6 - H / 50, 2)), str(ln["line"]), fill=COLOURS["line"], font=f)
    return img


def oxide_map(prep, lo, hi):
    g = prep.image.gray
    rgb = np.zeros(g.shape + (3,), np.uint8)
    rgb[prep.coat.eroded & (g >= lo) & (g <= hi)] = OXIDE_MAP_RGB
    return Image.fromarray(rgb)


def plain(prep):
    return Image.fromarray(np.repeat(prep.image.gray[..., None], 3, axis=2))
