"""The Phase 2 pages, driven like a person would drive them (headless). Saves screenshots to tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from unittest import mock

from PySide6.QtWidgets import QApplication

from app_context import AppContext
from database.queries import customers, rates, shipments
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.shipment_dialogs import CarrierDialog, ChargeDialog, PackageDialog, PaymentDialog, ReverseDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)


class Phase2Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S2", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S2", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S2", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def ctx(self):
        ctx = AppContext(tempfile.mkdtemp(prefix="p2_"), machine_id=device_id())
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "S2", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        run_cycle(ctx)
        return ctx

    def window(self, role="counter", ctx=None):
        ctx = ctx or self.ctx()
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name, size=(1280, 820)):
        widget.resize(*size)
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def fill_form(self, page, **over):
        v = {"name": "Ali Mohamed", "phone": "0700 111 222", "rname": "Amina Hassan", "country": "Somalia", "city": "Mogadishu", "weight": 2.5, "freight": "1500", "pay": "1000"}
        v.update(over)
        page.sender.name.setText(v["name"])
        page.sender.phone.setText(v["phone"])
        page.recipient.name.setText(v["rname"])
        page.recipient.phone.setText("+252 61 000 0000")
        page.recipient.street.setText("Hodan district")
        page.recipient.city.setText(v["city"])
        page.recipient.country.setCurrentText(v["country"])
        first = page.editors[0]
        for spin, value in zip((first.weight, first.length, first.width, first.height), (v["weight"], 40, 30, 25)):
            spin.setValue(value)
        first.description.setEditText("Clothing and textiles")
        page.charges["freight"].setText(v["freight"])
        page.pay_amount.setText(v["pay"])
        page.pay_ref.setText("QWE123")

    def test_registering_a_shipment_through_the_form(self):
        window = self.window("counter")
        page = window.pages["new_shipment"]
        window.tabs.setCurrentWidget(page)
        with mock.patch("ui.tabs.new_shipment_tab.show_saved") as shown:
            self.assertFalse(page.save())                                           # an empty form says what is missing
            self.assertIn("customer", page.message.text())
            self.fill_form(page, rname="")
            self.assertFalse(page.save())
            self.assertIn("recipient", page.message.text())
            self.fill_form(page)
            self.assertIn("6 kg", page.chargeable.text(), "volume weight (40x30x25 cm = 6 kg) is larger than the real 2.5 kg")
            self.assertEqual(page.total.text(), "Total KES 1,500.00")
            self.shot(window, "new-shipment")
            self.assertTrue(page.save())
        message = shown.call_args[0][2]
        self.assertRegex(message, r"Reference LBC-NBO-\d{4}-\d{6}")
        self.assertIn("Receipt RCT-NBO-", message)
        s = shipments.get_shipment(window.ctx.db, page.last_saved["id"])
        self.assertEqual((s["totals"]["billed_minor"], s["totals"]["paid_minor"], s["sender"]["name"], s["recipient"]["country"]), (150000, 100000, "Ali Mohamed", "Somalia"))
        self.assertEqual(page.sender.name.text(), "", "the form is cleared, ready for the next customer")
        self.assertEqual(page.currency.currentText(), "KES")

    def test_a_dollar_shipment_paid_in_shillings_asks_for_the_rate(self):
        window = self.window("counter")
        page = window.pages["new_shipment"]
        self.fill_form(page, freight="200", pay="129.50", phone="0733 000 111")
        page.currency.setCurrentText("USD")
        page.pay_currency.setCurrentText("KES")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertFalse(page.save(), "paying KES for a USD shipment needs today's rate")
            self.assertIn("rate", page.message.text())
            page.pay_rate.setText("129.5")
            self.assertTrue(page.save())
        s = shipments.list_shipments(window.ctx.db)[0]
        self.assertEqual((s["currency"], s["billed"], s["paid"]), ("USD", 20000, 100), "USD 200.00 billed, KES 129.50 = USD 1.00 paid")

    def test_the_form_warns_about_an_existing_phone_number_and_a_counter_picks_the_customer(self):
        window = self.window("counter")
        page = window.pages["new_shipment"]
        existing = customers.create_customer(window.ctx.db, self.ids["counter"], "Faith Wanjiru", "0711 222 333")
        page.sender.phone.setText("+254 711 222 333")
        self.assertIn("Faith Wanjiru", page.duplicate.text())
        page.search.setText("Faith")
        self.assertEqual(page.matches.count(), 1)
        page.pick_customer(page.matches.item(0))
        self.assertEqual(page.customer_id, existing)

    def test_the_shipments_page_lists_searches_and_takes_payments_steps_and_a_manager_reverses(self):
        ctx = self.ctx()
        counter, manager = self.window("counter", ctx), self.window("manager", ctx)
        page = counter.pages["new_shipment"]
        self.fill_form(page, name="Searchable Sender", phone="0755 100 200", pay="")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.assertTrue(page.save())
        sid = page.last_saved["id"]
        ship = counter.pages["shipments"]
        counter.tabs.setCurrentWidget(ship)
        ship.search.setText("Searchable")
        self.assertEqual(ship.list.rowCount(), 1)
        ship.open_shipment(sid)
        self.assertEqual(ship.shown["totals"]["balance_minor"], 150000)
        self.shot(counter, "shipments")
        dialog = PaymentDialog(ctx, counter.user, ship.shown)
        self.assertEqual(dialog.amount.text(), "1500.00", "the box starts at the balance")
        dialog.amount.setText("700")
        dialog.reference.setText("MPESA9")
        self.assertTrue(dialog.submit())
        dialog = PaymentDialog(ctx, counter.user, shipments.get_shipment(ctx.db, sid))
        dialog.amount.setText("900")                       # KES 100 more than the 800 owed: the dialog works out the change instead of refusing
        self.assertIn("Give back KES 100.00", dialog.change_note.text())
        self.assertTrue(dialog.submit())
        self.assertEqual(dialog.change, (10000, "KES"))
        ship.open_shipment(sid)
        self.assertEqual(ship.shown["totals"]["balance_minor"], 0)
        # recording steps: only the allowed next ones are offered; a wrong one cannot even be chosen
        self.assertEqual([ship.next.itemText(i) for i in range(ship.next.count())], ["Received", "Cancelled"])
        ship.next.setCurrentIndex(0)
        ship.record_step()
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["derived_status"], "RECEIVED")
        # a counter cannot reverse; the manager can, with a reason
        payment = next(p for p in ship.shown["payments"] if p["amount_minor"] == 70000)
        reverse = ReverseDialog(ctx, counter.user, payment)
        reverse.reason.setText("wrong shipment")
        self.assertFalse(reverse.submit())
        self.assertIn("manager or accountant", reverse.message.text())
        reverse = ReverseDialog(ctx, manager.user, payment)
        self.assertFalse(reverse.submit())
        self.assertIn("reason", reverse.message.text())
        reverse.reason.setText("wrong shipment")
        self.assertTrue(reverse.submit())
        self.assertEqual(shipments.get_shipment(ctx.db, sid)["totals"]["balance_minor"], 70000)
        # carrier details and an extra charge
        carrier = CarrierDialog(ctx, counter.user, shipments.get_shipment(ctx.db, sid))
        carrier.carrier.setCurrentText("DHL")
        carrier.tracking.setText("1234567890")
        self.assertTrue(carrier.submit())
        charge = ChargeDialog(ctx, counter.user, shipments.get_shipment(ctx.db, sid))
        charge.kind.setCurrentIndex(charge.kind.findData("packaging"))
        charge.amount.setText("50")
        self.assertTrue(charge.submit())
        final = shipments.get_shipment(ctx.db, sid)
        self.assertEqual((final["carrier"], final["tracking_no"], final["totals"]["billed_minor"]), ("DHL", "1234567890", 155000))
        # the manager's view of the same shipment shows the reverse button; the counter's does not
        ship.open_shipment(sid)
        manager_ship = manager.pages["shipments"]
        manager_ship.open_shipment(sid)
        texts = lambda w: {b.text() for b in w.detail.findChildren(type(page.findChildren(object)[0]).__mro__[0]) if hasattr(b, "text")}  # noqa: E731
        self.assertIn("Reverse selected payment", {b.text() for b in manager_ship.detail.findChildren(__import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton)})
        self.assertNotIn("Reverse selected payment", {b.text() for b in ship.detail.findChildren(__import__("PySide6.QtWidgets", fromlist=["QPushButton"]).QPushButton)})
        manager.tabs.setCurrentWidget(manager_ship)
        self.shot(manager, "shipment-detail")

    def test_management_sets_the_rate_and_payment_screens_use_it(self):
        ctx = self.ctx()
        manager, counter, accountant = self.window("manager", ctx), self.window("counter", ctx), self.window("accountant", ctx)
        self.assertIsNone(counter.management)
        self.assertIsNone(accountant.management, "an accountant has no Management page")
        page = manager.management
        page.rate_edit.setText("500000")
        self.assertFalse(page.save_rate())
        self.assertIn("believable", page.rate_message.text())
        page.rate_edit.setText("129.5")
        self.assertTrue(page.save_rate())
        page.refresh()
        self.assertIn("USD 1 = KES 129.5, set today by Manager Person", page.rate_text.text())
        shipment_page = self.window("counter", ctx).pages["new_shipment"]
        self.assertEqual(shipment_page.pay_rate.text(), "129.5", "the payment form starts with the shared rate")
        self.assertIn("set today", shipment_page.rate_note.text())
        manager.tabs.setCurrentWidget(page)
        self.shot(manager, "management-rate")

    def test_packages_and_notes_can_be_changed_after_saving_and_a_refused_change_is_shown_to_staff(self):
        ctx = self.ctx()
        window = self.window("counter", ctx)
        page = window.pages["new_shipment"]
        self.fill_form(page, phone="0799 123 456", pay="")
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            page.save()
        sid = page.last_saved["id"]
        ship = window.pages["shipments"]
        ship.open_shipment(sid)
        add = PackageDialog(ctx, window.user, ship.shown)
        add.weight.setText("3.5")
        add.length.setText("20")
        add.width.setText("20")
        add.height.setText("20")
        add.inside.setText("Shoes")
        self.assertTrue(add.submit())
        bad = PackageDialog(ctx, window.user, ship.shown)
        bad.weight.setText("abc")
        self.assertFalse(bad.submit())
        self.assertIn("numbers", bad.message.text())
        ship.open_shipment(sid)
        self.assertEqual([p["package_ref"][-3:] for p in ship.shown["packages"]], ["P01", "P02"])
        second = ship.shown["packages"][1]
        edit = PackageDialog(ctx, window.user, ship.shown, second)
        edit.weight.setText("4")
        self.assertTrue(edit.submit())
        ship.open_shipment(sid)
        self.assertEqual(ship.shown["packages"][1]["weight_g"], 4000)
        ship.notes.setText("Collect after 5 pm")
        ship.save_notes()
        ship.open_shipment(sid)
        self.assertEqual(ship.shown["notes"], "Collect after 5 pm")
        # something the server refuses (a warehouse account may not add customers; here faked from this PC) is shown, not silently lost
        from sync import outbox
        with ctx.db.get_db(write=True) as conn:
            outbox.queue(conn, "customer.upsert", "customers", "00000000-0000-4000-8000-0000000000aa", {"name": "Not allowed"}, self.ids["warehouse"])
        window.apply_cycle(run_cycle(ctx))
        self.assertIn("1 change(s) refused", window.refused_label.text())
        window.tabs.setCurrentWidget(window.tabs.widget(window.tabs.count() - 1)) if window.management else None
        manager = self.window("manager", ctx)
        manager.management.refresh()
        self.assertFalse(manager.management.refused_frame.isHidden())
        self.assertIn("role may not do that", manager.management.refused_text.text())
        manager.management.clear_refused()
        self.assertEqual(manager.refused_label.text(), "")

    def test_balances_are_shown_per_currency_and_open_the_shipment(self):
        ctx = self.ctx()
        window = self.window("counter", ctx)
        page = window.pages["new_shipment"]
        with mock.patch("ui.tabs.new_shipment_tab.show_saved"):
            self.fill_form(page, phone="0766 300 400", pay="")
            page.save()
            self.fill_form(page, phone="0766 300 500", pay="", freight="100")
            page.currency.setCurrentText("USD")
            page.save()
        balances = window.pages["balances"]
        window.tabs.setCurrentWidget(balances)
        balances.refresh()
        self.assertIn("KES: KES 1,500.00 on 1 shipment", balances.totals.text())
        self.assertIn("USD: USD 100.00 on 1 shipment", balances.totals.text())
        self.assertEqual(balances.table.rowCount(), 2)
        self.shot(window, "balances")
        balances.table.selectRow(0)
        balances.open()
        self.assertIs(window.tabs.currentWidget(), window.pages["shipments"])

    def test_customers_page_refuses_a_duplicate_number_and_edits_a_customer(self):
        window = self.window("counter")
        page = window.pages["customers"]
        page.new()
        page.name.setText("Brand New")
        page.phone.setText("0788 900 100")
        self.assertTrue(page.save())
        page.new()
        page.name.setText("Same Number")
        page.phone.setText("+254 788 900 100")
        self.assertFalse(page.save())
        self.assertIn("Brand New", page.message.text())
        page.refresh()
        page.search.setText("Brand")
        page.table.selectRow(0)
        page.phone.setText("0788 900 101")
        self.assertTrue(page.save())
        self.assertEqual(customers.find_by_phone(window.ctx.db, "0788900101")[0]["name"], "Brand New")

    def test_a_manager_settles_a_conflict_from_the_review_page(self):
        a_ctx, b_ctx, m_ctx = self.ctx(), self.ctx(), self.ctx()
        counter, manager = self.ids["counter"], self.ids["manager"]
        cid = customers.create_customer(a_ctx.db, counter, "Review Customer")
        sid = shipments.create_shipment(a_ctx.db, counter, cid, {"name": "R", "country": "Kenya"}, [{"weight_g": 1000}], [], "KES", year=a_ctx.year())["id"]
        run_cycle(a_ctx)
        run_cycle(b_ctx)
        shipments.update_fields(a_ctx.db, counter, sid, carrier="DHL")
        shipments.update_fields(b_ctx.db, counter, sid, carrier="UPS")
        run_cycle(a_ctx)
        run_cycle(b_ctx)
        run_cycle(m_ctx)
        window = self.window("manager", m_ctx)
        self.assertNotIn("review", window.pages, "the Review page is hidden for now")
        from ui.tabs.review_tab import ReviewTab                      # the page itself still works, for when it comes back
        page = ReviewTab(m_ctx, window)
        page.refresh()
        self.assertGreaterEqual(len(page.items), 1)
        row = next(r for r, item in enumerate(page.items) if item["entity_id"] == sid)
        page.table.selectRow(row)
        self.assertIn("carrier", page.text.text())
        self.assertTrue(page.decide("accept"))
        run_cycle(m_ctx)
        run_cycle(a_ctx)
        self.assertEqual(shipments.get_shipment(a_ctx.db, sid)["carrier"], "UPS")
        counter_page = self.window("counter", a_ctx)
        self.assertNotIn("Review", counter_page.tab_titles(), "a counter never sees the review page")


if __name__ == "__main__":
    unittest.main()
