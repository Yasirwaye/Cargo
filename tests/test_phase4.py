"""Phase 4: weigh and pack, holds and problems, delivery confirmation, custody, and the day-closing cash count. Two PCs and the real Worker."""
import unittest
from datetime import date, timedelta

from database.queries import customers, dayclose, manifests, operations, payments, rates, shipments
from database.queries.permissions import NotAllowed
from tests import test_phase2b as p2

COUNTER, MANAGER, WAREHOUSE, ACCOUNTANT, OWNER = p2.COUNTER, p2.MANAGER, p2.WAREHOUSE, p2.ACCOUNTANT, "u-owner"


def days_ago(n: int) -> str:
    return (date.fromisoformat(rates.business_date()) - timedelta(days=n)).isoformat()


class FloorTests(p2.Base):
    def registered(self, pc, **kw):
        return self.shipment(pc, status="CREATED", carrier=p2.unique(), **kw)

    def test_receive_weigh_and_pack_then_the_other_pc_sees_the_real_weights(self):
        a, b = self.ready(), self.ready()
        sid = self.registered(a, packages=2)
        operations.receive(a.db, WAREHOUSE, sid)
        packages = shipments.get_shipment(a.db, sid)["packages"]
        with self.assertRaises(ValueError):
            operations.pack(a.db, WAREHOUSE, sid, [{"id": packages[0]["id"], "weight_g": 3100, "length_mm": 400, "width_mm": 300, "height_mm": 200}])        # the second package was not weighed
        with self.assertRaises(ValueError):
            operations.pack(a.db, WAREHOUSE, sid, [{**{k: p[k] for k in ("id", "length_mm", "width_mm", "height_mm")}, "weight_g": 0} for p in packages])
        real = [{"id": p["id"], "weight_g": 3100 + 100 * n, "length_mm": 410, "width_mm": 300, "height_mm": 210, "packaging_type": "Box"} for n, p in enumerate(packages)]
        operations.pack(a.db, WAREHOUSE, sid, real, "Wrapped in bubble wrap")
        got = shipments.get_shipment(a.db, sid)
        self.assertEqual((got["derived_status"], got["packaging_notes"], [p["weight_g"] for p in got["packages"]]), ("PACKED", "Wrapped in bubble wrap", [3100, 3200]))
        a.sync(); b.sync()
        self.assertEqual([p["weight_g"] for p in shipments.get_shipment(b.db, sid)["packages"]], [3100, 3200])
        self.assertEqual(a.digest(), b.digest())
        with self.assertRaises(ValueError):
            operations.pack(a.db, WAREHOUSE, sid, real)                                  # already packed
        self.assertEqual(self.server(f"SELECT packaging_notes FROM shipments WHERE id = '{sid}'"), [{"packaging_notes": "Wrapped in bubble wrap"}])

    def test_a_hold_or_a_problem_needs_a_reason_here_and_on_the_server_and_shows_on_the_board(self):
        a = self.ready()
        sid = self.shipment(a, carrier=p2.unique())              # packed
        for call in (operations.hold, operations.problem):
            with self.assertRaises(ValueError):
                call(a.db, WAREHOUSE, sid, "  ")
        operations.hold(a.db, WAREHOUSE, sid, "Customer asked to wait")
        self.assertIn(sid, [s["id"] for s in operations.board(a.db)["problem"]])
        self.assertEqual(next(s for s in operations.board(a.db)["problem"] if s["id"] == sid)["why"], "Customer asked to wait")
        self.assertNotIn("DELIVERED", shipments.next_statuses("IN_TRANSIT"))
        a.raw_mutation("event.add", "shipment_events", "77777777-7777-4777-8777-777777777777", {"shipment_id": sid, "type": "EXCEPTION", "note": ""}, user=WAREHOUSE)
        self.assertTrue(any("reason" in why for _, why in a.sync().rejected))

    def test_the_board_shows_where_parcels_wait_and_how_long(self):
        a = self.ready()
        waiting, at_branch = self.registered(a), self.shipment(a, carrier=p2.unique())
        with a.db.get_db(write=True) as conn:                     # make one parcel 9 days old
            conn.execute("UPDATE shipment_events SET occurred_at = '2026-12-20T10:00:00Z' WHERE shipment_id = ? AND type = 'PACKED'", (at_branch,))
        board = operations.board(a.db)
        self.assertIn(waiting, [s["id"] for s in board["waiting"]])
        old = next(s for s in board["branch"] if s["id"] == at_branch)
        self.assertTrue(old["old"] and old["days"] >= 9)
        self.assertLessEqual(operations.board(a.db)["branch"][0]["days"], old["days"] + 1)   # oldest first

    def test_delivery_confirmation_and_the_custody_timeline_across_two_pcs(self):
        a, b = self.ready(), self.ready()
        carrier = p2.unique()
        sid = self.shipment(a, packages=2, carrier=carrier)
        man = manifests.create(a.db, WAREHOUSE, carrier, year=p2.YEAR)
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)
        manifests.seal(a.db, WAREHOUSE, man["id"])
        manifests.dispatch(a.db, WAREHOUSE, man["id"], "Courier Joe", "ID 77", packages_counted=2)
        with self.assertRaises(ValueError):
            operations.confirm_delivery(a.db, COUNTER, sid, "", "2027-01-01")
        with self.assertRaises(ValueError):
            operations.confirm_delivery(a.db, COUNTER, sid, "Amina", (date.today() + timedelta(days=5)).isoformat())
        a.sync(); b.sync()
        shipments.add_event(b.db, WAREHOUSE, sid, "IN_TRANSIT", "Left Nairobi, tracking updated")
        operations.confirm_delivery(b.db, COUNTER, sid, "Amina Hassan", rates.business_date(), "Signed on the carrier's phone")
        with self.assertRaises(ValueError):
            operations.confirm_delivery(b.db, COUNTER, sid, "Amina", rates.business_date())          # already delivered
        b.sync(); a.sync(); b.sync()
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "DELIVERED")
        self.assertEqual(self.server(f"SELECT receiver_name FROM delivery_confirmations WHERE shipment_id = '{sid}'"), [{"receiver_name": "Amina Hassan"}])
        self.assertEqual(a.digest(), b.digest())
        trail = operations.custody(a.db, sid)
        first_package = next(iter(trail["packages"].values()))
        names = [s["what"] for s in first_package["steps"]]
        for expected in ("CREATED", "RECEIVED", "PACKED", "ON_MANIFEST", "MANIFESTED", "HANDOVER", "HANDED_TO_CARRIER", "IN_TRANSIT", "DELIVERED", "DELIVERY_CONFIRMED"):
            self.assertIn(expected, names)
        handover = next(s for s in first_package["steps"] if s["what"] == "HANDOVER")
        self.assertIn("Courier Joe", handover["note"])
        self.assertTrue(all(s["who"] for s in first_package["steps"] if s["what"] in ("RECEIVED", "PACKED", "IN_TRANSIT")), "every step says who did it")
        self.assertEqual(len(trail["packages"]), 2)

    def test_the_server_refuses_a_delivery_that_is_not_yet_possible(self):
        a = self.ready()
        sid = self.shipment(a, carrier=p2.unique())              # only packed
        a.raw_mutation("delivery.confirm", "delivery_confirmations", "88888888-8888-4888-8888-888888888888",
                       {"shipment_id": sid, "receiver_name": "Someone", "delivered_on": rates.business_date(), "event_id": "99999999-9999-4999-8999-999999999999"}, user=COUNTER)
        self.assertTrue(any("cannot be confirmed" in why for _, why in a.sync().rejected))
        with self.assertRaises(ValueError):
            operations.confirm_delivery(a.db, COUNTER, sid, "Someone", rates.business_date())
        with self.assertRaises(NotAllowed):
            operations.confirm_delivery(a.db, ACCOUNTANT, sid, "Someone", rates.business_date())


