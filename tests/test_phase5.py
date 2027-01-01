"""Phase 5 management: staff and roles, company details, the computers list, the activity log, update check, backups and restore, full export."""
import csv
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import tempfile
import unittest
import uuid
from pathlib import Path

from PySide6.QtWidgets import QApplication

from database import backups
from database.queries import branding, customers, invoices, payments, rates, shipments, staff
from database.queries.permissions import NotAllowed
from licensing.export import export_all
from printing import service
from sync import remote
from tests import test_phase2b as p2
from tests.test_domain import local_db

app = QApplication.instance() or QApplication([])
OWNER, MANAGER, COUNTER = "u-owner", p2.MANAGER, p2.COUNTER


class ManagementSyncTests(p2.Base):
    def test_staff_added_changed_and_switched_off_reach_the_other_pc(self):
        a, b = self.ready(), self.ready()
        name = p2.unique("Newcomer")
        uid = staff.add_staff(a.db, MANAGER, name, "counter")
        with self.assertRaises(ValueError):
            staff.add_staff(a.db, MANAGER, name.upper(), "counter")
        with self.assertRaises(NotAllowed):
            staff.add_staff(a.db, MANAGER, "Would-be owner", "owner")
        with self.assertRaises(NotAllowed):
            staff.add_staff(a.db, COUNTER, "Nobody", "counter")
        a.sync(); b.sync()
        self.assertIn(name, [s["name"] for s in staff.list_staff(b.db)])
        staff.set_role(b.db, MANAGER, uid, "warehouse")
        b.sync(); a.sync()
        self.assertEqual(next(s["role"] for s in staff.list_staff(a.db) if s["id"] == uid), "warehouse")
        staff.set_active(a.db, MANAGER, uid, False)
        a.sync(); b.sync()
        self.assertEqual(next(s["status"] for s in staff.list_staff(b.db) if s["id"] == uid), "disabled")
        staff.set_active(b.db, MANAGER, uid, True)
        b.sync(); a.sync()
        self.assertEqual(a.digest(), b.digest())

    def test_the_safety_rules_are_checked_here_and_on_the_server(self):
        a = self.ready()
        uid = staff.add_staff(a.db, MANAGER, p2.unique("Clerk"), "counter")
        a.sync()
        with self.assertRaises(NotAllowed):
            staff.set_role(a.db, MANAGER, MANAGER, "owner")                       # yourself
        with self.assertRaises(NotAllowed):
            staff.set_active(a.db, MANAGER, OWNER, False)                         # a manager cannot touch an owner
        with self.assertRaises(NotAllowed):
            staff.set_role(a.db, MANAGER, uid, "owner")
        with self.assertRaises(ValueError):
            staff.set_role(a.db, OWNER, uid, "chief")
        a.raw_mutation("user.upsert", "users", MANAGER, {"role": "owner"}, user=MANAGER)                # the server refuses too
        a.raw_mutation("user.upsert", "users", uid, {"role": "owner"}, user=MANAGER)
        a.raw_mutation("user.upsert", "users", OWNER, {"status": "disabled"}, user=OWNER)
        report = a.sync()
        self.assertEqual(len(report.rejected), 3, report.rejected)
        self.assertEqual(self.server("SELECT role, status FROM users WHERE id = 'u-owner'"), [{"role": "owner", "status": "active"}])

    def test_company_details_are_shared_and_printed_on_the_documents(self):
        a, b = self.ready(), self.ready()
        with self.assertRaises(NotAllowed):
            branding.update(a.db, COUNTER, phone="0700")
        with self.assertRaises(ValueError):
            branding.update(a.db, MANAGER, address="x" * 500)
        with self.assertRaises(ValueError):
            branding.update(a.db, MANAGER, colour="red")
        branding.update(a.db, MANAGER, display_name="Labuuh Cargo Ltd", address="Eastleigh, 1st Avenue, Nairobi", phone="+254 700 000 000", footer_text="Thank you for shipping with us")
        a.sync(); b.sync()
        got = branding.get(b.db)
        self.assertEqual((got["company_name"], got["phone"], got["footer_text"]), ("Labuuh Cargo Ltd", "+254 700 000 000", "Thank you for shipping with us"))
        sid = self.shipment(b, carrier=p2.unique())
        path = str(Path(tempfile.mkdtemp()) / "inv.pdf")
        inv = invoices.issue(b.db, COUNTER, sid, year=p2.YEAR)["id"]
        service.print_document(b.db, {"id": COUNTER, "name": "Counter"}, "invoice", inv, pdf_path=path)
        from pypdf import PdfReader
        text = " ".join(PdfReader(path).pages[0].extract_text().split())
        for expected in ("LABUUH CARGO LTD", "Eastleigh, 1st Avenue, Nairobi", "+254 700 000 000", "Thank you for shipping with us"):
            self.assertIn(expected, text)
        b.sync(); a.sync()
        self.assertEqual(a.digest(), b.digest())

    def test_the_computers_list_the_activity_log_and_the_update_check(self):
        a, b = self.ready(), self.ready()
        computers = remote.devices(a.api)
        self.assertGreaterEqual(len(computers), 2)
        self.assertEqual([d["this_computer"] for d in computers].count(True), 1)
        sid = self.shipment(a, carrier=p2.unique())
        pay = payments.record_payment(a.db, COUNTER, sid, 1000, "KES", year=p2.YEAR)
        payments.reverse_payment(a.db, MANAGER, pay["id"], "entered twice")
        rates.set_rate(a.db, MANAGER, "131")
        staff.add_staff(a.db, MANAGER, p2.unique("Audited"), "counter")
        import database.queries.manifests as manifests
        manifests.set_lock(a.db, MANAGER, sid, True)
        a.sync()
        entries = remote.activity(a.api, limit=100)
        actions = {e["action"] for e in entries}
        for needed in ("payment.add", "rate.set", "user.upsert", "shipment.lock", "shipment.create"):
            self.assertIn(needed, actions)
        reversal = next(e for e in entries if e["action"] == "payment.add" and e["detail"].get("entry_type") == "reversal")
        self.assertEqual((reversal["detail"]["reason"], reversal["who"], reversal["role"]), ("entered twice", "u-mgr", "manager"))      # (the test company's staff are named after their ids)
        self.assertTrue(reversal["computer"] is not None or reversal["device_id"])
        self.assertNotIn("pin_hash", str(entries))
        only_users = remote.activity(a.api, "user.")
        self.assertTrue(only_users and all(e["action"].startswith("user.") for e in only_users))
        self.assertEqual(remote.check_for_updates(a.api, "0.1.0")["state"], "current")
        self.assertEqual(remote.check_for_updates(a.api, "0.0.1")["state"], "available")      # no minimum has been set by the owner, so an older program is only told an update exists

    def test_the_update_check_compares_versions_properly(self):
        class Fake:
            def __init__(self, latest, minimum):
                self.answer = {"latest": latest, "minimum": minimum}

            def request(self, *_):
                return self.answer
        self.assertEqual(remote.check_for_updates(Fake("0.10.0", "0.2.0"), "0.9.5")["state"], "available")     # 0.10 is newer than 0.9
        self.assertEqual(remote.check_for_updates(Fake("0.10.0", "0.2.0"), "0.1.9")["state"], "too_old")
        self.assertEqual(remote.check_for_updates(Fake("0.10.0", "0.2.0"), "0.10.0")["state"], "current")


