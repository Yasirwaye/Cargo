"""The Foundation sync tests, one branch: two or more PCs sharing data through the real Worker."""
import threading
import time
import unittest

from sync.engine import ApplyInterrupted
from sync.http import Locked, Offline
from sync.numbers import NoNumbersLeft
from tests.cloud_fixture import URL, Cloud
from tests.helpers import Pc


class SyncBase(unittest.TestCase):
    cloud = None

    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        users = {"u-owner": "owner", "u-mgr": "manager", "u-counter": "counter", "u-wh": "warehouse", "u-acc": "accountant", "u-off": "counter"}
        cls.cloud.company("S1", users=users, max_devices=60, extra_branches={"ZZZ": "Second"})
        cls.cloud.company("S2", users={"u2-owner": "owner"}, max_devices=10)
        plain = [f"CODE-S1-{n:04d}" for n in range(1, 41)]
        cls.cloud.execute("\n".join([cls.cloud.code_sql("S1", "NBO", p) for p in plain]
                                    + [cls.cloud.code_sql("S1", "ZZZ", "CODE-S1-ZZZ1"), cls.cloud.code_sql("S2", "NBO", "CODE-S2-0001"), cls.cloud.code_sql("S2", "NBO", "CODE-S2-0002")]
                                    + ["UPDATE users SET status = 'disabled' WHERE id = 'u-off';"]))
        cls.codes = iter(plain)
        cls.codes_s2 = iter(["CODE-S2-0001", "CODE-S2-0002"])

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def pc(self, user="u-counter", tenant="S1"):
        pc = Pc(URL, tenant, user=user)
        pc.enroll(next(self.codes) if tenant == "S1" else next(self.codes_s2))
        return pc

    def server(self, sql):
        return self.cloud.query(sql)

    def shipment(self, pc, currency="KES"):
        sid = pc.create_shipment(pc.create_customer("Test customer"), currency=currency)
        pc.add_package(sid, 1000)
        return sid


