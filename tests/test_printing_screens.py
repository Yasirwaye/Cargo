"""The printing screens, driven like a person would drive them (headless). Screenshots in tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app_context import AppContext
from database.queries import customers, invoices, manifests, payments, shipments
from printing import service
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.print_dialogs import HistoryDialog, PrintDialog, PrintSettingsDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class PrintScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S4", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S4", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S4", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def window(self, role="counter", ctx=None):
        if ctx is None:
            ctx = AppContext(tempfile.mkdtemp(prefix="pr_"), machine_id=device_id())
            code = admin_call("POST", "enrolment-codes", {"tenant_id": "S4", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            ctx.enroll(URL, code)
            run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name, size=(900, 700)):
        widget.resize(*size)
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def shipment(self, ctx):
        user = self.ids["counter"]
        cid = customers.create_customer(ctx.db, user, "Ali Mohamed", "0700 111 222")
        made = shipments.create_shipment(ctx.db, user, cid, RECIPIENT, [PACKAGE, PACKAGE], [{"kind": "freight", "amount_minor": 150000}], "KES", year=ctx.year(), carrier="DHL", tracking_no="D-1")
        return made["id"]

    def test_print_labels_then_the_reprint_flow_and_the_history(self):
        window = self.window("counter")
        ctx = window.ctx
        sid = self.shipment(ctx)
        out = Path(tempfile.mkdtemp())
        packages = shipments.get_shipment(ctx.db, sid)["packages"]
        dialog = PrintDialog(ctx, window.user, "label", sid, packages=packages)
        self.assertEqual(len(dialog.package_boxes), 2)
        dialog.pdf_path = str(out / "labels.pdf")
        dialog.copies.setValue(2)
        self.shot(dialog, "print_dialog")
        self.assertTrue(dialog.submit())
        self.assertEqual((dialog.result["kind"], dialog.result["pages"]), ("original", 4))
        self.assertTrue((out / "labels.pdf").exists())
        # the second time it is a reprint: a reason is needed, and one label can be chosen
        again = PrintDialog(ctx, window.user, "label", sid, packages=packages)
        self.assertIn("REPRINT", " ".join(w.text() for w in again.findChildren(QLabel)))
        again.pdf_path = str(out / "one.pdf")
        again.package_boxes[1].setChecked(False)
        self.assertFalse(again.submit())
        self.assertIn("why", again.message.text().lower())
        again.reason.setText("Label damaged")
        self.shot(again, "print_dialog_reprint")
        self.assertTrue(again.submit())
        self.assertEqual((again.result["kind"], again.result["pages"]), ("reprint", 1))
        # a printer that does not exist: the attempt fails, is kept, and can be retried
        broken = PrintDialog(ctx, window.user, "invoice", invoices.issue(ctx.db, window.user["id"], sid, year=ctx.year())["id"])
        broken.printer.addItem("Ghost printer", "Ghost printer")
        broken.printer.setCurrentIndex(broken.printer.count() - 1)
        self.assertFalse(broken.submit())
        self.assertIn("no printer called", broken.message.text())
        history = HistoryDialog(ctx, window.user)
        self.assertEqual([r for r in range(history.table.rowCount())], [0, 1, 2])
        self.shot(history, "print_history", (900, 520))
        failed = next(j for j in history.jobs if j["status"] == "failed")
        retry = PrintDialog(ctx, window.user, job=failed)
        retry.pdf_path = str(out / "invoice.pdf")
        self.assertTrue(retry.submit())
        self.assertEqual(retry.result["kind"], "original")
        history.show_jobs()
        self.assertEqual(history.table.rowCount(), 4)

    def test_the_shipment_page_has_print_buttons_and_a_receipt_needs_a_payment_selected(self):
        window = self.window("counter")
        ctx = window.ctx
        sid = self.shipment(ctx)
        payments.record_payment(ctx.db, self.ids["counter"], sid, 50000, "KES", year=ctx.year())
        page = window.pages["shipments"]
        page.open_shipment(sid)
        self.assertTrue(any(b.text().startswith("Labels") for b in page.detail.findChildren(QPushButton)))
        self.assertTrue(any(b.text().startswith("Receipt of selected") for b in page.detail.findChildren(QPushButton)))
        self.shot(window, "shipment_print_buttons", (1280, 900))

    def test_the_manager_sets_printing_up_and_prints_a_test_page_to_pdf(self):
        window = self.window("manager")
        ctx = window.ctx
        dialog = PrintSettingsDialog(ctx, window.user)
        dialog.stock.setCurrentText("100x100")
        dialog.terms.setPlainText("Our terms.")
        self.assertTrue(dialog.submit())
        self.assertEqual(service.label_size(ctx.db), (100.0, 100.0))
        self.assertEqual(ctx.db.get_setting("print_terms"), "Our terms.")
        bad = PrintSettingsDialog(ctx, window.user)
        bad.stock.setCurrentText("big")
        self.assertFalse(bad.submit())
        self.assertIn("100x150", bad.message.text())
        self.shot(PrintSettingsDialog(ctx, window.user), "print_settings", (620, 900))
        self.assertIsNotNone(window.management.print_frame)
        counter = self.window("counter", ctx)
        self.assertIsNone(counter.management)

    def test_a_manifest_is_printed_from_the_dispatch_tab(self):
        window = self.window("warehouse")
        ctx = window.ctx
        sid = self.shipment(ctx)
        for step in ("RECEIVED", "PACKED"):
            shipments.add_event(ctx.db, self.ids["counter"], sid, step)
        man = manifests.create(ctx.db, window.user["id"], "DHL", year=ctx.year())
        manifests.add_shipment(ctx.db, window.user["id"], man["id"], sid)
        dialog = PrintDialog(ctx, window.user, "manifest", man["id"])
        dialog.pdf_path = str(Path(tempfile.mkdtemp()) / "m.pdf")
        self.assertTrue(dialog.submit())
        self.assertEqual(dialog.result["pages"], 1)


if __name__ == "__main__":
    unittest.main()
