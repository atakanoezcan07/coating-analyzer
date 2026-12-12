"""Main window of Coating Analyzer."""
import os
import subprocess
import sys
import traceback
from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6.QtCore import QLocale, QObject, QRunnable, QSettings, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QProgressDialog, QPushButton,
                               QScrollArea, QSlider, QSpinBox, QSplitter, QStyle, QToolBar, QVBoxLayout, QWidget)

from .. import __version__, analysis, eds, export, imageio, multiotsu, render
from ..normalize import normalize
from .image_view import ImageView

APP = "Coating Analyzer"


# ----------------------------------------------------------------------------- background work
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int, str)


class Task(QRunnable):
    live = set()                 # keep Python references until the signals are delivered

    def __init__(self, fn, *args, **kw):
        super().__init__()
        self.setAutoDelete(False)
        self.fn, self.args, self.kw = fn, args, kw
        self.signals = _Signals()
        self.cancelled = False
        Task.live.add(self)
        self.signals.done.connect(self._release)
        self.signals.failed.connect(self._release)

    def _release(self, *_):
        QTimer.singleShot(0, lambda: Task.live.discard(self))

    def run(self):
        try:
            r = self.fn(*self.args, **self.kw)
        except Exception as e:                                   # noqa: BLE001
            traceback.print_exc()
            self.signals.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.signals.done.emit(r)


def open_folder(path):
    path = str(path)
    if sys.platform == "win32":
        os.startfile(path)                                       # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


# ----------------------------------------------------------------------------- small widgets
class SliderSpin(QWidget):
    valueChanged = Signal(int)

    def __init__(self, lo, hi, value):
        super().__init__()
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(lo, hi)
        self.spin = QSpinBox()
        self.spin.setRange(lo, hi)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.slider.valueChanged.connect(self.spin.setValue)
        self.spin.valueChanged.connect(self.slider.setValue)
        self.spin.valueChanged.connect(self.valueChanged)
        self.setValue(value)

    def value(self):
        return self.spin.value()

    def setValue(self, v):
        self.spin.setValue(int(v))


class HistCanvas(FigureCanvasQTAgg):
    def __init__(self):
        self.fig = Figure(figsize=(3.2, 1.7), dpi=100, tight_layout=True)
        super().__init__(self.fig)
        self.ax = self.fig.add_subplot(111)

    def plot(self, counts, marks):
        ax = self.ax
        ax.clear()
        ax.fill_between(np.arange(256), np.log10(1 + np.asarray(counts, float)), color="0.45", step="mid")
        for x, c in marks:
            ax.axvline(x, color=c, lw=1.2)
        ax.set_xlim(0, 255)
        ax.set_xlabel("Grey level (coating)", fontsize=8)
        ax.set_ylabel("log10(1+n)", fontsize=8)
        ax.tick_params(labelsize=7)
        self.draw_idle()


