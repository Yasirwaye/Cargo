"""The Phase 5 screens: Reports and the finished Management dialogs, driven like a person would. Screenshots in tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import csv
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from app_context import AppContext
from database.queries import branding, customers, payments, rates, shipments, staff
from sync.cycle import run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.management_dialogs import ActivityDialog, BranchDialog, ComputersDialog, RestoreDialog, StaffDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class Phase5Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S6", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S6", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S6", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def window(self, role="manager", ctx=None):
        if ctx is None:
            ctx = AppContext(tempfile.mkdtemp(prefix="p5_"), machine_id=device_id())
            code = admin_call("POST", "enrolment-codes", {"tenant_id": "S6", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            ctx.enroll(URL, code)
            run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name, size=(1280, 820)):
        widget.resize(*size)
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def data(self, ctx):
        user = self.ids["counter"]
        rates.set_rate(ctx.db, self.ids["manager"], "130")
        cid = customers.create_customer(ctx.db, user, "Ali Mohamed", "0700 111 222")
        sid = shipments.create_shipment(ctx.db, user, cid, RECIPIENT, [PACKAGE], [{"kind": "freight", "amount_minor": 150000}], "KES", year=ctx.year(), carrier="DHL", tracking_no="T")["id"]
        payments.record_payment(ctx.db, user, sid, 50000, "KES", "mpesa", year=ctx.year())
        return sid

    def test_every_role_sees_the_reports_it_may_and_they_export_to_csv(self):
        window = self.window("owner")
        ctx = window.ctx
        self.data(ctx)
        page = window.pages["reports"]
        window.tabs.setCurrentWidget(page)
        page.refresh()
        self.assertEqual(page.which.count(), 7)
        out = Path(tempfile.mkdtemp())
        for i in range(page.which.count()):
            page.which.setCurrentIndex(i)
            page.show_report()
            self.assertEqual(page.message.text(), "", page.which.currentText())
            self.assertEqual(page.table.rowCount(), len(page.report.rows))
            page.csv_path = str(out / f"{page.report.key}.csv")
            with mock.patch("ui.tabs.reports_tab.show_info"):
                page.export()
            with open(page.csv_path, newline="", encoding="utf-8-sig") as file:
                self.assertEqual(len(list(csv.reader(file))) - 1, len(page.report.rows))
        page.which.setCurrentIndex(page.which.findData("outstanding"))
        page.show_report()
        self.shot(window, "report_outstanding")
        page.which.setCurrentIndex(page.which.findData("shipments_breakdown"))
        page.group.setCurrentIndex(1)
        page.show_report()
        self.assertEqual(page.report.params["group_by"], "carrier")
        self.shot(window, "report_breakdown")
        page.start.setText("not a day")
        page.show_report()
        self.assertIn("2027-01-31", page.message.text())
        accountant = self.window("accountant", ctx).pages["reports"]
        accountant.refresh()
        self.assertEqual(accountant.which.count(), 6)
        self.assertNotIn("Staff activity", [accountant.which.itemText(i) for i in range(accountant.which.count())])

    def test_staff_company_details_computers_and_the_activity_log(self):
        window = self.window("manager")
        ctx = window.ctx
        sid = self.data(ctx)
        staff_box = StaffDialog(ctx, window.user)
        staff_box.name.setText("Fatuma Noor")
        staff_box.email.setText("fatuma@example.test")
        staff_box.role.setCurrentIndex(staff_box.role.findData("counter"))
        with mock.patch("ui.dialogs.management_dialogs.show_info") as shown:
            staff_box.add()
        self.assertIn("Temporary password for Fatuma Noor", shown.call_args[0][2])
        self.assertIn("Fatuma Noor", [p["name"] for p in staff_box.people])
        staff_box.table.selectRow(next(r for r, p in enumerate(staff_box.people) if p["name"] == "Fatuma Noor"))
        staff_box.toggle()
        self.assertEqual(next(p["status"] for p in staff_box.people if p["name"] == "Fatuma Noor"), "disabled")
        staff_box.table.selectRow(next(r for r, p in enumerate(staff_box.people) if p["id"] == window.user["id"]))
        staff_box.toggle()
        self.assertIn("yourself", staff_box.message.text())
        self.shot(staff_box, "staff_dialog", (640, 640))
        details = BranchDialog(ctx, window.user)
        details.fields["address"].setText("Eastleigh, Nairobi")
        details.fields["phone"].setText("+254 700 000 000")
        self.assertTrue(details.submit())
        self.assertEqual(branding.get(ctx.db)["address"], "Eastleigh, Nairobi")
        run_cycle(ctx)
        computers = ComputersDialog(ctx)
        self.assertGreaterEqual(computers.table.rowCount(), 1)
        self.assertIn("(this computer)", computers.table.item(0, 0).text() + computers.table.item(computers.table.rowCount() - 1, 0).text())
        self.shot(computers, "computers_dialog", (760, 360))
        log = ActivityDialog(ctx)
        texts = [log.table.item(r, 2).text() for r in range(log.table.rowCount())]
        self.assertIn("Payment", texts)
        self.assertIn("Changed company details", texts)
        self.assertNotIn("Something went wrong", log.message.text())
        log.filter.setCurrentIndex(3)
        self.assertTrue(all(log.table.item(r, 2).text() in ("Staff account changed", "PIN changed") for r in range(log.table.rowCount())))
        self.shot(log, "activity_log", (980, 560))

    def test_restore_a_backup_from_the_screen(self):
        window = self.window("manager")
        ctx = window.ctx
        customers.create_customer(ctx.db, self.ids["counter"], "Kept customer", "0700 000 010")
        ctx.backup("hourly")
        customers.create_customer(ctx.db, self.ids["counter"], "Lost customer", "0700 000 011")
        dialog = RestoreDialog(ctx)
        self.assertGreaterEqual(dialog.table.rowCount(), 1)
        self.assertFalse(dialog.submit())
        self.assertIn("Select", dialog.message.text())
        dialog.table.selectRow(0)
        self.assertFalse(dialog.submit())
        self.assertIn("RESTORE", dialog.message.text())
        dialog.confirm.setText("RESTORE")
        self.shot(dialog, "restore_dialog", (700, 520))
        self.assertTrue(dialog.submit())
        self.assertTrue(dialog.restored and dialog.safety.exists())
        with ctx.db.get_db() as conn:
            names = [r[0] for r in conn.execute("SELECT name FROM customers WHERE name LIKE '%customer'")]
        self.assertIn("Kept customer", names)
        self.assertNotIn("Lost customer", names)

    def test_management_offers_the_new_buttons_to_managers_only(self):
        window = self.window("manager")
        text = " ".join(b.text() for b in window.management.findChildren(QPushButton))
        for expected in ("Staff and roles...", "Company and branch details...", "Activity log...", "Restore a backup...", "Computers at this branch...", "Check for updates"):
            self.assertIn(expected, text)
        window.tabs.setCurrentWidget(window.management)
        self.shot(window, "management_complete", (1280, 1500))


if __name__ == "__main__":
    unittest.main()
