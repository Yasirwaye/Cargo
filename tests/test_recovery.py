"""Acceptance tests T13 (a lock while a computer is offline), T14 (the server database restored from a backup), and the offline sign-in limit."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import time
import unittest
from datetime import date, datetime, timedelta, timezone

from app_context import AppContext
from database.queries import customers
from licensing.accounts import Accounts, make_pin_hash
from sync import outbox, reseed
from sync.cycle import run_cycle
from sync.http import Refused
from tests.cloud_fixture import ADMIN_TOKEN, URL, Cloud, admin_call
from tests.helpers import Pc, device_id
from tests.test_owner_licence_viewer import Base
from tools import d1_backup, d1_restore


class RestoreDrill(unittest.TestCase):
    def company(self, tenant, devices=2):
        admin_call("POST", "tenants", {"id": tenant, "name": f"Company {tenant}", "max_devices_per_branch": 6})
        branch = admin_call("POST", "branches", {"tenant_id": tenant, "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        owner = admin_call("POST", "users", {"tenant_id": tenant, "branch_id": branch, "name": "Owner", "role": "owner"})[1]["user_id"]
        pcs = []
        for _ in range(devices):
            code = admin_call("POST", "enrolment-codes", {"tenant_id": tenant, "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
            pc = Pc(URL, tenant, user=owner)
            pc.enroll(code)
            pcs.append(pc)
        return branch, owner, pcs

    def work(self, pc, name, money=1000):
        sid = pc.create_shipment(pc.create_customer(name), currency="KES")
        pc.add_package(sid, 1500)
        pc.add_charge(sid, "freight", 50000)
        pc.add_payment(sid, money, "KES")
        return sid

    def test_the_server_is_rebuilt_from_a_backup_and_the_computers_bring_back_what_it_lacks(self):
        first = Cloud()
        first.start()
        try:
            branch, owner, (pc1, pc2) = self.company("R1")
            for pc in (pc1, pc2):
                pc.sync()
            self.work(pc1, "Before backup A")
            self.work(pc2, "Before backup B")
            pc1.sync(); pc2.sync(); pc1.sync()
            backup = d1_backup.backup(URL, ADMIN_TOKEN)
            after = [self.work(pc1, "After backup 1", 2000), self.work(pc1, "After backup 2", 3000)]           # made after the backup was taken, already synced
            pc1.sync(); pc2.sync()
            total_shipments = first.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'R1'")[0]["n"]
            self.assertEqual(total_shipments, 4)
        finally:
            first.stop()
        rebuilt = Cloud()                                              # a brand-new empty database: the old one is gone
        rebuilt.start()
        try:
            rebuilt.execute(d1_restore.build_sql(backup))
            self.assertEqual(rebuilt.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'R1'")[0]["n"], 2, "the backup only had the first two")
            self.assertEqual(rebuilt.query("SELECT count(*) AS n FROM devices WHERE tenant_id = 'R1'")[0]["n"], 2, "computers and their keys came back: nobody is enrolled again")
            for pc in (pc1, pc2):
                pc.sync()                                              # the epoch changed: each computer fetches everything again, without errors or duplicates
                self.assertEqual(pc.engine.pending(), 0)
                with pc.db.get_db() as conn:
                    self.assertIsNotNone(conn.execute("SELECT value FROM sync_state WHERE key = 'server_restored_at'").fetchone(), "the computer noticed the restore")
            self.assertEqual(pc1.count("shipments"), 4, "a computer keeps what it already had")
            # the computers still hold the two shipments the restored server lost: the window is closed, so re-sending is refused
            self.assertEqual(reseed.status(pc1.api)["reseed_open"], False)
            reseed.queue_all(pc1.db, owner)
            refused = pc1.sync().rejected
            self.assertTrue(refused and all("not accepting" in why for _, why in refused), refused[:2])
            self.assertEqual(rebuilt.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'R1'")[0]["n"], 2)
            # the owner opens the window; the computer re-sends; the server adds only what is missing
            server_before = rebuilt.query("SELECT id, row_rev, carrier FROM shipments WHERE tenant_id = 'R1' ORDER BY id")
            with pc1.db.get_db(write=True) as conn:                    # a local value that differs from the server's must NOT overwrite it
                conn.execute("UPDATE shipments SET carrier = 'LOCAL-ONLY-CHANGE' WHERE id = ?", (server_before[0]["id"],))
            admin_call("POST", "recovery/open", {"hours": 2})
            self.assertTrue(reseed.status(pc1.api)["reseed_open"])
            queued = reseed.queue_all(pc1.db, owner)
            self.assertGreater(queued, 10)
            self.assertEqual(reseed.queue_all(pc1.db, owner), 0, "pressing the button twice does not queue everything twice")
            for _ in range(60):
                report = pc1.sync()
                if not pc1.engine.pending():
                    break
            self.assertEqual(pc1.engine.pending(), 0)
            self.assertEqual(rebuilt.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'R1'")[0]["n"], 4, "the two lost shipments are back")
            self.assertEqual(rebuilt.query(f"SELECT carrier FROM shipments WHERE id = '{server_before[0]['id']}'")[0]["carrier"], server_before[0]["carrier"], "an existing row is never overwritten")
            for table in ("customers", "shipment_packages", "shipment_charges", "payments"):
                self.assertEqual(rebuilt.query(f"SELECT count(*) AS n FROM {table} WHERE tenant_id = 'R1'")[0]["n"], pc1.count(table), table)
            self.assertEqual(rebuilt.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'R1'")[0]["n"], 4, "no payment doubled")
            pc2.sync(); pc1.sync(); pc2.sync()
            with pc1.db.get_db(write=True) as conn:
                conn.execute("UPDATE shipments SET carrier = ? WHERE id = ?", (server_before[0]["carrier"], server_before[0]["id"]))
            self.assertEqual(pc1.digest(), pc2.digest(), "both computers agree again")
            admin_call("POST", "recovery/close", {})
            self.assertFalse(reseed.status(pc1.api)["reseed_open"])
        finally:
            rebuilt.stop()

    def test_a_computer_cannot_use_the_recovery_door_for_anything_else(self):
        cloud = Cloud()
        cloud.start()
        try:
            branch, owner, (pc,) = self.company("R2", 1)
            other_branch, _, (other,) = self.company("R3", 1)
            pc.sync()
            admin_call("POST", "recovery/open", {"hours": 1})
            stranger = {"id": "11111111-1111-4111-8111-111111111111", "tenant_id": "R3", "branch_id": other_branch, "name": "Not mine", "phone": None, "phone_normalized": None, "email": None,
                        "residence": "", "notes": "", "created_by": owner, "created_at": "2027-01-01T00:00:00Z", "updated_at": "2027-01-01T00:00:00Z", "row_rev": 1}
            mine = {**stranger, "id": "22222222-2222-4222-8222-222222222222", "tenant_id": "R2", "branch_id": branch, "name": "Mine"}
            cases = [("customers", stranger), ("customers", {**mine, "id": "33333333-3333-4333-8333-333333333333", "extra_column": "x"}), ("tenants", {"id": "x", "tenant_id": "R2", "branch_id": branch}),
                     ("nonsense", mine), ("customers", {**mine, "id": "", }), ("customers", {**mine, "branch_id": "some-other-branch"})]
            for table, row in cases:
                pc.raw_mutation("row.restore", table, row.get("id", "x") or "x", {"table": table, "row": row}, user=owner)
            pc.raw_mutation("row.restore", "customers", mine["id"], {"table": "customers", "row": mine}, user=owner)
            report = pc.sync()
            self.assertEqual(len(report.rejected), len(cases), report.rejected)
            self.assertEqual(cloud.query("SELECT name FROM customers WHERE tenant_id IN ('R2', 'R3')"), [{"name": "Mine"}], "only the computer's own row was added")
        finally:
            cloud.stop()


class LockWhileOfflineTests(Base):
    def test_work_made_before_the_lock_is_kept_and_work_made_after_it_is_refused(self):
        branch = self.onboard("L1")
        owner = self.user("L1", branch, "Owner", "owner")
        pc = self.pc("L1", branch, user=owner)
        pc.sync()
        pc.engine.ensure_numbers(2026)
        before = pc.create_customer("Made before the lock, still offline")
        time.sleep(1.2)
        self.assertEqual(admin_call("POST", "license/company", {"tenant_id": "L1", "status": "LOCKED", "lock_level": "B"})[0], 200)
        time.sleep(1.2)
        after = pc.create_customer("Made after the lock")
        report = pc.engine.push()
        self.assertEqual((report.applied, len(report.rejected)), (1, 1), report.rejected)
        self.assertIn("after the computer was locked", report.rejected[0][1])
        self.assertEqual([r["name"] for r in self.cloud.query("SELECT name FROM customers WHERE tenant_id = 'L1'")], ["Made before the lock, still offline"])
        self.assertEqual(self.cloud.query("SELECT locked_at IS NOT NULL AS has FROM licenses l JOIN devices d ON d.device_id = l.device_id WHERE d.tenant_id = 'L1'"), [{"has": 1}])
        admin_call("POST", "license/company", {"tenant_id": "L1", "status": "ACTIVE"})
        self.assertEqual(self.cloud.query("SELECT locked_at IS NULL AS cleared FROM licenses l JOIN devices d ON d.device_id = l.device_id WHERE d.tenant_id = 'L1'"), [{"cleared": 1}])

    def test_an_unpaid_computer_still_delivers_old_work_and_very_late_work_is_marked(self):
        branch = self.onboard("L2")
        owner = self.user("L2", branch, "Owner", "owner")
        pc = self.pc("L2", branch, user=owner)
        pc.sync()
        long_ago = (date.today() - timedelta(days=5)).isoformat()
        admin_call("POST", "license/company", {"tenant_id": "L2", "expires_at": long_ago, "grace_days": 0, "lock_level": "A"})
        old = pc.create_customer("Made six days ago")
        new = pc.create_customer("Made today")
        six_days_ago = (datetime.now(timezone.utc) - timedelta(days=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
        with pc.db.get_db(write=True) as conn:
            conn.execute("UPDATE outbox SET payload = json_set(payload, '$.device_time', ?) WHERE json_extract(payload, '$.id') = ?", (six_days_ago, old))
        report = pc.engine.push()
        self.assertEqual((report.applied, len(report.rejected)), (1, 1))
        self.assertEqual([r["name"] for r in self.cloud.query("SELECT name FROM customers WHERE tenant_id = 'L2'")], ["Made six days ago"])
        marks = self.cloud.query("SELECT action FROM audit_log WHERE tenant_id = 'L2' AND action = 'late.sync.after.lock'")
        self.assertEqual(len(marks), 1, "arriving more than 72 hours after the lock leaves a mark for the owner")

    def test_a_locked_app_still_sends_what_was_made_before_the_lock_through_its_normal_cycle(self):
        branch = self.onboard("L3")
        owner = self.user("L3", branch, "Owner", "owner")
        ctx = AppContext(tempfile.mkdtemp(prefix="l3_"), machine_id=device_id())
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "L3", "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        ctx.enroll(URL, code)
        run_cycle(ctx)
        customers.create_customer(ctx.db, owner, "Typed just before the lock", "0700 000 001")
        time.sleep(1.2)
        admin_call("POST", "license/company", {"tenant_id": "L3", "status": "LOCKED", "lock_level": "A"})
        result = run_cycle(ctx)
        self.assertEqual(result.pending, 0, "the locked computer delivered its earlier work")
        self.assertEqual(ctx.licence.current().name, "LOCKED")
        self.assertEqual([r["name"] for r in self.cloud.query("SELECT name FROM customers WHERE tenant_id = 'L3'")], ["Typed just before the lock"])


class OfflineSignInTests(unittest.TestCase):
    def test_a_computer_that_has_not_connected_for_a_week_will_not_sign_anyone_in(self):
        from tests.helpers import make_db
        db = make_db()
        with db.get_db(write=True) as conn:
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, created_at) VALUES ('u', 't', 'b', 'Ann', 'counter', ?, 'x')", (make_pin_hash("4827"),))
        now = [datetime(2027, 1, 20, tzinfo=timezone.utc).timestamp()]
        accounts = Accounts(db, clock=lambda: now[0])
        self.assertEqual(accounts.sign_in("u", "4827"), "ok", "a computer that never synced is not blocked (it has no staff list anyway)")
        stamp = lambda days: (datetime.fromtimestamp(now[0], timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
        with db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (stamp(6),))
        self.assertEqual(accounts.sign_in("u", "4827"), "ok")
        with db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (stamp(8),))
        self.assertEqual(accounts.sign_in("u", "4827"), "offline_expired")
        self.assertEqual(accounts.sign_in("u", "wrong"), "offline_expired", "it does not even say whether the PIN was right")
        with db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (stamp(0),))
        self.assertEqual(accounts.sign_in("u", "4827"), "ok")


if __name__ == "__main__":
    unittest.main()
