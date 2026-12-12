"""Loading SEM images: 8-bit grey, data bar removed, pixel size from metadata or file name."""
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import tifffile
from PIL import Image

PX_1000X_UM = 0.13724        # Phenom XL pixel size at 1000x for 3840 px wide images
DATABARS = (135, 67)         # Phenom data bar heights (3840 / 1920 px wide images)
IMAGE_EXT = {".tif", ".tiff", ".png", ".jpg", ".jpeg", ".bmp"}
SKIP_WORDS = ("_oxide", "_thickness", "_scalebar", "_map", "_overlay", "_multiotsu", "Oxygen", "points)")


@dataclass
class SemImage:
    path: Path
    gray: np.ndarray                 # uint8, data bar removed
    px_um: float
    px_source: str
    meta: dict = field(default_factory=dict)

    @property
    def title(self):
        return self.path.name

    @property
    def stem(self):
        return self.path.stem

    @property
    def sample(self):
        return self.path.parent.name


def _to_gray(a):
    if a.ndim == 3:
        a = a[..., :3].astype(np.float64)
        if a.dtype != np.uint8 and a.max() > 255:
            a = a / a.max() * 255
        return np.floor(a.mean(axis=2) + 0.5).astype(np.uint8)       # ImageJ RGB -> 8-bit: (R+G+B)/3
    if a.dtype == np.uint8:
        return a
    a = a.astype(np.float64)
    lo, hi = float(a.min()), float(a.max())
    return np.zeros(a.shape, np.uint8) if hi <= lo else np.floor((a - lo) / (hi - lo) * 255 + 0.5).astype(np.uint8)


def _phenom_meta(path):
    try:
        with tifffile.TiffFile(path) as t:
            tag = t.pages[0].tags.get("FEI_TITAN")
            if tag is None:
                return {}
            xml = tag.value if isinstance(tag.value, str) else tag.value.decode("utf-8", "replace")
    except Exception:
        return {}
    meta = {}
    m = re.search(r'<pixelWidth unit="(\w+)">([\d.eE+-]+)<', xml)
    if m:
        f = {"nm": 1e-3, "um": 1.0, "m": 1e6}.get(m.group(1))
        if f:
            meta["px_um"] = float(m.group(2)) * f
    for key, pat in (("databar", r"<databarHeight>(\d+)<"), ("kV", r'<highVoltage unit="kV">(-?[\d.]+)<'),
                     ("instrument", r"<type>(\w+)</type>")):
        m = re.search(pat, xml)
        if m:
            meta[key] = m.group(1)
    return meta


def pixel_from_name(name):
    m = re.match(r"^(\d+)x_", name)
    if m:
        return PX_1000X_UM * 1000 / int(m.group(1))
    return None


def load(path, px_um=None):
    path = Path(path)
    try:
        with Image.open(path) as im:
            a = np.asarray(im)
    except Exception:
        a = tifffile.imread(path)
        if a.ndim == 3 and a.shape[0] in (3, 4) and a.shape[-1] not in (3, 4):
            a = np.moveaxis(a, 0, -1)
    g = _to_gray(a)
    meta = _phenom_meta(path) if path.suffix.lower() in (".tif", ".tiff") else {}
    h, w = g.shape
    bar = h - w * 9 // 16
    if bar in DATABARS or (meta.get("databar") and bar == int(meta["databar"])):
        g = g[:h - bar]
    if px_um:
        src = "given"
    elif "px_um" in meta:
        px_um, src = meta["px_um"], "metadata"
    elif pixel_from_name(path.name):
        px_um, src = pixel_from_name(path.name) * 3840 / w, "file name"
    else:
        px_um, src = PX_1000X_UM, "default (check!)"
    return SemImage(path, np.ascontiguousarray(g), float(px_um), src, meta)


def is_analysis_image(p):
    p = Path(p)
    return (p.suffix.lower() in IMAGE_EXT and not p.name.startswith(".")
            and not any(w in p.name for w in SKIP_WORDS))


def list_images(folder, recursive=False):
    folder = Path(folder)
    it = folder.rglob("*") if recursive else folder.iterdir()
    return sorted(p for p in it if p.is_file() and is_analysis_image(p) and "results" not in
                  [q.lower() for q in p.relative_to(folder).parts[:-1]])


def find_eds_oxygen_map(path):
    """Phenom export: <stem>_analysis_*_map/*_Oxygen_*.tif(f) next to the mapping BSE image."""
    path = Path(path)
    for d in sorted(path.parent.glob(path.stem + "_analysis*")):
        if d.is_dir():
            for f in sorted(d.iterdir()):
                if "_Oxygen_" in f.name and f.suffix.lower() in (".tif", ".tiff"):
                    return f
    return None
