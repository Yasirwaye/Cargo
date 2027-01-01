"""A page drawn in millimetres, the same way for a printer, a PDF and a picture (so what the tests read back from a picture is what the printer gets).

Every document is designed on a sheet of a fixed size in mm. When the real paper is a little different (a driver that lists 4x6 inch instead of 100x150 mm,
or a printer with its own margins) the design is scaled to fit and centred. Bars are drawn in WHOLE printer dots so a scanner sees clean edges.
"""
from pathlib import Path

import segno
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QGuiApplication, QPainter

from printing import code128

FONT_DIR = Path(__file__).parent / "fonts"
FAMILY = "DejaVu Sans"
_loaded = False
UNIT = 10          # the painter works in tenths of a millimetre, so font sizes can be fractions of a millimetre


def load_fonts() -> bool:
    """The two bundled fonts, so every computer prints the same letters. Returns False if they could not be loaded (the system font is used instead)."""
    global _loaded
    if QGuiApplication.instance() is None:              # Qt crashes (not raises) if fonts are touched before the application object exists
        raise RuntimeError("Printing needs the Qt application to be running first.")
    if not _loaded:
        ok = [QFontDatabase.addApplicationFont(str(FONT_DIR / name)) >= 0 for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")]
        _loaded = all(ok)
    return _loaded


class Sheet:
    def __init__(self, painter: QPainter, width_mm: float, height_mm: float, dpmm: float):
        """`painter` is already set up so that 1 unit = 0.1 mm of the design. `dpmm` is the printer's real dots per design mm (for whole-dot bars)."""
        self.p, self.w, self.h, self.dpmm = painter, width_mm, height_mm, dpmm
        load_fonts()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.fillRect(QRectF(0, 0, width_mm * UNIT, height_mm * UNIT), QColor("white"))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    # ---- text -------------------------------------------------------------------------------------------------
    def font(self, size_mm: float, bold: bool = False) -> QFont:
        f = QFont(FAMILY)
        f.setPixelSize(max(2, round(size_mm * UNIT)))
        f.setBold(bold)
        return f

    def text(self, x, y, w, h, value, size=3.6, bold=False, align="left", wrap=False, fit=True, valign="middle") -> None:
        """Text in a box (mm). If it does not fit on one line it is shrunk (down to 55%), then cut, never allowed to run into the next box."""
        value = "" if value is None else str(value)
        size_now = size
        if fit and not wrap:
            while size_now > size * 0.55 and QFontMetricsF(self.font(size_now, bold)).horizontalAdvance(value) > w * UNIT:
                size_now *= 0.93
        self.p.setFont(self.font(size_now, bold))
        self.p.setPen(QColor("black"))
        horizontal = {"left": Qt.AlignmentFlag.AlignLeft, "right": Qt.AlignmentFlag.AlignRight, "center": Qt.AlignmentFlag.AlignHCenter}[align]
        vertical = Qt.AlignmentFlag.AlignTop if wrap or valign == "top" else Qt.AlignmentFlag.AlignVCenter
        flags = horizontal | vertical | (Qt.TextFlag.TextWordWrap if wrap else Qt.TextFlag(0))
        if not wrap:
            metrics = QFontMetricsF(self.p.font())
            value = metrics.elidedText(value, Qt.TextElideMode.ElideRight, w * UNIT)
        self.p.drawText(QRectF(x * UNIT, y * UNIT, w * UNIT, h * UNIT), int(flags), value)

    # ---- lines and boxes -----------------------------------------------------------------------------------------
    def rule(self, x1, y, x2, width=0.25) -> None:
        self.p.setPen(self._pen(width))
        self.p.drawLine(round(x1 * UNIT), round(y * UNIT), round(x2 * UNIT), round(y * UNIT))

    def box(self, x, y, w, h, width=0.35) -> None:
        self.p.setPen(self._pen(width))
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        self.p.drawRect(QRectF(x * UNIT, y * UNIT, w * UNIT, h * UNIT))

    def fill(self, x, y, w, h) -> None:
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(QColor("black"))
        self.p.drawRect(QRectF(x * UNIT, y * UNIT, w * UNIT, h * UNIT))
        self.p.setBrush(Qt.BrushStyle.NoBrush)

    def _pen(self, width_mm):
        from PySide6.QtGui import QPen
        pen = QPen(QColor("black"))
        pen.setWidthF(max(width_mm, 1 / self.dpmm) * UNIT)
        return pen

    # ---- codes ------------------------------------------------------------------------------------------------
    def bars(self, text: str, x, y, h, max_width) -> float:
        """Code 128. Each narrow bar is a whole number of printer dots (about 0.25 mm). Returns the width used in mm."""
        modules = code128.total_modules(text)
        dots = max(2, round(0.25 * self.dpmm))
        while dots > 1 and modules * dots / self.dpmm > max_width:
            dots -= 1
        module = dots / self.dpmm
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(QColor("black"))
        cursor, is_bar = x, True
        for width in code128.encode(text):
            if is_bar:
                self.p.drawRect(QRectF(cursor * UNIT, y * UNIT, width * module * UNIT, h * UNIT))
            cursor += width * module
            is_bar = not is_bar
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        return cursor - x

    def qr(self, text: str, x, y, size) -> float:
        """A QR code of `size` mm including its quiet zone. Whole dots per module. Returns the size used."""
        matrix = segno.make(text, error="m", micro=False).matrix
        count = len(matrix)
        dots = max(1, int(size * self.dpmm // (count + 8)))
        module = dots / self.dpmm
        self.p.setPen(Qt.PenStyle.NoPen)
        self.p.setBrush(QColor("black"))
        for r, row in enumerate(matrix):
            c = 0
            while c < count:
                if row[c]:
                    start = c
                    while c < count and row[c]:
                        c += 1
                    self.p.drawRect(QRectF((x + (4 + start) * module) * UNIT, (y + (4 + r) * module) * UNIT, (c - start) * module * UNIT, module * UNIT))
                else:
                    c += 1
        self.p.setBrush(Qt.BrushStyle.NoBrush)
        return (count + 8) * module

    # ---- a table ------------------------------------------------------------------------------------------------
    def table(self, x, y, columns: list, rows: list, row_h=6.2, size=3.4, header_size=3.2) -> float:
        """columns: [(title, width_mm, 'left'|'right'|'center')]. Returns the y below the last row."""
        total = sum(c[1] for c in columns)
        self.rule(x, y, x + total, 0.35)
        cursor = x
        for title, width, align in columns:
            self.text(cursor + 0.8, y, width - 1.6, row_h, title, header_size, True, align)
            cursor += width
        y += row_h
        self.rule(x, y, x + total, 0.35)
        for row in rows:
            cursor = x
            for (title, width, align), value in zip(columns, row):
                self.text(cursor + 0.8, y, width - 1.6, row_h, value, size, False, align)
                cursor += width
            y += row_h
        self.rule(x, y, x + total, 0.35)
        return y

    # ---- the REPRINT mark ----------------------------------------------------------------------------------------
    def stamp(self, words: str, x, y, w=36, h=7) -> None:
        self.p.setPen(self._pen(0.6))
        self.box(x, y, w, h, 0.6)
        self.text(x, y, w, h, words, 3.8, True, "center")
