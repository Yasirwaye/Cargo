"""The app window, sign-in, lock screen and Management tab, run without a display (offscreen). Also saves screenshots to tests/_work/screens."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication

from app_context import AppContext
from sync.cycle import CycleResult, run_cycle
from tests.cloud_fixture import URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from ui.dialogs.enroll_dialog import EnrollDialog
from ui.dialogs.pin_dialogs import ChoosePinDialog
from ui.dialogs.signin_dialog import SignInDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)


class ShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud({"SUPPORT_PHONE": "0700 000 000"})
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "A1", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "A1", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {role: admin_call("POST", "users", {"tenant_id": "A1", "branch_id": cls.branch, "name": role.title() + " Person", "role": role})[1]["user_id"]
                   for role in ("owner", "manager", "counter", "warehouse", "accountant")}
        setup = cls.fresh_ctx()
        for role, pin in (("owner", "7391"), ("manager", "8264"), ("counter", "5827"), ("warehouse", "4926"), ("accountant", "3685")):
            setup.accounts.set_pin(cls.ids[role], cls.ids[role], pin)
        run_cycle(setup)

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    @classmethod
    def fresh_ctx(cls, **kw):
        ctx = AppContext(tempfile.mkdtemp(prefix="shell_"), machine_id=device_id(), **kw)
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "A1", "branch_id": cls.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        return ctx

    def window(self, role="owner", ctx=None):
        ctx = ctx or self.fresh_ctx()
        run_cycle(ctx)
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def shot(self, widget, name):
        widget.resize(1280, 800) if hasattr(widget, "resize") and widget.width() < 400 else None
        widget.grab().save(str(SCREENS / f"{name}.png"))

    def test_each_role_sees_only_its_own_tabs(self):
        expected = {"owner": 14, "manager": 14, "counter": 7, "warehouse": 4, "accountant": 4}
        ctx = self.fresh_ctx()
        for role, count in expected.items():
            window = self.window(role, ctx)
            self.assertEqual(len(window.tab_titles()), count, f"{role}: {window.tab_titles()}")
        self.assertEqual(self.window("counter", ctx).tab_titles(), ["Home", "New Shipment", "Shipments", "Operations", "Balances", "Day closing", "Customers"])
        self.assertNotIn("Management", self.window("counter", ctx).tab_titles())
        self.assertIn("Management", self.window("manager", ctx).tab_titles())
        window = self.window("owner", ctx)
        window.sign_out()
        self.assertEqual((window.tab_titles(), window.user_label.text()), ([], "Not signed in"))

    def test_the_header_shows_sync_and_licence_state(self):
        window = self.window()
        window.apply_cycle(run_cycle(window.ctx))
        self.assertTrue(window.sync_text.text().startswith("Synced "), window.sync_text.text())
        window.apply_cycle(CycleResult(online=False, pending=3, oldest_pending_age=9 * 3600))
        self.assertEqual(window.sync_text.text(), "Offline, 3 waiting")
        self.assertIn("#F59E0B", window.sync_text.styleSheet().upper(), "9 hours unsent is orange")
        window.apply_cycle(CycleResult(online=False, pending=3, oldest_pending_age=26 * 3600))
        self.assertIn("#F87171", window.sync_text.styleSheet().upper(), "26 hours unsent is red")
        self.shot(window, "main-owner")

    def test_lock_levels_cover_or_warn_and_export_is_always_possible(self):
        ctx = self.fresh_ctx()
        window = self.window("owner", ctx)
        change = lambda **b: (admin_call("POST", "license", {"tenant_id": "A1", "device_id": ctx.machine_id, **b}), ctx.licence.refresh(), window.refresh_licence())  # noqa: E731
        self.assertTrue(window.lock.isHidden() and window.banner.isHidden())
        change(expires_at=(date.today() + timedelta(days=2)).isoformat())
        self.assertFalse(window.banner.isHidden(), "payment due soon: a yellow warning")
        self.assertTrue(window.lock.isHidden())
        change(expires_at="2020-01-01", lock_level="A")
        self.assertFalse(window.banner.isHidden())
        self.assertIn("Read only", window.banner.text())
        self.assertTrue(window.lock.isHidden(), "level A lets people look")
        self.shot(window, "main-read-only")
        change(lock_level="B")
        self.assertFalse(window.lock.isHidden(), "level B covers the pages")
        self.assertIn("0700 000 000", window.lock.help.text(), "the support number comes from the server, not the code")
        self.assertIn("nothing has been deleted", window.lock.help.text())
        self.shot(window, "main-locked")
        counts = window.export_data(tempfile.mkdtemp(), quiet=True)                  # export works while locked
        self.assertIn("customers", counts)
        change(extend_days=30)
        self.assertTrue(window.lock.isHidden() and window.banner.isHidden(), "unlocked again after the payment")

    def test_sign_in_right_wrong_locked_and_first_pin(self):
        ctx = self.fresh_ctx()
        empty = SignInDialog(ctx)                                  # before the first sync there is nobody to sign in
        self.assertEqual(empty.names.count(), 0)
        self.assertIn("has not arrived", empty.message.text())
        empty.reload()                                             # the "Reload staff list" button
        self.assertEqual(empty.names.count(), 5)
        dialog = SignInDialog(ctx)
        self.assertEqual(dialog.names.count(), 5)
        self.shot(dialog, "sign-in")
        dialog.names.setCurrentIndex(dialog.names.findData(self.ids["counter"]))
        dialog.pin.setText("0000")
        self.assertFalse(dialog.attempt())
        self.assertEqual(dialog.message.text(), "That PIN is not right.")
        dialog.pin.setText("5827")
        self.assertTrue(dialog.attempt())
        self.assertEqual((dialog.user["name"], dialog.user["role"]), ("Counter Person", "counter"))
        dialog = SignInDialog(ctx)
        dialog.names.setCurrentIndex(dialog.names.findData(self.ids["warehouse"]))
        for wrong in ("1111", "2222", "3333"):
            dialog.pin.setText(wrong)
            dialog.attempt()
        dialog.pin.setText("4926")
        self.assertFalse(dialog.attempt())
        self.assertIn("Wait", dialog.message.text(), "locked: even the right PIN waits")

    def test_a_temporary_pin_forces_choosing_a_new_one_at_sign_in(self):
        ctx = self.fresh_ctx()
        run_cycle(ctx)
        temporary = ctx.accounts.reset_for(self.ids["manager"], self.ids["accountant"])
        dialog = SignInDialog(ctx)
        dialog.names.setCurrentIndex(dialog.names.findData(self.ids["accountant"]))
        dialog.pin.setText(temporary)

        def choose(self_):                                         # stands in for the person typing a new PIN twice
            self_.first.setText("2749")
            self_.second.setText("2749")
            return 1 if self_.save() else 0
        with mock.patch.object(ChoosePinDialog, "exec", choose):
            self.assertTrue(dialog.attempt())
        self.assertEqual(ctx.accounts.sign_in(self.ids["accountant"], "2749"), "ok")
        self.assertEqual(ctx.accounts.sign_in(self.ids["accountant"], temporary), "wrong")

    def test_choosing_a_pin_refuses_easy_or_mismatched_pins(self):
        ctx = self.fresh_ctx()
        dialog = ChoosePinDialog(ctx.accounts, self.ids["owner"], self.ids["owner"], "Owner")
        for first, second, expect in (("1234", "1234", "too easy"), ("7391", "7392", "not the same"), ("12", "12", "exactly 4")):
            dialog.first.setText(first)
            dialog.second.setText(second)
            self.assertFalse(dialog.save())
            self.assertIn(expect, dialog.message.text())

    def test_management_lets_a_manager_but_not_a_counter_give_temporary_pins(self):
        ctx = self.fresh_ctx()
        manager = self.window("manager", ctx)
        self.assertFalse(manager.management.staff_frame.isHidden())
        names = [manager.management.staff.itemText(i) for i in range(manager.management.staff.count())]
        self.assertFalse(any("owner" in n for n in names), "a manager cannot reset an owner")
        manager.management.staff.setCurrentIndex(manager.management.staff.findData(self.ids["warehouse"]))
        with mock.patch("ui.tabs.management_tab.show_info") as shown:
            manager.management.give_temporary_pin()
        self.assertRegex(shown.call_args[0][2], r"temporary PIN for Warehouse Person \(warehouse\) is \d{4}")
        self.assertTrue(self.window("counter", ctx).management is None)
        manager.tabs.setCurrentWidget(manager.management)
        manager.management.refresh()
        self.shot(manager, "management")

    def test_the_enrolment_screen_accepts_a_good_code_and_explains_a_bad_one(self):
        ctx = AppContext(tempfile.mkdtemp(prefix="shell_"), machine_id=device_id())
        self.assertFalse(ctx.enrolled)
        dialog = EnrollDialog(ctx)
        dialog.server.setText(URL)
        dialog.code.setText("ABCD-EFGH-JKLM")
        self.assertFalse(dialog.connect_now())
        self.assertIn("wrong", dialog.message.text())
        dialog.server.setText("http://127.0.0.1:9")
        self.assertFalse(dialog.connect_now())
        self.assertIn("Could not reach the server", dialog.message.text())
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "A1", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        dialog.server.setText(URL)
        dialog.code.setText(code)
        self.shot(dialog, "enrol")
        self.assertTrue(dialog.connect_now())
        self.assertTrue(ctx.enrolled)
        self.assertEqual(ctx.licence.current().name, "ACTIVE")


if __name__ == "__main__":
    unittest.main()


class EnrolPasteTests(unittest.TestCase):
    def test_a_code_pasted_with_words_around_it_is_still_read(self):
        import re
        pattern = r"\b([A-Za-z0-9]{4}-[A-Za-z0-9]{4}-[A-Za-z0-9]{4})\b"
        for pasted in ("NBO: 6VMH-EBPF-ZRKR", "  6vmh-ebpf-zrkr ", "One-time code for My Mac at labuuh-test / NBO: 6VMH-EBPF-ZRKR\n"):
            self.assertEqual(re.search(pattern, pasted).group(1).upper(), "6VMH-EBPF-ZRKR")
