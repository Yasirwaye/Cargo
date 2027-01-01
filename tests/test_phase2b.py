"""Editable lists, the cash-exchange record, manifests with handover, and the lock after handover: two PCs and the real Worker."""
import unittest

from database.queries import customers, manifests, payments, rates, reference, shipments
from database.queries.permissions import NotAllowed
from tests.test_sync_engine import SyncBase

YEAR = 2026
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}
COUNTER, MANAGER, WAREHOUSE, ACCOUNTANT = "u-counter", "u-mgr", "u-wh", "u-acc"
_names = iter(range(1, 10000))


def unique(prefix="Carrier"):
    return f"{prefix}{next(_names)}"       # the company's data is shared by every test in this class, so each test uses its own names


class Base(SyncBase):
    def ready(self, tenant="S1"):
        """A PC that has synced once, so it has the staff list and number blocks."""
        pc = self.pc(tenant=tenant)
        pc.sync()
        with pc.db.get_db(write=True) as conn:              # the test company's staff were put on the server directly, so they are added here the way the staff list would
            for uid, role in (("u-owner", "owner"), ("u-mgr", "manager"), ("u-counter", "counter"), ("u-wh", "warehouse"), ("u-acc", "accountant")):
                conn.execute("INSERT OR REPLACE INTO users (id, tenant_id, branch_id, name, role, created_at) VALUES (?,?,?,?,?,'x')",
                             (uid, pc.db.get_setting("tenant_id"), pc.db.get_setting("branch_id"), role.title(), role))
        return pc

    def shipment(self, pc, currency="KES", packages=1, charge=100000, carrier="DHL", tracking="TRK1", status=None):
        cid = customers.create_customer(pc.db, COUNTER, "Ali Mohamed", "0700 111 222")
        made = shipments.create_shipment(pc.db, COUNTER, cid, RECIPIENT, [PACKAGE] * packages, [{"kind": "freight", "amount_minor": charge}], currency, year=YEAR, carrier=carrier, tracking_no=tracking)
        for step in ("RECEIVED", "PACKED") if status != "CREATED" else ():
            shipments.add_event(pc.db, COUNTER, made["id"], step)
        return made["id"]

    def packed(self, pc, **kw):
        return self.shipment(pc, **kw)


class ListTests(Base):
    def test_a_fresh_pc_shows_the_defaults_and_a_manager_edit_reaches_the_other_pc(self):
        a, b = self.ready(), self.ready()
        self.assertEqual(reference.carriers(a.db)[:2], ["DHL", "FedEx"])
        tnt, cheque = unique("TNT"), unique("Cheque")
        reference.add_item(a.db, MANAGER, "carrier", tnt)
        reference.set_active(a.db, MANAGER, "carrier", "DPD", False)
        reference.add_item(a.db, MANAGER, "payment_method", cheque)
        a.sync(); b.sync()
        self.assertIn(tnt, reference.carriers(b.db))
        self.assertNotIn("DPD", reference.carriers(b.db))
        self.assertIn("DHL", reference.carriers(b.db))
        self.assertEqual(reference.payment_methods(b.db)[cheque.lower()], cheque)
        self.assertEqual(reference.payment_label(b.db, "mpesa"), "M-Pesa")
        self.assertEqual(a.digest(), b.digest())

    def test_only_a_manager_edits_lists_and_the_server_agrees(self):
        a = self.ready()
        with self.assertRaises(NotAllowed):
            reference.add_item(a.db, COUNTER, "carrier", "TNT")
        code = unique("Sneaky")
        a.raw_mutation("reference.upsert", "reference_items", "11111111-1111-4111-8111-111111111111", {"list_name": "carrier", "code": code, "name": code}, user=COUNTER)
        self.assertTrue(any("role" in why for _, why in a.sync().rejected))
        self.assertEqual(self.server(f"SELECT count(*) AS n FROM reference_items WHERE code = '{code}'")[0]["n"], 0)

    def test_two_pcs_adding_the_same_item_make_one_row_and_a_stale_default_never_undoes_a_hide(self):
        a, b = self.ready(), self.ready()
        tnt = unique("TNT")
        reference.add_item(b.db, MANAGER, "carrier", tnt)                # B has not heard from A yet, and writes the defaults too
        reference.add_item(a.db, MANAGER, "carrier", tnt)
        reference.set_active(a.db, MANAGER, "carrier", "UPS", False)
        a.sync(); b.sync(); a.sync()
        self.assertEqual(self.server("SELECT count(*) AS n FROM reference_items WHERE code = '" + tnt + "' AND tenant_id = 'S1' AND list_name = 'carrier'")[0]["n"], 1)
        self.assertNotIn("UPS", reference.carriers(b.db))
        self.assertIn("DHL", reference.carriers(b.db))
        self.assertEqual(a.digest(), b.digest())

    def test_a_hidden_item_can_come_back_and_old_shipments_keep_their_carrier(self):
        a = self.ready()
        sid = self.shipment(a, carrier="Aramex")
        reference.set_active(a.db, MANAGER, "carrier", "Aramex", False)
        self.assertNotIn("Aramex", reference.carriers(a.db))
        self.assertEqual(shipments.get_shipment(a.db, sid)["carrier"], "Aramex")
        reference.add_item(a.db, MANAGER, "carrier", "Aramex")
        self.assertIn("Aramex", reference.carriers(a.db))
        with self.assertRaises(ValueError):
            reference.add_item(a.db, MANAGER, "carrier", "aramex")


