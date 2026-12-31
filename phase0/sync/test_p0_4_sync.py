"""P0-4 / P0-5 / P0-6: two computers sharing data through the Worker, including the hard cases."""
import json
import unittest
import urllib.request

from phase0.common import metric, scratch
from phase0.encryption import keystore
from phase0.sync.client import ApplyInterrupted, Offline, Computer
from phase0.sync.worker_fixture import LocalWorker, URL

DEVICES = [
    ("T1-A", "T1", "NBO"), ("T1-B", "T1", "NBO"),
    ("T2-A", "T2", "NBO"), ("T2-B", "T2", "NBO"),
    ("T3-A", "T3", "NBO"), ("T3-B", "T3", "NBO"),
    ("T4-A", "T4", "NBO"), ("T4-B", "T4", "NBO"),
    ("T5-A", "T5", "NBO"), ("T5-B", "T5", "NBO"),
    ("T6-A", "T6", "NBO"), ("T6-OTHER", "T6", "ZZZ"),   # the synthetic second branch, same company
    ("T7-A", "T7", "NBO"), ("T7-B", "T7", "NBO"), ("T8-A", "T8", "NBO"), ("T8-B", "T8", "NBO"),
    ("T9-A", "T9", "NBO"), ("T9-FIRED", "T9", "NBO"),
    ("T10-A", "T10", "NBO"), ("T11-A", "T11", "NBO"), ("T12-A", "T12", "NBO"), ("T12-B", "T12", "NBO"),
]
KEY = keystore.new_key()


def pair(tag, test_name):
    folder = scratch(f"p0_4_{test_name}")
    a, b = Computer(folder, KEY, f"{tag}-A", URL), Computer(folder, KEY, f"{tag}-B", URL)
    a.ensure_numbers()
    b.ensure_numbers()
    return a, b


