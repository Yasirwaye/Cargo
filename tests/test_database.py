import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from database import driver, keystore
from database.connection import Database, split_statements
from database.init_db import SCHEMA_VERSION, init_database, latest_version, schema_sql
from tests.helpers import make_db


class SchemaTests(unittest.TestCase):
    def test_a_new_database_has_every_table_and_the_right_version(self):
        db = make_db()
        with db.get_db() as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], latest_version())
        for table in ("branches", "users", "customers", "shipments", "shipment_packages", "shipment_charges", "payments", "exchange_rates",
                      "shipment_events", "review_items", "audit_log", "app_config", "outbox", "sync_state", "number_blocks", "reconcile_queue"):
            self.assertIn(table, tables)

    def test_every_business_table_is_scoped_by_company_and_branch(self):
        db = make_db()
        with db.get_db() as conn:
            for (table,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name IN "
                                         "('branches','users','customers','shipments','shipment_packages','shipment_charges','payments',"
                                         "'shipment_events','review_items','audit_log')").fetchall():
                columns = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                self.assertTrue({"id", "tenant_id", "branch_id"} <= columns, table)

    def test_money_is_whole_numbers_and_only_kes_or_usd(self):
        db = make_db()
        with db.get_db(write=True) as conn:
            conn.execute("INSERT INTO customers (id, tenant_id, branch_id, name, created_at, updated_at) VALUES ('c','t','b','n','x','x')")
            conn.execute("INSERT INTO shipments (id, tenant_id, branch_id, ref, customer_id, created_at) VALUES ('s','t','b','R-1','c','x')")
            with self.assertRaises(driver.DatabaseError):
                conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, amount_minor, currency, created_at) VALUES ('p','t','b','s',100,'EUR','x')")
            with self.assertRaises(driver.DatabaseError):
                conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, amount_minor, currency, created_at) VALUES ('p','t','b','s',-5,'KES','x')")

    def test_a_reference_is_unique_per_company_not_across_companies(self):
        db = make_db()
        with db.get_db(write=True) as conn:
            for tenant, sid in (("t1", "s1"), ("t2", "s2")):
                conn.execute("INSERT INTO shipments (id, tenant_id, branch_id, ref, created_at) VALUES (?, ?, 'b', 'LBC-NBO-2026-000001', 'x')", (sid, tenant))
            with self.assertRaises(driver.DatabaseError):
                conn.execute("INSERT INTO shipments (id, tenant_id, branch_id, ref, created_at) VALUES ('s3', 't1', 'b', 'LBC-NBO-2026-000001', 'x')")


class EncryptionTests(unittest.TestCase):
    def test_file_is_unreadable_without_the_key(self):
        folder = Path(tempfile.mkdtemp())
        db = make_db(folder)
        db.set_setting("secret", "ZXQ-PLAINTEXT-MARKER")
        self.assertNotEqual(db.path.read_bytes()[:16], b"SQLite format 3\x00")
        self.assertNotIn(b"ZXQ-PLAINTEXT-MARKER", db.path.read_bytes())
        with self.assertRaises(sqlite3.DatabaseError):
            sqlite3.connect(str(db.path)).execute("SELECT * FROM sqlite_master").fetchall()
        with self.assertRaises(driver.DatabaseError):
            Database(db.path, keystore.new_key()).get_setting("secret")

    def test_settings_round_trip(self):
        db = make_db()
        db.set_setting("a", "1")
        db.set_setting("a", "2")
        self.assertEqual((db.get_setting("a"), db.get_setting("missing", "d")), ("2", "d"))


class TransactionTests(unittest.TestCase):
    def test_a_failure_inside_the_block_rolls_everything_back(self):
        db = make_db()
        with self.assertRaises(RuntimeError):
            with db.get_db(write=True) as conn:
                conn.execute("INSERT INTO app_config VALUES ('x', '1')")
                raise RuntimeError("boom")
        self.assertEqual(db.get_setting("x", "none"), "none")


