"""Invoices: numbered from the branch's own series, frozen when issued, one at a time per shipment, voided (never deleted) with a reason."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from database.queries import invoices, reports, shipments
from database.queries.permissions import NotAllowed
from printing import service
from tests import test_phase2b as p2
from tests.test_phase2b import COUNTER, MANAGER, WAREHOUSE, YEAR

app = QApplication.instance() or QApplication([])
ACCOUNTANT = p2.ACCOUNTANT


class InvoiceTests(p2.Base):
    def test_numbers_are_unique_across_computers_and_one_invoice_is_in_force_per_shipment(self):
        a, b = self.ready(), self.ready()
        one, two = self.shipment(a, carrier=p2.unique()), self.shipment(b, carrier=p2.unique(), charge=250000)
        first, second = invoices.issue(a.db, COUNTER, one, year=YEAR), invoices.issue(b.db, COUNTER, two, year=YEAR)
        self.assertRegex(first["invoice_no"], r"^INV-NBO-2026-\d{6}$")
        self.assertNotEqual(first["invoice_no"], second["invoice_no"], "each computer has its own block of numbers")
        with self.assertRaises(ValueError):
            invoices.issue(a.db, COUNTER, one, year=YEAR)                          # already has one
        a.sync(); b.sync(); a.sync()
        self.assertEqual(a.digest(), b.digest())
        self.assertEqual([i["invoice_no"] for i in invoices.for_shipment(b.db, one)], [first["invoice_no"]])
        self.assertEqual(self.server(f"SELECT status, total_minor, currency FROM invoices WHERE id = '{first['id']}'"), [{"status": "issued", "total_minor": 100000, "currency": "KES"}])
        with self.assertRaises(NotAllowed):
            invoices.issue(a.db, WAREHOUSE, one, year=YEAR)

    def test_a_voided_invoice_stays_on_record_its_number_is_never_reused_and_a_new_one_can_follow(self):
        a, b = self.ready(), self.ready()
        sid = self.shipment(a, carrier=p2.unique())
        first = invoices.issue(a.db, COUNTER, sid, year=YEAR)
        a.sync(); b.sync()
        for who, error in ((COUNTER, NotAllowed), (WAREHOUSE, NotAllowed)):
            with self.assertRaises(error):
                invoices.void(b.db, who, first["id"], "wrong")
        with self.assertRaises(ValueError):
            invoices.void(b.db, MANAGER, first["id"], "  ")
        invoices.void(b.db, MANAGER, first["id"], "Customer name was wrong")
        with self.assertRaises(ValueError):
            invoices.void(b.db, ACCOUNTANT, first["id"], "again")                   # already voided
        b.sync(); a.sync()
        self.assertEqual(invoices.get(a.db, first["id"])["status"], "voided")
        self.assertIsNone(invoices.active_for(a.db, sid))
        shipments.add_charge(a.db, COUNTER, sid, "packaging", 5000, "Extra box")      # the charges changed, so a new invoice is needed
        second = invoices.issue(a.db, COUNTER, sid, year=YEAR)
        self.assertNotEqual(second["invoice_no"], first["invoice_no"])
        self.assertEqual(second["total_minor"], 105000)
        invoices.void(a.db, ACCOUNTANT, second["id"], "Issued by mistake")          # an accountant may void too
        a.sync(); b.sync(); a.sync()
        self.assertEqual({r["invoice_no"]: r["status"] for r in self.server(f"SELECT invoice_no, status FROM invoices WHERE shipment_id = '{sid}'")}, {first["invoice_no"]: "voided", second["invoice_no"]: "voided"})
        self.assertEqual(self.server(f"SELECT void_reason FROM invoices WHERE id = '{first['id']}'"), [{"void_reason": "Customer name was wrong"}])
        self.assertEqual(a.digest(), b.digest())

    def test_the_server_refuses_invoices_that_do_not_match_the_charges_or_the_numbers(self):
        a = self.ready()
        sid = self.shipment(a, carrier=p2.unique())
        a.sync()
        with a.db.get_db() as conn:
            row = conn.execute("SELECT next FROM number_blocks WHERE scope = 'invoice' AND next <= last ORDER BY id LIMIT 1").fetchone()
        mine = f"INV-NBO-2026-{row['next']:06d}"                                      # a number that really is in this computer's block
        good = {"shipment_id": sid, "currency": "KES", "total_minor": 100000, "lines": [["Freight", 100000]], "bill_to": {"name": "X"}}
        cases = [({**good, "invoice_no": "INV-NBO-2026-999999"}, "block"),                         # a number that is not this computer's
                 ({**good, "invoice_no": "LBC-NBO-2026-000001"}, "Bad invoice number"),
                 ({**good, "invoice_no": mine, "total_minor": 5, "lines": [["Freight", 5]]}, "charges changed"),
                 ({**good, "invoice_no": mine, "lines": [["Freight", 99999]]}, "does not add up"),
                 ({**good, "invoice_no": mine, "currency": "USD"}, "currency"),
                 ({**good, "invoice_no": mine, "lines": []}, "needs its lines")]
        for n, (data, _) in enumerate(cases):
            a.raw_mutation("invoice.issue", "invoices", f"a0000000-0000-4000-8000-00000000000{n}", data, user=COUNTER)
        a.raw_mutation("invoice.void", "invoices", "a0000000-0000-4000-8000-000000000099", {"reason": "x"}, user=MANAGER)
        report = a.sync()
        self.assertEqual(len(report.rejected), len(cases) + 1, report.rejected)
        for (_, expected), (_, why) in zip(cases, report.rejected):
            self.assertIn(expected.lower(), why.lower())
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM invoices WHERE shipment_id = '{sid}'")[0]["n"], 0)

    def test_the_printed_invoice_is_frozen_shows_its_number_and_says_voided_when_it_is(self):
        a = self.ready()
        sid = self.shipment(a, carrier=p2.unique())
        issued = invoices.issue(a.db, COUNTER, sid, year=YEAR)
        shipments.add_charge(a.db, COUNTER, sid, "other", 99999, "Added after the invoice")
        out = Path(tempfile.mkdtemp())
        service.print_document(a.db, {"id": COUNTER, "name": "Counter"}, "invoice", issued["id"], pdf_path=str(out / "a.pdf"))
        from pypdf import PdfReader
        text = " ".join(PdfReader(str(out / "a.pdf")).pages[0].extract_text().split())
        self.assertIn(issued["invoice_no"], text)
        self.assertIn("KES 1,000.00", text)
        self.assertNotIn("Added after the invoice", text, "charges added later are not on the issued invoice")
        self.assertIn("KES 1,999.99", text, "but the balance on the day of printing does include them")
        self.assertNotIn("VOIDED", text)
        invoices.void(a.db, MANAGER, issued["id"], "Wrong customer")
        service.print_document(a.db, {"id": COUNTER, "name": "Counter"}, "invoice", issued["id"], pdf_path=str(out / "b.pdf"), reason="copy for the file")
        voided = " ".join(PdfReader(str(out / "b.pdf")).pages[0].extract_text().split())
        self.assertIn("VOIDED", voided)
        self.assertIn("Wrong customer", voided)

    def test_the_invoices_report_lists_both_and_only_counts_the_issued(self):
        a = self.ready()
        keep, drop = self.shipment(a, carrier=p2.unique(), charge=30000), self.shipment(a, carrier=p2.unique(), charge=70000)
        invoices.issue(a.db, COUNTER, keep, year=YEAR)
        gone = invoices.issue(a.db, COUNTER, drop, year=YEAR)
        invoices.void(a.db, MANAGER, gone["id"], "duplicate")
        from database.queries import rates
        today = rates.business_date()
        report = reports.run(a.db, MANAGER, "invoices", start=today, end=today)
        rows = [r for r in report.rows if r[0].startswith("INV-")]
        mine = [r for r in rows if r[2] in (shipments.get_shipment(a.db, keep)["ref"], shipments.get_shipment(a.db, drop)["ref"])]
        self.assertEqual(sorted((r[5], r[6]) for r in mine), [(30000, "Issued"), (70000, "VOIDED")])
        total = next(r for r in report.rows if r[0] == "TOTAL ISSUED KES")
        self.assertGreaterEqual(total[5], 30000)
        self.assertNotIn(70000, [r[5] for r in report.rows if r[0] == "TOTAL ISSUED KES"])
        summary = reports.daily_summary(a.db, today)
        self.assertTrue(any(r[0].startswith("Invoices voided") and r[3] >= 70000 for r in summary.rows))
        self.assertIn("invoices", reports.allowed("accountant"))
        self.assertTrue(reports.REPORTS["invoices"])


if __name__ == "__main__":
    unittest.main()
