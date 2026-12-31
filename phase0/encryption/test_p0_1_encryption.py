"""P0-1: the local database is unreadable without the key. Run on the Mac now, and on the Windows laptop for the real result."""
import sqlite3
import time
import unittest

from phase0.common import metric, scratch
from phase0.encryption import edb, keystore

MARKER = "ZXQ-SECRET-CUSTOMER-AMINA-HASSAN"


def make_db(folder, key):
    path = folder / "cargo.db"
    conn = edb.connect(path, key)
    conn.execute("CREATE TABLE customers (id TEXT PRIMARY KEY, name TEXT NOT NULL)")
    with conn:
        conn.executemany("INSERT INTO customers VALUES (?, ?)", [(str(i), f"{MARKER}-{i}") for i in range(200)])
    return path, conn


class EncryptionTests(unittest.TestCase):
    def setUp(self):
        self.folder = scratch("p0_1")
        self.key = keystore.new_key()

    def test_file_is_not_plain_sqlite(self):
        path, conn = make_db(self.folder, self.key)
        conn.close()
        self.assertNotEqual(path.read_bytes()[:16], b"SQLite format 3\x00")

    def test_no_readable_text_in_file_or_wal(self):
        path, conn = make_db(self.folder, self.key)
        with conn:
            conn.execute("INSERT INTO customers VALUES ('x', ?)", (MARKER + "-WAL",))  # stays in the WAL until a checkpoint
        for file in self.folder.iterdir():  # while the connection is still open: database, -wal, -shm
            self.assertNotIn(MARKER.encode(), file.read_bytes(), f"plain text found in {file.name}")
        conn.close()
        self.assertNotIn(MARKER.encode(), path.read_bytes())

    def test_standard_sqlite_cannot_open_it(self):
        path, conn = make_db(self.folder, self.key)
        conn.close()
        with self.assertRaises(sqlite3.DatabaseError):
            sqlite3.connect(str(path)).execute("SELECT * FROM sqlite_master").fetchall()

    def test_wrong_key_fails(self):
        path, conn = make_db(self.folder, self.key)
        conn.close()
        with self.assertRaises(Exception):
            edb.connect(path, keystore.new_key())

    def test_right_key_reads_back(self):
        path, conn = make_db(self.folder, self.key)
        conn.close()
        again = edb.connect(path, self.key)
        self.assertEqual(again.execute("SELECT count(*) FROM customers").fetchone()[0], 200)
        again.close()

    def test_key_survives_protect_and_unprotect(self):
        wrapped = keystore.protect(self.key)
        self.assertNotIn(self.key, wrapped)
        self.assertEqual(keystore.unprotect(wrapped), self.key)
        metric("P0-1", "key protection backend", keystore.BACKEND)

    def test_backup_stays_encrypted_and_is_complete(self):
        path, conn = make_db(self.folder, self.key)
        target = edb.connect(self.folder / "backup.db", self.key, wal=False)
        conn.backup(target)
        target.close()
        conn.close()
        self.assertNotEqual((self.folder / "backup.db").read_bytes()[:16], b"SQLite format 3\x00")
        restored = edb.connect(self.folder / "backup.db", self.key)
        self.assertEqual(restored.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(restored.execute("SELECT count(*) FROM customers").fetchone()[0], 200)
        restored.close()

    def test_speed_overhead(self):
        rows = [(str(i), f"customer {i} " + "x" * 80) for i in range(10_000)]

        def timed(connection):
            connection.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
            start = time.perf_counter()
            with connection:
                connection.executemany("INSERT INTO t VALUES (?, ?)", rows)
            insert = time.perf_counter() - start
            start = time.perf_counter()
            for i in range(0, 10_000, 10):
                connection.execute("SELECT name FROM t WHERE id = ?", (str(i),)).fetchone()
            return insert, time.perf_counter() - start

        encrypted = timed(edb.connect(self.folder / "enc.db", self.key))
        plain_conn = sqlite3.connect(str(self.folder / "plain.db"))
        plain = timed(plain_conn)
        metric("P0-1", "10,000 inserts, encrypted", round(encrypted[0] * 1000), "ms")
        metric("P0-1", "10,000 inserts, plain", round(plain[0] * 1000), "ms")
        metric("P0-1", "1,000 lookups, encrypted", round(encrypted[1] * 1000), "ms")
        metric("P0-1", "1,000 lookups, plain", round(plain[1] * 1000), "ms")
        self.assertLess(encrypted[0], 5.0)  # a counter does not enter 10,000 rows at once; this is a generous ceiling


if __name__ == "__main__":
    unittest.main()
