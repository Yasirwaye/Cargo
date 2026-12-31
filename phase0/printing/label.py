"""Draws the 100 x 150 mm shipping label. The same function draws to a printer, a PDF or a picture,
so what the tests read back from a picture is what the printer receives."""
import segno
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter

from phase0.printing import code128

LABEL_MM = (100.0, 150.0)
MARGIN_MM = 4.0


def draw_bars(painter: QPainter, text: str, x: float, y: float, height: float, module_px: int) -> float:
    """Whole-pixel bars (no smoothing) so every printer dot is either black or white. Returns the width drawn."""
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    cursor, is_bar = x, True
    for width in code128.encode(text):
        w = width * module_px
        if is_bar:
            painter.drawRect(QRectF(cursor, y, w, height))
        cursor += w
        is_bar = not is_bar
    return cursor - x


def draw_qr(painter: QPainter, text: str, x: float, y: float, size_px: float) -> float:
    matrix = segno.make(text, error="m", micro=False).matrix
    count = len(matrix)
    module = int(size_px // (count + 8))  # four-module quiet zone on each side, whole pixels per module
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("black"))
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    offset = 4 * module
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                painter.drawRect(QRectF(x + offset + c * module, y + offset + r * module, module, module))
    return (count + 8) * module


def draw_label(painter: QPainter, dpi: float, data: dict) -> None:
    """data: company, branch, shipment_ref, package_ref, package_no, package_total, to_name, to_phone, to_place,
    from_line, carrier, tracking, weight, size, contents, fragile, date, staff."""
    mm = dpi / 25.4
    px = lambda value: value * mm  # noqa: E731
    left, right = px(MARGIN_MM), px(LABEL_MM[0] - MARGIN_MM)
    width = right - left
    painter.fillRect(QRectF(0, 0, px(LABEL_MM[0]), px(LABEL_MM[1])), QColor("white"))
    painter.setPen(QColor("black"))

    def text(x, y, w, h, value, size_mm, bold=False, align=Qt.AlignmentFlag.AlignLeft):
        font = QFont("Helvetica")
        font.setPixelSize(max(6, int(px(size_mm))))
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor("black"))
        painter.drawText(QRectF(x, y, w, h), int(align | Qt.AlignmentFlag.AlignVCenter), value)

    def rule(y):
        painter.setPen(QColor("black"))
        painter.drawLine(int(left), int(y), int(right), int(y))

    y = px(MARGIN_MM)
    text(left, y, width * 0.7, px(8), data["company"].upper(), 5.5, True)
    text(left + width * 0.7, y, width * 0.3, px(8), data["branch"], 5.5, True, Qt.AlignmentFlag.AlignRight)
    y += px(9)
    rule(y)
    y += px(1.5)
    text(left, y, width * 0.72, px(8), data["shipment_ref"], 4.8, True)
    text(left + width * 0.72, y, width * 0.28, px(8), f"P {data['package_no']} / {data['package_total']}", 4.8, True,
         Qt.AlignmentFlag.AlignRight)
    y += px(9.5)

    module_px = max(1, round(0.25 * mm))  # 0.25 mm = 2 dots at 203 dpi
    quiet = 10 * module_px
    bars_width = code128.total_modules(data["package_ref"]) * module_px
    draw_bars(painter, data["package_ref"], left + quiet, y, px(18), module_px)
    text(left, y + px(18.5), bars_width + 2 * quiet, px(4.5), data["package_ref"], 3.2, False, Qt.AlignmentFlag.AlignHCenter)
    qr_top = y + px(23.5)
    qr_size = draw_qr(painter, data["package_ref"], right - px(26), qr_top - px(1), px(26))
    y = qr_top + px(1)
    text(left, y, width - px(27), px(6), "TO:", 3.2, True)
    text(left, y + px(6), width - px(27), px(9), data["to_name"].upper(), 6.0, True)
    text(left, y + px(15), width - px(27), px(6), data["to_phone"], 4.0)
    y = qr_top + qr_size + px(1)
    text(left, y, width, px(11), data["to_place"], 6.5, True)
    y += px(12)
    rule(y)
    y += px(1)
    text(left, y, width, px(5), "FROM: " + data["from_line"], 3.2)
    y += px(6)
    rule(y)
    y += px(1)
    text(left, y, width, px(5.5), f"CARRIER: {data['carrier']}    TRK: {data['tracking']}", 3.6)
    text(left, y + px(5.5), width, px(5.5), f"WEIGHT: {data['weight']}   SIZE: {data['size']}", 3.6)
    text(left, y + px(11), width * 0.7, px(5.5), f"CONTENTS: {data['contents']}", 3.6)
    if data.get("fragile"):
        painter.setPen(QColor("black"))
        painter.setBrush(Qt.BrushStyle.NoBrush)  # an outline only; the brush was left black by the barcode
        painter.drawRect(QRectF(left + width * 0.72, y + px(11), width * 0.28, px(5.5)))
        text(left + width * 0.72, y + px(11), width * 0.28, px(5.5), "FRAGILE", 3.6, True, Qt.AlignmentFlag.AlignHCenter)
    y += px(18)
    rule(y)
    y += px(1)
    text(left, y, width * 0.6, px(5), data["date"], 3.2)
    text(left + width * 0.6, y, width * 0.4, px(5), "Served: " + data["staff"], 3.2, False, Qt.AlignmentFlag.AlignRight)


SAMPLE = dict(company="Labuuh Cargo", branch="NBO", shipment_ref="LBC-NBO-2026-000457",
              package_ref="LBC-NBO-2026-000457-P01", package_no=1, package_total=3, to_name="Amina Hassan",
              to_phone="+252 61 000 0000", to_place="Mogadishu, Somalia", from_line="Ali Mohamed  +254 700 000 000",
              carrier="DHL Express", tracking="1234567890", weight="12.5 kg", size="40x30x25 cm", contents="Clothing",
              fragile=True, date="30 Dec 2026  14:05", staff="Faith")
