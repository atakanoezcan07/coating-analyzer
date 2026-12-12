"""Open the main window, load an image, wait for the analysis and save screenshots."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication  # noqa: E402

from coating_analyzer.gui.main_window import MainWindow  # noqa: E402

img, out = Path(sys.argv[1]), Path(sys.argv[2])
app = QApplication(sys.argv)
w = MainWindow()
w.resize(1600, 950)
w.show()
w.add_paths([img])
t = time.time()
while (w.prep is None) and time.time() - t < 120:
    app.processEvents()
    time.sleep(0.05)
for _ in range(40):
    app.processEvents()
    time.sleep(0.05)
w.grab().save(str(out / "gui_oxide.png"))
w.view_mode.setCurrentIndex(1)
for _ in range(20):
    app.processEvents()
    time.sleep(0.05)
w.grab().save(str(out / "gui_thickness.png"))
w.method.setCurrentIndex(1)
t = time.time()
while w.otsu is None and time.time() - t < 60:
    app.processEvents()
    time.sleep(0.05)
w.view_mode.setCurrentIndex(0)
for _ in range(30):
    app.processEvents()
    time.sleep(0.05)
w.grab().save(str(out / "gui_otsu.png"))
print("prep", w.prep is not None, "otsu", w.otsu is not None)
w.settings.clear()
