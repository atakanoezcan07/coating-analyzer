"""Saving results: CSV tables (one row per image, re-runs replace rows) and overlay images."""
import csv
from pathlib import Path

import numpy as np

from . import render
from .analysis import class_limits

SUMMARY = ["key", "sample", "image", "pixel_um", "matrix_peak", "matrix_FWHM", "oxide_threshold_below_peak",
           "oxide_threshold_source", "pore_threshold_below_peak", "coating_area_um2", "pore_area_%", "DGC_area_%",
           "MGC_area_%", "oxide_area_%", "oxide_area_%_min", "oxide_area_%_max", "oxide_cells",
           "oxide_area_%_cells_mean", "oxide_area_%_cells_SD", "thickness_lines", "thickness_um_mean",
           "thickness_um_SD", "thickness_um_min", "thickness_um_max", "particles_excluded", "particle_area_um2"]
CELLS = ["key", "sample", "image", "cell", "column", "row", "x_from_um", "x_to_um", "coating_area_um2",
         "pore_area_%", "oxide_area_%"]
LINES = ["key", "sample", "image", "line", "x_um", "thickness_um", "note"]
EDS = ["key", "sample", "image", "eds_map", "matrix_peak", "matrix_FWHM", "best_threshold_below_peak", "best_r",
       "plateau_from", "plateau_to", "chosen_threshold_below_peak", "chosen_r", "oxide_grey_from",
       "oxide_grey_to", "oxide_area_%_map_area"]


def write_rows(path, header, key, rows):
    """Rewrite the CSV: rows of other images kept, rows of this image (same key) replaced."""
    path = Path(path)
    old = []
    if path.exists():
        with open(path, newline="", encoding="utf-8") as f:
            old = [r for r in csv.DictReader(f) if r.get("key") != key]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header, extrasaction="ignore")
        w.writeheader()
        w.writerows(old)
        w.writerows(rows)


def _f(x, n=2):
    return f"{x:.{n}f}"


def image_key(image):
    return f"{image.sample}/{image.title}"


def out_paths(out_dir, image, suffix=""):
    out_dir = Path(out_dir)
    sub = out_dir / image.sample
    sub.mkdir(parents=True, exist_ok=True)
    return out_dir, sub / f"{image.sample}_{image.stem}{suffix}"


def save_threshold(out_dir, prep, res, params, images=True):
    img = prep.image
    key, px = image_key(img), img.px_um
    tab, base = out_paths(out_dir, img)
    ids = dict(key=key, sample=img.sample, image=img.title)
    write_rows(tab / "summary.csv", SUMMARY, key, [dict(
        ids, pixel_um=_f(px, 5), matrix_peak=res.peak, matrix_FWHM=_f(res.fwhm),
        oxide_threshold_below_peak=res.oxide_off, oxide_threshold_source=res.oxide_source.replace(",", ";"),
        pore_threshold_below_peak=res.pore_off, coating_area_um2=_f(res.coating_area_um2, 0),
        **{"pore_area_%": _f(res.pore_pct), "DGC_area_%": _f(res.dgc_pct), "MGC_area_%": _f(res.mgc_pct),
           "oxide_area_%": _f(res.oxide_pct), "oxide_area_%_min": _f(res.oxide_pct_min),
           "oxide_area_%_max": _f(res.oxide_pct_max), "oxide_area_%_cells_mean": _f(res.cells_mean),
           "oxide_area_%_cells_SD": _f(res.cells_sd)},
        oxide_cells=len(res.cells), thickness_lines=len(res.lines), thickness_um_mean=_f(res.thickness_mean),
        thickness_um_SD=_f(res.thickness_sd), thickness_um_min=_f(res.thickness_min),
        thickness_um_max=_f(res.thickness_max), particles_excluded=res.n_particles,
        particle_area_um2=_f(res.particle_area_um2, 1))])
    write_rows(tab / "oxide_columns.csv", CELLS, key, [dict(
        ids, cell=c["cell"], column=c["column"], row=c["row"], x_from_um=_f(c["x_from_um"], 1),
        x_to_um=_f(c["x_to_um"], 1), coating_area_um2=_f(c["coating_area_um2"], 0),
        **{"pore_area_%": _f(c["pore_pct"]), "oxide_area_%": _f(c["oxide_pct"])}) for c in res.cells])
    write_rows(tab / "thickness_lines.csv", LINES, key, [dict(
        ids, line=l["line"], x_um=_f(l["x_um"], 1), thickness_um=_f(l["thickness_um"]), note=l["note"])
        for l in res.lines])
    with open(f"{base}_histogram.csv", "w", newline="", encoding="utf-8") as f:
        f.write("grey_level,pixels\n" + "".join(f"{v},{int(c)}\n" for v, c in enumerate(prep.counts)))
    if images:
        rgb = render.class_overlay(prep, res.pore_off, res.oxide_off)
        render.add_scale_bar(render.decorate(rgb, prep, columns=params.columns, rows=params.rows,
                                             cells=res.cells), px).save(f"{base}_oxide.png")
        render.add_scale_bar(render.decorate(np.asarray(render.plain(prep)), prep, lines=res.lines,
                                             thickness=True), px).save(f"{base}_thickness.png")
        pt, dt, mt, wt = class_limits(prep.peak, res.pore_off, res.oxide_off)
        render.add_scale_bar(render.oxide_map(prep, pt, mt - 1), px).save(f"{base}_oxide_map.png")
        render.add_scale_bar(render.plain(prep), px).save(f"{base}_scalebar.png")
    return tab


def save_eds(out_dir, prep, cal, map_path, chosen):
    img = prep.image
    key = image_key(img)
    pt = prep.peak - 108
    with open(Path(out_dir) / f"{img.sample}_{img.stem}_eds_calibration.csv", "w", encoding="utf-8") as f:
        f.write("oxide_threshold_below_peak,oxide_area_%,r_EDS\n" + "".join(
            f"{o},{x:.2f},{r:.4f}\n" for o, x, r in zip(cal.offsets, cal.oxide_pct, cal.r)))
    write_rows(Path(out_dir) / "eds_calibrations.csv", EDS, key, [dict(
        key=key, sample=img.sample, image=img.title, eds_map=Path(map_path).name, matrix_peak=prep.peak,
        matrix_FWHM=_f(prep.fwhm), best_threshold_below_peak=cal.best, best_r=_f(cal.best_r, 3),
        plateau_from=cal.plateau[0], plateau_to=cal.plateau[1], chosen_threshold_below_peak=chosen,
        chosen_r=_f(cal.r_at(chosen), 3), oxide_grey_from=pt, oxide_grey_to=prep.peak - chosen - 1,
        **{"oxide_area_%_map_area": _f(float(cal.oxide_pct[abs(cal.offsets - chosen).argmin()]))})])
