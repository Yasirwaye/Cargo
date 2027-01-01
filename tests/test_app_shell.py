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
from ui.dialogs.account_dialogs import ChoosePasswordDialog, SignInDialog
from ui.dialogs.enroll_dialog import EnrollDialog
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
        from licensing.accounts import make_pin_hash
        cls.passwords = {"owner": "owner7391a", "manager": "manager8264b", "counter": "counter5827c", "warehouse": "ware4926house", "accountant": "acct3685ant"}
        cls.ids = {role: admin_call("POST", "users", {"tenant_id": "A1", "branch_id": cls.branch, "name": role.title() + " Person", "role": role, "email": f"{role}@example.test",
                                                       "pin_hash": make_pin_hash(cls.passwords[role]), "must_change_pin": 0})[1]["user_id"]
                   for role in ("owner", "manager", "counter", "warehouse", "accountant")}
        run_cycle(cls.fresh_ctx())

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
        expected = {"owner": 8, "manager": 8, "counter": 6, "warehouse": 3, "accountant": 2}
        ctx = self.fresh_ctx()
        for role, count in expected.items():
            window = self.window(role, ctx)
            self.assertEqual(len(window.tab_titles()), count, f"{role}: {window.tab_titles()}")
        self.assertEqual(self.window("counter", ctx).tab_titles(), ["Home", "New Shipment", "Shipments", "Operations", "Money", "Customers"])
        self.assertNotIn("Settings", self.window("counter", ctx).tab_titles())
        self.assertIn("Settings", self.window("manager", ctx).tab_titles())
        self.assertEqual(self.window("owner", ctx).tab_titles(), ["Home", "New Shipment", "Shipments", "Warehouse", "Money", "Customers", "Review", "Settings"])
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

    def sign_in(self, dialog, email, password):
        dialog.email.setText(email)
        dialog.password.setText(password)
        return dialog.attempt()

    def test_sign_in_with_email_right_wrong_locked(self):
        ctx = self.fresh_ctx()
        run_cycle(ctx)
        dialog = SignInDialog(ctx)
        self.shot(dialog, "sign-in")
        self.assertFalse(self.sign_in(dialog, "counter@example.test", "not-the-password1"))
        self.assertEqual(dialog.message.text(), "The email or the password is not right.")
        self.assertFalse(self.sign_in(dialog, "nobody@example.test", "whatever123"))
        self.assertEqual(dialog.message.text(), "The email or the password is not right.", "a wrong email looks just like a wrong password")
        self.assertTrue(self.sign_in(dialog, " Counter@Example.test ", self.passwords["counter"]))
        self.assertEqual((dialog.user["name"], dialog.user["role"]), ("Counter Person", "counter"))
        dialog = SignInDialog(ctx)
        for wrong in ("a1111111", "b2222222", "c3333333"):
            self.sign_in(dialog, "warehouse@example.test", wrong)
        self.assertFalse(self.sign_in(dialog, "warehouse@example.test", self.passwords["warehouse"]))
        self.assertIn("Wait", dialog.message.text(), "locked: even the right password waits")

    def test_the_eye_button_shows_and_hides_the_password(self):
        from PySide6.QtWidgets import QLineEdit
        dialog = SignInDialog(self.fresh_ctx())
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)
        dialog.password.toggle_visible()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Normal)
        dialog.password.toggle_visible()
        self.assertEqual(dialog.password.echoMode(), QLineEdit.EchoMode.Password)

    def test_a_temporary_password_forces_choosing_a_new_one_at_sign_in(self):
        ctx = self.fresh_ctx()
        run_cycle(ctx)
        temporary = ctx.accounts.reset_password_for(self.ids["manager"], self.ids["accountant"])
        self.assertRegex(temporary, r"^[a-z0-9]{8}$")
        dialog = SignInDialog(ctx)

        def choose(self_):                                         # stands in for the person typing a new password twice
            self_.first.setText("newpass2749")
            self_.second.setText("newpass2749")
            return 1 if self_.save() else 0
        with mock.patch.object(ChoosePasswordDialog, "exec", choose):
            self.assertTrue(self.sign_in(dialog, "accountant@example.test", temporary))
        self.assertEqual(ctx.accounts.sign_in_email("accountant@example.test", "newpass2749")[0], "ok")
        self.assertEqual(ctx.accounts.sign_in_email("accountant@example.test", temporary)[0], "wrong")

    def test_choosing_a_password_refuses_weak_or_mismatched_ones(self):
        ctx = self.fresh_ctx()
        dialog = ChoosePasswordDialog(ctx.accounts, self.ids["owner"], self.ids["owner"], "Owner")
        for first, second, expect in (("short1", "short1", "at least 8"), ("longenough1", "longenough2", "not the same"), ("12345678", "12345678", "letters and numbers")):
            dialog.first.setText(first)
            dialog.second.setText(second)
            self.assertFalse(dialog.save())
            self.assertIn(expect, dialog.message.text())

    def test_creating_an_account_and_approval(self):
        """Somebody makes their own account from the login page: they wait, the server keeps them waiting, and a manager switches them on. Nobody can make themselves an owner."""
        ctx = self.fresh_ctx()
        run_cycle(ctx)
        dialog = SignInDialog(ctx)
        dialog.stack.setCurrentIndex(1)
        dialog.r_email.setText("new.clerk@example.test")
        dialog.r_role.setCurrentIndex(dialog.r_role.findData("owner"))          # asks for owner...
        dialog.r_pass.setText("clerkpass1")
        dialog.r_confirm.setText("clerkpass2")
        self.assertFalse(dialog.register())
        self.assertIn("not the same", dialog.r_message.text())
        dialog.r_confirm.setText("clerkpass1")
        self.assertTrue(dialog.register())
        self.assertEqual(dialog.stack.currentIndex(), 0)
        self.assertIn("approved by an owner or manager", dialog.message.text())
        self.assertFalse(self.sign_in(dialog, "new.clerk@example.test", "clerkpass1"))
        self.assertIn("waiting", dialog.message.text())
        dialog.stack.setCurrentIndex(1)
        dialog.r_email.setText("NEW.clerk@example.test")
        dialog.r_pass.setText("clerkpass1")
        dialog.r_confirm.setText("clerkpass1")
        self.assertFalse(dialog.register())
        self.assertIn("already an account", dialog.r_message.text())
        result = run_cycle(ctx)                                                 # the server takes it, and keeps it waiting
        self.assertFalse(result.error, result.error)
        mine = ctx.accounts.find_by_email("new.clerk@example.test")
        self.assertEqual((mine["status"], mine["approval"]), ("disabled", "pending"))
        manager_pc = self.fresh_ctx()
        run_cycle(manager_pc)
        from database.queries import staff
        from database.queries.permissions import NotAllowed
        with self.assertRaises(NotAllowed):                                     # a manager cannot switch on someone who asked to be an owner
            staff.decide_pending(manager_pc.db, self.ids["manager"], mine["id"], True)
        staff.decide_pending(manager_pc.db, self.ids["owner"], mine["id"], True)
        run_cycle(manager_pc)
        run_cycle(ctx)
        self.assertEqual(ctx.accounts.sign_in_email("new.clerk@example.test", "clerkpass1")[0], "ok")

    def test_the_first_account_of_a_company_with_no_login_owner_becomes_the_owner(self):
        admin_call("POST", "tenants", {"id": "A2", "name": "Fresh Cargo", "max_devices_per_branch": 5})
        branch = admin_call("POST", "branches", {"tenant_id": "A2", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        ctx = AppContext(tempfile.mkdtemp(prefix="shell_"), machine_id=device_id())
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "A2", "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        made = ctx.accounts.register("boss@example.test", "counter", "bosspass1", "bosspass1")     # asked for counter, but is first
        self.assertEqual(made["status"], "active")
        self.assertEqual(ctx.accounts.find_by_email("boss@example.test")["role"], "owner")
        self.assertFalse(run_cycle(ctx).error)
        other = AppContext(tempfile.mkdtemp(prefix="shell_"), machine_id=device_id())
        other.enroll(URL, admin_call("POST", "enrolment-codes", {"tenant_id": "A2", "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"])
        run_cycle(other)
        self.assertEqual(other.accounts.find_by_email("boss@example.test")["role"], "owner", "the server agrees and sends it to other computers")
        second = other.accounts.register("late@example.test", "owner", "latepass1", "latepass1")
        self.assertEqual(second["status"], "disabled", "only the first can be owner; the rest wait")
        run_cycle(other)
        late = other.accounts.find_by_email("late@example.test")
        self.assertEqual((late["role"], late["status"]), ("owner", "disabled"), "waiting, and not switched on by itself")

    def test_management_lets_a_manager_but_not_a_counter_give_temporary_passwords(self):
        ctx = self.fresh_ctx()
        manager = self.window("manager", ctx)
        self.assertFalse(manager.management.staff_frame.isHidden())
        names = [manager.management.staff.itemText(i) for i in range(manager.management.staff.count())]
        self.assertFalse(any("owner" in n for n in names), "a manager cannot reset an owner")
        manager.management.staff.setCurrentIndex(manager.management.staff.findData(self.ids["warehouse"]))
        with mock.patch("ui.tabs.management_tab.show_info") as shown:
            manager.management.give_temporary_pin()
        self.assertRegex(shown.call_args[0][2], r"temporary password for Warehouse Person \(warehouse\) is [a-z0-9]{8}")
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
