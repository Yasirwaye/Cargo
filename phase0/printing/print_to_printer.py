"""Prints the Phase 0 sample pages on a real printer, or to a PDF for a dry run.

    python -m phase0.printing.print_to_printer --list
    python -m phase0.printing.print_to_printer --label --printer "NAME OF YOUR LABEL PRINTER" [--width 100 --height 150]
    python -m phase0.printing.print_to_printer --a4 --printer "NAME OF YOUR A4 PRINTER"
    python -m phase0.printing.print_to_printer --label --pdf label-test.pdf          (no printer: writes a PDF)

Nothing is sent to a printer unless you give --printer.
"""
import argparse
import sys

from PySide6.QtCore import QMarginsF, QSizeF
from PySide6.QtGui import QGuiApplication, QPageLayout, QPageSize, QPainter
from PySide6.QtPrintSupport import QPrinter, QPrinterInfo

from phase0.printing import label
from phase0.printing.a4 import draw_a4


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--label", action="store_true")
    parser.add_argument("--a4", action="store_true")
    parser.add_argument("--printer")
    parser.add_argument("--pdf")
    parser.add_argument("--width", type=float, default=100.0, help="label width in mm")
    parser.add_argument("--height", type=float, default=150.0, help="label height in mm")
    parser.add_argument("--copies", type=int, default=3, help="number of labels (packages)")
    args = parser.parse_args()
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841

    if args.list:
        default = QPrinterInfo.defaultPrinterName()
        for info in QPrinterInfo.availablePrinters():
            print(("* " if info.printerName() == default else "  ") + info.printerName())
            sizes = [s.name() for s in info.supportedPageSizes()]
            print("      paper sizes this printer offers: " + (", ".join(sizes[:40]) + (" ..." if len(sizes) > 40 else "") if sizes else "(none reported)"))
        print("(* = default printer)")
        return 0
    if not (args.label or args.a4) or not (args.printer or args.pdf):
        parser.error("choose --label or --a4, and --printer NAME or --pdf FILE")

    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    if args.pdf:
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(args.pdf)
    else:
        printer.setPrinterName(args.printer)
        if not printer.isValid():
            print(f"There is no printer called {args.printer!r}. Use --list to see the names.")
            return 1
    if args.label:
        label.LABEL_MM = (args.width, args.height)
        printer.setPageSize(QPageSize(QSizeF(args.width, args.height), QPageSize.Unit.Millimeter, "Label", QPageSize.SizeMatchPolicy.ExactMatch))
    else:
        printer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Unit.Millimeter)
    printer.setResolution(printer.resolution())
    dpi = printer.resolution()
    painter = QPainter()
    if not painter.begin(printer):
        print("The printer could not be started.")
        return 1
    try:
        if args.label:
            for n in range(1, args.copies + 1):
                if n > 1:
                    printer.newPage()
                label.draw_label(painter, dpi, dict(label.SAMPLE, package_no=n, package_total=args.copies, package_ref=f"LBC-NBO-2026-000457-P{n:02d}"))
        else:
            draw_a4(painter, dpi, copy_name="CUSTOMER COPY")
            printer.newPage()
            draw_a4(painter, dpi, copy_name="BRANCH COPY")
    finally:
        painter.end()
    size = printer.pageLayout().pageSize().size(QPageSize.Unit.Millimeter)
    print(f"Done: {printer.printerName() or args.pdf} at {dpi} dpi, page {size.width():.1f} x {size.height():.1f} mm")
    return 0


if __name__ == "__main__":
    sys.exit(main())
