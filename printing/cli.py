"""Try printing from the terminal, with made-up content.

    python -m printing.cli --list                                   printers and the paper sizes each one offers
    python -m printing.cli --sample label --pdf label.pdf           write a sample 4x6 label set to a PDF file (also: master note receipt invoice manifest)
    python -m printing.cli --sample label --printer "NAME"          print it on a real printer (add --paper "4x6in" to pick the driver's paper size)
    python -m printing.cli --test --printer "NAME" [--label-size 100x150]   a test page: frame, ruler, barcode
    python -m printing.cli --sample label --png label.png           a picture of the first page, as a thermal printer would print it
"""
import argparse
import sys

from PySide6.QtWidgets import QApplication

from printing import render, samples


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--sample", choices=sorted(samples.SAMPLES))
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--printer")
    parser.add_argument("--paper", default="")
    parser.add_argument("--pdf")
    parser.add_argument("--png")
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--label-size", default="100x150")
    parser.add_argument("--reprint", action="store_true", help="stamp it REPRINT, to see how a reprint looks")
    args = parser.parse_args(argv)
    app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841
    if args.list:
        for p in render.list_printers():
            print(("* " if p["default"] else "  ") + p["name"])
            print("      paper: " + (", ".join(p["papers"][:40]) or "(none reported)"))
        print("(* = default printer)")
        return 0
    if args.test:
        from printing import documents
        w, h = (float(x) for x in args.label_size.split("x"))
        snapshot = {"doc_type": "test_page", "version": 1, "size": [w, h], "title": "Test page", "ref": "test", "entity_id": "test",
                    "pages": [{**samples.COMMON, "printer": args.printer or "PDF file"}]}
    elif args.sample:
        snapshot = samples.SAMPLES[args.sample]()
    else:
        parser.error("choose --list, --sample NAME or --test")
    stamp = "REPRINT 2" if args.reprint else ""
    try:
        if args.png:
            render.to_images(snapshot, 203, stamp)[0].save(args.png)
            print(f"Wrote {args.png}")
        if args.pdf:
            print(render.to_pdf(args.pdf, snapshot, stamp, args.copies))
        if args.printer:
            print(render.to_printer(args.printer, snapshot, args.paper, stamp, args.copies, tuple(float(x) for x in args.label_size.split("x")) if snapshot["doc_type"] in ("label", "master_label", "test_page") else None))
        if not (args.png or args.pdf or args.printer):
            parser.error("choose where to send it: --pdf FILE, --png FILE or --printer NAME")
    except render.PrintError as problem:
        print(problem)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