class BackupTests(unittest.TestCase):
    def test_backup_restores_identical_data_and_old_ones_are_pruned(self):
        folder = Path(tempfile.mkdtemp())
        db = make_db(folder)
        db.set_setting("shop", "Nairobi")
        for i in range(5):
            db.rolling_backup(folder / "backups", "hourly", keep=3, stamp=f"2026010{i}-000000")
        self.assertEqual(len(list((folder / "backups").glob("hourly-*.db"))), 3)
        newest = sorted((folder / "backups").glob("hourly-*.db"))[-1]
        db.set_setting("shop", "CHANGED")
        safety = db.restore_from(newest, folder / "safety")
        self.assertEqual(db.get_setting("shop"), "Nairobi")
        self.assertTrue(safety and safety.exists(), "a safety copy of the replaced data must be made")
        self.assertEqual(Database(safety, db.key).get_setting("shop"), "CHANGED")

    def test_integrity_check_catches_damage_and_empty_files(self):
        folder = Path(tempfile.mkdtemp())
        db = make_db(folder)
        self.assertTrue(db.integrity_ok())
        original = db.path.read_bytes()
        for damaged in (original[: len(original) // 2], bytes(4096) + original[4096:], b""):
            for suffix in ("-wal", "-shm"):
                Path(str(db.path) + suffix).unlink(missing_ok=True)
            db.path.write_bytes(damaged)
            self.assertFalse(db.integrity_ok())

    def test_restore_refuses_a_bad_backup_and_leaves_the_live_data_alone(self):
        folder = Path(tempfile.mkdtemp())
        db = make_db(folder)
        db.set_setting("keep", "me")
        bad = folder / "bad.db"
        bad.write_bytes(b"not a database")
        with self.assertRaises(ValueError):
            db.restore_from(bad, folder / "safety")
        self.assertEqual(db.get_setting("keep"), "me")


class UpgradeTests(unittest.TestCase):
    NEXT = latest_version() + 1          # a made-up upgrade AFTER the real ones
    UP2 = "ALTER TABLE customers ADD COLUMN tag TEXT NOT NULL DEFAULT '';\nUPDATE customers SET tag = 'old';\n"

    def populated(self):
        folder = Path(tempfile.mkdtemp())
        db = make_db(folder)
        with db.get_db(write=True) as conn:
            conn.execute("INSERT INTO customers (id, tenant_id, branch_id, name, created_at, updated_at) VALUES ('c','t','b','n','x','x')")
            for i in range(500):
                conn.execute("INSERT INTO outbox (mutation_id, payload) VALUES (?, '{}')", (f"m{i}",))
        return folder, db

    def test_upgrade_keeps_unsent_changes_and_takes_a_verified_backup_first(self):
        folder, db = self.populated()
        result = init_database(db, folder / "backups", upgrades={self.NEXT: self.UP2}, target=self.NEXT)
        self.assertEqual(result, "upgraded")
        with db.get_db() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], self.NEXT)
            self.assertEqual(conn.execute("SELECT tag FROM customers").fetchone()[0], "old")
            self.assertEqual(conn.execute("SELECT count(*) FROM outbox").fetchone()[0], 500)
        backups = list((folder / "backups").glob(f"before-upgrade-to-{self.NEXT}-*.db"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(init_database(db, folder / "backups", upgrades={self.NEXT: self.UP2}, target=self.NEXT), "current")

    def test_a_failing_upgrade_changes_nothing(self):
        folder, db = self.populated()
        broken = self.UP2 + "ALTER TABLE no_such_table ADD COLUMN x TEXT;\n"
        with self.assertRaises(driver.DatabaseError):
            init_database(db, folder / "backups", upgrades={self.NEXT: broken}, target=self.NEXT)
        with db.get_db() as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], self.NEXT - 1)
            self.assertNotIn("tag", [r[1] for r in conn.execute("PRAGMA table_info(customers)")])
            self.assertEqual(conn.execute("SELECT count(*) FROM outbox").fetchone()[0], 500)

    def test_a_database_from_a_newer_version_is_refused(self):
        folder, db = self.populated()
        init_database(db, folder / "backups", upgrades={self.NEXT: self.UP2}, target=self.NEXT)
        with self.assertRaises(RuntimeError):
            init_database(db, folder / "backups", upgrades={}, target=1)

    def test_a_new_database_with_pending_upgrades_is_built_directly_at_the_latest_version(self):
        folder = Path(tempfile.mkdtemp())
        db = Database(folder / "x.db", keystore.new_key())
        self.assertEqual(init_database(db, folder / "b", upgrades={2: self.UP2}, target=2), "created")
        with db.get_db() as conn:
            self.assertIn("tag", [r[1] for r in conn.execute("PRAGMA table_info(customers)")])

    def test_sql_splitter_handles_comments_and_multiple_statements(self):
        statements = split_statements("-- hello\nCREATE TABLE a (x INTEGER);\n\n-- more\nINSERT INTO a VALUES (1);\n")
        self.assertEqual(statements, ["CREATE TABLE a (x INTEGER);", "INSERT INTO a VALUES (1);"])


if __name__ == "__main__":
    unittest.main()
