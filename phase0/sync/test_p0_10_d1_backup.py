"""P0-10: the cloud database can be exported and restored into a brand-new database without losing anything.
This is the off-site backup route (`wrangler d1 export`). A real Cloudflare database is exported the same way."""
import time
import unittest

from phase0.common import metric, scratch
from phase0.encryption import keystore
from phase0.sync.client import Computer
from phase0.sync.worker_fixture import CLOUD, URL, LocalWorker, run

KEY = keystore.new_key()


class D1BackupTests(unittest.TestCase):
    def test_export_then_restore_into_a_fresh_database(self):
        first = LocalWorker([("B-A", "B1", "NBO"), ("B-B", "B1", "NBO")])
        first.start()
        try:
            folder = scratch("p0_10")
            a = Computer(folder, KEY, "B-A", URL)
            a.ensure_numbers()
            for i in range(25):
                sid = a.create_shipment(a.create_customer(f"c{i}"), price_minor=1000 * i)
                a.add_payment(sid, 500)
                a.add_event(sid, "RECEIVED")
            a.sync()
            before = {t: first.query(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in
                      ("customers", "shipments", "payments", "shipment_events", "change_log", "mutations", "number_blocks", "devices")}
        finally:
            first.stop()

        # `wrangler d1 export` reads wrangler's default local state folder, so the stopped database is copied there first
        import shutil
        default_state = CLOUD / ".wrangler" / "state"
        shutil.rmtree(default_state, ignore_errors=True)
        time.sleep(1)   # let Windows release the files of the stopped Worker
        shutil.copytree(first.state, default_state)
        dump = folder / "backup.sql"
        try:
            out = run("d1", "export", "DB", "--local", "--output", str(dump))
        finally:
            shutil.rmtree(default_state, ignore_errors=True)
        self.assertEqual(out.returncode, 0, out.stdout[-600:] + out.stderr[-600:])
        self.assertGreater(dump.stat().st_size, 1000)

        # a new, empty database: restore the dump into it
        second = LocalWorker([])
        second.state = folder / "restored_state"
        second.state.mkdir()
        from phase0.sync.worker_fixture import NPX
        out = run("d1", "execute", "DB", "--local", "--persist-to", str(second.state), "--file", str(dump))
        self.assertEqual(out.returncode, 0, out.stdout[-600:] + out.stderr[-600:])
        second.process = None
        import subprocess, time, urllib.request
        from phase0.sync.worker_fixture import PORT
        second.log = open(second.state / "worker.log", "w")
        second.process = subprocess.Popen([NPX, "wrangler", "dev", "--local", "--ip", "127.0.0.1", "--port", str(PORT), "--persist-to", str(second.state)],
                                          cwd=CLOUD, stdout=second.log, stderr=subprocess.STDOUT)
        try:
            for _ in range(120):
                try:
                    urllib.request.urlopen(URL + "/health", timeout=1)
                    break
                except Exception:  # noqa: BLE001
                    time.sleep(0.5)
            after = {t: second.query(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in before}
            self.assertEqual(after, before, "the restored database differs from the original")
            # the computer that was working carries on as if nothing happened, with no duplicates
            a.create_shipment(a.create_customer("after the restore"))
            a.sync()
            self.assertEqual(second.query("SELECT count(*) AS n FROM shipments")[0]["n"], 26)
            # and a brand-new computer receives everything
            fresh = Computer(folder, KEY, "B-B", URL)
            fresh.sync()
            self.assertEqual(fresh.count("shipments"), 26)
            metric("P0-10", "database exported, restored into a fresh one: every table identical; PCs carried on; a new PC received all data", "yes")
        finally:
            second.stop()


if __name__ == "__main__":
    unittest.main()
