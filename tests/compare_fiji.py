"""Compare the Python analysis with summary.csv written by the Fiji macro on the same images.

    python tests/compare_fiji.py FIJI_SUMMARY_CSV IMAGE_ROOT [IMAGE_ROOT ...] [--out report.csv]

Images are looked up as <IMAGE_ROOT>/<sample>/<image>. The pixel size and thresholds of the Fiji
row are used so that only the image analysis itself is compared.
"""
import argparse
import csv
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from coating_analyzer import analysis, imageio  # noqa: E402

FIELDS = [("coating_area_um2", "coating_area_um2", "rel"), ("pore_area_%", "pore_pct", "abs"),
          ("oxide_area_%", "oxide_pct", "abs"), ("oxide_area_%_cells_mean", "cells_mean", "abs"),
          ("thickness_um_mean", "thickness_mean", "abs"), ("particles_excluded", "n_particles", "abs")]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("summary")
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--out", default="fiji_comparison.csv")
    a = ap.parse_args()
    rows = list(csv.DictReader(open(a.summary, encoding="utf-8")))
    out = []
    for r in rows:
        path = next((Path(root) / r["sample"] / r["image"] for root in a.roots
                     if (Path(root) / r["sample"] / r["image"]).exists()), None)
        if path is None:
            print("missing", r["key"])
            continue
        t = time.time()
        img = imageio.load(path, float(r["pixel_um"]))
        prep = analysis.prepare(img)
        res = analysis.measure(prep, analysis.Params(oxide=int(r["oxide_threshold_below_peak"]),
                                                     pore=int(r["pore_threshold_below_peak"])))
        line = dict(key=r["key"], seconds=round(time.time() - t, 1), peak_fiji=r["matrix_peak"], peak_py=res.peak)
        for fk, pk, _ in FIELDS:
            line[fk + "_fiji"] = float(r[fk])
            line[fk + "_py"] = round(float(getattr(res, pk)), 3)
        out.append(line)
        print(f"{r['key']:55s} oxide {r['oxide_area_%']:>6} / {res.oxide_pct:6.2f}  "
              f"thick {r['thickness_um_mean']:>7} / {res.thickness_mean:7.2f}  "
              f"part {r['particles_excluded']} / {res.n_particles}", flush=True)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    print("\nimages:", len(out))
    for fk, _, kind in FIELDS:
        d = [abs(o[fk + "_py"] - o[fk + "_fiji"]) / (o[fk + "_fiji"] or 1) * (100 if kind == "rel" else 1)
             if kind == "rel" else abs(o[fk + "_py"] - o[fk + "_fiji"]) for o in out]
        d.sort()
        print(f"{fk:28s} median diff {d[len(d) // 2]:.3f}  95% {d[int(len(d) * 0.95)]:.3f}  max {d[-1]:.3f}"
              + ("  (% rel.)" if kind == "rel" else ""))


if __name__ == "__main__":
    main()