class SyncTests(unittest.TestCase):
    worker = None

    @classmethod
    def setUpClass(cls):
        cls.worker = LocalWorker(DEVICES)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.worker.stop()

    def test_two_computers_create_offline_at_once_then_converge(self):
        a, b = pair("T1", "converge")
        customers = {}
        for who, name in ((a, "A"), (b, "B")):  # both are "offline": nothing is synced while they work
            for i in range(20):
                cid = who.create_customer(f"{name} customer {i}", f"07{i:08d}")
                sid = who.create_shipment(cid, weight_g=1000 + i, price_minor=250_000)
                who.add_payment(sid, 100_000, "KES")
                who.add_payment(sid, 500, "USD", "mpesa")
                who.add_event(sid, "RECEIVED")
                who.add_event(sid, "PACKED")
        self.assertEqual(a.pending(), 20 * 6)
        for _ in range(2):  # reconnect: both sync, then once more so each sees the other's work
            a.sync()
            b.sync()
        a.sync()
        self.assertEqual((a.count("customers"), a.count("shipments"), a.count("payments"), a.count("shipment_events")), (40, 40, 80, 80))
        self.assertEqual(a.digest(), b.digest(), "the two computers hold different data")
        refs = [r[0] for r in a.conn.execute("SELECT ref FROM shipments")]
        self.assertEqual(len(set(refs)), 40, "duplicate references")
        server = self.worker.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'T1'")[0]["n"]
        self.assertEqual(server, 40)
        self.assertEqual(a.pending() + b.pending(), 0)
        metric("P0-4", "two computers, 240 changes created offline together, converged identically", "yes")
        metric("P0-5", "references unique across the two computers", f"{len(set(refs))} of {len(refs)}")

    def test_repeated_sends_change_nothing(self):
        a, _ = pair("T2", "repeat")
        cid = a.create_customer("Repeat")
        sid = a.create_shipment(cid)
        a.add_payment(sid, 100_000)
        payloads = [json.loads(p) for (p,) in a.conn.execute("SELECT payload FROM outbox ORDER BY n")]
        for _ in range(5):
            req = urllib.request.Request(URL + "/api/v1/push", data=json.dumps({"mutations": payloads}).encode(), method="POST",
                                         headers={"X-Machine-Id": "T2-A", "Content-Type": "application/json"})
            reply = json.loads(urllib.request.urlopen(req).read())
        self.assertTrue(all(r.get("duplicate") for r in reply["results"]))
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'T2'")[0]["n"], 1)
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'T2'")[0]["n"], 1)
        metric("P0-4", "same push sent 5 times: payments stored", 1)

    def test_answer_lost_after_the_server_saved(self):
        a, _ = pair("T3", "droplost")
        sid = a.create_shipment(a.create_customer("Lost answer"))
        a.add_payment(sid, 100_000)
        with self.assertRaises(Offline):
            a.push(drop_answer_once=True)  # the server saved it all, then its answer was "lost"
        self.assertEqual(a.pending(), 3, "the computer must still think the changes are unsent")
        a.push()  # sends again: the server recognises each one
        self.assertEqual(a.pending(), 0)
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'T3'")[0]["n"], 1)
        metric("P0-4", "answer lost after commit: resend caused no duplicate", "yes")

    def test_pull_cut_in_the_middle_resumes(self):
        a, b = pair("T4", "pullcut")
        for i in range(30):
            a.create_shipment(a.create_customer(f"c{i}"))
        a.sync()
        with self.assertRaises(ApplyInterrupted):
            b.sync(interrupt_after=10)
        self.assertEqual(b.count("shipments"), 0, "half a batch was applied")
        b.sync()
        self.assertEqual(b.count("shipments"), 30)
        self.assertEqual(a.digest(), b.digest())
        metric("P0-4", "pull interrupted at 10 of 60: nothing half-applied, resumed fully", "yes")

    def test_conflicts_are_merged_or_held(self):
        a, b = pair("T5", "conflict")
        cid = a.create_customer("Original Name", "0700000000")
        sid = a.create_shipment(cid, weight_g=5000, notes="original")
        a.sync()
        b.sync()
        # both edit, offline
        a.update_shipment(sid, notes="A's note")                 # descriptive
        b.update_customer(cid, phone="0711111111")               # a different descriptive record field
        a.update_customer(cid, name="Renamed By A")              # same customer, different field: merges
        a.update_shipment(sid, weight_g=5200)                    # sensitive
        b.update_shipment(sid, weight_g=4800)                    # sensitive, same field, same starting value
        a.sync()
        b.sync()
        a.sync()
        shipment = self.worker.query(f"SELECT notes, weight_g FROM shipments WHERE id = '{sid}'")[0]
        customer = self.worker.query(f"SELECT name, phone FROM customers WHERE id = '{cid}'")[0]
        self.assertEqual(shipment["notes"], "A's note")
        self.assertEqual(customer, {"name": "Renamed By A", "phone": "0711111111"}, "descriptive fields did not merge")
        self.assertEqual(shipment["weight_g"], 5200, "the first weight stays until a manager decides")
        items = self.worker.query("SELECT kind, field, base_value, current_value, incoming_value FROM review_items WHERE tenant_id = 'T5'")
        self.assertEqual(items, [{"kind": "field_conflict", "field": "weight_g", "base_value": "5000", "current_value": "5200", "incoming_value": "4800"}])
        self.assertEqual(a.digest(), b.digest())
        metric("P0-4", "descriptive fields merged, conflicting weight held for review (value kept)", "yes")

    def test_payments_cannot_be_edited_and_duplicates_are_flagged(self):
        a, _ = pair("T7", "payments")
        sid = a.create_shipment(a.create_customer("Pay"))
        pid = a.add_payment(sid, 100_000, "KES", "mpesa")
        a.add_payment(sid, 100_000, "KES", "mpesa")   # the same payment entered twice
        a.sync()
        # a hand-made attempt to edit a payment
        req = urllib.request.Request(URL + "/api/v1/push", method="POST", headers={"X-Machine-Id": "T7-A", "Content-Type": "application/json"},
                                     data=json.dumps({"mutations": [{"mutation_id": "m-edit-1", "op": "payment.update", "table": "payments", "id": pid,
                                                                    "data": {"amount_minor": 1}, "base": {}}]}).encode())
        result = json.loads(urllib.request.urlopen(req).read())["results"][0]
        self.assertEqual(result["status"], "rejected")
        kinds = [r["kind"] for r in self.worker.query("SELECT kind FROM review_items WHERE tenant_id = 'T7'")]
        self.assertEqual(kinds, ["possible_duplicate_payment"])
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'T7'")[0]["n"], 2)
        # a reversal is the way to correct it
        a.add_payment(sid, 100_000, "KES", "mpesa", entry_type="reversal", reverses_payment_id=pid)
        a.sync()
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'T7'")[0]["n"], 3)
        metric("P0-6", "payment edit refused; duplicate payment flagged; reversal accepted", "yes")

    def test_bad_status_step_is_kept_but_flagged(self):
        a, _ = pair("T8", "status")
        sid = a.create_shipment(a.create_customer("Status"))
        a.add_event(sid, "RECEIVED")
        a.add_event(sid, "DELIVERED")  # skipping packing, manifest and carrier: not an allowed step
        a.sync()
        ship = self.worker.query(f"SELECT derived_status FROM shipments WHERE id = '{sid}'")[0]
        events = self.worker.query(f"SELECT type, validation_state FROM shipment_events WHERE shipment_id = '{sid}' ORDER BY created_at, rowid")
        self.assertEqual(ship["derived_status"], "RECEIVED")
        self.assertEqual(events, [{"type": "RECEIVED", "validation_state": "accepted"}, {"type": "DELIVERED", "validation_state": "flagged"}])
        self.assertEqual(self.worker.query("SELECT kind FROM review_items WHERE tenant_id = 'T8'")[0]["kind"], "flagged_event")
        metric("P0-6", "invalid status step stored as a fact, flagged, status not moved", "yes")

    def test_a_computer_cannot_use_numbers_it_was_not_given(self):
        a, b = pair("T8", "foreignref")
        sid = a.create_shipment(a.create_customer("Mine"))
        ref = a.conn.execute("SELECT ref FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
        number = int(ref[-6:])
        stolen = f"LBC-NBO-2026-{(number + 100000):06d}"  # far outside any block
        req = urllib.request.Request(URL + "/api/v1/push", method="POST", headers={"X-Machine-Id": "T8-B", "Content-Type": "application/json"},
                                     data=json.dumps({"mutations": [{"mutation_id": "m-x", "op": "shipment.create", "table": "shipments", "id": "x1",
                                                                    "data": {"ref": stolen}, "base": {}}]}).encode())
        self.assertEqual(json.loads(urllib.request.urlopen(req).read())["results"][0]["status"], "rejected")
        # and A's number cannot be used by B either
        req = urllib.request.Request(URL + "/api/v1/push", method="POST", headers={"X-Machine-Id": "T8-B", "Content-Type": "application/json"},
                                     data=json.dumps({"mutations": [{"mutation_id": "m-y", "op": "shipment.create", "table": "shipments", "id": "x2",
                                                                    "data": {"ref": ref}, "base": {}}]}).encode())
        self.assertEqual(json.loads(urllib.request.urlopen(req).read())["results"][0]["status"], "rejected")
        metric("P0-5", "reference numbers outside a computer's own block refused", "yes")

    def test_blocks_do_not_overlap_and_run_out_safely(self):
        folder = scratch("p0_4_blocks")
        a = Computer(folder, KEY, "T8-A", URL)
        b = Computer(folder, KEY, "T8-B", URL)
        a.ensure_numbers(size=5)
        b.ensure_numbers(size=5)
        rows = self.worker.query("SELECT machine_id, block_start, block_end FROM number_blocks WHERE tenant_id = 'T8' AND block_end - block_start = 4")
        spans = sorted((r["block_start"], r["block_end"]) for r in rows)
        self.assertTrue(all(spans[i][1] < spans[i + 1][0] for i in range(len(spans) - 1)), "blocks overlap")
        for _ in range(5):
            a.create_shipment(a.create_customer("x"))
        with self.assertRaises(RuntimeError):
            a.create_shipment(a.create_customer("y"))   # block empty, offline: a clear message, no clash
        self.assertEqual(a.count("shipments"), 5 + len(a.conn.execute("SELECT 1 FROM shipments WHERE 0").fetchall()))

    def test_other_branch_sees_nothing_of_nairobi(self):
        folder = scratch("p0_4_scope")
        nbo, other = Computer(folder, KEY, "T6-A", URL), Computer(folder, KEY, "T6-OTHER", URL, branch_code="ZZZ")
        nbo.ensure_numbers()
        sid = nbo.create_shipment(nbo.create_customer("Nairobi only"))
        nbo.add_payment(sid, 5000)
        nbo.sync()
        other.sync()
        self.assertEqual((other.count("customers"), other.count("shipments"), other.count("payments")), (0, 0, 0))
        metric("P0-6", "a device of another branch received none of Nairobi's data", "yes")

    def test_two_companies_may_use_the_same_reference_number(self):
        """Regression: references were unique across ALL companies, so one company's number blocked another's."""
        folder = scratch("p0_4_twocompanies")
        one, two = Computer(folder, KEY, "T10-A", URL), Computer(folder, KEY, "T11-A", URL)
        one.ensure_numbers()
        two.ensure_numbers()
        one.create_shipment(one.create_customer("Company one"))
        two.create_shipment(two.create_customer("Company two"))
        one.sync()
        two.sync()
        refs = {r[0] for r in one.conn.execute("SELECT ref FROM shipments")} | {r[0] for r in two.conn.execute("SELECT ref FROM shipments")}
        self.assertEqual(refs, {"LBC-NBO-2026-000001"})  # both companies hold number 1, and both were accepted
        self.assertEqual((one.count("shipments"), two.count("shipments")), (1, 1))
        self.assertEqual((one.count("customers"), two.count("customers")), (1, 1))
        metric("P0-6", "two companies both issued reference number 000001 (per-company uniqueness)", "yes")

    def test_both_computers_hit_the_server_at_the_same_moment(self):
        """Real simultaneity (two threads), for pushes that touch the same shipment and for number-block requests."""
        import threading
        a, b = pair("T12", "simultaneous")
        sid = a.create_shipment(a.create_customer("Shared"))
        a.sync()
        b.sync()
        for who in (a, b):  # both record 10 different payments and 5 events on the SAME shipment while "offline"
            for i in range(10):
                who.add_payment(sid, 1000 + i + (500 if who is b else 0), "KES", "cash")
        a.add_event(sid, "RECEIVED")
        b.add_event(sid, "RECEIVED")
        errors = []
        gate = threading.Barrier(2)

        def go(who):
            try:
                gate.wait()
                who.push()
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        threads = [threading.Thread(target=go, args=(who,)) for who in (a, b)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        self.assertEqual(errors, [])
        a.sync()
        b.sync()
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'T12'")[0]["n"], 20)
        self.assertEqual(a.digest(), b.digest())
        # block requests at the same moment
        spans, failures = [], []
        gate2 = threading.Barrier(2)

        def grab(who):
            gate2.wait()
            for _ in range(8):
                try:
                    reply = who._call("POST", "/api/v1/blocks", {"scope": "receipt", "year": 2026, "size": 10})
                    spans.append((reply["start"], reply["end"]))
                except Offline as error:
                    failures.append(str(error))

        threads = [threading.Thread(target=grab, args=(who,)) for who in (a, b)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        spans.sort()
        overlaps = [1 for i in range(len(spans) - 1) if spans[i][1] >= spans[i + 1][0]]
        metric("P0-5", "16 simultaneous block requests from 2 computers: granted / refused / overlapping", f"{len(spans)} / {len(failures)} / {len(overlaps)}")
        self.assertEqual(overlaps, [], "two computers were given the same numbers")
        self.assertEqual(failures, [], "a block request failed under simultaneous load")

    def test_unknown_or_disabled_computer_is_refused(self):
        folder = scratch("p0_4_auth")
        stranger = Computer(folder, KEY, "NOT-REGISTERED", URL)
        with self.assertRaises(Offline):
            stranger.ensure_numbers()
        self.worker.query("UPDATE devices SET status = 'REVOKED' WHERE machine_id = 'T9-FIRED'")
        fired = Computer(folder, KEY, "T9-FIRED", URL)
        with self.assertRaises(Offline):
            fired.ensure_numbers()

    def test_push_of_50_changes_takes_how_long(self):
        a, _ = pair("T8", "speed")
        for i in range(25):
            a.create_shipment(a.create_customer(f"s{i}"))
        import time
        start = time.perf_counter()
        a.push()
        elapsed = time.perf_counter() - start
        metric("P0-4", "push of 50 changes, wall time on this Mac (CPU time on Cloudflare must be measured after a deploy)", round(elapsed * 1000), "ms")


if __name__ == "__main__":
    unittest.main()
