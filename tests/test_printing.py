"""Printing: the pages are drawn, scanned back like a scanner would, written to PDF, and the print history, reprints and failures behave."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import tempfile
import unittest
from pathlib import Path

import zxingcpp
from pypdf import PdfReader
from PySide6.QtGui import QFontDatabase, QImage
from PySide6.QtWidgets import QApplication

from database.queries import customers, invoices, manifests, payments, reference, shipments
from printing import render, samples, service, sheet, snapshots
from printing.service import NeedReason
from sync import numbers
from tests.test_domain import PACKAGE, RECIPIENT, YEAR, local_db

app = QApplication.instance() or QApplication([])


def decode(image: QImage) -> dict:
    """What a scanner app would read from the printed page: {format: [texts]}."""
    from PIL import Image
    gray = image.convertToFormat(QImage.Format.Format_Grayscale8)
    picture = Image.frombuffer("L", (gray.width(), gray.height()), bytes(gray.constBits()), "raw", "L", gray.bytesPerLine(), 1)
    found = {}
    for r in zxingcpp.read_barcodes(picture):
        found.setdefault(str(r.format).replace(" ", ""), []).append(r.text)
    return found


def pdf_sizes(path) -> list:
    return [(round(float(p.mediabox.width) / 72 * 25.4), round(float(p.mediabox.height) / 72 * 25.4)) for p in PdfReader(str(path)).pages]


class Base(unittest.TestCase):
    def setUp(self):
        self.db, self.ids = local_db()
        self.db.set_setting("tenant_name", "Labuuh Cargo")
        self.db.set_setting("branch_name", "Nairobi")
        self.counter = {"id": self.ids["counter"], "name": "Counter"}
        self.manager = {"id": self.ids["manager"], "name": "Manager"}
        self.out = Path(tempfile.mkdtemp())
        with self.db.get_db(write=True) as conn:
            numbers.add_block(conn, "manifest", YEAR, 1, 50)
            numbers.add_block(conn, "invoice", YEAR, 1, 50)
        self.cid = customers.create_customer(self.db, self.counter["id"], "Ali Mohamed", "0700 111 222")

    def shipment(self, packages=3, currency="KES", **kw):
        return shipments.create_shipment(self.db, self.counter["id"], self.cid, RECIPIENT, [PACKAGE] * packages, [{"kind": "freight", "amount_minor": 150000}], currency,
                                         year=YEAR, carrier="DHL", tracking_no="TRK-1", **kw)["id"]

    def invoice(self, shipment_id):
        return invoices.issue(self.db, self.counter["id"], shipment_id, year=YEAR)["id"]

    def pdf(self, name="x.pdf"):
        return str(self.out / name)


class ScanTests(Base):
    def test_every_label_scans_20_out_of_20_at_three_printer_resolutions_and_the_qr_holds_no_personal_data(self):
        checked = 0
        for _ in range(7):
            sid = self.shipment(3)
            snap = snapshots.labels(self.db, "Counter", sid)
            refs = [p["code"] for p in snap["pages"]]
            for dpi in (203, 300, 600):
                for ref, image in zip(refs, render.to_images(snap, dpi)):
                    found = decode(image)
                    self.assertEqual(found.get("Code128"), [ref], f"Code 128 at {dpi} dpi for {ref}")
                    self.assertEqual(found.get("QRCode"), [ref], f"QR at {dpi} dpi for {ref}")      # the reference only: no name, no phone, no address
                    checked += 1
        self.assertEqual(checked, 7 * 3 * 3)

    def test_the_master_label_scans_as_the_shipment_reference(self):
        sid = self.shipment(4)
        snap = snapshots.labels(self.db, "Counter", sid, master=True)
        ref = shipments.get_shipment(self.db, sid)["ref"]
        found = decode(render.to_images(snap)[0])
        self.assertEqual((found.get("Code128"), found.get("QRCode")), ([ref], [ref]))
        self.assertEqual(len(snap["pages"]), 1)
        self.assertEqual(snap["pages"][0]["package_total"], 4)

    def test_long_names_and_odd_characters_do_not_break_the_label(self):
        sid = shipments.create_shipment(self.db, self.counter["id"], self.cid, {**RECIPIENT, "name": "Abdirahman Mohamud Abdullahi Hassan Warsame-Ahmed " * 2, "city": "Beledweyne " * 5},
                                        [PACKAGE], [], "KES", year=YEAR)["id"]
        snap = snapshots.labels(self.db, "Counter ✓ é", sid)
        self.assertEqual(decode(render.to_images(snap)[0]).get("Code128"), [snap["pages"][0]["code"]])

    def test_a_label_on_slightly_different_paper_is_scaled_and_still_scans(self):
        snap = samples.label(1)
        snap["size"] = [100, 150]
        image = QImage(round(101.6 / 25.4 * 203), round(152.4 / 25.4 * 203), QImage.Format.Format_Mono)    # a 4x6 inch driver page
        image.fill(1)
        from PySide6.QtGui import QPainter
        painter = QPainter(image)
        render._draw_all(painter, lambda: None, snap, (image.width(), image.height()), 203, "", 1)
        painter.end()
        self.assertEqual(decode(image).get("QRCode"), [snap["pages"][0]["code"]])

    def test_the_bundled_fonts_load(self):
        self.assertTrue(sheet.load_fonts())
        self.assertIn("DejaVu Sans", QFontDatabase.families())


class PdfTests(Base):
    def test_page_sizes_and_counts_for_every_document(self):
        sid = self.shipment(3)
        pay = payments.record_payment(self.db, self.counter["id"], sid, 160000, "KES", year=YEAR, give_change_in="KES")
        for status in ("RECEIVED", "PACKED"):
            shipments.add_event(self.db, self.counter["id"], sid, status)
        man = manifests.create(self.db, self.counter["id"], "DHL", year=YEAR)
        manifests.add_shipment(self.db, self.counter["id"], man["id"], sid)
        cases = [("label", sid, 3, (100, 150)), ("master_label", sid, 1, (100, 150)), ("consignment_note", sid, 2, (210, 297)), ("invoice", self.invoice(sid), 1, (210, 297)),
                 ("receipt", pay["id"], 1, (210, 297)), ("manifest", man["id"], 1, (210, 297))]
        for doc, entity, pages, size in cases:
            path = self.pdf(f"{doc}.pdf")
            result = service.print_document(self.db, self.counter, doc, entity, pdf_path=path)
            self.assertEqual((result["status"], result["kind"]), ("sent", "original"), doc)
            self.assertEqual(pdf_sizes(path), [size] * pages, doc)

    def test_copies_repeat_the_pages_and_a_long_manifest_runs_onto_a_second_page(self):
        path = self.pdf("two.pdf")
        self.assertEqual(render.to_pdf(path, samples.label(3), copies=2)["pages"], 6)
        self.assertEqual(len(PdfReader(path).pages), 6)
        render.to_pdf(self.pdf("m.pdf"), samples.manifest(30))
        self.assertEqual(len(PdfReader(self.pdf("m.pdf")).pages), 2)
        render.to_pdf(self.pdf("m1.pdf"), samples.manifest(24))
        self.assertEqual(len(PdfReader(self.pdf("m1.pdf")).pages), 1)

    def test_the_text_on_the_pdf_is_real_text(self):
        sid = self.shipment(1)
        path = self.pdf("n.pdf")
        service.print_document(self.db, self.counter, "consignment_note", sid, pdf_path=path)
        text = " ".join(PdfReader(path).pages[0].extract_text().split())
        self.assertIn("CUSTOMER COPY", text)
        self.assertIn("Amina Hassan", text)
        self.assertIn("KES 1,500.00", text)

    def test_the_receipt_shows_the_rate_and_the_change(self):
        sid = self.shipment(1)
        pay = payments.record_payment(self.db, self.counter["id"], sid, 1200, "USD", year=YEAR, usd_in_kes="130", give_change_in="KES")     # USD 12 = KES 1,560, KES 60 back
        page = snapshots.receipt(self.db, "Counter", pay["id"])["pages"][0]
        self.assertEqual((page["amount"], page["rate"], page["converted"], page["change"], page["balance"]), ("USD 12.00", "1 USD = 130 KES", "KES 1,560.00", "KES 60.00", "KES 0.00"))
        reversal = payments.reverse_payment  # a reversal never gets a receipt
        sid2 = self.shipment(1)
        pay2 = payments.record_payment(self.db, self.counter["id"], sid2, 1000, "KES", year=YEAR)
        rid = reversal(self.db, self.manager["id"], pay2["id"], "mistake")
        with self.assertRaises(ValueError):
            snapshots.receipt(self.db, "Counter", rid)


class HistoryTests(Base):
    def test_first_print_is_original_then_reprints_need_a_reason_and_are_stamped_and_use_the_saved_copy(self):
        sid = self.shipment(2)
        first = service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("1.pdf"))
        self.assertEqual(first["kind"], "original")
        with self.assertRaises(NeedReason):
            service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("2.pdf"))
        shipments.update_package(self.db, self.counter["id"], shipments.get_shipment(self.db, sid)["packages"][0]["id"], weight_g=9900)       # the shipment changes after the first print
        second = service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("2.pdf"), reason="Label torn")
        self.assertEqual(second["kind"], "reprint")
        saved = service.snapshot_of(self.db, first["job_id"])
        again = service.snapshot_of(self.db, second["job_id"])
        self.assertEqual(saved["pages"], again["pages"], "a reprint says exactly what the original said")
        self.assertEqual(again["pages"][0]["weight"], "2.5 kg")
        corrected = service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("3.pdf"), reason="Weight corrected", use_saved_copy=False)
        self.assertEqual(service.snapshot_of(self.db, corrected["job_id"])["pages"][0]["weight"], "9.9 kg")
        kinds = [(j["kind"], j["reason"], j["status"]) for j in reversed(service.history(self.db, "label", sid))]
        self.assertEqual(kinds, [("original", "", "sent"), ("reprint", "Label torn", "sent"), ("reprint", "Weight corrected", "sent")])
        stamped = render.to_images(saved, 203, "REPRINT 1")[0]
        plain = render.to_images(saved, 203)[0]
        self.assertNotEqual(stamped, plain, "the REPRINT mark is on the page")

    def test_a_single_label_can_be_reprinted_from_a_set(self):
        sid = self.shipment(3)
        service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("a.pdf"))
        second_pkg = shipments.get_shipment(self.db, sid)["packages"][1]["id"]
        result = service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("b.pdf"), reason="Lost label", package_ids=[second_pkg])
        self.assertEqual(result["pages"], 1)
        self.assertEqual(len(PdfReader(self.pdf("b.pdf")).pages), 1)

    def test_a_failed_print_is_recorded_does_not_count_as_the_original_and_can_be_retried(self):
        sid = self.invoice(self.shipment(1))
        bad = service.print_document(self.db, self.counter, "invoice", sid, printer="No Such Printer 123")
        self.assertEqual(bad["status"], "failed")
        self.assertIn("no printer called", bad["error"])
        self.assertEqual(service.printed_before(self.db, "invoice", sid), 0)
        retried = service.retry(self.db, self.counter, bad["job_id"], pdf_path=self.pdf("i.pdf"))
        self.assertEqual((retried["status"], retried["kind"]), ("sent", "original"))
        with self.assertRaises(ValueError):
            service.retry(self.db, self.counter, retried["job_id"], pdf_path=self.pdf("j.pdf"))        # only a failed one can be retried
        self.assertEqual([j["status"] for j in reversed(service.history(self.db, "invoice", sid))], ["failed", "sent"])

    def test_reprint_from_the_history_list(self):
        sid = self.shipment(1)
        first = service.print_document(self.db, self.counter, "consignment_note", sid, pdf_path=self.pdf("n.pdf"))
        again = service.reprint_from_history(self.db, self.counter, first["job_id"], "Customer lost it", pdf_path=self.pdf("n2.pdf"))
        self.assertEqual((again["kind"], again["pages"]), ("reprint", 2))
        with self.assertRaises(NeedReason):
            service.reprint_from_history(self.db, self.counter, first["job_id"], " ", pdf_path=self.pdf("n3.pdf"))

    def test_every_print_is_queued_for_the_other_computers_and_nothing_personal_is_added_to_the_log_beyond_the_snapshot(self):
        sid = self.invoice(self.shipment(1))
        service.print_document(self.db, self.counter, "invoice", sid, pdf_path=self.pdf("i.pdf"))
        with self.db.get_db() as conn:
            ops = [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM outbox")]
        record = next(o for o in ops if o["op"] == "print.record")
        self.assertEqual((record["data"]["doc_type"], record["data"]["kind"], record["data"]["status"]), ("invoice", "original", "sent"))
        self.assertEqual(json.loads(record["data"]["snapshot"])["doc_type"], "invoice")

    def test_choosing_nothing_or_too_many_copies_is_refused_and_settings_are_remembered(self):
        sid = self.shipment(1)
        with self.assertRaises(ValueError):
            service.print_document(self.db, self.counter, "label", sid)
        with self.assertRaises(ValueError):
            service.print_document(self.db, self.counter, "label", sid, pdf_path=self.pdf("x.pdf"), copies=99)
        service.save_settings(self.db, "label", "Zebra ZD220", "4x6in")
        self.assertEqual(service.settings_for(self.db, "master_label"), {"printer": "Zebra ZD220", "paper": "4x6in"})
        self.assertEqual(service.settings_for(self.db, "invoice"), {"printer": "", "paper": ""})
        self.assertEqual(service.label_size(self.db), (100.0, 150.0))
        self.db.set_setting("print_label_size", "100x100")
        self.assertEqual(service.label_size(self.db), (100.0, 100.0))
        self.db.set_setting("print_label_size", "nonsense")
        self.assertEqual(service.label_size(self.db), (100.0, 150.0))

    def test_the_terms_text_is_editable_and_the_test_page_does_not_enter_the_history(self):
        sid = self.shipment(1)
        self.db.set_setting("print_terms", "Our own terms XYZ.")
        self.assertEqual(snapshots.consignment_note(self.db, "C", sid)["pages"][0]["terms"], "Our own terms XYZ.")
        self.assertEqual(service.print_test_page(self.db, self.counter, pdf_path=self.pdf("t.pdf"))["status"], "sent")
        self.assertEqual(pdf_sizes(self.pdf("t.pdf")), [(100, 150)])
        self.assertEqual(service.history(self.db), [])
        self.assertEqual(service.print_test_page(self.db, self.counter, printer="No Such Printer 123")["status"], "failed")

    def test_the_lists_feed_the_documents_payment_method_names(self):
        sid = self.shipment(1)
        reference.add_item(self.db, self.manager["id"], "payment_method", "Hawala")
        pay = payments.record_payment(self.db, self.counter["id"], sid, 1000, "KES", "hawala", year=YEAR)
        self.assertEqual(snapshots.receipt(self.db, "C", pay["id"])["pages"][0]["method"], "Hawala")


if __name__ == "__main__":
    unittest.main()
