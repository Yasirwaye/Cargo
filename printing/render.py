"""Sends a snapshot to a printer, a PDF file or a picture. The same drawing code is used for all three."""
import copy

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter, QPdfWriter
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

from printing.documents import DRAWERS
from printing.sheet import UNIT, Sheet

MAX_UPSCALE = 1.1          # a design is enlarged a little to fill slightly bigger paper (4x6 in vs 100x150 mm), never blown up onto a big sheet
PDF_DPI = 600


class PrintError(Exception):
    """Something staff can understand and act on (printer off, wrong name)."""


def list_printers() -> list:
    default = QPrinterInfo.defaultPrinterName()
    return [{"name": i.printerName(), "default": i.printerName() == default, "papers": [s.name() for s in i.supportedPageSizes()]} for i in QPrinterInfo.availablePrinters()]


def _pages(snapshot: dict, stamp: str, copies: int) -> list:
    pages = []
    for page in snapshot["pages"]:
        page = copy.deepcopy(page)
        if stamp:
            page["stamp"] = stamp
        pages.extend([page] * max(1, copies))
    return pages


def _draw_all(painter: QPainter, new_page, snapshot: dict, page_px: tuple, dpi: float, stamp: str, copies: int) -> int:
    width_mm, height_mm = snapshot["size"]
    dpmm = dpi / 25.4
    fit = min(page_px[0] / (width_mm * dpmm), page_px[1] / (height_mm * dpmm))
    scale = min(fit, MAX_UPSCALE)
    draw = DRAWERS[snapshot["doc_type"]]
    pages = _pages(snapshot, stamp, copies)
    for number, page in enumerate(pages):
        if number:
            new_page()
        painter.save()
        painter.translate((page_px[0] - width_mm * dpmm * scale) / 2, (page_px[1] - height_mm * dpmm * scale) / 2)
        painter.scale(dpmm * scale / UNIT, dpmm * scale / UNIT)
        draw(Sheet(painter, width_mm, height_mm, dpmm * scale), page)
        painter.restore()
    return len(pages)


def to_pdf(path, snapshot: dict, stamp: str = "", copies: int = 1) -> dict:
    """A PDF whose pages are exactly the design size (100 x 150 mm for labels, A4 for the rest)."""
    width_mm, height_mm = snapshot["size"]
    writer = QPdfWriter(str(path))
    writer.setResolution(PDF_DPI)
    writer.setTitle(snapshot.get("title", "Labuuh Cargo"))
    writer.setPageSize(QPageSize(QSizeF(width_mm, height_mm), QPageSize.Unit.Millimeter, "Design", QPageSize.SizeMatchPolicy.ExactMatch))
    writer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    painter = QPainter()
    if not painter.begin(writer):
        raise PrintError("The PDF file could not be written. Is the folder writable and the file closed in another program?")
    try:
        count = _draw_all(painter, writer.newPage, snapshot, (width_mm * PDF_DPI / 25.4, height_mm * PDF_DPI / 25.4), PDF_DPI, stamp, copies)
    finally:
        painter.end()
    return {"pages": count, "dpi": PDF_DPI, "page_mm": (width_mm, height_mm), "destination": str(path)}


def to_images(snapshot: dict, dpi: int = 203, stamp: str = "", mono: bool = True) -> list:
    """One picture per page, 1 bit like a thermal printer prints. Used by the tests to scan what would be printed."""
    width_mm, height_mm = snapshot["size"]
    size = (round(width_mm / 25.4 * dpi), round(height_mm / 25.4 * dpi))
    images = []
    for page in _pages(snapshot, stamp, 1):
        image = QImage(size[0], size[1], QImage.Format.Format_Mono if mono else QImage.Format.Format_RGB32)
        image.fill(1 if mono else 0xFFFFFFFF)
        painter = QPainter(image)
        _draw_all(painter, lambda: None, {**snapshot, "pages": [page]}, size, dpi, "", 1)
        painter.end()
        images.append(image)
    return images


def to_printer(printer_name: str, snapshot: dict, paper: str = "", stamp: str = "", copies: int = 1, page_mm: tuple = None) -> dict:
    """`paper` is a paper size NAME from the printer's own list (see list_printers); empty means `page_mm` (the label stock, if set) or else the design size exactly."""
    info = QPrinterInfo.printerInfo(printer_name)
    if info.isNull():
        raise PrintError(f"There is no printer called '{printer_name}' on this computer. Choose another one in Management > Printing.")
    if info.state() == QPrinter.PrinterState.Error:
        raise PrintError(f"The printer '{printer_name}' reports a problem (out of paper, cover open or switched off). Fix it and press Retry.")
    printer = QPrinter(info, QPrinter.PrinterMode.HighResolution)
    width_mm, height_mm = page_mm or snapshot["size"]
    chosen = next((s for s in info.supportedPageSizes() if s.name() == paper), None) if paper else None
    printer.setPageSize(chosen or QPageSize(QSizeF(width_mm, height_mm), QPageSize.Unit.Millimeter, "Design", QPageSize.SizeMatchPolicy.ExactMatch))
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    printer.setFullPage(True)
    printer.setDocName(snapshot.get("title", "Labuuh Cargo"))
    dpi = printer.resolution()
    painter = QPainter()
    if not painter.begin(printer):
        raise PrintError(f"The printer '{printer_name}' could not be started. Check that it is switched on and connected.")
    try:
        rect = printer.paperRect(QPrinter.Unit.DevicePixel)
        count = _draw_all(painter, printer.newPage, snapshot, (rect.width(), rect.height()), dpi, stamp, copies)
    finally:
        painter.end()
    page = printer.pageLayout().pageSize().size(QPageSize.Unit.Millimeter)
    return {"pages": count, "dpi": dpi, "page_mm": (round(page.width(), 1), round(page.height(), 1)), "destination": printer_name}
