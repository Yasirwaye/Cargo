"""The app's local tables and the cloud's tables must never drift apart, and the shared rules must match the schema."""
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

from database.init_db import schema_sql, upgrade_files

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "cloud" / "rules.json").read_text())


def local_sql() -> str:
    return schema_sql() + "\n" + "\n".join(text for _, text in sorted(upgrade_files().items()))


def cloud_sql() -> str:
    return "\n".join(f.read_text() for f in sorted((ROOT / "cloud" / "migrations").glob("[0-9][0-9][0-9][0-9]_*.sql")))


def tables(sql: str) -> dict:
    conn = sqlite3.connect(":memory:")
    conn.executescript(sql)
    out = {}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall():
        out[name] = [(r[1], r[2], r[3], r[4], r[5]) for r in conn.execute(f"PRAGMA table_info({name})")]
    return out


class ParityTests(unittest.TestCase):
    def test_the_cloud_migration_file_is_up_to_date(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "build_cloud_schema.py"), "--check"], capture_output=True)
        self.assertEqual(result.returncode, 0, "run: python tools/build_cloud_schema.py")

    def test_every_shared_table_has_identical_columns_locally_and_in_the_cloud(self):
        local = tables(local_sql())
        cloud = tables(cloud_sql())
        for table in RULES["synced_tables"] + ["audit_log"]:  # every synced table, in every migration
            self.assertIn(table, local)
            self.assertIn(table, cloud)
            self.assertEqual(local[table], cloud[table], table)

    def test_every_synced_table_can_be_scoped_by_company_and_branch(self):
        for table in RULES["synced_tables"]:
            self.assertTrue({"id", "tenant_id", "branch_id"} <= {c[0] for c in tables(local_sql())[table]}, table)

    def test_the_field_classes_name_real_columns(self):
        local = tables(local_sql())
        for table, classes in RULES["field_classes"].items():
            columns = {c[0] for c in local[table]}
            for field in classes["A"] + classes["B"]:
                self.assertIn(field, columns, f"{table}.{field}")
            self.assertFalse(set(classes["A"]) & set(classes["B"]), "a field cannot be both descriptive and sensitive")

    def test_status_transitions_only_use_known_states(self):
        states = set(RULES["transitions"])
        for source, targets in RULES["transitions"].items():
            self.assertTrue(set(targets) <= states, source)

    def test_the_audit_log_and_the_cloud_only_tables_are_not_sent_to_pcs(self):
        for table in ("audit_log", "tenants", "devices", "licenses", "mutations", "change_log", "enrolment_codes", "viewers", "number_blocks"):
            self.assertNotIn(table, RULES["synced_tables"])


if __name__ == "__main__":
    unittest.main()
