"""The Phase 2b pages (lists editor, change, swap, Dispatch, the lock), driven like a person would drive them. Screenshots in tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app_context import AppContext
from database.queries import customers, manifests, payments, reference, shipments
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.list_dialogs import ListsDialog, SwapDialog
from ui.dialogs.manifest_dialogs import HandoverDialog, NewManifestDialog, UnlockDialog
from ui.dialogs.shipment_dialogs import PaymentDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class Phase2bScreens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S3", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S3", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S3", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def window(self, role="manager", ctx=None):
        if ctx is None:
            ctx = AppContext(tempfile.mkdtemp(prefix="p2b_"), machine_id=device_id())
            code = admin_call("POST", "enrolment-codes", {"tenant_id": "S3", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            ctx.enroll(URL, code)
            run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name, size=(1280, 820)):
        widget.resize(*size)
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def packed(self, ctx, carrier="DHL", tracking="TRK-1", charge=100000, currency="KES"):
        user = self.ids["counter"]
        cid = customers.create_customer(ctx.db, user, "Ali Mohamed", "0700 111 222")
        made = shipments.create_shipment(ctx.db, user, cid, RECIPIENT, [PACKAGE], [{"kind": "freight", "amount_minor": charge}], currency, year=ctx.year(), carrier=carrier, tracking_no=tracking)
        for step in ("RECEIVED", "PACKED"):
            shipments.add_event(ctx.db, user, made["id"], step)
        return made["id"]

    def test_a_manager_edits_the_lists_and_the_new_shipment_page_offers_them(self):
        window = self.window("manager")
        ctx = window.ctx
        dialog = ListsDialog(ctx, window.user)
        dialog.name.setText("TNT Express")
        self.assertIsNone(dialog.add())
        dialog.which.setCurrentIndex(0)
        dialog.table.selectRow(next(r for r, i in enumerate(dialog.items) if i["name"] == "DPD"))
        dialog.toggle()
        self.assertEqual(dialog.message.text(), "")
        self.shot(dialog, "lists_dialog", (560, 560))
        page = window.pages["new_shipment"]
        page.refresh()
        offered = [page.carrier.itemText(i) for i in range(page.carrier.count())]
        self.assertIn("TNT Express", offered)
        self.assertNotIn("DPD", offered)
        self.assertIn("Clothing and textiles", [page.editors[0].description.itemText(i) for i in range(page.editors[0].description.count())])
        counter_window = self.window("counter", ctx)
        self.assertFalse(any(isinstance(w, QPushButton) and w.text() == "Edit the lists..." for w in counter_window.findChildren(QPushButton)))
        self.assertIsNone(counter_window.management)

    def test_overpaying_shows_the_change_and_records_it(self):
        window = self.window("counter")
        ctx = window.ctx
        sid = self.packed(ctx, tracking="TRK-CH")
        dialog = PaymentDialog(ctx, window.user, shipments.get_shipment(ctx.db, sid))
        dialog.amount.setText("1500")
        self.assertFalse(dialog.change_note.isHidden())
        self.assertIn("KES 500.00", dialog.change_note.text())
        self.shot(dialog, "payment_with_change", (440, 520))
        self.assertTrue(dialog.submit())
        self.assertEqual(dialog.change, (50000, "KES"))
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["totals"]["balance_minor"], 0)
        page = window.pages["shipments"]
        page.open_shipment(sid)
        self.assertIn("Change given back: KES 500.00", " ".join(w.text() for w in page.detail.findChildren(QLabel)))
        self.shot(window, "shipment_with_change")

    def test_a_swap_is_recorded_by_a_manager_and_shown(self):
        window = self.window("manager")
        dialog = SwapDialog(window.ctx, window.user)
        dialog.got_amount.setText("100")
        dialog.gave_amount.setText("12950")
        self.assertIn("129.50", dialog.rate_text.text())
        self.assertTrue(dialog.submit())
        window.management.refresh()
        self.assertIn("Swap: received USD 100.00, paid out KES 12,950.00", window.management.swap_text.text())
        self.shot(window.management, "management_lists_and_swaps")
        accountant = self.window("accountant", window.ctx)
        accountant.pages["balances"].refresh()
        self.assertFalse(accountant.pages["balances"].swap_button.isHidden())

    def test_the_dispatch_tab_from_empty_to_handed_over_and_locked(self):
        window = self.window("warehouse")
        ctx = window.ctx
        sid = self.packed(ctx, carrier="Aramex", tracking="ARX-77")
        page = window.pages["dispatch"]
        window.tabs.setCurrentWidget(page)
        page.refresh()
        self.shot(window, "dispatch_empty")
        dialog = NewManifestDialog(ctx, window.user)
        dialog.carrier.setCurrentText("Aramex")
        self.assertTrue(dialog.submit())
        page.refresh()
        page.select(dialog.created["id"])
        self.assertEqual(page.shown["status"], "draft")
        self.assertEqual(page.ready.count(), 1)
        page.add_shipment()
        self.assertEqual(page.shown["packages"], 1)
        self.shot(window, "dispatch_draft")
        with mock.patch("ui.tabs.dispatch_tab.show_info"):
            page.seal()
        self.assertEqual(page.shown["status"], "sealed")
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["derived_status"], "MANIFESTED")
        wrong = HandoverDialog(ctx, window.user, page.shown)
        wrong.counted.setText("5")
        wrong.who.setText("Courier Joe")
        self.assertFalse(wrong.submit())
        self.assertIn("count does not match", wrong.message.text())
        right = HandoverDialog(ctx, window.user, page.shown)
        right.counted.setText("1")
        right.who.setText("Courier Joe")
        right.ref.setText("ID 4455")
        self.assertTrue(right.submit())
        page.refresh()
        self.assertEqual(page.shown["status"], "dispatched")
        self.shot(window, "dispatch_handed_over")
        # the shipment page now shows the lock, and its carrier button is off
        window.tabs.setCurrentWidget(window.pages["shipments"])
        window.pages["shipments"].open_shipment(sid)
        shown = window.pages["shipments"]
        texts = " ".join(w.text() for w in shown.detail.findChildren(QLabel))
        self.assertIn("LOCKED since the handover", texts)
        carrier_button = next(w for w in shown.detail.findChildren(QPushButton) if w.text().startswith("Carrier and tracking"))
        self.assertFalse(carrier_button.isEnabled())
        self.shot(window, "shipment_locked")

    def test_a_manager_unlocks_with_a_reason(self):
        window = self.window("manager")
        ctx = window.ctx
        sid = self.packed(ctx, carrier="UPS", tracking="UPS-1")
        man = manifests.create(ctx.db, window.user["id"], "UPS", year=ctx.year())
        manifests.add_shipment(ctx.db, window.user["id"], man["id"], sid)
        manifests.seal(ctx.db, window.user["id"], man["id"])
        manifests.dispatch(ctx.db, window.user["id"], man["id"], "Driver", packages_counted=1)
        dialog = UnlockDialog(ctx, window.user, shipments.get_shipment(ctx.db, sid))
        self.assertFalse(dialog.submit())
        self.assertIn("reason", dialog.message.text())
        dialog.reason.setText("Wrong tracking number was typed")
        self.assertTrue(dialog.submit())
        shipments.update_fields(ctx.db, window.user["id"], sid, tracking_no="UPS-2")
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["tracking_no"], "UPS-2")


if __name__ == "__main__":
    unittest.main()
