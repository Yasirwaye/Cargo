"""The background sync cycle and the header text, tested without any screens."""
import tempfile
import time
import unittest
from datetime import date, timedelta
from pathlib import Path

from app_context import AppContext
from licensing.accounts import Accounts
from sync.cycle import CycleResult, describe, run_cycle
from tests.cloud_fixture import URL, Cloud, admin_call
from tests.helpers import device_id


class CycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "C1", "name": "Cargo One", "max_devices_per_branch": 10})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "C1", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.owner = admin_call("POST", "users", {"tenant_id": "C1", "branch_id": cls.branch, "name": "Owner", "role": "owner"})[1]["user_id"]

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def app(self, **kw):
        ctx = AppContext(tempfile.mkdtemp(prefix="app_"), machine_id=device_id(), **kw)
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "C1", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        return ctx

    def test_enrolment_stores_everything_the_app_needs_and_the_database_key_is_wrapped(self):
        ctx = self.app()
        self.assertTrue(ctx.enrolled)
        self.assertEqual((ctx.tenant_name, ctx.branch_name, ctx.db.get_setting("branch_code")), ("Cargo One", "Nairobi", "NBO"))
        self.assertEqual(ctx.licence.current().name, "ACTIVE", "the licence was fetched during enrolment")
        key_file = (ctx.data_dir / "db.key").read_bytes()
        self.assertNotIn(ctx.db.key, key_file)
        reopened = AppContext(ctx.data_dir, machine_id=ctx.machine_id)          # closing and opening the app again
        self.assertTrue(reopened.enrolled)
        self.assertEqual(reopened.db.get_setting("tenant_name"), "Cargo One")

    def test_a_cycle_sends_and_fetches_and_the_header_says_so(self):
        a, b = self.app(), self.app()
        a.accounts.set_pin(self.owner, self.owner, "7391")
        result = run_cycle(a)
        self.assertEqual((result.online, result.pending, result.locked), (True, 0, False))
        text, colour = describe(result)
        self.assertTrue(text.startswith("Synced "), text)
        self.assertEqual(colour, "SUCCESS")
        run_cycle(b)
        self.assertEqual(b.accounts.sign_in(self.owner, "7391"), "ok", "the PIN set on one PC reached the other")

    def test_offline_keeps_changes_and_the_warning_grows_with_their_age(self):
        ctx = self.app()
        ctx.accounts.set_pin(self.owner, self.owner, "7391")
        ctx.api.base_url = "http://127.0.0.1:9"                                  # nothing is listening: the internet is down
        result = run_cycle(ctx)
        self.assertEqual((result.online, result.pending), (False, 1))
        self.assertEqual(describe(result), ("Offline, 1 waiting", "TEXT_MUTED"))
        for age, colour in ((2 * 3600, "WARNING_SOFT"), (9 * 3600, "WARNING"), (25 * 3600, "DANGER")):
            result.oldest_pending_age = age
            self.assertEqual(describe(result)[1], colour, age)
        ctx.api.base_url = URL
        self.assertEqual(run_cycle(ctx).pending, 0, "the waiting change was sent once the connection came back")

    def test_a_locked_pc_still_delivers_what_it_made_before_the_lock_and_a_read_only_one_still_receives_data(self):
        ctx = self.app()
        ctx.accounts.set_pin(self.owner, self.owner, "7391")                       # made before the lock
        time.sleep(1.2)
        admin_call("POST", "license", {"tenant_id": "C1", "device_id": ctx.machine_id, "status": "LOCKED", "lock_level": "A"})
        result = run_cycle(ctx)
        self.assertEqual(ctx.licence.current().name, "LOCKED")
        self.assertEqual((result.pending, result.locked), (0, False), "level A: the work made before the lock still reaches the server, and data still arrives")
        time.sleep(1.2)
        ctx.accounts.set_pin(self.owner, self.owner, "4826")                       # typed after the lock (the screens would not allow it): refused, not silently kept
        result = run_cycle(ctx)
        self.assertEqual(result.pending, 0)
        self.assertEqual(result.rejected, 1)
        admin_call("POST", "license", {"tenant_id": "C1", "device_id": ctx.machine_id, "status": "ACTIVE", "extend_days": 30})
        result = run_cycle(ctx)
        self.assertEqual((ctx.licence.current().name, result.pending), ("ACTIVE", 0))

    def test_a_wrong_pc_clock_is_reported_not_hidden(self):
        ctx = self.app(clock=lambda: time.time() + 4000)
        result = run_cycle(ctx)
        self.assertTrue(result.clock_wrong)
        self.assertEqual(describe(result)[1], "DANGER")

    def test_describe_texts(self):
        self.assertEqual(describe(CycleResult(online=True, last_sync_at="2027-01-01T14:02:09Z")), ("Synced 17:02", "SUCCESS"))   # Nairobi time is UTC+3
        self.assertEqual(describe(CycleResult(online=True, pending=3))[0], "Syncing, 3 waiting")
        self.assertEqual(describe(CycleResult(locked=True, pending=2))[0], "Locked, 2 waiting")
        self.assertEqual(describe(CycleResult())[0], "Offline")

    def test_startup_checks_make_the_daily_backup_and_notice_a_damaged_database(self):
        ctx = self.app()
        self.assertEqual(ctx.startup_checks(), [])
        self.assertTrue(ctx.daily_backup_done_today())
        self.assertEqual(len(list((ctx.backup_dir).glob("daily-*.db"))), 1)
        ctx.db.path.write_bytes(b"damaged")
        for suffix in ("-wal", "-shm"):
            Path(str(ctx.db.path) + suffix).unlink(missing_ok=True)
        self.assertIn("damaged", ctx.startup_checks()[0])


if __name__ == "__main__":
    unittest.main()