class CalibrationDialog(QDialog):
    def __init__(self, parent, cal, map_name):
        super().__init__(parent)
        self.setWindowTitle("EDS calibration")
        self.cal = cal
        lay = QVBoxLayout(self)
        fig = Figure(figsize=(6, 3.4), dpi=100, tight_layout=True)
        canvas = FigureCanvasQTAgg(fig)
        ax = fig.add_subplot(111)
        ax.plot(cal.offsets, cal.r, "o-", ms=3, color="0.2")
        ax.axvspan(cal.plateau[0], cal.plateau[1], color="tab:green", alpha=0.15, label="within 0.005 of best r")
        self.vline = ax.axvline(cal.best, color="tab:red")
        ax.set_xlabel("Oxide threshold (grey levels below matrix peak)")
        ax.set_ylabel("Pearson r with EDS O map")
        ax.legend(loc="lower right", fontsize=8)
        self.canvas = canvas
        lay.addWidget(canvas)
        lay.addWidget(QLabel(f"Map: {map_name}<br>Best match: peak-{cal.best} (r = {cal.best_r:.3f}); "
                             f"plateau peak-{cal.plateau[0]} ... peak-{cal.plateau[1]}"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Accepted threshold: peak -"))
        self.spin = QSpinBox()
        self.spin.setRange(int(cal.offsets.min()), int(cal.offsets.max()))
        self.spin.setSingleStep(2)
        self.spin.setValue(cal.best)
        self.info = QLabel()
        row.addWidget(self.spin)
        row.addWidget(self.info, 1)
        lay.addLayout(row)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.spin.valueChanged.connect(self._moved)
        self._moved(cal.best)

    def _moved(self, v):
        self.vline.set_xdata([v, v])
        self.canvas.draw_idle()
        i = int(np.argmin(np.abs(self.cal.offsets - v)))
        self.info.setText(f"r = {self.cal.r[i]:.3f}, oxide {self.cal.oxide_pct[i]:.2f} % in the map area")


class NormalizeDialog(QDialog):
    def __init__(self, parent, start):
        super().__init__(parent)
        self.setWindowTitle("Normalise contrast")
        f = QFormLayout(self)
        f.addRow(QLabel("Stretches every image so that the substrate and the coating matrix peaks\n"
                        "land on the same grey levels. Input: a folder with one subfolder per sample."))
        self.src = QPushButton(start or "Choose…")
        self.dst = QPushButton("Choose…")
        self.src.clicked.connect(lambda: self._pick(self.src))
        self.dst.clicked.connect(lambda: self._pick(self.dst))
        self.sub = QSpinBox()
        self.sub.setRange(1, 254)
        self.sub.setValue(195)
        self.mat = QSpinBox()
        self.mat.setRange(2, 255)
        self.mat.setValue(230)
        f.addRow("Input folder", self.src)
        f.addRow("Output folder", self.dst)
        f.addRow("Substrate peak →", self.sub)
        f.addRow("Matrix peak →", self.mat)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _pick(self, btn):
        d = QFileDialog.getExistingDirectory(self, "Folder", btn.text() if Path(btn.text()).exists() else "")
        if d:
            btn.setText(d)


# ----------------------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP} {__version__}")
        self.resize(1500, 900)
        self.settings = QSettings("CoatingAnalyzer", "CoatingAnalyzer")
        self.pool = QThreadPool.globalInstance()
        self.paths, self.cache, self.polygons, self.px_given = [], {}, {}, {}
        self.current, self.prep, self.otsu, self.result = None, None, None, None
        self.ox_source = "Saaedi et al. 2008"
        self._busy = 0
        self._build()
        self.timer = QTimer(self, singleShot=True, interval=60)
        self.timer.timeout.connect(self.refresh)
        self._update_eds_label()

    # ---------------------------------------------------------------- layout
    def _build(self):
        st = self.style()
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
        self.addToolBar(tb)

        def act(text, icon, slot, key=None):
            a = QAction(st.standardIcon(icon), text, self)
            a.triggered.connect(slot)
            if key:
                a.setShortcut(QKeySequence(key))
            tb.addAction(a)
            return a
        act("Open images", QStyle.SP_DialogOpenButton, self.open_images, "Ctrl+O")
        act("Open folder", QStyle.SP_DirOpenIcon, self.open_folder, "Ctrl+Shift+O")
        tb.addSeparator()
        act("Save results", QStyle.SP_DialogSaveButton, self.save_current, "Ctrl+S")
        act("Analyse all", QStyle.SP_ArrowForward, self.analyse_all, "Ctrl+R")
        act("Results folder", QStyle.SP_DirLinkIcon, self.choose_out)
        tb.addSeparator()
        act("EDS calibration", QStyle.SP_FileDialogDetailedView, self.calibrate_eds)
        act("Normalise contrast", QStyle.SP_BrowserReload, self.normalize_dialog)
        tb.addSeparator()
        act("About", QStyle.SP_MessageBoxInformation, self.about)

        # left: image list
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.select_row)
        self.list.setMinimumWidth(220)

        # centre: view
        centre = QWidget()
        cl = QVBoxLayout(centre)
        cl.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Oxide / pores", "Thickness", "Oxide map", "Original"])
        self.view_mode.currentIndexChanged.connect(self.schedule)
        fit = QPushButton("Fit")
        fit.clicked.connect(lambda: self.view.fit())
        self.view_info = QLabel()
        bar.addWidget(QLabel("Show"))
        bar.addWidget(self.view_mode)
        bar.addWidget(fit)
        bar.addWidget(self.view_info, 1)
        cl.addLayout(bar)
        self.view = ImageView()
        self.view.polygonFinished.connect(self.polygon_done)
        self.view.filesDropped.connect(self.add_paths)
        cl.addWidget(self.view, 1)

        # right: settings and results
        side = QWidget()
        sl = QVBoxLayout(side)

        g = QGroupBox("Method")
        f = QFormLayout(g)
        self.method = QComboBox()
        self.method.addItems(["Thresholds (matrix peak offsets)", "Multi-Otsu (automatic)"])
        self.method.currentIndexChanged.connect(self.method_changed)
        f.addRow(self.method)
        sl.addWidget(g)

        g = QGroupBox("Image")
        f = QFormLayout(g)
        self.px = QDoubleSpinBox()
        self.px.setDecimals(5)
        self.px.setRange(0.00001, 100)
        self.px.setSuffix(" µm")
        self.px.editingFinished.connect(self.px_changed)
        self.px_src = QLabel()
        f.addRow("Pixel size", self.px)
        f.addRow("", self.px_src)
        self.phase = QComboBox()
        self.phase.addItems(["Automatic (next to resin)", "Brighter metal phase", "Darker metal phase"])
        self.phase.currentIndexChanged.connect(self.reprepare)
        f.addRow("Coating", self.phase)
        self.particles = QCheckBox("Exclude foreign particles")
        self.particles.setChecked(True)
        self.particles.toggled.connect(self.reprepare)
        f.addRow(self.particles)
        row = QHBoxLayout()
        b1 = QPushButton("Draw region")
        b1.setToolTip("Click the corners of the coating, double-click to finish, Esc to cancel")
        b1.clicked.connect(self.draw_region)
        b2 = QPushButton("Automatic")
        b2.clicked.connect(self.reset_region)
        row.addWidget(b1)
        row.addWidget(b2)
        f.addRow(row)
        sl.addWidget(g)

        self.thr_group = QGroupBox("Thresholds (grey levels below matrix peak)")
        f = QFormLayout(self.thr_group)
        self.oxide = SliderSpin(3, 80, int(self.settings.value("oxide", 31)))
        self.oxide.valueChanged.connect(self.oxide_moved)
        self.pore = SliderSpin(40, 200, int(self.settings.value("pore", 108)))
        self.pore.valueChanged.connect(self.schedule)
        f.addRow("Oxide", self.oxide)
        row = QHBoxLayout()
        for text, slot in (("Saaedi (31)", self.use_saaedi), ("2×FWHM", self.use_fwhm), ("EDS", self.use_eds)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        f.addRow("Start from", row)
        self.eds_label = QLabel()
        self.eds_label.setWordWrap(True)
        f.addRow(self.eds_label)
        f.addRow("Pores", self.pore)
        sl.addWidget(self.thr_group)

        self.otsu_group = QGroupBox("Multi-Otsu")
        f = QFormLayout(self.otsu_group)
        self.weighting = QComboBox()
        self.weighting.addItems(["log", "linear"])
        self.weighting.currentIndexChanged.connect(self.run_otsu)
        f.addRow("Histogram weighting", self.weighting)
        self.otsu_group.hide()
        sl.addWidget(self.otsu_group)

        g = QGroupBox("Grid and thickness")
        f = QFormLayout(g)
        self.cols = QSpinBox()
        self.cols.setRange(1, 40)
        self.cols.setValue(10)
        self.rows = QSpinBox()
        self.rows.setRange(1, 10)
        self.rows.setValue(1)
        self.skip = QSpinBox()
        self.skip.setRange(0, 100)
        self.skip.setValue(50)
        self.skip.setSuffix(" % of fullest cell")
        self.lines = QSpinBox()
        self.lines.setRange(1, 200)
        self.lines.setValue(20)
        for w in (self.cols, self.rows, self.skip, self.lines):
            w.valueChanged.connect(self.grid_changed)
        f.addRow("Columns", self.cols)
        f.addRow("Rows", self.rows)
        f.addRow("Skip cells below", self.skip)
        f.addRow("Thickness lines", self.lines)
        sl.addWidget(g)

        g = QGroupBox("Results")
        v = QVBoxLayout(g)
        self.res_label = QLabel("Open an SEM-BSE image (or drop files here).")
        self.res_label.setWordWrap(True)
        self.res_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.res_label)
        self.hist = HistCanvas()
        self.hist.setMinimumHeight(160)
        v.addWidget(self.hist)
        sl.addWidget(g)
        sl.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidget(side)
        scroll.setWidgetResizable(True)
        scroll.setMinimumWidth(380)

        split = QSplitter()
        split.addWidget(self.list)
        split.addWidget(centre)
        split.addWidget(scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 900, 400])
        self.setCentralWidget(split)
        self.status = self.statusBar()
        self.out_label = QLabel()
        self.status.addPermanentWidget(self.out_label)
        self._show_out()

    # ---------------------------------------------------------------- files
    def open_images(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Open SEM images", self.settings.value("last_dir", ""),
                                                "Images (*.tif *.tiff *.png *.jpg *.jpeg *.bmp)")
        if files:
            self.add_paths(files)

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Folder with images (subfolders = samples)",
                                             self.settings.value("last_dir", ""))
        if d:
            self.add_paths([d])

    def add_paths(self, paths):
        new = []
        for p in map(Path, paths):
            if p.is_dir():
                new += imageio.list_images(p) or imageio.list_images(p, recursive=True)
            elif imageio.is_analysis_image(p):
                new.append(p)
        new = [p for p in new if p not in self.paths]
        if not new:
            return
        self.settings.setValue("last_dir", str(new[0].parent))
        if not self.settings.value("out_dir"):
            self.settings.setValue("out_dir", str(new[0].parent.parent / "Coating_results"))
            self._show_out()
        for p in new:
            self.paths.append(p)
            it = QListWidgetItem(f"{p.parent.name} / {p.name}")
            it.setToolTip(str(p))
            self.list.addItem(it)
        if self.list.currentRow() < 0:
            self.list.setCurrentRow(len(self.paths) - len(new))

    def choose_out(self):
        d = QFileDialog.getExistingDirectory(self, "Results folder", self.settings.value("out_dir", ""))
        if d:
            self.settings.setValue("out_dir", d)
            self._show_out()

    def out_dir(self):
        d = Path(self.settings.value("out_dir") or Path.home() / "Coating_results")
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _show_out(self):
        self.out_label.setText(f"Results: {self.settings.value('out_dir') or '(not set)'}")

    # ---------------------------------------------------------------- image selection / preparation
    def phase_key(self):
        return ["auto", "bright", "dark"][self.phase.currentIndex()]

    def cache_key(self, path):
        poly = self.polygons.get(path)
        return (path, self.phase_key(), self.particles.isChecked(), self.px_given.get(path),
                tuple(poly) if poly else None)

    def select_row(self, row):
        if row < 0 or row >= len(self.paths):
            return
        self.current = self.paths[row]
        self.view.clear_polygon()
        self.reprepare()

    def reprepare(self, *_):
        if self.current is None:
            return
        key = self.cache_key(self.current)
        if key in self.cache:
            self._prepared(key, self.cache[key])
            return
        path = self.current
        try:
            img = imageio.load(path, self.px_given.get(path))
        except Exception as e:                                   # noqa: BLE001
            QMessageBox.warning(self, APP, f"Cannot open {path.name}:\n{e}")
            return
        self.prep = None
        self.view.set_image(img.gray, fit=True)
        self._set_px(img)
        self.res_label.setText("Finding the coating…")
        self._busy_on()
        poly = self.polygons.get(path)
        t = Task(analysis.prepare, img, self.phase_key(), poly, poly is None, self.particles.isChecked())
        t.signals.done.connect(lambda prep, key=key: self._prepared(key, prep))
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _prepared(self, key, prep):
        self._busy_off()
        self.cache[key] = prep
        if key != self.cache_key(self.current):
            return
        first = self.prep is None or self.prep.image.path != prep.image.path
        self.prep = prep
        self._set_px(prep.image)
        if self.method.currentIndex() == 1:
            self.run_otsu()
        else:
            self.refresh(fit=first)

    def _set_px(self, img):
        self.px.blockSignals(True)
        self.px.setValue(img.px_um)
        self.px.blockSignals(False)
        self.px_src.setText(f"<small>from {img.px_source}</small>")

    def px_changed(self):
        if self.current is None:
            return
        v = round(self.px.value(), 6)
        cur = self.prep.image.px_um if self.prep else None
        if cur is None or abs(v - cur) > 1e-7:
            self.px_given[self.current] = v
            self.reprepare()

    def draw_region(self):
        if self.prep is None:
            return
        self.view_mode.setCurrentIndex(3)
        self.view.start_polygon()
        self.status.showMessage("Click the corners of the coating; double-click to finish, Esc to cancel.", 8000)

    def polygon_done(self, pts):
        self.polygons[self.current] = [(round(x, 1), round(y, 1)) for x, y in pts]
        self.view.clear_polygon()
        self.view_mode.setCurrentIndex(0)
        self.reprepare()

    def reset_region(self):
        if self.current in self.polygons:
            del self.polygons[self.current]
            self.reprepare()

    # ---------------------------------------------------------------- thresholds
    def params(self):
        return analysis.Params(oxide=self.oxide.value(), pore=max(self.pore.value(), self.oxide.value() + 2),
                               columns=self.cols.value(), rows=self.rows.value(), lines=self.lines.value(),
                               skip=self.skip.value(), oxide_source=self.ox_source)

    def oxide_moved(self, v):
        self.ox_source = "manual"
        self.schedule()

    def _set_oxide(self, v, source):
        self.oxide.blockSignals(True)
        self.oxide.setValue(v)
        self.oxide.blockSignals(False)
        self.ox_source = source
        self.schedule()

    def use_saaedi(self):
        self._set_oxide(31, "Saaedi et al. 2008")

    def use_fwhm(self):
        if self.prep:
            self._set_oxide(self.prep.auto_oxide, "2xFWHM")

    def eds_cal(self):
        v = self.settings.value("eds_threshold")
        return (int(v), self.settings.value("eds_r", ""), self.settings.value("eds_image", "")) if v else None

    def use_eds(self):
        c = self.eds_cal()
        if not c:
            QMessageBox.information(self, APP, "No EDS calibration yet. Use 'EDS calibration' in the toolbar\n"
                                               "with the BSE image of an EDS mapping.")
            return
        self._set_oxide(c[0], f"EDS calibration {c[2]} (r={c[1]})")

    def _update_eds_label(self):
        c = self.eds_cal()
        self.eds_label.setText(f"<small>EDS calibration: peak-{c[0]} (r = {c[1]}, {c[2]})</small>" if c
                               else "<small>No EDS calibration saved.</small>")

    def method_changed(self, i):
        self.thr_group.setVisible(i == 0)
        self.otsu_group.setVisible(i == 1)
        if i == 1:
            self.run_otsu()
        else:
            self.schedule()

    def grid_changed(self):
        if self.method.currentIndex() == 1:
            self.run_otsu()
        else:
            self.schedule()

    def schedule(self, *_):
        if self.method.currentIndex() == 1 and self.sender() is not self.view_mode:
            return
        self.timer.start()

    # ---------------------------------------------------------------- preview
    def refresh(self, fit=False):
        prep = self.prep
        if prep is None:
            return
        px = prep.image.px_um
        mode = self.view_mode.currentIndex()
        if self.method.currentIndex() == 1:
            r = self.otsu
            if r is None:
                return
            if mode == 0:
                rgb = np.asarray(render.decorate(render.otsu_overlay(prep, r.t1, r.t2, r.white), prep,
                                                 self.cols.value(), self.rows.value(), cells=r.cells))
            elif mode == 2:
                rgb = np.asarray(render.oxide_map(prep, r.t1, r.t2 - 1))
            else:
                rgb = prep.image.gray
            self.view.set_image(rgb, fit=fit)
            return
        p = self.params()
        res = analysis.measure(prep, p)
        self.result = res
        if mode == 0:
            rgb = np.asarray(render.decorate(render.class_overlay(prep, p.pore, p.oxide), prep,
                                             p.columns, p.rows, cells=res.cells))
        elif mode == 1:
            rgb = np.asarray(render.decorate(np.repeat(prep.image.gray[..., None], 3, 2), prep,
                                             lines=res.lines, thickness=True))
        elif mode == 2:
            pt, dt, mt, wt = analysis.class_limits(prep.peak, p.pore, p.oxide)
            rgb = np.asarray(render.oxide_map(prep, pt, mt - 1))
        else:
            rgb = prep.image.gray
        self.view.set_image(rgb, fit=fit)
        pt, dt, mt, wt = analysis.class_limits(prep.peak, p.pore, p.oxide)
        self.hist.plot(prep.counts, [(pt, "#0078ff"), (mt, "#ff9600"), (wt, "#00dcdc"), (prep.peak, "0.1")])
        notes = list(prep.notes)
        if res.edge_lines:
            notes.append(f"Thickness not valid on {res.edge_lines} of {len(res.lines)} lines "
                         "(coating reaches the image edge).")
        self.res_label.setText(
            f"<b>{prep.image.sample} / {prep.image.title}</b><br>"
            f"Matrix peak {prep.peak}, FWHM {prep.fwhm:.1f} (2×FWHM = {prep.auto_oxide})<br>"
            f"Oxide grey {pt}–{mt - 1}, pores &lt; {pt} &nbsp; <small>[{self.ox_source}]</small><br>"
            f"<span style='font-size:15px'><b>Oxide {res.oxide_pct:.2f} %</b></span> "
            f"(±10 grey: {res.oxide_pct_min:.2f}–{res.oxide_pct_max:.2f})<br>"
            f"Pores {res.pore_pct:.2f} % &nbsp; Cells ({len(res.cells)}): {res.cells_mean:.2f} ± {res.cells_sd:.2f} %<br>"
            f"<b>Thickness {res.thickness_mean:.1f} ± {res.thickness_sd:.1f} µm</b> "
            f"({len(res.lines)} lines, {res.thickness_min:.1f}–{res.thickness_max:.1f})<br>"
            f"Coating area {res.coating_area_um2:,.0f} µm² &nbsp; Particles excluded: {res.n_particles} "
            f"({res.particle_area_um2:.1f} µm²)"
            + "".join(f"<br><span style='color:#b36b00'>⚠ {n}</span>" for n in notes))
        self.view_info.setText(f"  {prep.image.gray.shape[1]}×{prep.image.gray.shape[0]} px, {px:.5f} µm/px")

    def run_otsu(self, *_):
        prep = self.prep
        if prep is None or self.method.currentIndex() != 1:
            return
        self._busy_on()
        t = Task(multiotsu.measure, prep, self.weighting.currentText(), self.cols.value(), self.rows.value(),
                 self.skip.value())
        t.signals.done.connect(lambda r, prep=prep: self._otsu_done(prep, r))
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _otsu_done(self, prep, r):
        self._busy_off()
        if prep is not self.prep:
            return
        self.otsu = r
        self.refresh()
        self.hist.plot(prep.counts, [(r.t1, "#0078ff"), (r.t2, "#ff9600"), (r.white, "#00dcdc")])
        self.res_label.setText(
            f"<b>{prep.image.sample} / {prep.image.title}</b><br>"
            f"Matrix peak {r.peak}; Otsu t1 = {r.t1} (pore|oxide), t2 = {r.t2} (oxide|matrix), white ≥ {r.white}<br>"
            f"= peak-{r.peak - r.t1} / peak-{r.peak - r.t2}<br>"
            f"<span style='font-size:15px'><b>Oxide {r.oxide_pct:.2f} %</b></span> "
            f"(±5 grey: {r.oxide_pct_thr_min:.2f}–{r.oxide_pct_thr_max:.2f}; 1 px edge: "
            f"{r.oxide_pct_erode:.2f}–{r.oxide_pct_dilate:.2f})<br>"
            f"Pores {r.pore_pct:.2f} % &nbsp; White {r.white_pct:.2f} % &nbsp; Saturated {r.saturated_pct:.2f} %<br>"
            f"Cells ({len(r.cells)}): {r.cells_mean:.2f} ± {r.cells_sd:.2f} %"
            + "".join(f"<br><span style='color:#b36b00'>⚠ {n}</span>" for n in prep.notes))

    # ---------------------------------------------------------------- saving
    def save_current(self):
        if self.prep is None:
            return
        out = self.out_dir()
        try:
            if self.method.currentIndex() == 1:
                if self.otsu is None:
                    return
                export.save_otsu(out, self.prep, self.otsu, self.cols.value(), self.rows.value())
            else:
                p = self.params()
                export.save_threshold(out, self.prep, analysis.measure(self.prep, p), p)
                self.settings.setValue("oxide", p.oxide)
                self.settings.setValue("pore", p.pore)
        except Exception as e:                                   # noqa: BLE001
            QMessageBox.warning(self, APP, f"Saving failed:\n{e}")
            return
        it = self.list.item(self.paths.index(self.current))
        it.setIcon(self.style().standardIcon(QStyle.SP_DialogApplyButton))
        self.status.showMessage(f"Saved {self.prep.image.title} → {out}", 6000)

    def analyse_all(self):
        if not self.paths:
            return
        otsu = self.method.currentIndex() == 1
        mode = 0
        if not otsu:
            box = QMessageBox(self)
            box.setWindowTitle("Analyse all images")
            box.setText(f"Analyse {len(self.paths)} images and save the results.\nOxide threshold for every image:")
            b_same = box.addButton(f"This value (peak-{self.oxide.value()})", QMessageBox.AcceptRole)
            b_fwhm = box.addButton("2×FWHM of each image", QMessageBox.AcceptRole)
            box.addButton(QMessageBox.Cancel)
            box.exec()
            if box.clickedButton() not in (b_same, b_fwhm):
                return
            mode = 0 if box.clickedButton() is b_same else 1
        params = self.params()
        cfg = dict(phase=self.phase_key(), particles=self.particles.isChecked(), weighting=self.weighting.currentText(),
                   cols=self.cols.value(), rows=self.rows.value(), skip=self.skip.value())
        out = self.out_dir()
        paths = list(self.paths)
        polys, pxs = dict(self.polygons), dict(self.px_given)
        dlg = QProgressDialog("Analysing…", "Cancel", 0, len(paths), self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        task = Task(lambda: None)

        def work():
            done, errors = 0, []
            for i, path in enumerate(paths):
                if task.cancelled:
                    break
                task.signals.progress.emit(i, len(paths), path.name)
                try:
                    img = imageio.load(path, pxs.get(path))
                    poly = polys.get(path)
                    prep = analysis.prepare(img, cfg["phase"], poly, poly is None, cfg["particles"])
                    if otsu:
                        r = multiotsu.measure(prep, cfg["weighting"], cfg["cols"], cfg["rows"], cfg["skip"])
                        export.save_otsu(out, prep, r, cfg["cols"], cfg["rows"])
                    else:
                        p = analysis.Params(**{**params.__dict__})
                        if mode == 1:
                            p.oxide, p.oxide_source = prep.auto_oxide, "2xFWHM"
                        export.save_threshold(out, prep, analysis.measure(prep, p), p)
                    done += 1
                except Exception as e:                           # noqa: BLE001
                    errors.append(f"{path.name}: {e}")
            return done, errors
        task.fn = work
        task.signals.progress.connect(lambda i, n, name: (dlg.setValue(i), dlg.setLabelText(f"{i + 1}/{n}  {name}")))
        dlg.canceled.connect(lambda: setattr(task, "cancelled", True))

        def finished(r):
            dlg.setValue(len(paths))
            self._busy_off()
            done, errors = r
            msg = f"{done} of {len(paths)} images saved in\n{out}"
            if errors:
                msg += "\n\nErrors:\n" + "\n".join(errors[:10])
            if QMessageBox.question(self, APP, msg + "\n\nOpen the results folder?") == QMessageBox.Yes:
                open_folder(out)
        task.signals.done.connect(finished)
        task.signals.failed.connect(self._failed)
        self._busy_on()
        self.pool.start(task)

    # ---------------------------------------------------------------- EDS calibration
    def calibrate_eds(self):
        path = self.current if self.current and imageio.find_eds_oxygen_map(self.current) else None
        if path is None:
            f, _ = QFileDialog.getOpenFileName(
                self, "BSE image of an EDS mapping (not the coloured map)", self.settings.value("last_dir", ""),
                "Images (*.tif *.tiff)")
            if not f:
                return
            path = Path(f)
        map_path = imageio.find_eds_oxygen_map(path)
        if map_path is None:
            f, _ = QFileDialog.getOpenFileName(self, "EDS oxygen map (… _Oxygen_(… points).tiff)",
                                               str(path.parent), "TIFF (*.tif *.tiff)")
            if not f:
                return
            map_path = Path(f)
        self._busy_on()
        self.status.showMessage("EDS calibration…")
        t = Task(eds.calibrate, path, map_path, self.phase_key(), self.pore.value(), self.px_given.get(path))
        t.signals.done.connect(lambda r, mp=map_path: self._calibrated(r, mp))
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _calibrated(self, r, map_path):
        self._busy_off()
        self.status.clearMessage()
        prep, em, cal = r
        dlg = CalibrationDialog(self, cal, map_path.name)
        if dlg.exec() != QDialog.Accepted:
            return
        chosen = dlg.spin.value()
        name = f"{prep.image.sample}/{prep.image.title}"
        self.settings.setValue("eds_threshold", chosen)
        self.settings.setValue("eds_r", f"{cal.r_at(chosen):.3f}")
        self.settings.setValue("eds_image", name)
        try:
            export.save_eds(self.out_dir(), prep, cal, map_path, chosen)
        except Exception as e:                                   # noqa: BLE001
            QMessageBox.warning(self, APP, f"Could not save the calibration table:\n{e}")
        self._update_eds_label()
        self.method.setCurrentIndex(0)
        self.use_eds()

    # ---------------------------------------------------------------- normalisation
    def normalize_dialog(self):
        start = str(self.current.parent.parent) if self.current else ""
        dlg = NormalizeDialog(self, start)
        if dlg.exec() != QDialog.Accepted:
            return
        src, dst = Path(dlg.src.text()), Path(dlg.dst.text())
        if not src.is_dir() or not dlg.dst.text() or dlg.dst.text() == "Choose…":
            QMessageBox.warning(self, APP, "Choose an input and an output folder.")
            return
        self._busy_on()
        t = Task(normalize, src, dst, dlg.sub.value(), dlg.mat.value())
        t.signals.done.connect(lambda log: self._normalized(dst, log))
        t.signals.failed.connect(self._failed)
        self.pool.start(t)

    def _normalized(self, dst, log):
        self._busy_off()
        clipped = sum(1 for r in log if r["matrix_peak_clipped"] != "no")
        msg = f"{len(log)} images written to\n{dst}"
        if clipped:
            msg += f"\n\n{clipped} overexposed images: contrast estimated, results unreliable."
        if QMessageBox.question(self, APP, msg + "\n\nOpen the normalised images now?") == QMessageBox.Yes:
            self.add_paths([dst])

    # ---------------------------------------------------------------- misc
    def _busy_on(self):
        self._busy += 1
        QApplication.setOverrideCursor(Qt.BusyCursor)

    def _busy_off(self):
        if self._busy > 0:
            self._busy -= 1
            QApplication.restoreOverrideCursor()

    def _failed(self, msg):
        self._busy_off()
        QMessageBox.warning(self, APP, msg)

    def about(self):
        QMessageBox.about(self, APP, f"<b>{APP} {__version__}</b><br>Oxide content, porosity and thickness of "
                                     "thermal-spray coatings from SEM-BSE images.<br><br>Thresholds after "
                                     "J. Saaedi et al., Surf. Coat. Technol. 202 (2008) 5804-5811.<br>"
                                     "MIT License")


def main():
    QLocale.setDefault(QLocale(QLocale.English, QLocale.UnitedStates))
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    icon = Path(__file__).resolve().parent.parent / "assets" / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        w.add_paths(sys.argv[1:])
    shot = os.environ.get("COATING_ANALYZER_SELFTEST")       # save a window screenshot when ready, then quit
    if shot:
        def check():
            if w.prep is not None and w._busy == 0:
                w.grab().save(shot)
                app.quit()
            else:
                QTimer.singleShot(500, check)
        QTimer.singleShot(1000, check)
    sys.exit(app.exec())