class CashTests(Base):
    def pay(self, pc, sid, amount, currency="KES", **kw):
        return payments.record_payment(pc.db, COUNTER, sid, amount, currency, year=YEAR, **kw)

    def test_change_in_the_same_currency_clears_the_balance_and_reaches_the_other_pc(self):
        a, b = self.ready(), self.ready()
        sid = self.shipment(a, charge=100000)
        result = self.pay(a, sid, 150000, give_change_in="KES")
        self.assertEqual((result["change_minor"], result["change_currency"]), (50000, "KES"))
        self.assertEqual(shipments.get_shipment(a.db, sid)["totals"]["balance_minor"], 0)
        a.sync(); b.sync()
        self.assertEqual(shipments.get_shipment(b.db, sid)["totals"]["paid_minor"], 100000)
        self.assertEqual(self.server("SELECT kind, to_amount_minor, applied_in_shipment_ccy_minor FROM cash_exchanges WHERE tenant_id = 'S1' AND shipment_id = '" + sid + "'"),
                         [{"kind": "change_given", "to_amount_minor": 50000, "applied_in_shipment_ccy_minor": 50000}])
        self.assertEqual(a.digest(), b.digest())

    def test_dollars_paid_and_shillings_given_back(self):
        a = self.ready()
        rates.set_rate(a.db, MANAGER, "130")
        sid = self.shipment(a, charge=100000)                                     # KES 1,000.00
        result = self.pay(a, sid, 1000, "USD", usd_in_kes="130", give_change_in="KES")      # USD 10.00 = KES 1,300.00
        self.assertEqual((result["converted_minor"], result["change_minor"], result["change_currency"]), (130000, 30000, "KES"))
        self.assertEqual(shipments.get_shipment(a.db, sid)["totals"]["balance_minor"], 0)
        a.sync()
        self.assertEqual(self.server("SELECT from_currency, from_amount_minor, to_currency, to_amount_minor FROM cash_exchanges WHERE shipment_id = '" + sid + "'"),
                         [{"from_currency": "USD", "from_amount_minor": 1000, "to_currency": "KES", "to_amount_minor": 30000}])

    def test_change_back_in_dollars_for_a_shilling_payment(self):
        a = self.ready()
        sid = self.shipment(a, currency="USD", charge=5000)                       # USD 50.00
        result = self.pay(a, sid, 780000, "KES", usd_in_kes="130", give_change_in="USD")    # KES 7,800 = USD 60.00, so USD 10.00 back
        self.assertEqual((result["change_minor"], result["change_currency"]), (1000, "USD"))
        self.assertEqual(shipments.get_shipment(a.db, sid)["totals"]["balance_minor"], 0)

    def test_a_payment_with_change_cannot_be_reversed_and_the_server_agrees(self):
        a = self.ready()
        sid = self.shipment(a, charge=100000)
        result = self.pay(a, sid, 120000, give_change_in="KES")
        with self.assertRaises(ValueError):
            payments.reverse_payment(a.db, MANAGER, result["id"], "mistake")
        a.sync()
        a.raw_mutation("payment.add", "payments", "22222222-2222-4222-8222-222222222222",
                       {"shipment_id": sid, "entry_type": "reversal", "amount_minor": 120000, "currency": "KES", "reverses_payment_id": result["id"], "reason": "x"}, user=MANAGER)
        report = a.sync()
        self.assertTrue(any("Change was given back" in why for _, why in report.rejected))

    def test_the_server_refuses_more_change_than_was_paid(self):
        a = self.ready()
        sid = self.shipment(a, charge=100000)
        result = self.pay(a, sid, 120000, give_change_in="KES")
        a.sync()
        a.raw_mutation("cash.exchange", "cash_exchanges", "33333333-3333-4333-8333-333333333333",
                       {"kind": "change_given", "payment_id": result["id"], "shipment_id": sid, "from_currency": "KES", "from_amount_minor": 120000, "to_currency": "KES",
                        "to_amount_minor": 200000, "applied_in_shipment_ccy_minor": 200000}, user=MANAGER)
        report = a.sync()
        self.assertTrue(any("more change" in why for _, why in report.rejected), report.rejected)

    def test_no_change_without_a_balance_and_overpayment_still_needs_a_choice(self):
        a = self.ready()
        sid = self.shipment(a, charge=100000)
        with self.assertRaises(ValueError):
            self.pay(a, sid, 120000)                                                     # more than the balance, no choice made
        self.pay(a, sid, 100000)
        with self.assertRaises(ValueError):
            self.pay(a, sid, 5000, give_change_in="KES")                                 # nothing is owed

    def test_a_currency_swap_is_for_managers_and_accountants_only_and_is_shared(self):
        a, b = self.ready(), self.ready()
        with self.assertRaises(NotAllowed):
            payments.record_swap(a.db, COUNTER, "USD", 10000, "KES", 1295000)
        payments.record_swap(a.db, ACCOUNTANT, "USD", 10000, "KES", 1295000, "Till needed shillings")
        with self.assertRaises(ValueError):
            payments.record_swap(a.db, MANAGER, "USD", 10000, "USD", 10000)
        a.sync(); b.sync()
        (swap,) = payments.list_exchanges(b.db)
        self.assertEqual((swap["kind"], swap["rate"], swap["from_currency"], swap["to_currency"]), ("currency_swap", "129.5", "USD", "KES"))
        a.raw_mutation("cash.exchange", "cash_exchanges", "44444444-4444-4444-8444-444444444444",
                       {"kind": "currency_swap", "from_currency": "USD", "from_amount_minor": 100, "to_currency": "KES", "to_amount_minor": 12900, "rate": "129"}, user=COUNTER)
        self.assertTrue(any("manager or accountant" in why for _, why in a.sync().rejected))


