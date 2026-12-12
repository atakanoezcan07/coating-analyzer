"""Zoomable image view with optional polygon drawing."""
import numpy as np
from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsPolygonItem, QGraphicsScene, QGraphicsView


def to_qimage(rgb):
    rgb = np.ascontiguousarray(rgb)
    if rgb.ndim == 2:
        h, w = rgb.shape
        img = QImage(rgb.data, w, h, w, QImage.Format_Grayscale8)
    else:
        h, w, _ = rgb.shape
        img = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888)
    return img.copy()


class ImageView(QGraphicsView):
    polygonFinished = Signal(list)
    filesDropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.item = QGraphicsPixmapItem()
        self.item.setTransformationMode(Qt.SmoothTransformation)
        self.scene().addItem(self.item)
        self.poly_item = QGraphicsPolygonItem()
        pen = QPen(QColor(0, 255, 0))
        pen.setCosmetic(True)
        pen.setWidth(2)
        self.poly_item.setPen(pen)
        self.poly_item.setBrush(QBrush(QColor(0, 255, 0, 40)))
        self.scene().addItem(self.poly_item)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setBackgroundBrush(QColor(40, 40, 40))
        self.setAcceptDrops(True)
        self.drawing = False
        self.points = []
        self._has_image = False

    def set_image(self, rgb, fit=False):
        self.item.setPixmap(QPixmap.fromImage(to_qimage(rgb)))
        self.scene().setSceneRect(self.item.boundingRect())
        if fit or not self._has_image:
            self.fit()
        self._has_image = True

    def clear(self):
        self.item.setPixmap(QPixmap())
        self._has_image = False
        self.clear_polygon()

    def fit(self):
        self.fitInView(self.item, Qt.KeepAspectRatio)

    def wheelEvent(self, e):
        f = 1.25 if e.angleDelta().y() > 0 else 0.8
        self.scale(f, f)

    # --- polygon drawing: click points, double-click to close, Esc to cancel
    def start_polygon(self):
        self.drawing = True
        self.points = []
        self.poly_item.setPolygon(QPolygonF())
        self.setDragMode(QGraphicsView.NoDrag)
        self.viewport().setCursor(Qt.CrossCursor)

    def clear_polygon(self):
        self.points = []
        self.poly_item.setPolygon(QPolygonF())

    def _stop(self):
        self.drawing = False
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.viewport().unsetCursor()

    def mousePressEvent(self, e):
        if self.drawing and e.button() == Qt.LeftButton:
            p = self.mapToScene(e.position().toPoint())
            self.points.append((p.x(), p.y()))
            self.poly_item.setPolygon(QPolygonF([QPointF(x, y) for x, y in self.points]))
            return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.drawing:
            self._stop()
            if len(self.points) >= 3:
                self.polygonFinished.emit(list(self.points))
            else:
                self.clear_polygon()
            return
        super().mouseDoubleClickEvent(e)

    def keyPressEvent(self, e):
        if self.drawing and e.key() == Qt.Key_Escape:
            self._stop()
            self.clear_polygon()
            return
        super().keyPressEvent(e)

    # --- drag and drop of files / folders
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.filesDropped.emit([u.toLocalFile() for u in e.mimeData().urls()])
