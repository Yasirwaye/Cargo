"""Phase 6 on the PC: phone viewer accounts, the company's feature switches, the update check and the too-old-program warning."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import hashlib
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from PySide6.QtWidgets import QApplication, QMessageBox

from app_context import AppContext
from sync.cycle import run_cycle
from tests.cloud_fixture import SIGNING_KEY, URL, WORK, Cloud, admin_call
from tests.helpers import device_id
from tests.test_phase6 import login
from tools import release as release_tool
from ui.dialogs.management_dialogs import ViewersDialog
from ui.main_window import MainWindow
from ui.styles.theme_engine import apply_theme

app = QApplication.instance() or QApplication([])
apply_theme(app)
SCREENS = WORK / "screens"
SCREENS.mkdir(parents=True, exist_ok=True)


class Phase6Screens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "S7", "name": "Labuuh Cargo", "max_devices_per_branch": 20})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "S7", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.ids = {r: admin_call("POST", "users", {"tenant_id": "S7", "branch_id": cls.branch, "name": r.title() + " Person", "role": r})[1]["user_id"]
                   for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def ctx(self):
        ctx = AppContext(tempfile.mkdtemp(prefix="p6_"), machine_id=device_id())
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "S7", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        run_cycle(ctx)
        return ctx

    def window(self, role, ctx):
        window = MainWindow(ctx)
        window.set_user(next(u for u in ctx.accounts.users() if u["id"] == self.ids[role]))
        return window

    def test_a_manager_makes_and_switches_off_a_phone_viewer_from_the_app(self):
        ctx = self.ctx()
        window = self.window("manager", ctx)
        dialog = ViewersDialog(ctx, window.user)
        dialog.name.setText("Amina Boss")
        dialog.pin.setText("123456")
        dialog.add()
        self.assertIn("easy one", dialog.message.text())
        dialog.pin.setText("482913")
        with mock.patch("ui.dialogs.management_dialogs.show_info") as shown:
            dialog.add()
        self.assertRegex(shown.call_args[0][2], r"Login name: aminaboss\d{3}")
        self.assertEqual(dialog.table.rowCount(), 1)
        viewer_id = dialog.items[0]["id"]
        self.assertEqual(login(viewer_id, "482913")[0], 200)
        dialog.table.selectRow(0)
        dialog.toggle()
        self.assertEqual(dialog.table.item(0, 2).text(), "Switched off")
        self.assertEqual(login(viewer_id, "482913")[0], 401)
        dialog.resize(600, 520)
        dialog.grab().save(str(SCREENS / "viewers_dialog.png"))
        counter = self.window("counter", ctx)
        self.assertIsNone(counter.management, "a counter has no Management page, so no way to make viewers")

    def test_the_owner_of_the_platform_can_switch_reports_off_for_a_company(self):
        ctx = self.ctx()
        self.assertIn("Reports", self.window("manager", ctx).tab_titles())
        admin_call("POST", "tenants/features", {"tenant_id": "S7", "features": {"reports": False}})
        run_cycle(ctx)
        self.assertEqual(ctx.licence.features().get("reports"), False)
        self.assertNotIn("Reports", self.window("manager", ctx).tab_titles())
        self.assertIn("Management", self.window("manager", ctx).tab_titles())
        admin_call("POST", "tenants/features", {"tenant_id": "S7", "features": {"reports": True}})
        run_cycle(ctx)
        self.assertIn("Reports", self.window("manager", ctx).tab_titles())

    def test_the_update_check_downloads_a_verified_installer_and_a_too_old_program_is_told(self):
        ctx = self.ctx()
        window = self.window("manager", ctx)
        data = b"installer" * 500
        token = release_tool.sign_release(SIGNING_KEY, "0.2.0", "https://example.com/setup.exe", hashlib.sha256(data).hexdigest(), len(data), "0.1.0", "Better printing")
        self.assertEqual(admin_call("POST", "releases", {"token": token})[0], 200)
        management = window.management
        with mock.patch("ui.tabs.management_tab.show_info") as info, mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            management.check_updates()
        self.assertFalse(info.called, "declining the download does nothing")
        downloaded = Path(tempfile.mkdtemp()) / "setup.exe"
        with mock.patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes) as asked, mock.patch("sync.updater.download", return_value=downloaded) as download, \
                mock.patch("ui.tabs.management_tab.show_info") as info:
            management.check_updates()
        self.assertIn("Version 0.2.0 is available", asked.call_args[0][2])
        self.assertIn("Better printing", asked.call_args[0][2])
        self.assertEqual(download.call_args[0][0]["sha256"], hashlib.sha256(data).hexdigest())
        self.assertIn("downloaded and checked", info.call_args[0][2])
        # the owner raises the minimum: this program may no longer send, and the header says so
        admin_call("POST", "releases/minimum", {"version": "9.0.0"})
        try:
            from tests.helpers import Pc  # noqa: F401
            from database.queries import customers
            customers.create_customer(ctx.db, self.ids["counter"], "Waits", "0700 999 999")
            result = run_cycle(ctx)
            self.assertTrue(result.upgrade_required)
            window.apply_cycle(result)
            self.assertIn("Update needed", window.sync_text.text())
            self.assertTrue(result.pending >= 1)
        finally:
            admin_call("POST", "releases/minimum", {"version": "0.1.0"})
        self.assertFalse(run_cycle(ctx).upgrade_required)


if __name__ == "__main__":
    unittest.main()
