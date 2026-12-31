"""Renders labels to a picture (for the scan tests) and to a PDF (for printing and export)."""
from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter

from phase0.printing.label import LABEL_MM, draw_label


def to_image(data: dict, dpi: int = 203) -> QImage:
    width, height = round(LABEL_MM[0] / 25.4 * dpi), round(LABEL_MM[1] / 25.4 * dpi)
    image = QImage(width, height, QImage.Format.Format_Mono)  # 1 bit: what a thermal printer prints
    image.fill(1)
    image.setDotsPerMeterX(round(dpi / 0.0254))
    image.setDotsPerMeterY(round(dpi / 0.0254))
    painter = QPainter(image)
    draw_label(painter, dpi, data)
    painter.end()
    return image


def to_pdf(path, labels: list, dpi: int = 203) -> None:
    """One page per package, page size exactly 100 x 150 mm."""
    writer = QPdfWriter(str(path))
    writer.setResolution(dpi)
    writer.setPageSize(QPageSize(QSizeF(*LABEL_MM), QPageSize.Unit.Millimeter, "Label 100x150",
                                 QPageSize.SizeMatchPolicy.ExactMatch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    painter = QPainter(writer)
    for number, data in enumerate(labels):
        if number:
            writer.newPage()
        draw_label(painter, dpi, data)
    painter.end()
