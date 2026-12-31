"""P0-3: a local database upgrade keeps the unsent changes, and a failed upgrade rolls back."""
import time
import unittest

from phase0.common import metric, scratch
from phase0.encryption import edb, keystore, migrate


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.folder = scratch("p0_3")
        (self.folder / "backups").mkdir()
        self.key = keystore.new_key()
        self.path = self.folder / "cargo.db"
        conn = edb.connect(self.path, self.key, wal=False)
        conn.execute("CREATE TABLE shipments (id TEXT PRIMARY KEY, n INTEGER UNIQUE, body TEXT)")
        conn.execute("CREATE TABLE outbox (mutation_id TEXT PRIMARY KEY, n INTEGER)")
        with conn:
            conn.executemany("INSERT INTO shipments VALUES (?, ?, ?)", [(f"s{i}", i, "x" * 100) for i in range(100_000)])
            conn.executemany("INSERT INTO outbox VALUES (?, ?)", [(f"m{i}", i) for i in range(500)])
        conn.execute("PRAGMA user_version = 1")
        conn.close()

    def counts(self):
        conn = edb.connect(self.path, self.key, wal=False)
        out = (conn.execute("SELECT count(*) FROM shipments").fetchone()[0],
               conn.execute("SELECT count(*) FROM outbox").fetchone()[0],
               conn.execute("PRAGMA user_version").fetchone()[0])
        conn.close()
        return out

    def test_upgrade_keeps_unsent_changes_and_takes_a_backup(self):
        start = time.perf_counter()
        backup = migrate.upgrade(self.path, self.key, migrate.V1_TO_V2, 2, self.folder / "backups")
        metric("P0-3", "upgrade of 100,000 rows incl. backup", round(time.perf_counter() - start, 2), "s")
        self.assertEqual(self.counts(), (100_000, 500, 2))
        self.assertTrue(backup.exists())
        conn = edb.connect(self.path, self.key, wal=False)
        self.assertEqual(conn.execute("SELECT count(*) FROM shipments WHERE carrier = 'DHL'").fetchone()[0], 50_000)

    def test_failure_halfway_rolls_back_completely(self):
        broken = migrate.V1_TO_V2 + ["ALTER TABLE no_such_table ADD COLUMN x TEXT"]
        with self.assertRaises(Exception):
            migrate.upgrade(self.path, self.key, broken, 2, self.folder / "backups")
        self.assertEqual(self.counts(), (100_000, 500, 1))  # still version 1, nothing half-applied
        conn = edb.connect(self.path, self.key, wal=False)
        columns = [row[1] for row in conn.execute("PRAGMA table_info(shipments)")]
        self.assertNotIn("carrier", columns)

    def test_backup_restores_the_old_version(self):
        backup = migrate.upgrade(self.path, self.key, migrate.V1_TO_V2, 2, self.folder / "backups")
        self.path.unlink()
        backup.replace(self.path)
        self.assertEqual(self.counts(), (100_000, 500, 1))


if __name__ == "__main__":
    unittest.main()
