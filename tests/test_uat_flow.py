"""The UAT script (docs/UAT-SCRIPT.md) walked through by machine on two computers and the real Worker: register, pay, print, pack, dispatch, deliver, close the day, work offline, reconnect."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date
from pathlib import Path

from PySide6.QtWidgets import QApplication

from database.queries import customers, dayclose, invoices, manifests, operations, payments, rates, reports, review, shipments
from database.queries.permissions import NotAllowed
from printing import service
from sync import remote
from tests import test_phase2b as p2
from tests.test_phase2b import COUNTER, MANAGER, WAREHOUSE, YEAR
from tests.test_sync_engine import SyncBase

app = QApplication.instance() or QApplication([])
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PKG = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class UatFlow(p2.Base):
    def test_a_day_at_the_branch_from_the_first_shipment_to_the_closing_count(self):
        a, b = self.ready(), self.ready()                         # counter's computer and warehouse's computer
        out = Path(tempfile.mkdtemp())
        user = lambda pc, key: {"id": key, "name": key}  # noqa: E731
        rates.set_rate(a.db, MANAGER, "130")
        # 2-3: register and pay with change; a USD shipment paid partly in shillings
        carrier = p2.unique("Carrier")
        cid = customers.create_customer(a.db, COUNTER, "Ali Mohamed", "0700 111 222")
        kes = shipments.create_shipment(a.db, COUNTER, cid, RECIPIENT, [PKG, PKG], [{"kind": "freight", "amount_minor": 450000}], "KES", year=YEAR)["id"]
        paid = payments.record_payment(a.db, COUNTER, kes, 500000, "KES", "cash", year=YEAR, give_change_in="KES")
        self.assertEqual((paid["change_minor"], shipments.get_shipment(a.db, kes)["totals"]["balance_minor"]), (50000, 0))
        usd = shipments.create_shipment(a.db, COUNTER, cid, RECIPIENT, [PKG], [{"kind": "freight", "amount_minor": 20000}], "USD", year=YEAR)["id"]
        payments.record_payment(a.db, COUNTER, usd, 1300000, "KES", "mpesa", year=YEAR, usd_in_kes="130")         # KES 13,000 = USD 100
        self.assertEqual(shipments.get_shipment(a.db, usd)["totals"]["balance_minor"], 10000)
        # 5-6: printing and a marked reprint
        labels = service.print_document(a.db, user(a, COUNTER), "label", kes, pdf_path=str(out / "l.pdf"))
        self.assertEqual((labels["kind"], labels["pages"]), ("original", 2))
        with self.assertRaises(service.NeedReason):
            service.print_document(a.db, user(a, COUNTER), "label", kes, pdf_path=str(out / "l2.pdf"))
        self.assertEqual(service.print_document(a.db, user(a, COUNTER), "label", kes, pdf_path=str(out / "l2.pdf"), reason="torn")["kind"], "reprint")
        self.assertEqual(service.print_document(a.db, user(a, COUNTER), "consignment_note", kes, pdf_path=str(out / "note.pdf"))["status"], "sent")
        invoice = invoices.issue(a.db, COUNTER, kes, year=YEAR)
        self.assertRegex(invoice["invoice_no"], r"^INV-NBO-2026-\d{6}$")
        self.assertEqual(service.print_document(a.db, user(a, COUNTER), "invoice", invoice["id"], pdf_path=str(out / "invoice.pdf"))["status"], "sent")
        self.assertEqual(service.print_document(a.db, user(a, COUNTER), "receipt", paid["id"], pdf_path=str(out / "r.pdf"))["status"], "sent")
        # 7-8: the warehouse computer sees it, receives and packs with real weights; carrier booked
        a.sync(); b.sync()
        operations.receive(b.db, WAREHOUSE, kes)
        packages = shipments.get_shipment(b.db, kes)["packages"]
        operations.pack(b.db, WAREHOUSE, kes, [{"id": p["id"], "weight_g": 3000, "length_mm": 400, "width_mm": 300, "height_mm": 250} for p in packages], "bubble wrap")
        b.sync(); a.sync()
        self.assertEqual([p["weight_g"] for p in shipments.get_shipment(a.db, kes)["packages"]], [3000, 3000])
        shipments.update_fields(a.db, COUNTER, kes, carrier=carrier, tracking_no="TRK-UAT-1")
        a.sync(); b.sync()
        # 9-11: manifest, wrong count refused, handover, the lock, a manager's unlock
        man = manifests.create(b.db, WAREHOUSE, carrier, year=YEAR)
        manifests.add_shipment(b.db, WAREHOUSE, man["id"], kes)
        manifests.seal(b.db, WAREHOUSE, man["id"])
        with self.assertRaises(ValueError):
            manifests.dispatch(b.db, WAREHOUSE, man["id"], "Driver", packages_counted=1)
        manifests.dispatch(b.db, WAREHOUSE, man["id"], "Courier Joe", "ID 77", packages_counted=2)
        b.sync(); a.sync()
        self.assertEqual(shipments.get_shipment(a.db, kes)["derived_status"], "HANDED_TO_CARRIER")
        with self.assertRaises(ValueError):
            shipments.update_fields(a.db, COUNTER, kes, carrier="Other")
        manifests.set_lock(a.db, MANAGER, kes, False, "wrong tracking number")
        shipments.update_fields(a.db, MANAGER, kes, tracking_no="TRK-UAT-2")
        # 12-13: tracking, delivery, custody; holds need reasons
        shipments.add_event(a.db, WAREHOUSE, kes, "IN_TRANSIT", "left Nairobi")
        operations.confirm_delivery(a.db, COUNTER, kes, "Amina Hassan", date.today().isoformat(), "signed")
        self.assertEqual(shipments.get_shipment(a.db, kes)["derived_status"], "DELIVERED")
        whats = {s["what"] for step in operations.custody(a.db, kes)["packages"].values() for s in step["steps"]}
        self.assertTrue({"RECEIVED", "PACKED", "ON_MANIFEST", "HANDOVER", "IN_TRANSIT", "DELIVERY_CONFIRMED"} <= whats)
        with self.assertRaises(ValueError):
            operations.hold(a.db, WAREHOUSE, usd, "")
        # 14: a reversal by a manager with a reason keeps both entries
        first_payment = next(p for p in shipments.get_shipment(a.db, usd)["payments"] if p["entry_type"] == "payment")
        with self.assertRaises(NotAllowed):
            payments.reverse_payment(a.db, COUNTER, first_payment["id"], "wrong")
        payments.reverse_payment(a.db, MANAGER, first_payment["id"], "entered on the wrong shipment")
        self.assertEqual(shipments.get_shipment(a.db, usd)["totals"]["balance_minor"], 20000)
        # 15-16: day closing in both currencies with a difference, then approval by someone else
        figures = dayclose.expected(a.db, rates.business_date())
        self.assertEqual(figures["KES"]["cash_received"] - figures["KES"]["change_given"], 450000, "cash counts only cash, minus the change given back")
        with self.assertRaises(ValueError):
            dayclose.close_day(a.db, COUNTER, rates.business_date(), {"KES": {"counted_minor": figures["KES"]["expected"] - 100}})
        ids = dayclose.close_day(a.db, COUNTER, rates.business_date(), {"KES": {"counted_minor": figures["KES"]["expected"] - 100, "note": "KES 1 short, coin for the guard"}, "USD": {"counted_minor": figures["USD"]["expected"]}})
        a.sync(); b.sync()
        with self.assertRaises(NotAllowed):
            dayclose.decide(b.db, COUNTER, ids[0], True)
        for closing in dayclose.closings(b.db, rates.business_date()):
            dayclose.decide(b.db, MANAGER, closing["id"], True)
        # 17: the reports agree with the screens, per currency
        summary = reports.daily_summary(b.db, rates.business_date())
        self.assertEqual({r[1]: r[3] for r in summary.rows if r[0] == "Billed (charges added)"}, {"KES": 450000, "USD": 20000})
        outstanding = {r[0][6:]: r[8] for r in reports.outstanding(b.db).rows if r[0].startswith("TOTAL ")}
        self.assertEqual(outstanding, {c: v["owed_minor"] for c, v in shipments.outstanding(b.db)["by_currency"].items()})
        # 18: the owner's phone
        viewer = remote.create_viewer(a.api, MANAGER, "Owner Phone", "482913")
        self.assertRegex(viewer["id"], r"^ownerphone\d{3}$")
        # 19-20: offline on both computers, then reconnect; a weight edited on both computers goes to review
        offline_a = shipments.create_shipment(a.db, COUNTER, cid, RECIPIENT, [PKG], [{"kind": "freight", "amount_minor": 1000}], "KES", year=YEAR)["id"]
        offline_b = shipments.create_shipment(b.db, COUNTER, customers.create_customer(b.db, COUNTER, "Fatuma Noor", "0700 222 333"), RECIPIENT, [PKG], [{"kind": "freight", "amount_minor": 2000}], "KES", year=YEAR)["id"]
        a.sync(); b.sync(); a.sync()
        self.assertEqual({offline_a, offline_b} <= {s["id"] for s in shipments.list_shipments(a.db)} and {offline_a, offline_b} <= {s["id"] for s in shipments.list_shipments(b.db)}, True)
        refs = [s["ref"] for s in shipments.list_shipments(a.db)]
        self.assertEqual(len(refs), len(set(refs)), "no reference number was used twice")
        weight_target = shipments.get_shipment(a.db, offline_a)["packages"][0]["id"]
        shipments.update_package(a.db, COUNTER, weight_target, weight_g=4000)
        shipments.update_package(b.db, WAREHOUSE, weight_target, weight_g=4300)
        a.sync(); b.sync(); a.sync()
        open_items = review.list_open(a.db)
        self.assertTrue(open_items, "the clash is waiting for a manager")
        review.resolve(a.db, MANAGER, open_items[0]["id"], "accept", "the warehouse scale is right")
        a.sync(); b.sync(); a.sync(); b.sync()
        self.assertEqual(a.digest(), b.digest(), "both computers hold exactly the same data at the end")


if __name__ == "__main__":
    unittest.main()