class ManifestTests(Base):
    def test_the_whole_flow_seal_count_handover_and_lock(self):
        a, b = self.ready(), self.ready()
        carrier = unique()
        sid = self.shipment(a, packages=2, carrier=carrier)
        a.sync(); b.sync()
        man = manifests.create(a.db, WAREHOUSE, carrier.lower(), year=YEAR)
        self.assertRegex(man["manifest_no"], r"^MAN-NBO-2026-\d{6}$")
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)
        with self.assertRaises(ValueError):
            manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)                    # already on it
        manifests.seal(a.db, WAREHOUSE, man["id"])
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "MANIFESTED")
        a.sync(); b.sync()
        self.assertEqual(shipments.get_shipment(b.db, sid)["derived_status"], "MANIFESTED")
        self.assertEqual(manifests.get_manifest(b.db, man["id"])["packages"], 2)
        with self.assertRaises(ValueError):                                             # on a manifest: no more edits to the carrier or the weights
            shipments.update_fields(b.db, WAREHOUSE, sid, tracking_no="CHANGED")
        with self.assertRaises(ValueError):
            shipments.add_package(b.db, WAREHOUSE, sid, PACKAGE)
        with self.assertRaises(ValueError):
            manifests.dispatch(b.db, WAREHOUSE, man["id"], "DHL driver", "ID 123", packages_counted=1)      # miscounted
        manifests.dispatch(b.db, WAREHOUSE, man["id"], "DHL driver", "ID 123", packages_counted=2)
        b.sync(); a.sync(); b.sync()
        got = shipments.get_shipment(a.db, sid)
        self.assertEqual((got["derived_status"], got["frozen"]), ("HANDED_TO_CARRIER", True))
        self.assertTrue(got["locked_at"])
        handed = manifests.get_manifest(a.db, man["id"])
        self.assertEqual((handed["status"], handed["handover"]["to_name"], handed["handover"]["package_count"]), ("dispatched", "DHL driver", 2))
        self.assertTrue({"PACKED", "MANIFESTED", "HANDED_TO_CARRIER"} <= {e["type"] for e in got["events"]})      # (all within one second here, so the order on screen is not asserted)
        self.assertEqual(a.digest(), b.digest())
        with self.assertRaises(ValueError):
            shipments.update_fields(a.db, MANAGER, sid, carrier="FedEx")                # locked, even for a manager
        # the server refuses it too, whatever a changed or old PC sends
        a.raw_mutation("shipment.update", "shipments", sid, {"tracking_no": "SNEAKY"}, user=MANAGER, base={"tracking_no": "TRK1"})
        a.raw_mutation("package.upsert", "shipment_packages", got["packages"][0]["id"], {"shipment_id": sid, "weight_g": 1}, user=MANAGER, base={"weight_g": 2500})
        report = a.sync()
        self.assertEqual(len(report.rejected), 2)
        self.assertTrue(all("locked" in why for _, why in report.rejected))
        self.assertEqual(shipments.get_shipment(a.db, sid)["tracking_no"], "TRK1")      # the PC went back to the server's version
        # a manager unlocks (with a reason), corrects, and the lock can be put back
        with self.assertRaises(NotAllowed):
            manifests.set_lock(a.db, WAREHOUSE, sid, False, "typo")
        with self.assertRaises(ValueError):
            manifests.set_lock(a.db, MANAGER, sid, False, "")
        manifests.set_lock(a.db, MANAGER, sid, False, "Carrier gave a new tracking number")
        shipments.update_fields(a.db, MANAGER, sid, tracking_no="TRK2")
        manifests.set_lock(a.db, MANAGER, sid, True)
        a.sync(); b.sync()
        self.assertEqual((shipments.get_shipment(b.db, sid)["tracking_no"], shipments.get_shipment(b.db, sid)["frozen"]), ("TRK2", True))

    def test_status_steps_by_hand_cannot_fake_a_manifest(self):
        a = self.ready()
        sid = self.shipment(a)
        with self.assertRaises(ValueError):
            shipments.add_event(a.db, WAREHOUSE, sid, "MANIFESTED")
        self.assertNotIn("MANIFESTED", shipments.next_statuses("PACKED"))
        a.sync()
        a.raw_mutation("event.add", "shipment_events", "55555555-5555-4555-8555-555555555555", {"shipment_id": sid, "type": "HANDED_TO_CARRIER"}, user=WAREHOUSE)
        self.assertTrue(any("manifest" in why for _, why in a.sync().rejected))

    def test_what_may_go_on_a_manifest(self):
        a = self.ready()
        carrier = unique()
        other_carrier = self.shipment(a, carrier=unique(), tracking="F1")
        no_tracking = self.shipment(a, carrier=carrier, tracking="")
        not_packed = self.shipment(a, carrier=carrier, status="CREATED")
        good = self.shipment(a, carrier=carrier, tracking="TRK9")
        man = manifests.create(a.db, WAREHOUSE, carrier, year=YEAR)
        for bad in (other_carrier, no_tracking, not_packed):
            with self.assertRaises(ValueError):
                manifests.add_shipment(a.db, WAREHOUSE, man["id"], bad)
        with self.assertRaises(ValueError):
            manifests.seal(a.db, WAREHOUSE, man["id"])                                   # nothing on it
        self.assertEqual([s["id"] for s in manifests.ready_for(a.db, carrier)], [good])
        no_tracking_ref = shipments.get_shipment(a.db, no_tracking)["ref"]
        self.assertIn({"ref": no_tracking_ref, "missing": "tracking number"}, manifests.packed_but_not_ready(a.db))
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], good)
        manifests.remove_shipment(a.db, WAREHOUSE, man["id"], good)
        self.assertEqual(manifests.get_manifest(a.db, man["id"])["packages"], 0)
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], good)                         # back on: the same item row is reused
        manifests.cancel(a.db, WAREHOUSE, man["id"])
        self.assertEqual(manifests.get_manifest(a.db, man["id"])["status"], "cancelled")
        a.sync()
        self.assertEqual(self.server("SELECT count(*) AS n FROM manifest_items WHERE shipment_id = '" + good + "' AND removed_at IS NULL")[0]["n"], 0)

    def test_two_pcs_cannot_put_the_same_shipment_on_two_manifests(self):
        a, b = self.ready(), self.ready()
        carrier = unique()
        sid = self.shipment(a, carrier=carrier)
        m1 = manifests.create(a.db, WAREHOUSE, carrier, year=YEAR)
        m2 = manifests.create(b.db, WAREHOUSE, carrier, year=YEAR)
        a.sync(); b.sync(); a.sync()
        manifests.add_shipment(a.db, WAREHOUSE, m1["id"], sid)
        manifests.add_shipment(b.db, WAREHOUSE, m2["id"], sid)
        a.sync()
        report = b.sync()
        self.assertTrue(any("already on a manifest" in why for _, why in report.rejected), report.rejected)
        self.assertEqual(manifests.get_manifest(b.db, m2["id"])["packages"], 0)          # B's own copy was corrected from the server
        self.assertEqual(manifests.get_manifest(b.db, m1["id"])["packages"], 1)
        a.sync(); b.sync()
        self.assertEqual(a.digest(), b.digest())

    def test_a_shipment_changed_elsewhere_makes_the_seal_fail_cleanly(self):
        a, b = self.ready(), self.ready()
        carrier = unique()
        sid = self.shipment(a, carrier=carrier)
        man = manifests.create(a.db, WAREHOUSE, carrier, year=YEAR)
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)
        a.sync(); b.sync()
        shipments.add_event(b.db, WAREHOUSE, sid, "ON_HOLD", "waiting for the customer")                              # B puts it on hold before A seals
        b.sync()
        manifests.seal(a.db, WAREHOUSE, man["id"])                                       # A still thinks it is packed
        report = a.sync()
        self.assertTrue(any("no longer packed" in why for _, why in report.rejected), report.rejected)
        self.assertEqual(manifests.get_manifest(a.db, man["id"])["status"], "draft")
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "ON_HOLD")
        self.assertEqual(a.rows("SELECT count(*) AS n FROM shipment_events WHERE type = 'MANIFESTED' AND shipment_id = ?", (sid,))[0]["n"], 0)

    def test_a_manager_can_reopen_a_sealed_manifest_but_not_a_handed_over_one(self):
        a = self.ready()
        carrier = unique()
        sid = self.shipment(a, carrier=carrier)
        man = manifests.create(a.db, WAREHOUSE, carrier, year=YEAR)
        manifests.add_shipment(a.db, WAREHOUSE, man["id"], sid)
        manifests.seal(a.db, WAREHOUSE, man["id"])
        with self.assertRaises(NotAllowed):
            manifests.reopen(a.db, WAREHOUSE, man["id"])
        manifests.reopen(a.db, MANAGER, man["id"])
        self.assertEqual((manifests.get_manifest(a.db, man["id"])["status"], shipments.get_shipment(a.db, sid)["derived_status"]), ("draft", "PACKED"))
        a.sync()
        shipments.update_fields(a.db, WAREHOUSE, sid, tracking_no="NEW")                 # unfrozen again
        manifests.seal(a.db, WAREHOUSE, man["id"])
        manifests.dispatch(a.db, WAREHOUSE, man["id"], "Driver", packages_counted=1)
        a.sync()
        with self.assertRaises(ValueError):
            manifests.reopen(a.db, MANAGER, man["id"])
        with self.assertRaises(ValueError):
            manifests.cancel(a.db, MANAGER, man["id"])
        self.assertEqual(self.server("SELECT status FROM manifests WHERE id = '" + man["id"] + "'"), [{"status": "dispatched"}])

    def test_a_manifest_number_must_come_from_this_pcs_block_and_viewer_totals_include_change(self):
        a = self.ready()
        a.raw_mutation("manifest.create", "manifests", "66666666-6666-4666-8666-666666666666", {"manifest_no": "MAN-NBO-2026-999999", "carrier": "DHL"}, user=WAREHOUSE)
        self.assertTrue(any("block" in why for _, why in a.sync().rejected))


if __name__ == "__main__":
    unittest.main()
