"""Batch analysis from the command line.

    coating-analyzer-cli IMAGES_OR_FOLDERS... --out RESULTS [--method threshold|otsu]
                         [--oxide 31 | --oxide fwhm] [--pore 108] [--columns 10] [--rows 1]
                         [--lines 20] [--skip 50] [--coating auto|bright|dark] [--no-particles]
    coating-analyzer-cli --calibrate MAPPING_BSE.tiff --out RESULTS
    coating-analyzer-cli --normalize IN_DIR NORM_DIR [--substrate 195] [--matrix 230]
"""
import argparse
import sys
from pathlib import Path

from . import __version__, analysis, eds, export, imageio, multiotsu
from .normalize import normalize


def main(argv=None):
    ap = argparse.ArgumentParser(prog="coating-analyzer-cli", description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--out", default="Coating_results")
    ap.add_argument("--method", choices=["threshold", "otsu"], default="threshold")
    ap.add_argument("--oxide", default="31", help="grey levels below the matrix peak, or 'fwhm' (2 x FWHM)")
    ap.add_argument("--pore", type=int, default=108)
    ap.add_argument("--columns", type=int, default=10)
    ap.add_argument("--rows", type=int, default=1)
    ap.add_argument("--lines", type=int, default=20)
    ap.add_argument("--skip", type=float, default=50)
    ap.add_argument("--coating", choices=["auto", "bright", "dark"], default="auto")
    ap.add_argument("--no-particles", action="store_true", help="do not exclude foreign particles")
    ap.add_argument("--weighting", choices=["log", "linear"], default="log")
    ap.add_argument("--px", type=float, help="pixel size in um (default: metadata / file name)")
    ap.add_argument("-r", "--recursive", action="store_true")
    ap.add_argument("--no-images", action="store_true", help="tables only")
    ap.add_argument("--calibrate", metavar="MAPPING_BSE", help="EDS calibration with this mapping image")
    ap.add_argument("--normalize", nargs=2, metavar=("IN_DIR", "OUT_DIR"))
    ap.add_argument("--substrate", type=int, default=195)
    ap.add_argument("--matrix", type=int, default=230)
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)
    out = Path(a.out)

    if a.normalize:
        log = normalize(a.normalize[0], a.normalize[1], a.substrate, a.matrix)
        for r in log:
            print(f"{r['image']:40s} gap {r['gap']:5} gain {r['gain']:6}  clipped: {r['matrix_peak_clipped']}")
        return 0

    if a.calibrate:
        out.mkdir(parents=True, exist_ok=True)
        prep, em, cal = eds.calibrate(a.calibrate, None, a.coating, a.pore, a.px)
        export.save_eds(out, prep, cal, imageio.find_eds_oxygen_map(a.calibrate), cal.best)
        print(f"Best match: peak-{cal.best} (r = {cal.best_r:.3f}), plateau peak-{cal.plateau[0]}...{cal.plateau[1]}")
        return 0

    images = []
    for p in map(Path, a.paths):
        images += imageio.list_images(p, a.recursive) if p.is_dir() else [p]
    if not images:
        ap.error("no images given")
    out.mkdir(parents=True, exist_ok=True)
    for i, path in enumerate(images, 1):
        img = imageio.load(path, a.px)
        prep = analysis.prepare(img, a.coating, particles=not a.no_particles)
        if a.method == "otsu":
            r = multiotsu.measure(prep, a.weighting, a.columns, a.rows, a.skip)
            export.save_otsu(out, prep, r, a.columns, a.rows, images=not a.no_images)
            print(f"[{i}/{len(images)}] {img.sample}/{img.title}: t1 {r.t1}, t2 {r.t2}, oxide {r.oxide_pct:.2f} %")
            continue
        fwhm = a.oxide.lower() == "fwhm"
        p = analysis.Params(oxide=prep.auto_oxide if fwhm else int(a.oxide), pore=a.pore, columns=a.columns,
                            rows=a.rows, lines=a.lines, skip=a.skip, oxide_source="2xFWHM" if fwhm else "fixed")
        r = analysis.measure(prep, p)
        export.save_threshold(out, prep, r, p, images=not a.no_images)
        print(f"[{i}/{len(images)}] {img.sample}/{img.title}: oxide {r.oxide_pct:.2f} % (peak-{p.oxide}), "
              f"pores {r.pore_pct:.2f} %, thickness {r.thickness_mean:.1f} +/- {r.thickness_sd:.1f} um"
              + "".join(f"\n    {n}" for n in prep.notes))
    print(f"Results in {out.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
