# PyInstaller spec: Windows (folder with CoatingAnalyzer.exe) and macOS (CoatingAnalyzer.app)
import sys

block_cipher = None
icon = "coating_analyzer/assets/icon.ico" if sys.platform == "win32" else "coating_analyzer/assets/icon.png"

a = Analysis(
    ["run_app.py"],
    datas=[("coating_analyzer/assets", "coating_analyzer/assets")],
    hiddenimports=["skimage.filters.rank", "matplotlib.backends.backend_qtagg"],
    excludes=["tkinter", "PyQt5", "PyQt6", "IPython", "pandas", "pytest", "notebook", "sphinx",
              "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.Qt3DCore", "PySide6.QtQuick",
              "PySide6.QtQml", "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization"],
    noarchive=False,
)
# Qt parts a widgets app does not need (software OpenGL, QML/Quick, PDF, translations)
DROP = ("opengl32sw", "Qt6Quick", "Qt6Qml", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6OpenGL.", "QtQuick", "QtQml",
        "PySide6/translations", "PySide6\\translations", "qmltooling", "virtualkeyboard")
a.binaries = [b for b in a.binaries if not any(d in b[0] for d in DROP)]
a.datas = [d for d in a.datas if not any(x in d[0] for x in DROP)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="CoatingAnalyzer", console=False, icon=icon,
          upx=False)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, name="CoatingAnalyzer", upx=False)
if sys.platform == "darwin":
    app = BUNDLE(coll, name="CoatingAnalyzer.app", icon=icon, bundle_identifier="io.github.atakanoezcan07.coatinganalyzer",
                 info_plist={"CFBundleShortVersionString": "1.0.0", "NSHighResolutionCapable": True,
                             "CFBundleDisplayName": "Coating Analyzer"})
