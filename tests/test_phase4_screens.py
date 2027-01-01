"""The Phase 4 screens (Operations, Day closing), driven like a person would drive them. Screenshots in tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app_context import AppContext
from database.queries import customers, dayclose, manifests, operations, payments, rates, shipments
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.operations_dialogs import DeliveryDialog, PackDialog, StepDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme
from ui.tabs.dayclose_tab import DecisionDialog

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class Phase4Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S5", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S5", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S5", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def window(self, role="warehouse", ctx=None):
        if ctx is None:
            ctx = AppContext(tempfile.mkdtemp(prefix="p4_"), machine_id=device_id())
            code = admin_call("POST", "enrolment-codes", {"tenant_id": "S5", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            ctx.enroll(URL, code)
            run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name, size=(1280, 820)):
        widget.resize(*size)
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def registered(self, ctx, packages=2, carrier="DHL"):
        user = self.ids["counter"]
        cid = customers.create_customer(ctx.db, user, "Ali Mohamed", "0700 111 222")
        return shipments.create_shipment(ctx.db, user, cid, RECIPIENT, [PACKAGE] * packages, [{"kind": "freight", "amount_minor": 150000}], "KES", year=ctx.year(), carrier=carrier, tracking_no="T-1")["id"]

    def select(self, page, sid):
        for r in range(page.table.rowCount()):
            if page.table.item(r, 0).data(256) == sid:
                page.table.selectRow(r)
                return
        self.fail("the shipment is not on the board")

    def buttons(self, page):
        return [b.text() for b in page.detail.findChildren(QPushButton)]

    def test_a_parcel_goes_from_registered_to_delivered_through_the_operations_tab(self):
        window = self.window("warehouse")
        ctx = window.ctx
        sid = self.registered(ctx)
        page = window.pages["operations"]
        window.tabs.setCurrentWidget(page)
        page.refresh()
        self.select(page, sid)
        self.assertEqual(self.buttons(page)[:1], ["Receive at the branch"])
        self.shot(window, "operations_board")
        page.receive()
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["derived_status"], "RECEIVED")
        self.assertIn("Weigh and pack...", self.buttons(page))
        dialog = PackDialog(ctx, window.user, shipments.get_shipment(ctx.db, sid))
        dialog.table.cellWidget(0, 1).setValue(3.4)
        dialog.table.cellWidget(1, 1).setValue(0)
        self.assertFalse(dialog.submit())
        self.assertIn("weight", dialog.message.text())
        dialog.table.cellWidget(1, 1).setValue(2.9)
        dialog.notes.setPlainText("Bubble wrap")
        self.shot(dialog, "pack_dialog", (700, 460))
        self.assertTrue(dialog.submit())
        got = shipments.get_shipment(ctx.db, sid)
        self.assertEqual((got["derived_status"], [p["weight_g"] for p in got["packages"]], got["packaging_notes"]), ("PACKED", [3400, 2900], "Bubble wrap"))
        # a hold needs a reason
        hold = StepDialog(ctx, window.user, got, ["ON_HOLD"], "Put on hold")
        self.assertFalse(hold.submit())
        self.assertIn("reason", hold.message.text())
        hold.note.setText("Customer asked to wait")
        self.assertTrue(hold.submit())
        page.refresh()
        self.select(page, sid)
        self.assertIn("Release or cancel...", self.buttons(page))
        window.tabs.setCurrentWidget(page)
        self.shot(window, "operations_hold")
        shipments.add_event(ctx.db, self.ids["warehouse"], sid, "PACKED")
        man = manifests.create(ctx.db, window.user["id"], "DHL", year=ctx.year())
        manifests.add_shipment(ctx.db, window.user["id"], man["id"], sid)
        manifests.seal(ctx.db, window.user["id"], man["id"])
        manifests.dispatch(ctx.db, window.user["id"], man["id"], "Courier", packages_counted=2)
        page.refresh()
        self.select(page, sid)
        self.assertIn("Confirm delivery...", self.buttons(page))
        delivery = DeliveryDialog(ctx, window.user, shipments.get_shipment(ctx.db, sid))
        self.assertFalse(delivery.submit())
        self.assertIn("who received", delivery.message.text().lower())
        delivery.receiver.setText("Amina Hassan")
        self.assertTrue(delivery.submit())
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["derived_status"], "DELIVERED")
        page.refresh()
        self.assertEqual(page.table.rowCount() == 0 or all(page.table.item(r, 0).data(256) != sid for r in range(page.table.rowCount())), True)

    def test_the_custody_timeline_on_screen_names_who_did_what(self):
        window = self.window("manager")
        ctx = window.ctx
        sid = self.registered(ctx, 1)
        operations.receive(ctx.db, self.ids["warehouse"], sid)
        page = window.pages["operations"]
        page.refresh()
        self.select(page, sid)
        text = " ".join(w.text() for w in page.detail.findChildren(QLabel))
        self.assertIn("Received", text)
        self.assertIn("Warehouse Person", text)
        window.tabs.setCurrentWidget(page)
        self.shot(window, "operations_custody")

    def test_the_day_closing_tab_counts_each_currency_and_a_second_person_approves(self):
        window = self.window("counter")
        ctx = window.ctx
        sid = self.registered(ctx, 1)
        rates.set_rate(ctx.db, self.ids["manager"], "130")
        payments.record_payment(ctx.db, self.ids["counter"], sid, 200000, "KES", "cash", year=ctx.year(), give_change_in="KES")
        page = window.pages["day_close"]
        window.tabs.setCurrentWidget(page)
        page.day.setText((date.fromisoformat(rates.business_date()) - timedelta(days=6)).isoformat())      # an earlier day with no takings
        page.refresh()
        page.inputs["KES"]["counted"].setText("10")
        self.assertIn("Over by", page.inputs["KES"]["variance"].text())
        page.close_day()
        self.assertIn("over", page.message.text())
        page.inputs["KES"]["note"].setText("A customer left a tip")
        with mock.patch("ui.tabs.dayclose_tab.show_info"):
            page.close_day()
        page.refresh()
        self.assertIn("Closed by Counter Person", page.inputs["KES"]["status"].text())
        self.assertTrue(page.inputs["USD"]["counted"].isEnabled())
        self.shot(window, "day_closing")
        # today's figure shows the cash that really moved: 2,000 in and 500 change out
        page.today()
        self.assertIn("KES 1,500.00", page.inputs["KES"]["expected"].text())
        # the manager approves from their own window
        boss = self.window("manager", ctx)
        boss_page = boss.pages["day_close"]
        boss_page.day.setText((date.fromisoformat(rates.business_date()) - timedelta(days=6)).isoformat())
        boss_page.refresh()
        self.assertFalse(boss_page.approve_button.isHidden())
        pending = next(c for c in boss_page.rows if c["status"] == "pending")
        dialog = DecisionDialog(ctx, boss.user, pending, False)
        self.assertFalse(dialog.submit())
        dialog.note.setText("Please recount")
        self.assertTrue(dialog.submit())
        boss_page.refresh()
        boss.tabs.setCurrentWidget(boss_page)
        self.shot(boss, "day_closing_manager")
        clerk = self.window("counter", ctx).pages["day_close"]
        clerk.refresh()
        self.assertTrue(clerk.approve_button.isHidden())


if __name__ == "__main__":
    unittest.main()
