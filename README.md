# Coating Analyzer

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25165018.svg)](https://doi.org/10.5281/zenodo.25165018)

Desktop app for measuring **oxide content, porosity and thickness** of thermal-spray coatings from SEM backscattered-electron (BSE) cross-section images. Runs on Windows and macOS; no ImageJ/Fiji installation needed.

## Download

Get the latest version from the [Releases](../../releases) page:

- **Windows:** `CoatingAnalyzer-windows.zip`. Unzip it and run `CoatingAnalyzer.exe`.
- **macOS:** `CoatingAnalyzer-macos.zip`. Unzip it and move `CoatingAnalyzer.app` to Applications. The app is not signed, so the first time you need to right-click it and choose **Open**.

## Features

- **Automatic coating detection.** Finds the coating as a metal phase of the grey-level histogram. When the substrate is a second metal phase, it picks the one next to the mounting resin. You can also draw the region yourself.
- **Oxide and pore classes** set relative to the coating matrix peak, after Saaedi et al. (2008). A live preview updates as you move the thresholds.
- **Three ways to set the oxide threshold:** a fixed value, 2 × FWHM of the matrix peak, or an **EDS calibration**. The EDS calibration correlates the oxide fraction with an EDS oxygen map over a range of thresholds and shows the best match and its plateau.
- **Foreign-particle filter.** Smooth grit or substrate fragments inside the coating are excluded instead of being counted as oxide.
- **Thickness** measured along evenly spaced lines, with a warning when the coating reaches the image edge.
- **Local oxide content** in a grid of cells (mean ± SD).
- **Contrast normalisation** for images taken with different SEM brightness/contrast settings.
- **Batch analysis** of whole folders. One subfolder per sample.
- **Pixel size** read from the image metadata (Phenom TIFF) or from the file name (`2000x_...`). It can also be entered by hand.

## Output

For each image, in `<results>/<sample>/`: an oxide overlay, a thickness overlay, an oxide map and a scale-bar image (all PNG), plus the grey-level histogram (CSV).

Tables in `<results>/`:

| File | Content |
|---|---|
| `summary.csv` | one row per image: matrix peak, thresholds, pore/oxide area %, oxide range, cell mean ± SD, thickness statistics, excluded particles |
| `oxide_columns.csv` | one row per grid cell |
| `thickness_lines.csv` | one row per thickness line |
| `eds_calibrations.csv` | one row per EDS calibration |

Running an image again replaces its rows.

## Method

| Class | Grey level |
|---|---|
| Pore | < peak - 108 |
| Dark grey contrast (DGC, oxide) | peak - 108 ... midpoint |
| Medium grey contrast (MGC, oxide) | midpoint ... peak - oxide threshold (default 31) |
| Matrix | ... peak + 36 |
| White | > peak + 36 |

Oxide area % = (DGC + MGC) / all coating pixels (pores included) × 100. The coating edge (1.5 µm) is left out of the oxide measurement but included in the thickness.

The analysis is a port of the [Fiji macros](https://github.com/atakanoezcan07/sem-bse-oxide-analysis-fiji). On 79 SEM-BSE images it agrees with them within 0.01 percentage points of oxide area and 0.2 µm of thickness (`tests/compare_fiji.py`).

## Command line

```
coating-analyzer-cli images/ --out results --oxide 31          # or --oxide fwhm
coating-analyzer-cli --calibrate export/Mapping_1.tiff --out results
coating-analyzer-cli --normalize images/ normalised/ --substrate 195 --matrix 230
```

## Run from source

```
pip install -e .
coating-analyzer            # app
coating-analyzer-cli -h     # batch
python -m pytest tests/test_synthetic.py
```

Build the app with `build/build_windows.bat` (Windows) or `build/build_mac.sh` (macOS). Pushing a tag `v*` builds both on GitHub Actions and attaches them to the release.

## Citation

If you use Coating Analyzer in published work, please cite:

> Özcan, A. (2026). *Coating Analyzer* (Version 1.1.1) [Computer software]. Zenodo. https://doi.org/10.5281/zenodo.25165018

GitHub's **Cite this repository** button (from `CITATION.cff`) gives the same reference in APA and BibTeX format.

## Reference

J. Saaedi, T.W. Coyle, S. Mirdamadi, H. Arabi, J. Mostaghimi, *Phase formation in a Ni-50Cr HVOF coating*, Surface & Coatings Technology 202 (2008) 5804-5811. https://doi.org/10.1016/j.surfcoat.2008.05.056

## License

MIT