class DayClosingTests(p2.Base):
    def test_expected_cash_counts_only_cash_and_is_worked_out_per_currency(self):
        a = self.ready()
        rates.set_rate(a.db, MANAGER, "130")
        sid = self.shipment(a, charge=100000, carrier=p2.unique())
        payments.record_payment(a.db, COUNTER, sid, 150000, "KES", "cash", year=p2.YEAR, give_change_in="KES")      # +1,500 -500 change
        sid2 = self.shipment(a, charge=500000, carrier=p2.unique())
        payments.record_payment(a.db, COUNTER, sid2, 30000, "KES", "mpesa", year=p2.YEAR)                           # not in the drawer
        payments.record_payment(a.db, COUNTER, sid2, 1000, "USD", "cash", year=p2.YEAR, usd_in_kes="130")           # USD 10 in
        payments.record_swap(a.db, MANAGER, "USD", 10000, "KES", 1300000)                                           # +USD 100, -KES 13,000
        base = dayclose.expected(a.db, days_ago(30))
        self.assertEqual(base["KES"]["expected"], 0)
        today = dayclose.expected(a.db, rates.business_date())
        self.assertGreaterEqual(today["KES"]["cash_received"], 150000)
        self.assertGreaterEqual(today["KES"]["change_given"], 50000)
        self.assertEqual(today["USD"]["swap_in"] - today["USD"]["swap_out"] >= 10000, True)

    def test_closing_a_day_needs_a_reason_for_a_difference_and_a_second_person_to_approve(self):
        a, b = self.ready(), self.ready()
        day = days_ago(3)
        with self.assertRaises(ValueError):
            dayclose.close_day(a.db, COUNTER, rates.business_date().replace(rates.business_date()[:4], "2099"), {"KES": {"counted_minor": 0}})   # a future day
        with self.assertRaises(ValueError):
            dayclose.close_day(a.db, COUNTER, day, {"KES": {"counted_minor": 500}})                                                           # KES 5.00 over, no reason
        with self.assertRaises(NotAllowed):
            dayclose.close_day(a.db, WAREHOUSE, day, {"KES": {"counted_minor": 0}})
        ids = dayclose.close_day(a.db, COUNTER, day, {"KES": {"counted_minor": 500, "note": "A customer left a tip"}, "USD": {"counted_minor": 0}})
        self.assertEqual(len(ids), 2)
        with self.assertRaises(ValueError):
            dayclose.close_day(a.db, COUNTER, day, {"KES": {"counted_minor": 0}})           # that currency is closed already
        a.sync(); b.sync()
        rows = {c["currency"]: c for c in dayclose.closings(b.db, day)}
        self.assertEqual((rows["KES"]["expected_minor"], rows["KES"]["variance_minor"], rows["KES"]["status"]), (0, 500, "pending"))
        self.assertEqual((rows["USD"]["variance_minor"], rows["USD"]["closer"]), (0, "Counter"))
        with self.assertRaises(NotAllowed):
            dayclose.decide(b.db, COUNTER, rows["KES"]["id"], True)                          # the closer's own role may not approve at all
        with self.assertRaises(ValueError):
            dayclose.decide(b.db, MANAGER, rows["KES"]["id"], False, "")                     # a rejection needs a reason
        dayclose.decide(b.db, MANAGER, rows["USD"]["id"], True)
        dayclose.decide(b.db, MANAGER, rows["KES"]["id"], False, "Recount please")
        b.sync(); a.sync()
        self.assertEqual({c["currency"]: c["status"] for c in dayclose.closings(a.db, day)}, {"KES": "rejected", "USD": "approved"})
        ids = dayclose.close_day(a.db, COUNTER, day, {"KES": {"counted_minor": 0}})        # a rejected count can be done again
        a.sync()
        self.assertEqual(sorted(c["status"] for c in dayclose.closings(a.db, day) if c["currency"] == "KES"), ["pending", "rejected"])
        b.sync(); a.sync()
        self.assertEqual(a.digest(), b.digest())

    def test_a_manager_cannot_approve_their_own_count_but_an_owner_can_and_the_server_agrees(self):
        a = self.ready()
        day = days_ago(4)
        (mine,) = dayclose.close_day(a.db, MANAGER, day, {"KES": {"counted_minor": 0}})
        with self.assertRaises(NotAllowed):
            dayclose.decide(a.db, MANAGER, mine, True)
        a.sync()
        a.raw_mutation("day.approve", "day_closings", mine, {"decision": "approve"}, user=MANAGER)
        self.assertTrue(any("Someone else" in why for _, why in a.sync().rejected))
        dayclose.decide(a.db, OWNER, mine, True)
        a.sync()
        self.assertEqual(self.server(f"SELECT status FROM day_closings WHERE id = '{mine}'"), [{"status": "approved"}])

    def test_the_server_works_out_the_expected_cash_itself_and_the_pc_takes_its_figure(self):
        a, b = self.ready(), self.ready()
        day = rates.business_date()
        sid = self.shipment(a, charge=100000, carrier=p2.unique())
        a.sync(); b.sync()
        payments.record_payment(b.db, COUNTER, sid, 40000, "KES", "cash", year=p2.YEAR)
        b.sync(); a.sync()                                                                  # A knows about this one
        local = dayclose.expected(a.db, day)["KES"]["expected"]
        payments.record_payment(b.db, COUNTER, sid, 10000, "KES", "cash", year=p2.YEAR)
        b.sync()                                                                            # B took more cash: on the server, but A has not pulled it
        (closing,) = dayclose.close_day(a.db, COUNTER, day, {"KES": {"counted_minor": local, "note": "counted"}}) if self.free(a, day, "KES") else (None,)
        if closing is None:
            self.skipTest("today's KES was already closed by another test")
        a.sync()
        row = next(c for c in dayclose.closings(a.db, day) if c["id"] == closing)
        server = self.server(f"SELECT expected_minor, variance_minor FROM day_closings WHERE id = '{closing}'")[0]
        self.assertEqual(server["expected_minor"], local + 10000)
        self.assertEqual((row["expected_minor"], row["variance_minor"]), (server["expected_minor"], server["variance_minor"]))   # A's row was replaced by the server's figures
        self.assertEqual(row["variance_minor"], -10000)
        a.sync(); a.sync()
        dayclose.decide(a.db, OWNER, closing, False, "Counted before the last payment arrived")          # leave the day open again for other tests
        a.sync()

    def free(self, pc, day, currency) -> bool:
        return not any(c["currency"] == currency and c["status"] != "rejected" for c in dayclose.closings(pc.db, day))


if __name__ == "__main__":
    unittest.main()
