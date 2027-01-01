"""The Home page numbers and pages, the tabs, and the two first-run conveniences: a provisioning file that connects the computer by itself, and 'keep me signed in'."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from app_context import AppContext
from database.queries import customers, dashboard, payments, rates, shipments
from licensing import remember
from sync import numbers, provisioning
from tests.helpers import device_id
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.ctx = AppContext(tempfile.mkdtemp(prefix="home_"), machine_id=device_id())
        for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("tenant_name", "Labuuh Cargo"), ("branch_name", "Nairobi")):
            self.ctx.db.set_setting(key, value)
        with self.ctx.db.get_db(write=True) as conn:
            for role in ("owner", "counter", "warehouse", "accountant"):
                conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, created_at) VALUES (?,?,?,?,?,'x','x')", (f"u-{role}", "T", "B", role.title(), role))
            for scope in ("shipment", "receipt"):
                numbers.add_block(conn, scope, self.ctx.year(), 1, 50)
        apply_theme(app, "light")

    def window(self, role="owner"):
        window = MainWindow(self.ctx)
        window.set_user({"id": f"u-{role}", "name": role.title() + " Person", "role": role})
        window.resize(1280, 860)
        return window

    def add_data(self):
        rates.set_rate(self.ctx.db, "u-owner", "130")
        cid = customers.create_customer(self.ctx.db, "u-counter", "Ali Mohamed", "0700 111 222")
        sid = shipments.create_shipment(self.ctx.db, "u-counter", cid, RECIPIENT, [PACKAGE], [{"kind": "freight", "amount_minor": 150000}], "KES", year=self.ctx.year())["id"]
        payments.record_payment(self.ctx.db, "u-counter", sid, 50000, "KES", "mpesa", year=self.ctx.year())
        return sid

    def test_the_numbers_are_right_and_money_stays_per_currency(self):
        empty = dashboard.summary(self.ctx.db)
        self.assertEqual((empty["registered_today"], empty["owed"], empty["received_today"], empty["attention"]), (0, {}, {}, []))
        self.add_data()
        d = dashboard.summary(self.ctx.db)
        self.assertEqual(d["registered_today"], 1)
        self.assertEqual(d["owed"], {"KES": {"count": 1, "owed_minor": 100000}})
        self.assertEqual(d["received_today"], {"KES": 50000})
        self.assertEqual(d["counts"]["waiting"], 1)
        self.assertEqual(d["last7"][-1][1], 1)
        self.assertEqual(len(d["last7"]), 7)
        self.assertTrue(any("waiting to be received" in a[0] for a in d["attention"]))

    def test_every_role_lands_on_home_and_the_page_draws(self):
        self.add_data()
        for role in ("owner", "counter", "warehouse", "accountant"):
            window = self.window(role)
            self.assertEqual(window.tab_titles()[0], "Home", role)
            self.assertEqual(window.tabs.tabId(window.tabs.currentIndex()), "home")
            window.show()
            home = window.pages["home"]
            home.refresh()
            self.assertFalse(window.grab().isNull())
            window.close()

    def test_tabs_along_the_top_and_switching_pages(self):
        window = self.window("owner")
        self.assertEqual(window.tab_titles()[:3], ["Home", "New Shipment", "Shipments"])
        window.go("shipments")
        self.assertEqual(window.tabs.tabId(window.tabs.currentIndex()), "shipments")
        window.go("day_close")                                              # a page inside the Money tab
        self.assertEqual(window.tabs.tabId(window.tabs.currentIndex()), "money")
        self.assertIs(window.tabs.currentWidget().inner.currentWidget(), window.pages["day_close"])
        window.go("management")
        self.assertEqual(window.tabs.tabId(window.tabs.currentIndex()), "settings")
        self.assertNotIn("staff", self.window("counter").pages)

    def test_staff_company_and_subscription_pages(self):
        window = self.window("owner")
        for tab in ("staff", "company", "subscription"):
            window.go(tab)
            self.assertFalse(window.pages[tab].grab().isNull(), tab)
        staff = window.pages["staff"]
        self.assertEqual(staff.table.rowCount(), 4)
        window.go("company")
        company = window.pages["company"]
        company.fields["phone"].setText("0700 123 456")
        company.save()
        from database.queries import branding
        self.assertEqual(branding.get(self.ctx.db)["phone"], "0700 123 456")

    def test_theme_switch_keeps_the_sidebar(self):
        window = self.window("owner")
        window.toggle_theme()
        self.assertEqual(window.theme_button.toolTip(), "Switch to the white look")
        self.assertFalse(window.grab().isNull())


class FirstRunTests(unittest.TestCase):
    def test_provisioning_file_is_found_read_and_cleaned_up(self):
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(provisioning.find(folder)[1].get("code") if not (Path.home() / ".labuuh_cargo" / "enrol.json").exists() else None, None)
        path = provisioning.write(folder, "https://example.workers.dev/", "nbo: 6vmh-ebpf-zrkr", "Counter 1")
        self.assertEqual(json.loads(path.read_text())["server"], "https://example.workers.dev")
        found, data = provisioning.find(folder)
        self.assertEqual((found, data), (path, {"server": "https://example.workers.dev", "code": "6VMH-EBPF-ZRKR", "label": "Counter 1"}))
        provisioning.used(path)
        self.assertFalse(path.exists())

    def test_a_bad_provisioning_file_is_ignored(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "enrol.json").write_text("not json")
        self.assertEqual(provisioning.find(folder)[0] if not (Path.home() / ".labuuh_cargo" / "enrol.json").exists() else None, None)
        (folder / "enrol.json").write_text(json.dumps({"server": "https://x", "code": "nope"}))
        self.assertEqual(provisioning.find(folder)[0] if not (Path.home() / ".labuuh_cargo" / "enrol.json").exists() else None, None)

    def test_keep_me_signed_in_lasts_twelve_hours_and_stops_at_sign_out(self):
        ctx = AppContext(tempfile.mkdtemp(prefix="keep_"), machine_id=device_id())
        for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("tenant_name", "X"), ("branch_name", "Nairobi")):
            ctx.db.set_setting(key, value)
        with ctx.db.get_db(write=True) as conn:
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, must_change_pin, created_at) VALUES ('u1','T','B','Asha','counter','x',0,'x')")
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, must_change_pin, created_at) VALUES ('u2','T','B','Temp','counter','x',1,'x')")
        now = [1_000_000.0]
        clock = lambda: now[0]  # noqa: E731
        self.assertIsNone(remember.remembered(ctx.db, ctx.accounts, clock))
        remember.remember(ctx.db, "u1", clock)
        self.assertEqual(remember.remembered(ctx.db, ctx.accounts, clock)["name"], "Asha")
        now[0] += 11 * 3600
        remember.touch(ctx.db, clock)                                      # activity extends it
        now[0] += 11 * 3600
        self.assertEqual(remember.remembered(ctx.db, ctx.accounts, clock)["name"], "Asha")
        now[0] += 13 * 3600
        self.assertIsNone(remember.remembered(ctx.db, ctx.accounts, clock))
        remember.remember(ctx.db, "u2", clock)                             # someone who still has a temporary PIN must choose a PIN
        self.assertIsNone(remember.remembered(ctx.db, ctx.accounts, clock))
        remember.remember(ctx.db, "u1", clock)
        window = MainWindow(ctx)
        window.set_user({"id": "u1", "name": "Asha", "role": "counter"})
        window.sign_out()
        self.assertIsNone(remember.remembered(ctx.db, ctx.accounts, clock))


if __name__ == "__main__":
    unittest.main()