class LocalManagementTests(unittest.TestCase):
    def test_restore_brings_back_an_earlier_state_and_keeps_a_safety_copy(self):
        db, ids = local_db()
        folder = Path(tempfile.mkdtemp())
        customers.create_customer(db, ids["counter"], "Before the backup", "0700 000 001")
        db.rolling_backup(folder, "hourly", 24)
        customers.create_customer(db, ids["counter"], "After the backup", "0700 000 002")
        found = backups.list_backups(folder)
        self.assertEqual([(b["kind"], b["label"]) for b in found], [("hourly", "Hourly")])
        safety = db.restore_from(found[0]["path"], folder)
        with db.get_db() as conn:
            names = [r[0] for r in conn.execute("SELECT name FROM customers ORDER BY name")]
        self.assertEqual(names, ["Before the backup"])
        self.assertTrue(safety.exists() and [b["kind"] for b in backups.list_backups(folder)].count("before-restore") == 1)
        with self.assertRaises(ValueError):
            db.restore_from(folder / "nonsense.db", folder)

    def test_the_full_export_reloads_to_exactly_what_the_database_holds(self):
        db, ids = local_db()
        rates.set_rate(db, ids["manager"], "130")
        cid = customers.create_customer(db, ids["counter"], "Ali, \"the\" customer\nsecond line", "0700 111 222")         # commas, quotes and a line break survive
        made = shipments.create_shipment(db, ids["counter"], cid, {"name": "Amina", "country": "Somalia"}, [{"weight_g": 1000}], [{"kind": "freight", "amount_minor": 1000}], "KES", year=2026)
        payments.record_payment(db, ids["counter"], made["id"], 1000, "KES", year=2026)
        folder = Path(tempfile.mkdtemp())
        counts = export_all(db, folder)
        self.assertTrue((folder / "export_info.txt").exists())
        from sync.engine import RULES
        for table in RULES["synced_tables"]:
            with open(folder / f"{table}.csv", newline="", encoding="utf-8-sig") as file:
                read = list(csv.DictReader(file))
            self.assertEqual(len(read), counts[table], table)
            with db.get_db() as conn:
                ids_in_db = {r[0] for r in conn.execute(f"SELECT id FROM {table}")}
            self.assertEqual({r["id"] for r in read}, ids_in_db, table)
        with open(folder / "customers.csv", newline="", encoding="utf-8-sig") as file:
            self.assertEqual(next(csv.DictReader(file))["name"], "Ali, \"the\" customer\nsecond line")
        with open(folder / "users.csv", encoding="utf-8-sig") as file:
            self.assertNotIn("pin_hash", file.readline())


if __name__ == "__main__":
    unittest.main()