class ConvergenceTests(SyncBase):
    def test_two_pcs_create_offline_at_the_same_time_then_converge(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        b.engine.ensure_numbers(2026)
        a.sync()                                                       # what is already in the branch from other tests
        b.sync()
        base = {t: a.count(t) for t in ("customers", "shipments", "shipment_packages", "shipment_charges", "payments", "shipment_events")}
        for who in (a, b):  # both "offline": nothing is synced while they work
            for i in range(20):
                sid = who.create_shipment(who.create_customer(f"{who.device_id} customer {i}", f"07{i:08d}"), currency="KES" if i % 2 else "USD")
                who.add_package(sid, 1000 + i)
                who.add_package(sid, 2000 + i)
                who.add_charge(sid, "freight", 150_000, "KES" if i % 2 else "USD")
                who.add_payment(sid, 100_000, "KES" if i % 2 else "USD")
                who.add_event(sid, "RECEIVED")
                who.add_event(sid, "PACKED")
        self.assertEqual(a.engine.pending(), 20 * 8)
        a.sync()
        b.sync()
        a.sync()
        b.sync()
        self.assertEqual((a.engine.pending(), b.engine.pending()), (0, 0))
        counts = {t: a.count(t) - base[t] for t in base}
        self.assertEqual(counts, {"customers": 40, "shipments": 40, "shipment_packages": 80, "shipment_charges": 40, "payments": 40, "shipment_events": 120})
        self.assertEqual(a.digest(), b.digest(), "the two PCs hold different data")
        refs = [r["ref"] for r in a.rows("SELECT ref FROM shipments")]
        self.assertEqual(len(set(refs)), len(refs), "duplicate references")
        self.assertEqual(self.server("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'S1' AND created_by IN ('u-counter')")[0]["n"] >= 40, True)

    def test_sending_the_same_changes_again_stores_them_once(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.add_payment(sid, 50_000)
        import json
        with a.db.get_db() as conn:
            payloads = [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM outbox ORDER BY n")]
        for _ in range(5):
            reply = a.api.request("POST", "/api/v1/push", {"mutations": payloads})
        self.assertTrue(all(r.get("duplicate") for r in reply["results"]))
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM payments WHERE shipment_id = '{sid}'")[0]["n"], 1)
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM shipments WHERE id = '{sid}'")[0]["n"], 1)

    def test_an_answer_lost_after_the_server_saved_causes_no_duplicate(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.add_payment(sid, 50_000)
        with self.assertRaises(Offline):
            a.engine.push({"X-Test-Drop-After-Commit": "1"})        # the server saved everything, then its answer was "lost"
        self.assertEqual(a.engine.pending(), 4, "the PC must still think the changes are unsent")
        a.engine.push()
        self.assertEqual(a.engine.pending(), 0)
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM payments WHERE shipment_id = '{sid}'")[0]["n"], 1)

    def test_a_pull_cut_in_the_middle_applies_nothing_half_and_resumes(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        for i in range(30):
            a.create_shipment(a.create_customer(f"c{i}"))
        a.sync()
        with self.assertRaises(ApplyInterrupted):
            b.sync(interrupt_after=10)
        self.assertEqual((b.count("shipments"), b.engine.last_seq()), (0, 0), "half a batch was applied")
        b.sync()
        self.assertEqual(b.count("shipments"), self.server("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'S1' AND branch_id = 'S1-NBO'")[0]["n"])
        self.assertEqual(a.digest(), b.digest())

    def test_a_pc_that_comes_back_after_a_long_time_catches_up_fully(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        for i in range(90):   # 90 shipments are 270 rows with their customers and created-events: more than one pull page of 200
            a.create_shipment(a.create_customer(f"x{i}"))
        a.sync()
        b.sync()
        self.assertEqual(b.count("shipments"), self.server("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'S1' AND branch_id = 'S1-NBO'")[0]["n"])
        self.assertGreater(b.engine.last_seq(), 200, "the test must cover more than one page")
        self.assertEqual(a.digest(), b.digest())


class ConflictTests(SyncBase):
    def test_descriptive_fields_merge_and_a_clashing_weight_is_held_for_a_manager(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        cid = a.create_customer("Original Name", "0700000000")
        sid = a.create_shipment(cid)
        pid = a.add_package(sid, 5000)
        a.sync()
        b.sync()
        a.update_customer(cid, name="Renamed By A")                  # same customer, different descriptive fields: both kept
        b.update_customer(cid, phone="0711111111")
        a.update_shipment(sid, notes="A's note")
        a.update_package(pid, weight_g=5200)                         # the sensitive weight, changed on both from 5000
        b.update_package(pid, weight_g=4800)
        a.sync()
        b.sync()
        a.sync()
        self.assertEqual(self.server(f"SELECT name, phone FROM customers WHERE id = '{cid}'")[0], {"name": "Renamed By A", "phone": "0711111111"})
        self.assertEqual(self.server(f"SELECT notes FROM shipments WHERE id = '{sid}'")[0]["notes"], "A's note")
        self.assertEqual(self.server(f"SELECT weight_g FROM shipment_packages WHERE id = '{pid}'")[0]["weight_g"], 5200, "the first weight stays until a manager decides")
        items = self.server(f"SELECT kind, field, base_value, current_value, incoming_value FROM review_items WHERE entity_id = '{pid}'")
        self.assertEqual(items, [{"kind": "field_conflict", "field": "weight_g", "base_value": "5000", "current_value": "5200", "incoming_value": "4800"}])
        self.assertEqual(a.digest(), b.digest())
        self.assertEqual(len(a.rows("SELECT * FROM review_items WHERE status = 'open' AND entity_id = ?", (pid,))), 1, "managers' PCs receive the review item")

    def test_two_overlapping_edits_of_the_same_field_lose_nothing(self):
        """The Phase 0 finding: read, decide, then write is not atomic. A second push lands between A's read and A's write."""
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.sync()
        b.sync()
        a.update_shipment(sid, carrier="DHL")
        a.update_shipment(sid, notes="A's note")                     # two changes, so A's push is slow enough to overlap (test hook)
        b.update_shipment(sid, carrier="FedEx")
        errors = []

        def slow_push():
            try:
                a.engine.push({"X-Test-Pause-Ms-After-Read": "3000"})
            except Exception as error:  # noqa: BLE001
                errors.append(error)

        thread = threading.Thread(target=slow_push)
        thread.start()
        time.sleep(1.2)                                              # A has read the old state and is waiting
        b.engine.push()                                              # B's carrier lands first
        thread.join()
        self.assertEqual(errors, [])
        row = self.server(f"SELECT carrier, notes FROM shipments WHERE id = '{sid}'")[0]
        self.assertEqual(row, {"carrier": "FedEx", "notes": "A's note"}, "B's carrier must survive and A's note must still be saved")
        item = self.server(f"SELECT field, base_value, current_value, incoming_value FROM review_items WHERE entity_id = '{sid}'")
        self.assertEqual(item, [{"field": "carrier", "base_value": "", "current_value": "FedEx", "incoming_value": "DHL"}], "A's DHL must be held for review, not lost or applied")
        self.assertEqual(a.engine.pending(), 0)

    def test_an_invalid_status_step_is_kept_as_a_fact_and_flagged(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.add_event(sid, "RECEIVED")
        a.add_event(sid, "DELIVERED")                                # skips packing, manifest and the carrier
        a.sync()
        self.assertEqual(self.server(f"SELECT derived_status FROM shipments WHERE id = '{sid}'")[0]["derived_status"], "RECEIVED")
        events = self.server(f"SELECT type, validation_state FROM shipment_events WHERE shipment_id = '{sid}' ORDER BY created_at, rowid")
        self.assertEqual([(e["type"], e["validation_state"]) for e in events], [("CREATED", "accepted"), ("RECEIVED", "accepted"), ("DELIVERED", "flagged")])
        self.assertEqual(self.server(f"SELECT kind FROM review_items WHERE entity_id IN (SELECT id FROM shipment_events WHERE shipment_id = '{sid}')")[0]["kind"], "flagged_event")

    def test_a_shipment_gets_its_created_event_from_the_server(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.sync()
        b.sync()
        self.assertEqual([r["type"] for r in b.rows("SELECT type FROM shipment_events WHERE shipment_id = ?", (sid,))], ["CREATED"])


class MoneyTests(SyncBase):
    def test_payments_cannot_be_edited_duplicates_are_flagged_and_a_reversal_corrects(self):
        a, mgr = self.pc(), self.pc("u-mgr")
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        pid = a.add_payment(sid, 100_000, method="mpesa")
        pid2 = a.add_payment(sid, 100_000, method="mpesa")           # the same payment entered twice
        report = a.sync()
        self.assertEqual(report.flagged, 1)
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM payments WHERE shipment_id = '{sid}'")[0]["n"], 2, "both stay until a manager reverses one")
        self.assertEqual([r["kind"] for r in self.server(f"SELECT kind FROM review_items WHERE entity_table = 'payments'")][-1], "possible_duplicate_payment")
        edit = a.raw_mutation("payment.update", "payments", pid, {"amount_minor": 1})                 # there is no way to edit a payment
        a.sync()
        self.assertEqual(a.rows("SELECT state, result FROM outbox WHERE mutation_id = ?", (edit,))[0]["state"], "rejected")
        # a counter cannot reverse; a manager can, once
        a.add_payment(sid, 100_000, user="u-counter", method="mpesa", entry_type="reversal", reverses_payment_id=pid, reason="entered twice")
        r = a.sync()
        self.assertEqual(len(r.rejected), 1)
        self.assertIn("manager or accountant", r.rejected[0][1])
        mgr.engine.ensure_numbers(2026)
        mgr.sync()
        reversal = mgr.add_payment(sid, 100_000, method="mpesa", entry_type="reversal", reverses_payment_id=pid, reason="entered twice")
        self.assertEqual(mgr.sync().rejected, [])
        mgr.add_payment(sid, 100_000, method="mpesa", entry_type="reversal", reverses_payment_id=pid, reason="again")
        self.assertIn("already reversed", mgr.sync().rejected[0][1])
        mgr.add_payment(sid, 99_999, method="mpesa", entry_type="reversal", reverses_payment_id=pid2, reason="x")
        self.assertIn("must match", mgr.sync().rejected[0][1])
        self.assertEqual(self.server(f"SELECT reverses_payment_id FROM payments WHERE id = '{reversal}'")[0]["reverses_payment_id"], pid)

    def test_a_payment_in_another_currency_must_carry_its_exchange_rate(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a, "KES")
        a.add_payment(sid, 1000, "USD")                                                          # no rate recorded
        r = a.sync()
        self.assertIn("rate", r.rejected[0][1])
        a.add_payment(sid, 1000, "USD", rate_to_shipment_ccy="129.5", amount_in_shipment_ccy_minor=129_500)
        self.assertEqual(a.sync().rejected, [])
        row = self.server(f"SELECT currency, rate_to_shipment_ccy, amount_in_shipment_ccy_minor FROM payments WHERE shipment_id = '{sid}' AND currency = 'USD'")[0]
        self.assertEqual(row, {"currency": "USD", "rate_to_shipment_ccy": "129.5", "amount_in_shipment_ccy_minor": 129_500})

    def test_charge_rules(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a, "KES")
        a.add_charge(sid, "freight", 150_000)
        a.add_charge(sid, "discount", -10_000)
        a.add_charge(sid, "discount", 10_000)          # a positive discount
        a.add_charge(sid, "freight", -5)               # a negative freight
        a.add_charge(sid, "freight", 0)
        a.add_charge(sid, "freight", 100, "USD")       # not the shipment's currency
        r = a.sync()
        self.assertEqual(len(r.rejected), 4)
        self.assertEqual(self.server(f"SELECT sum(amount_minor) AS s FROM shipment_charges WHERE shipment_id = '{sid}'")[0]["s"], 140_000)

    def test_amounts_must_be_whole_numbers(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.raw_mutation("payment.add", "payments", "11111111-1111-4111-8111-111111111111", {"shipment_id": sid, "amount_minor": 10.5, "currency": "KES"})
        a.raw_mutation("payment.add", "payments", "11111111-1111-4111-8111-111111111112", {"shipment_id": sid, "amount_minor": -5, "currency": "KES"})
        a.raw_mutation("payment.add", "payments", "11111111-1111-4111-8111-111111111113", {"shipment_id": sid, "amount_minor": 100, "currency": "EUR"})
        self.assertEqual(len(a.sync().rejected), 3)


class PermissionTests(SyncBase):
    def test_roles_are_enforced_by_the_server(self):
        counter, warehouse, accountant = self.pc("u-counter"), self.pc("u-wh"), self.pc("u-acc")
        counter.engine.ensure_numbers(2026)
        sid = self.shipment(counter)
        counter.sync()
        warehouse.sync()
        warehouse.add_payment(sid, 1000)                              # a warehouse worker takes no money
        warehouse.create_customer("not allowed")
        warehouse.add_event(sid, "RECEIVED")                          # but moves parcels
        wh = warehouse.sync()
        self.assertEqual(len(wh.rejected), 2)
        self.assertTrue(all("role" in reason for _, reason in wh.rejected))
        self.assertEqual(wh.applied, 1)
        accountant.sync()
        accountant.create_customer("accountants do not register customers")
        self.assertEqual(len(accountant.sync().rejected), 1)

    def test_unknown_or_switched_off_users_are_refused(self):
        a = self.pc("u-off")                                          # this account was switched off
        a.engine.ensure_numbers(2026)
        a.create_customer("x")
        a.raw_mutation("customer.upsert", "customers", "22222222-2222-4222-8222-222222222222", {"name": "ghost"}, user="nobody")
        a.raw_mutation("customer.upsert", "customers", "22222222-2222-4222-8222-222222222223", {"name": "anonymous"}, user=None)
        self.assertEqual(len(a.sync().rejected), 3)

    def test_who_may_create_which_users(self):
        counter, mgr, owner = self.pc("u-counter"), self.pc("u-mgr"), self.pc("u-owner")
        counter.raw_mutation("user.upsert", "users", "33333333-3333-4333-8333-333333333331", {"name": "n", "role": "counter"})
        self.assertEqual(len(counter.sync().rejected), 1)
        mgr.raw_mutation("user.upsert", "users", "33333333-3333-4333-8333-333333333332", {"name": "New counter", "role": "counter"})
        mgr.raw_mutation("user.upsert", "users", "33333333-3333-4333-8333-333333333333", {"name": "Sneaky owner", "role": "owner"})
        r = mgr.sync()
        self.assertEqual((r.applied, len(r.rejected)), (1, 1))
        owner.raw_mutation("user.upsert", "users", "33333333-3333-4333-8333-333333333334", {"name": "Second owner", "role": "owner"})
        self.assertEqual(owner.sync().rejected, [])
        mgr.raw_mutation("user.upsert", "users", "u-owner", {"status": "disabled"})        # a manager cannot switch an owner off
        self.assertEqual(len(mgr.sync().rejected), 1)


class NumberAndScopeTests(SyncBase):
    def test_a_pc_cannot_use_numbers_it_was_not_given(self):
        a, b = self.pc(), self.pc()
        a.engine.ensure_numbers(2026)
        b.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        ref = a.rows("SELECT ref FROM shipments WHERE id = ?", (sid,))[0]["ref"]
        b.raw_mutation("shipment.create", "shipments", "44444444-4444-4444-8444-444444444441", {"ref": ref})                   # A's number
        b.raw_mutation("shipment.create", "shipments", "44444444-4444-4444-8444-444444444442", {"ref": "LBC-NBO-2026-900000"})  # nobody's number
        self.assertEqual(len(b.sync().rejected), 2)

    def test_blocks_do_not_overlap_even_when_requested_at_the_same_moment(self):
        a, b = self.pc(), self.pc()
        spans, failures = [], []
        gate = threading.Barrier(2)

        def grab(pc):
            gate.wait()
            for _ in range(8):
                try:
                    reply = pc.api.request("POST", "/api/v1/blocks", {"scope": "receipt", "year": 2026, "size": 10})
                    spans.append((reply["start"], reply["end"]))
                except Exception as error:  # noqa: BLE001
                    failures.append(error)

        threads = [threading.Thread(target=grab, args=(pc,)) for pc in (a, b)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        spans.sort()
        self.assertEqual(failures, [])
        self.assertEqual(len(spans), 16)
        self.assertEqual([1 for i in range(15) if spans[i][1] >= spans[i + 1][0]], [], "two PCs were given the same numbers")

    def test_running_out_of_numbers_while_offline_gives_a_clear_message(self):
        a = self.pc()
        a.engine.ensure_numbers(2026, size=3)
        cid = a.create_customer("x")
        for _ in range(3):
            a.create_shipment(cid)
        with self.assertRaises(NoNumbersLeft):
            a.create_shipment(cid)

    def test_reference_numbers_restart_each_year_with_their_own_block(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        a.create_shipment(a.create_customer("Late December"))
        a.year = 2027                                              # the year turns while the PC is working
        a.engine.ensure_numbers(2027)
        sid = a.create_shipment(a.create_customer("Early January"))
        a.sync()
        refs = [r["ref"] for r in a.rows("SELECT ref FROM shipments ORDER BY ref")][-2:]
        self.assertTrue(refs[0].startswith("LBC-NBO-2026-") and refs[1] == "LBC-NBO-2027-000001", refs)
        self.assertEqual(self.server(f"SELECT ref FROM shipments WHERE id = '{sid}'")[0]["ref"], "LBC-NBO-2027-000001")

    def test_two_companies_may_both_issue_reference_number_000001(self):
        self.cloud.company("X1", users={"x1-owner": "owner"})
        self.cloud.company("X2", users={"x2-owner": "owner"})
        self.cloud.execute(self.cloud.code_sql("X1", "NBO", "CODE-X1-0001") + "\n" + self.cloud.code_sql("X2", "NBO", "CODE-X2-0001"))
        one, two = Pc(URL, "X1", user="x1-owner"), Pc(URL, "X2", user="x2-owner")
        one.enroll("CODE-X1-0001")
        two.enroll("CODE-X2-0001")
        for pc in (one, two):
            pc.engine.ensure_numbers(2026)
            pc.create_shipment(pc.create_customer("x"))
            pc.sync()
        self.assertEqual([r["ref"] for r in one.rows("SELECT ref FROM shipments")], ["LBC-NBO-2026-000001"])
        self.assertEqual([r["ref"] for r in two.rows("SELECT ref FROM shipments")], ["LBC-NBO-2026-000001"])
        self.assertEqual(self.server("SELECT count(*) AS n FROM shipments WHERE ref = 'LBC-NBO-2026-000001'")[0]["n"], 2)

    def test_a_pc_sees_only_its_own_branch_and_its_own_company(self):
        nairobi = self.pc()
        nairobi.engine.ensure_numbers(2026)
        sid = self.shipment(nairobi)
        nairobi.add_payment(sid, 5000)
        nairobi.sync()
        other_branch = Pc(URL, "S1", user="u-counter")
        other_branch.enroll("CODE-S1-ZZZ1")
        other_branch.sync()
        other_company = self.pc(tenant="S2", user="u2-owner")
        other_company.sync()
        for pc in (other_branch, other_company):
            self.assertEqual((pc.count("customers"), pc.count("shipments"), pc.count("payments")), (0, 0, 0))
        other_company.raw_mutation("payment.add", "payments", "55555555-5555-4555-8555-555555555551", {"shipment_id": sid, "amount_minor": 5000, "currency": "KES"})
        self.assertEqual(len(other_company.sync().rejected), 1, "another company must not be able to touch this shipment")


class ResilienceTests(SyncBase):
    def test_a_change_that_always_fails_is_eventually_rejected_and_does_not_block_the_rest(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        good = a.create_customer("Good customer")
        a.raw_mutation("customer.upsert", "customers", "66666666-6666-4666-8666-666666666661", {"name": "Poison", "phone": {"not": "a text"}})
        later = a.create_customer("Another good one")
        for _ in range(2):
            with self.assertRaises(Offline):                                   # "try again in a moment", twice
                a.sync()
            self.assertEqual(self.server(f"SELECT count(*) AS n FROM customers WHERE id IN ('{good}', '{later}')")[0]["n"], 2, "the good changes must not be held back")
        report = a.sync()                                                      # the third time it is refused for good
        self.assertEqual(len(report.rejected), 1)
        self.assertEqual(a.engine.pending(), 0)
        self.assertEqual(a.rows("SELECT state FROM outbox WHERE mutation_id = ?", (report.rejected[0][0],))[0]["state"], "rejected")

    def test_a_locked_pc_cannot_get_new_numbers_but_still_delivers_what_it_made_before_the_lock(self):
        a = self.pc()
        a.engine.ensure_numbers(2026)
        sid = self.shipment(a)
        a.add_payment(sid, 150_000)
        time.sleep(1.2)
        self.cloud.execute(f"UPDATE licenses SET status = 'LOCKED', locked_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE device_id = '{a.device_id}';")      # locked by the owner
        with self.assertRaises(Locked):
            a.api.request("POST", "/api/v1/blocks", {"scope": "shipment", "year": 2026})
        self.assertEqual(a.api.request("GET", "/api/v1/pull?since=0")["changes"] is not None, True, "a locked PC can still read")
        self.assertEqual(a.engine.pending(), 4, "nothing is lost while it waits")
        report = a.engine.push()                                                       # the work was made before the lock: it is accepted even now
        self.assertEqual((a.engine.pending(), len(report.rejected)), (0, 0))
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM payments WHERE shipment_id = '{sid}'")[0]["n"], 1)
        time.sleep(1.2)
        a.add_payment(sid, 1_000)                                                       # made after the lock: refused, and said so
        self.assertEqual(len(a.engine.push().rejected), 1)
        self.cloud.execute(f"UPDATE licenses SET status = 'ACTIVE', locked_at = NULL WHERE device_id = '{a.device_id}';")

    def test_the_licence_is_signed_by_the_server_and_verified_with_the_public_key_only(self):
        from datetime import date
        from tests.cloud_fixture import SIGNING_PUBLIC_HEX
        import base64, json
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        a = self.pc()
        token = a.api.request("GET", "/api/v1/license")["token"]
        kind, body, signature = token.split(".")
        pad = lambda s: s + "=" * (-len(s) % 4)  # noqa: E731
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(SIGNING_PUBLIC_HEX)).verify(base64.urlsafe_b64decode(pad(signature)), body.encode())
        data = json.loads(base64.urlsafe_b64decode(pad(body)))
        self.assertEqual((kind, data["machine_id"], data["status"], data["lock_level"]), ("LBC1", a.device_id, "ACTIVE", "B"))
        with self.assertRaises(InvalidSignature):
            Ed25519PublicKey.from_public_bytes(bytes.fromhex(SIGNING_PUBLIC_HEX)).verify(base64.urlsafe_b64decode(pad(signature)), (body + "x").encode())


if __name__ == "__main__":
    unittest.main()
