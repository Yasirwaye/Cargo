"""The parcel picture: a cardboard box drawn from its real length, width and height. It grows and shrinks as the numbers change; a right click offers ready-made box sizes."""
import math

from PySide6.QtCore import QPointF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QMenu, QWidget

from ui.styles.theme_engine import Palette

# name, length, width, height in cm
BOX_SIZES = (("Envelope / flat pack", 35, 25, 3), ("Small box", 30, 20, 15), ("Medium box", 40, 30, 25), ("Large box", 60, 40, 40), ("Extra large box", 80, 50, 50),
             ("Tall box", 40, 30, 70), ("Suitcase", 70, 45, 30), ("Carton (big)", 100, 60, 60))
DEFAULT = (40.0, 30.0, 25.0)                     # shown, faded, while nothing is typed yet
COS, SIN = math.cos(math.radians(30)), math.sin(math.radians(30))


def corners(length: float, width: float, height: float, scale: float) -> dict:
    """The eight corners of the box in screen units, with (0, 0) at the front bottom corner."""
    l, w, h = length * scale, width * scale, height * scale
    def p(a, b, c):                                   # a along the length (up-left), b along the width (up-right), c up
        return QPointF(-COS * l * a + COS * w * b, -SIN * l * a - SIN * w * b - h * c)
    return {(a, b, c): p(a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)}


class BoxWidget(QWidget):
    size_picked = Signal(float, float, float)

    def __init__(self):
        super().__init__()
        self.dims = (0.0, 0.0, 0.0)
        self.setMinimumSize(420, 250)
        self.setToolTip("Right-click the box to choose a size. Or type the length, width and height below: the box follows.")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.DefaultContextMenu)

    def set_dims(self, length: float, width: float, height: float) -> None:
        self.dims = (float(length), float(width), float(height))
        self.update()

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        menu.addSection("Choose a box size")
        for name, l, w, h in BOX_SIZES:
            action = menu.addAction(f"{name}      {l} x {w} x {h} cm")
            action.setCheckable(True)
            action.setChecked((l, w, h) == self.dims)
            action.triggered.connect(lambda _=False, a=(l, w, h): self.size_picked.emit(*a))
        chosen = menu.exec(event.globalPos())
        event.accept()
        return chosen

    def paintEvent(self, _) -> None:
        empty = not all(self.dims)
        l, w, h = DEFAULT if empty else self.dims
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        big = max(l, w, h)
        scale = min(2.4, 150 / big)                                        # a 10 cm box looks small, a 100 cm box fills the picture
        c = corners(l, w, h, scale)
        xs, ys = [q.x() for q in c.values()], [q.y() for q in c.values()]
        left, right, top, bottom = min(xs), max(xs), min(ys), max(ys)
        margin_x, margin_y = 70, 34                                        # room for the arrows and letters
        ox = (self.width() - (right - left)) / 2 - left
        oy = (self.height() - (bottom - top)) / 2 - top - 6
        p.translate(ox, oy)
        p.setOpacity(0.35 if empty else 1.0)

        def face(points, colour):
            p.setPen(QPen(QColor(0, 0, 0, 40), 1))
            p.setBrush(QColor(colour))
            p.drawPolygon(QPolygonF([c[k] for k in points]))
        face([(0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)], "#A67C3D")      # the left face (length)
        face([(0, 0, 0), (0, 1, 0), (0, 1, 1), (0, 0, 1)], "#7A5428")      # the right face (width)
        face([(0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)], "#D4A25E")      # the lid
        # the tape across the lid and a little way down the left face
        def on_top(u, v):
            return c[(0, 0, 1)] + (c[(1, 0, 1)] - c[(0, 0, 1)]) * u + (c[(0, 1, 1)] - c[(0, 0, 1)]) * v
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#F5EFE6"))
        p.drawPolygon(QPolygonF([on_top(0.42, 0), on_top(0.62, 0), on_top(0.62, 1), on_top(0.42, 1)]))
        p.setBrush(QColor("#C9B8A6"))
        drop = QPointF(0, 0.22 * h * scale)
        p.drawPolygon(QPolygonF([on_top(0.42, 0), on_top(0.62, 0), on_top(0.62, 0) + drop, on_top(0.42, 0) + drop]))
        p.setOpacity(1.0)
        # dashed measuring arrows with their letters
        pen = QPen(QColor(Palette.BORDER_LIGHT), 1.3, Qt.PenStyle.DashLine)
        p.setPen(pen)
        font = QFont(self.font())
        font.setPointSize(13)
        p.setFont(font)
        gap = 26
        x = c[(0, 1, 0)].x() + gap                                         # height: to the right of the box
        p.drawLine(QPointF(x, c[(0, 1, 0)].y() - 2), QPointF(x, c[(0, 1, 1)].y() + 2))
        p.setPen(QColor(Palette.TEXT_PRIMARY))
        p.drawText(QPointF(x + 16, (c[(0, 1, 0)].y() + c[(0, 1, 1)].y()) / 2 + 6), "H")
        p.setPen(pen)
        off = QPointF(-SIN * gap * 0.6, gap * 0.6)                         # length: below the left bottom edge
        a, b = c[(0, 0, 0)] + QPointF(-14, 14), c[(1, 0, 0)] + QPointF(-14, 14)
        p.drawLine(a, b)
        p.setPen(QColor(Palette.TEXT_PRIMARY))
        p.drawText((a + b) / 2 + QPointF(-22, 24), "L")
        p.setPen(pen)
        a, b = c[(0, 0, 0)] + QPointF(14, 14), c[(0, 1, 0)] + QPointF(14, 14)
        p.drawLine(a, b)
        p.setPen(QColor(Palette.TEXT_PRIMARY))
        p.drawText((a + b) / 2 + QPointF(10, 26), "W")
