"""P0-7 (on the Mac): the label's barcode and QR are drawn correctly and can be read back from the pixels.
The real printer, paper size and phone-scanner tests still have to be done on the Windows laptop."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import zxingcpp
from PIL import Image
from PySide6.QtGui import QGuiApplication
from pypdf import PdfReader

from phase0.common import metric, scratch
from phase0.printing import code128
from phase0.printing.label import SAMPLE
from phase0.printing.render import to_image, to_pdf

app = QGuiApplication.instance() or QGuiApplication([])

REFS = ["LBC-NBO-2026-000457-P01", "LBC-NBO-2026-000001-P01", "LBC-NBO-2026-999999-P12", "LBC-NBO-2026-E3-000042-P02"]


def decode(image):
    path = scratch("p0_7_tmp") / "label.png"
    image.save(str(path))
    return zxingcpp.read_barcodes(Image.open(path).convert("L"))


class PrintingTests(unittest.TestCase):
    def test_encoder_is_read_back_correctly_by_an_independent_reader_for_all_printable_characters(self):
        """The other library packs digits into a different Code 128 subset, so its bars differ legitimately.
        Instead every printable character is encoded by us and decoded by zxing-cpp, a separate implementation."""
        from PySide6.QtGui import QImage, QPainter
        from phase0.printing.label import draw_bars
        chars = "".join(chr(c) for c in range(32, 127))
        samples = [chars[i:i + 20] for i in range(0, len(chars), 15)] + REFS
        for text in samples:
            module = 2
            width = (code128.total_modules(text) + 20) * module
            image = QImage(width, 120, QImage.Format.Format_Mono)
            image.fill(1)
            painter = QPainter(image)
            draw_bars(painter, text, 10 * module, 10, 100, module)
            painter.end()
            found = decode(image)
            self.assertTrue(found, f"nothing read for {text!r}")
            self.assertEqual(found[0].text, text)
        metric("P0-7", "strings encoded by us and decoded by an independent reader", len(samples))

    def test_barcode_and_qr_read_back_at_203_dpi(self):
        for ref in REFS:
            data = dict(SAMPLE, package_ref=ref)
            found = decode(to_image(data, 203))
            kinds = {item.format.name: item.text for item in found}
            self.assertEqual(kinds.get("Code128"), ref, f"barcode not read for {ref}: {kinds}")
            self.assertEqual(kinds.get("QRCode"), ref, f"QR not read for {ref}: {kinds}")
        metric("P0-7", "refs whose Code 128 + QR both decode from the rendered 203 dpi label", f"{len(REFS)} of {len(REFS)}")

    def test_also_reads_at_300_dpi(self):
        found = {item.format.name: item.text for item in decode(to_image(SAMPLE, 300))}
        self.assertEqual(found.get("Code128"), SAMPLE["package_ref"])
        self.assertEqual(found.get("QRCode"), SAMPLE["package_ref"])

    def test_barcode_fits_inside_the_label(self):
        modules = code128.total_modules(SAMPLE["package_ref"]) + 20  # plus quiet zones
        width_mm = modules * 0.25
        metric("P0-7", "barcode width including quiet zones", round(width_mm, 1), "mm (label printable width 92)")
        self.assertLess(width_mm, 92)

    def test_qr_has_no_personal_data(self):
        found = {item.format.name: item.text for item in decode(to_image(SAMPLE, 203))}
        for personal in ("Amina", "Hassan", "+252", "Ali Mohamed"):
            self.assertNotIn(personal, found["QRCode"])

    def test_pdf_has_one_page_per_package_at_100_by_150_mm(self):
        folder = scratch("p0_7")
        labels = [dict(SAMPLE, package_no=n, package_ref=f"LBC-NBO-2026-000457-P0{n}") for n in (1, 2, 3)]
        to_pdf(folder / "labels.pdf", labels)
        reader = PdfReader(str(folder / "labels.pdf"))
        self.assertEqual(len(reader.pages), 3)
        width_pt, height_pt = float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height)
        self.assertAlmostEqual(width_pt / 72 * 25.4, 100, delta=0.5)
        self.assertAlmostEqual(height_pt / 72 * 25.4, 150, delta=0.5)
        metric("P0-7", "PDF label page size", f"{width_pt / 72 * 25.4:.1f} x {height_pt / 72 * 25.4:.1f}", "mm")

    def test_save_sample_pictures_for_the_owner(self):
        out = scratch("p0_7_samples")
        to_image(SAMPLE, 203).save(str(out / "label-203dpi.png"))
        to_pdf(out / "label.pdf", [dict(SAMPLE, package_no=n, package_ref=f"LBC-NBO-2026-000457-P0{n}") for n in (1, 2, 3)])
        self.assertTrue((out / "label-203dpi.png").exists())


if __name__ == "__main__":
    unittest.main()
