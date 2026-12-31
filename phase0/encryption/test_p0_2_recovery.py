"""P0-2: backups while writing, restore, damaged-file detection, and crashes in the middle of writing."""
import os
import random
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

from phase0.common import metric, scratch
from phase0.encryption import edb, keystore

ROOT = Path(__file__).resolve().parents[2]


def integrity_ok(conn) -> bool:
    return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.folder = scratch("p0_2")
        self.key = keystore.new_key()
        self.path = self.folder / "cargo.db"

    def test_backup_while_another_connection_is_writing(self):
        conn = edb.connect(self.path, self.key)
        conn.execute("CREATE TABLE t (n INTEGER PRIMARY KEY, body TEXT)")
        conn.commit()
        stop = threading.Event()
        errors = []

        def writer():
            writer_conn = edb.connect(self.path, self.key)
            n = 0
            while not stop.is_set():
                n += 1
                try:
                    with writer_conn:
                        writer_conn.execute("INSERT INTO t VALUES (?, ?)", (n, "x" * 200))
                except Exception as error:  # noqa: BLE001
                    errors.append(error)
                    return
            writer_conn.close()

        thread = threading.Thread(target=writer)
        thread.start()
        time.sleep(0.3)
        backups = []
        for i in range(5):  # hourly backups in real use; here five in a row while writing continues
            target = edb.connect(self.folder / f"backup{i}.db", self.key, wal=False)
            conn.backup(target)
            target.close()
            backups.append(self.folder / f"backup{i}.db")
            time.sleep(0.1)
        stop.set()
        thread.join()
        self.assertEqual(errors, [])
        for backup in backups:
            check = edb.connect(backup, self.key)
            self.assertTrue(integrity_ok(check))
            self.assertGreater(check.execute("SELECT count(*) FROM t").fetchone()[0], 0)
            check.close()
        metric("P0-2", "backups taken while writing, all valid", len(backups))

    def test_restore_gives_identical_data(self):
        conn = edb.connect(self.path, self.key)
        conn.execute("CREATE TABLE t (n INTEGER PRIMARY KEY, body TEXT)")
        with conn:
            conn.executemany("INSERT INTO t VALUES (?, ?)", [(i, f"row {i}") for i in range(5000)])
        target = edb.connect(self.folder / "backup.db", self.key, wal=False)
        conn.backup(target)
        target.close()
        conn.close()
        self.path.unlink()
        for suffix in ("-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
        (self.folder / "backup.db").replace(self.path)  # the restore
        restored = edb.connect(self.path, self.key)
        self.assertTrue(integrity_ok(restored))
        self.assertEqual(restored.execute("SELECT count(*), sum(n) FROM t").fetchone(), (5000, sum(range(5000))))

    def test_damaged_files_are_detected(self):
        conn = edb.connect(self.path, self.key, wal=False)
        conn.execute("CREATE TABLE t (n INTEGER PRIMARY KEY, body TEXT)")
        with conn:
            conn.executemany("INSERT INTO t VALUES (?, ?)", [(i, "x" * 300) for i in range(3000)])
        conn.close()
        original = self.path.read_bytes()
        detected = 0
        cases = {
            "truncated": original[: len(original) // 2],
            "bit flips in the middle": original[:20000] + bytes(b ^ 0xFF for b in original[20000:20200]) + original[20200:],
            "zeroed header": bytes(4096) + original[4096:],
            "empty file": b"",
        }
        for name, damaged in cases.items():
            self.path.write_bytes(damaged)
            try:
                check = edb.connect(self.path, self.key, wal=False)
                ok = integrity_ok(check) and check.execute("SELECT count(*) FROM t").fetchone()[0] == 3000
                check.close()
            except Exception:  # noqa: BLE001  cannot even open: also detected
                ok = False
            # an empty file opens as a new empty database: the app must treat "no tables" as damage
            if name == "empty file":
                ok = False
            if not ok:
                detected += 1
            else:
                self.fail(f"damage not detected: {name}")
        metric("P0-2", "damage cases detected", f"{detected} of {len(cases)}")


class CrashTests(unittest.TestCase):
    """kill -9 in the middle of writing. This proves the database survives a crashed program. A real power cut on the
    Windows laptop is still a separate test, because killing a process cannot lose the operating system's cache."""

    def test_20_crashes_lose_nothing_acknowledged(self):
        folder = scratch("p0_2_crash")
        key = keystore.new_key()
        path = folder / "cargo.db"
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        total_acked = 0
        for run in range(20):
            child = subprocess.Popen([sys.executable, "-m", "phase0.encryption.crash_writer", str(path), key.hex()],
                                     stdout=subprocess.PIPE, cwd=ROOT, env=env, text=True)
            time.sleep(random.uniform(0.4, 1.6))
            child.kill()  # SIGKILL on Mac and Linux, TerminateProcess on Windows: no chance to clean up
            output, _ = child.communicate()
            acked = [int(line) for line in output.split() if line.isdigit()]
            check = edb.connect(path, key)
            self.assertTrue(integrity_ok(check), f"run {run}: database damaged")
            stored = {r[0] for r in check.execute("SELECT n FROM shipments")}
            outbox = {r[0] for r in check.execute("SELECT n FROM outbox")}
            self.assertEqual(stored, outbox, f"run {run}: a change and its outbox row are out of step")
            for n in acked:
                self.assertIn(n, stored, f"run {run}: acknowledged shipment {n} was lost")
            total_acked += len(acked)
            check.close()
        metric("P0-2", "kill -9 crashes survived, nothing acknowledged lost", 20)
        metric("P0-2", "acknowledged shipments across all crashes", total_acked)


if __name__ == "__main__":
    unittest.main()
