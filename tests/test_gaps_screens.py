"""The invoice and attachment screens, driven like a person would drive them. Screenshots in tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton

from app_context import AppContext
from database.queries import attachments, customers, invoices, shipments
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.attachment_dialogs import AddAttachmentDialog, ViewAttachmentDialog
from ui.dialogs.manifest_dialogs import VoidInvoiceDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class GapScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S8", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S8", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S8", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def window(self, role, ctx=None):
        if ctx is None:
            ctx = AppContext(tempfile.mkdtemp(prefix="p8_"), machine_id=device_id())
            code = admin_call("POST", "enrolment-codes", {"tenant_id": "S8", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            ctx.enroll(URL, code)
            run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shipment(self, ctx):
        cid = customers.create_customer(ctx.db, self.ids["counter"], "Ali Mohamed", "0700 111 222")
        return shipments.create_shipment(ctx.db, self.ids["counter"], cid, RECIPIENT, [PACKAGE], [{"kind": "freight", "amount_minor": 450000}], "KES", year=ctx.year(), carrier="DHL", tracking_no="T1")["id"]

    def picture(self) -> Path:
        path = Path(tempfile.mkdtemp()) / "proof.png"
        image = QImage(640, 480, QImage.Format.Format_RGB32)
        image.fill(QColor("#3366aa"))
        image.save(str(path), "PNG")
        return path

    def labels(self, page):
        return " ".join(w.text() for w in page.detail.findChildren(QLabel))

    def test_invoice_issue_print_and_void_from_the_shipment_page(self):
        window = self.window("counter")
        ctx = window.ctx
        sid = self.shipment(ctx)
        page = window.pages["shipments"]
        window.tabs.setCurrentWidget(page)
        page.open_shipment(sid)
        self.assertIn("No invoice yet", self.labels(page))
        self.assertFalse(any(b.text().startswith("Void the invoice") for b in page.detail.findChildren(QPushButton)), "a counter cannot void")
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            page.invoice()
        self.assertEqual(invoices.for_shipment(ctx.db, sid), [], "declining issues nothing")
        stub = mock.MagicMock()
        stub.return_value.exec.return_value = False
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), mock.patch("ui.tabs.shipments_tab.PrintDialog", stub):
            page.invoice()
        (issued,) = invoices.for_shipment(ctx.db, sid)
        self.assertRegex(issued["invoice_no"], r"^INV-NBO-\d{4}-\d{6}$")
        self.assertEqual(stub.call_args[0][3], issued["id"], "the print dialog opens for the invoice that was just issued")
        with mock.patch("ui.tabs.shipments_tab.PrintDialog", stub):
            page.invoice()                                                           # a second press prints the same invoice, it does not issue another
        self.assertEqual(len(invoices.for_shipment(ctx.db, sid)), 1)
        page.open_shipment(sid)
        self.assertIn(issued["invoice_no"], self.labels(page))
        boss = self.window("manager", ctx)
        boss_page = boss.pages["shipments"]
        boss.tabs.setCurrentWidget(boss_page)
        boss_page.open_shipment(sid)
        self.assertTrue(any(b.text().startswith("Void the invoice") for b in boss_page.detail.findChildren(QPushButton)))
        dialog = VoidInvoiceDialog(ctx, boss.user, issued)
        self.assertFalse(dialog.submit())
        self.assertIn("reason", dialog.message.text())
        dialog.reason.setText("Wrong customer name")
        self.assertTrue(dialog.submit())
        boss_page.open_shipment(sid)
        self.assertIn("VOIDED invoice", self.labels(boss_page))
        boss.resize(1280, 1100)
        boss.grab().save(str(SCREENS / "invoice_voided.png"))

    def test_attach_view_and_the_offline_message(self):
        window = self.window("warehouse")
        ctx = window.ctx
        sid = self.shipment(ctx)
        dialog = AddAttachmentDialog(ctx, window.user, shipments.get_shipment(ctx.db, sid), "delivery_photo")
        self.assertFalse(dialog.submit())
        self.assertIn("Choose a file", dialog.message.text())
        dialog.path = str(self.picture())
        dialog.note.setText("left with the guard")
        self.assertTrue(dialog.submit())
        page = window.pages["shipments"]
        window.tabs.setCurrentWidget(page)
        page.open_shipment(sid)
        self.assertEqual(page.file_table.rowCount(), 1)
        self.assertEqual(page.file_table.item(0, 1).text(), "Delivery photo")
        page.file_table.selectRow(0)
        window.resize(1280, 1000)
        window.grab().save(str(SCREENS / "attachments_panel.png"))
        (item,) = attachments.for_shipment(ctx.db, sid)
        view = ViewAttachmentDialog(ctx, item)
        self.assertIsNotNone(view.view.pixmap())
        view.grab().save(str(SCREENS / "attachment_view.png"))
        with ctx.db.get_db(write=True) as conn:                                      # as if the file has not arrived from the other computer yet
            conn.execute("DELETE FROM attachment_files WHERE id = ?", (item["id"],))
        ctx.api.base_url = "http://127.0.0.1:9"
        gone = ViewAttachmentDialog(ctx, item)
        self.assertIn("has not reached this computer yet", gone.message.text())
        ctx.api.base_url = URL


if __name__ == "__main__":
    unittest.main()
