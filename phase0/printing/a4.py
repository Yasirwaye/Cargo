"""A4 consignment note, first draft for Phase 0. Drawn in millimetres like the label."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter

from phase0.printing.label import SAMPLE, draw_bars, draw_qr
from phase0.printing import code128

A4_MM = (210.0, 297.0)


def draw_a4(painter: QPainter, dpi: float, data: dict = SAMPLE, copy_name: str = "CUSTOMER COPY") -> None:
    mm = dpi / 25.4
    px = lambda v: v * mm  # noqa: E731
    left, right = px(15), px(195)

    def text(x, y, w, h, value, size_mm, bold=False, align=Qt.AlignmentFlag.AlignLeft, wrap=False):
        font = QFont("Helvetica")
        font.setPixelSize(max(6, int(px(size_mm))))
        font.setBold(bold)
        painter.setFont(font)
        painter.setPen(QColor("black"))
        flags = align | (Qt.AlignmentFlag.AlignTop if wrap else Qt.AlignmentFlag.AlignVCenter) | (Qt.TextFlag.TextWordWrap if wrap else 0)
        painter.drawText(QRectF(x, y, w, h), int(flags), value)

    def money_row(x, y, label, amount, bold=False):  # label on the left, amount right-aligned, so the digits line up
        text(x, y, px(50), px(6), label, 3.8, bold)
        text(x + px(50), y, px(35), px(6), amount, 3.8, bold, Qt.AlignmentFlag.AlignRight)

    painter.fillRect(QRectF(0, 0, px(A4_MM[0]), px(A4_MM[1])), QColor("white"))
    painter.setPen(QColor("black"))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    # a 5 mm hairline frame just inside the page, so a test print shows exactly where the printer cuts off
    painter.drawRect(QRectF(px(5), px(5), px(200), px(287)))
    text(left, px(12), px(110), px(10), data["company"].upper(), 8, True)
    text(left, px(22), px(110), px(6), "Consignment note   Branch: " + data["branch"], 4)
    text(px(120), px(12), px(75), px(8), copy_name, 4.5, True, Qt.AlignmentFlag.AlignRight)
    text(px(120), px(21), px(75), px(8), data["shipment_ref"], 5, True, Qt.AlignmentFlag.AlignRight)
    painter.drawLine(int(left), int(px(32)), int(right), int(px(32)))
    module = max(1, round(0.25 * mm))
    draw_bars(painter, data["package_ref"], left, px(36), px(16), module)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    draw_qr(painter, data["package_ref"], right - px(28), px(34), px(28))
    y = px(70)
    for title, lines, x in (("SENDER", [data["from_line"]], left), ("RECIPIENT", [data["to_name"], data["to_phone"], data["to_place"]], px(110))):
        text(x, y, px(85), px(6), title, 3.5, True)
        for number, line in enumerate(lines):
            text(x, y + px(6 + 5.5 * number), px(85), px(5.5), line, 4)
    y = px(105)
    painter.drawLine(int(left), int(y), int(right), int(y))
    for x, title in ((left, "PKG"), (left + px(20), "WEIGHT"), (left + px(50), "SIZE"), (left + px(95), "CONTENTS")):
        text(x, y + px(1), px(40), px(6), title, 3.5, True)
    painter.drawLine(int(left), int(y + px(8)), int(right), int(y + px(8)))
    for n in range(1, 4):
        row = y + px(8 + 7 * (n - 1))
        for x, value in ((left, f"{n} of 3"), (left + px(20), "12.5 kg"), (left + px(50), "40x30x25 cm"), (left + px(95), data["contents"])):
            text(x, row + px(1), px(60), px(6), value, 3.8)
    y = px(140)
    painter.drawLine(int(left), int(y), int(right), int(y))
    text(left, y + px(2), px(100), px(6), f"CARRIER: {data['carrier']}    TRACKING: {data['tracking']}", 3.8)
    text(left, y + px(10), px(80), px(6), "CHARGES", 3.5, True)
    money_row(left, y + px(17), "Freight", "KES 18,500.00")
    money_row(left, y + px(23), "Packaging", "KES 500.00")
    money_row(left, y + px(29), "Total", "KES 19,000.00", True)
    money_row(px(110), y + px(17), "Paid (cash)", "KES 19,000.00")
    money_row(px(110), y + px(23), "Balance", "KES 0.00", True)
    text(left, px(205), px(180), px(12), "Terms: goods are carried subject to the carrier's conditions. Claims for loss or damage must be made within the period "
                                          "stated by the carrier. (sample text)", 3.0, wrap=True)
    for x, title in ((left, "Sender signature"), (px(110), "Staff signature")):
        painter.drawLine(int(x), int(px(245)), int(x + px(75)), int(px(245)))
        text(x, px(246), px(75), px(5), title, 3.2)
    text(left, px(280), px(180), px(5), f"{data['date']}   Served: {data['staff']}", 3.2)
