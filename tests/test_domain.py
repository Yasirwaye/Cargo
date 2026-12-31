"""Phase 2 business logic: money, customers, shipments, payments, statuses, balances and review decisions."""
import tempfile
import unittest
import uuid
from datetime import date, timedelta
from pathlib import Path

from database import keystore
from database.connection import Database
from database.init_db import init_database
from database.queries import customers, money, payments, rates, review, shipments
from database.queries.permissions import NotAllowed
from database.queries.phone import normalize_phone
from sync import numbers, outbox, problems
from tests.cloud_fixture import URL, Cloud, admin_call
from tests.helpers import Pc

YEAR = 2026


def local_db():
    """A PC's database as it looks after enrolment and a first sync, with no server at all."""
    folder = Path(tempfile.mkdtemp())
    db = Database(folder / "c.db", keystore.new_key())
    init_database(db, folder / "b")
    for key, value in (("tenant_id", "T"), ("branch_id", "B"), ("branch_code", "NBO"), ("reference_prefix", "LBC")):
        db.set_setting(key, value)
    ids = {}
    with db.get_db(write=True) as conn:
        for role in ("owner", "manager", "counter", "warehouse", "accountant"):
            ids[role] = str(uuid.uuid4())
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, created_at) VALUES (?, 'T', 'B', ?, ?, 'x')", (ids[role], role.title(), role))
        numbers.add_block(conn, "shipment", YEAR, 1, 300)
        numbers.add_block(conn, "receipt", YEAR, 1, 300)
    return db, ids


PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan district", "city": "Mogadishu", "country": "Somalia"}


class MoneyTests(unittest.TestCase):
    def test_amounts_are_exact_whole_numbers(self):
        self.assertEqual([money.to_minor(x) for x in ("1,500.50", "0.05", "12", " 7.1 ")], [150050, 5, 1200, 710])
        for bad in ("-1", "1.234", "abc", ""):
            with self.assertRaises(ValueError):
                money.to_minor(bad)
        self.assertEqual((money.format_money(150050, "KES"), money.format_money(5, "USD"), money.format_money(-2500, "KES")), ("KES 1,500.50", "USD 0.05", "KES -25.00"))

    def test_conversion_rounds_half_up_once_and_the_rate_means_shipment_units_per_payment_unit(self):
        self.assertEqual(money.rate_for("USD", "KES", "129.5"), "129.5")
        self.assertEqual(money.rate_for("KES", "KES", "129.5"), "1")
        self.assertEqual(money.convert(500, "129.5"), 64750)                          # USD 5.00 at 129.5 = KES 647.50
        self.assertEqual(money.convert(1, "129.5"), 130)                              # 129.5 cents rounds half up
        self.assertEqual(money.convert(12950, money.rate_for("KES", "USD", "129.5")), 100)     # KES 129.50 is USD 1.00 (100 cents)
        with self.assertRaises(ValueError):
            money.parse_rate("0")
        with self.assertRaises(ValueError):
            money.check_currency("EUR")

    def test_phone_numbers_match_however_they_were_typed(self):
        self.assertEqual({normalize_phone(x) for x in ("0700 000 000", "+254 700 000 000", "254700000000", "00254700000000")}, {"254700000000"})
        self.assertEqual(normalize_phone(""), "")


class ShipmentTests(unittest.TestCase):
    def setUp(self):
        self.db, self.ids = local_db()
        self.counter, self.manager = self.ids["counter"], self.ids["manager"]
        self.cid = customers.create_customer(self.db, self.counter, "Ali Mohamed", "0700 111 222")

    def new(self, currency="KES", packages=None, charges=None, **kw):
        return shipments.create_shipment(self.db, self.counter, self.cid, RECIPIENT, packages or [PACKAGE], charges if charges is not None else [{"kind": "freight", "amount_minor": 150000}],
                                         currency, year=YEAR, **kw)

    def test_a_shipment_is_saved_whole_with_a_reference_packages_charges_and_unsent_changes(self):
        made = self.new(packages=[PACKAGE, dict(PACKAGE, weight_g=1000)], charges=[{"kind": "freight", "amount_minor": 150000}, {"kind": "discount", "amount_minor": -10000}], contents_category="Clothing and textiles")
        self.assertEqual(made["ref"], "LBC-NBO-2026-000001")
        s = shipments.get_shipment(self.db, made["id"])
        self.assertEqual([p["package_ref"] for p in s["packages"]], ["LBC-NBO-2026-000001-P01", "LBC-NBO-2026-000001-P02"])
        self.assertEqual(s["totals"], {"currency": "KES", "billed_minor": 140000, "paid_minor": 0, "balance_minor": 140000})
        self.assertEqual((s["recipient"]["country"], s["sender"]["name"], s["destination_country"]), ("Somalia", "Ali Mohamed", "Somalia"))
        self.assertEqual(s["events"][0]["type"], "CREATED", "shown at once, before the server adds its own")
        with self.db.get_db() as conn:
            ops = [r[0] for r in conn.execute("SELECT json_extract(payload, '$.op') FROM outbox ORDER BY n")]
        self.assertEqual(ops, ["customer.upsert", "shipment.create", "package.upsert", "package.upsert", "charge.add", "charge.add"], "everything is queued in order, in the same transaction")
        self.assertEqual(self.new()["ref"], "LBC-NBO-2026-000002")

    def test_validation_and_roles(self):
        bad = [({"recipient": {"name": "", "country": "Somalia"}}, "recipient"), ({"recipient": {"name": "A", "country": ""}}, "recipient"), ({"packages": []}, "at least one package"),
               ({"packages": [dict(PACKAGE, weight_g=0)]}, "weight"), ({"charges": [{"kind": "freight", "amount_minor": -5}]}, "discount"),
               ({"charges": [{"kind": "discount", "amount_minor": 5}]}, "discount"), ({"currency": "EUR"}, "currency")]
        for override, expect in bad:
            args = dict(recipient=RECIPIENT, packages=[PACKAGE], charges=[], currency="KES")
            args.update(override)
            with self.assertRaises(ValueError) as caught:
                shipments.create_shipment(self.db, self.counter, self.cid, args["recipient"], args["packages"], args["charges"], args["currency"], year=YEAR)
            self.assertIn(expect, str(caught.exception))
        with self.assertRaises(NotAllowed):
            shipments.create_shipment(self.db, self.ids["warehouse"], self.cid, RECIPIENT, [PACKAGE], [], "KES", year=YEAR)
        with self.db.get_db() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM shipments").fetchone()[0], 0, "a refused shipment leaves nothing behind")
            self.assertEqual(conn.execute("SELECT next FROM number_blocks WHERE scope = 'shipment'").fetchone()[0], 1, "and does not use up a number")

    def test_the_volume_weight_is_used_when_it_is_larger(self):
        self.assertEqual(shipments.chargeable_weight_g(dict(weight_g=2500, length_mm=400, width_mm=300, height_mm=250)), 6000)     # 400x300x250 mm = 30,000 cm3 / 5 = 6 kg
        self.assertEqual(shipments.chargeable_weight_g(dict(weight_g=9000, length_mm=400, width_mm=300, height_mm=250)), 9000)
        self.assertEqual(shipments.get_shipment(self.db, self.new()["id"])["packages"][0]["chargeable_weight_g"], 6000)

    def test_payments_receipts_exchange_rates_overpayment_and_balances(self):
        sid = self.new("KES")["id"]
        first = payments.record_payment(self.db, self.counter, sid, 100000, "KES", "mpesa", "QWE123", year=YEAR)
        self.assertEqual(first["receipt_no"], "RCT-NBO-2026-000001")
        with self.assertRaises(ValueError) as caught:
            payments.record_payment(self.db, self.counter, sid, 500, "USD", year=YEAR)                  # paid in dollars with no rate
        self.assertIn("rate", str(caught.exception))
        usd = payments.record_payment(self.db, self.counter, sid, 300, "USD", "cash", year=YEAR, usd_in_kes="129.5")
        self.assertEqual(usd["converted_minor"], 38850)
        s = shipments.get_shipment(self.db, sid)
        self.assertEqual(s["totals"]["paid_minor"], 138850)
        self.assertEqual(s["totals"]["balance_minor"], 11150)
        stored = s["payments"][1]
        self.assertEqual((stored["currency"], stored["rate_to_shipment_ccy"], stored["amount_in_shipment_ccy_minor"]), ("USD", "129.5", 38850), "the rate and the converted amount are kept")
        with self.assertRaises(ValueError) as caught:
            payments.record_payment(self.db, self.counter, sid, 20000, "KES", year=YEAR)                  # more than the balance
        self.assertIn("more than the balance", str(caught.exception))
        payments.record_payment(self.db, self.counter, sid, 11150, "KES", year=YEAR)
        self.assertEqual(shipments.get_shipment(self.db, sid)["totals"]["balance_minor"], 0)
        usd_ship = self.new("USD", charges=[{"kind": "freight", "amount_minor": 20000}])["id"]
        paid = payments.record_payment(self.db, self.counter, usd_ship, 12950, "KES", "cash", year=YEAR, usd_in_kes="129.5")    # KES 129.50 against a dollar shipment
        self.assertEqual(paid["converted_minor"], 100)          # USD 1.00

    def test_a_payment_is_reversed_never_edited_and_only_by_a_manager_or_accountant(self):
        sid = self.new()["id"]
        paid = payments.record_payment(self.db, self.counter, sid, 150000, "KES", year=YEAR)["id"]
        with self.assertRaises(NotAllowed):
            payments.reverse_payment(self.db, self.counter, paid, "entered twice")
        with self.assertRaises(ValueError):
            payments.reverse_payment(self.db, self.manager, paid, "  ")
        payments.reverse_payment(self.db, self.manager, paid, "entered twice")
        with self.assertRaises(ValueError) as caught:
            payments.reverse_payment(self.db, self.ids["accountant"], paid, "again")
        self.assertIn("already reversed", str(caught.exception))
        s = shipments.get_shipment(self.db, sid)
        self.assertEqual((s["totals"]["paid_minor"], s["totals"]["balance_minor"]), (0, 150000), "a reversal brings the balance back")
        self.assertEqual([p["entry_type"] for p in s["payments"]], ["payment", "reversal"], "both stay visible")

    def test_outstanding_balances_are_always_per_currency(self):
        a, b, c = self.new("KES")["id"], self.new("USD", charges=[{"kind": "freight", "amount_minor": 20000}])["id"], self.new("KES")["id"]
        payments.record_payment(self.db, self.counter, c, 150000, "KES", year=YEAR)
        report = shipments.outstanding(self.db)
        self.assertEqual(report["by_currency"], {"KES": {"count": 1, "owed_minor": 150000}, "USD": {"count": 1, "owed_minor": 20000}}, "KES and USD are never added together")
        self.assertEqual({s["id"] for s in report["shipments"]}, {a, b})

    def test_status_steps_follow_the_rules_and_a_wrong_step_is_flagged_not_applied(self):
        sid = self.new()["id"]
        self.assertEqual(shipments.next_statuses("CREATED"), ["RECEIVED", "CANCELLED"])
        shipments.add_event(self.db, self.counter, sid, "RECEIVED")
        shipments.add_event(self.db, self.ids["warehouse"], sid, "PACKED")
        shipments.add_event(self.db, self.counter, sid, "DELIVERED", "skipped everything")
        s = shipments.get_shipment(self.db, sid)
        self.assertEqual(s["derived_status"], "PACKED")
        self.assertEqual([(e["type"], e["validation_state"]) for e in s["events"]], [("CREATED", "accepted"), ("RECEIVED", "accepted"), ("PACKED", "accepted"), ("DELIVERED", "flagged")])
        with self.assertRaises(ValueError):
            shipments.add_event(self.db, self.counter, sid, "TELEPORTED")

    def test_listing_and_searching(self):
        a = self.new()
        other = customers.create_customer(self.db, self.counter, "Faith Wanjiru", "0711 222 333")
        b = shipments.create_shipment(self.db, self.counter, other, dict(RECIPIENT, name="Zainab"), [PACKAGE], [], "USD", year=YEAR, carrier="DHL", tracking_no="9988776655")
        shipments.add_event(self.db, self.counter, a["id"], "RECEIVED")
        self.assertEqual({s["ref"] for s in shipments.list_shipments(self.db)}, {a["ref"], b["ref"]})
        for text, expected in (("Faith", b["ref"]), ("0700", a["ref"]), ("Zainab", b["ref"]), ("9988", b["ref"]), (a["ref"][-6:], a["ref"])):
            self.assertEqual([s["ref"] for s in shipments.list_shipments(self.db, text)], [expected], text)
        self.assertEqual([s["ref"] for s in shipments.list_shipments(self.db, status="RECEIVED")], [a["ref"]])
        self.assertEqual([c["name"] for c in customers.search(self.db, "ali")], ["Ali Mohamed"])
        self.assertEqual(len(customers.find_by_phone(self.db, "+254 700 111 222")), 1, "the same number typed differently is recognised")

    def test_customers_need_a_name_and_a_manager_not_a_warehouse_worker_makes_them(self):
        with self.assertRaises(ValueError):
            customers.create_customer(self.db, self.counter, "  ")
        with self.assertRaises(NotAllowed):
            customers.create_customer(self.db, self.ids["warehouse"], "Someone")
        customers.update_customer(self.db, self.counter, self.cid, phone="0722 000 000")
        self.assertEqual(customers.find_by_phone(self.db, "254722000000")[0]["name"], "Ali Mohamed")
        with self.assertRaises(ValueError):
            customers.update_customer(self.db, self.counter, self.cid, pin_hash="x")


class TwoPcTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "D1", "name": "Domain Co", "max_devices_per_branch": 10})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "D1", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        cls.users = {r: admin_call("POST", "users", {"tenant_id": "D1", "branch_id": cls.branch, "name": r.title(), "role": r})[1]["user_id"] for r in ("owner", "manager", "counter", "warehouse", "accountant")}

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def pc(self):
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "D1", "branch_id": self.branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        pc = Pc(URL, "D1")
        pc.enroll(code)
        pc.sync()
        return pc

    def test_a_shipment_with_a_dollar_payment_reaches_the_other_pc_with_identical_figures_and_a_reversal_works(self):
        a, b = self.pc(), self.pc()
        counter, manager = self.users["counter"], self.users["manager"]
        cid = customers.create_customer(a.db, counter, "Ali Mohamed", "0700 111 222")
        made = shipments.create_shipment(a.db, counter, cid, RECIPIENT, [PACKAGE, PACKAGE], [{"kind": "freight", "amount_minor": 150000}, {"kind": "packaging", "amount_minor": 5000}], "KES",
                                         year=YEAR, carrier="DHL", tracking_no="123")
        paid = payments.record_payment(a.db, counter, made["id"], 500, "USD", "cash", year=YEAR, usd_in_kes="129.5")
        kes = payments.record_payment(a.db, counter, made["id"], 50000, "KES", "mpesa", "XYZ", year=YEAR)
        a.sync()
        b.sync()
        sa, sb = shipments.get_shipment(a.db, made["id"]), shipments.get_shipment(b.db, made["id"])
        self.assertEqual(sa["totals"], sb["totals"])
        self.assertEqual(sb["totals"], {"currency": "KES", "billed_minor": 155000, "paid_minor": 64750 + 50000, "balance_minor": 40250})
        self.assertEqual([e["type"] for e in sb["events"]], ["CREATED"], "the server's CREATED event arrived, and only one")
        self.assertEqual((sb["carrier"], sb["tracking_no"]), ("DHL", "123"))
        self.assertEqual({p["receipt_no"] for p in sb["payments"]}, {paid["receipt_no"], kes["receipt_no"]})
        # the manager's PC reverses the M-Pesa payment; both PCs agree afterwards
        m = self.pc()
        payments.reverse_payment(m.db, manager, kes["id"], "wrong shipment")
        m.sync()
        a.sync()
        self.assertEqual(shipments.get_shipment(a.db, made["id"])["totals"]["balance_minor"], 90250)
        self.assertEqual(a.digest(), m.digest())
        # receipts are numbered per PC with no clash
        self.assertEqual(len({p["receipt_no"] for p in shipments.get_shipment(a.db, made["id"])["payments"] if p["receipt_no"]}), 2)

    def test_the_daily_rate_is_set_by_a_manager_shared_with_every_pc_and_checked_by_the_server(self):
        a, m = self.pc(), self.pc()
        counter, manager = self.users["counter"], self.users["manager"]
        self.assertEqual(rates.current(a.db), {})
        self.assertIn("No USD to KES rate", rates.describe(a.db))
        for bad in ("0", "0.5", "20000", "abc", ""):
            with self.assertRaises(ValueError):
                rates.set_rate(m.db, manager, bad)
        with self.assertRaises(NotAllowed):
            rates.set_rate(a.db, counter, "129.5")                                     # a counter cannot set the rate
        rates.set_rate(m.db, manager, "128.75")
        rates.set_rate(m.db, manager, "129.5")                                           # a newer rate replaces the older one
        m.sync()
        a.sync()
        current = rates.current(a.db)
        self.assertEqual((current["rate"], current["is_today"], current["set_by"]), ("129.5", True, "Manager"))
        self.assertIn("USD 1 = KES 129.5, set today by Manager", rates.describe(a.db))
        a.raw_mutation("rate.set", "exchange_rates", str(uuid.uuid4()), {"rate_date": rates.business_date(), "usd_in_kes": "abc"}, user=manager)
        a.raw_mutation("rate.set", "exchange_rates", str(uuid.uuid4()), {"rate_date": rates.business_date(), "usd_in_kes": "129.5"}, user=counter)
        report = a.sync()
        self.assertEqual(len(report.rejected), 2, "the server checks the value and the role too")
        self.assertEqual(rates.current(a.db)["rate"], "129.5")

    def test_packages_can_be_added_and_a_clash_is_refused_and_listed_for_staff(self):
        a, b = self.pc(), self.pc()
        counter = self.users["counter"]
        cid = customers.create_customer(a.db, counter, "Package Customer")
        sid = shipments.create_shipment(a.db, counter, cid, RECIPIENT, [PACKAGE], [], "KES", year=YEAR)["id"]
        a.sync()
        b.sync()
        first = shipments.add_package(a.db, counter, sid, {"weight_g": 3000, "description": "Extra box"})
        clash = shipments.add_package(b.db, counter, sid, {"weight_g": 4000, "description": "Another extra box"})     # both PCs picked package number 2
        a.sync()
        b.sync()
        a.sync()
        refs = [p["package_ref"][-3:] for p in shipments.get_shipment(a.db, sid)["packages"]]
        self.assertEqual(refs, ["P01", "P02"], "only one package number 2 exists")
        self.assertEqual(a.digest(), b.digest())
        self.assertEqual(problems.count(b.db), 1, "the PC that lost the race is told")
        item = problems.refused(b.db)[0]
        self.assertIn("package", item["what"])
        self.assertIn("already exists", item["reason"])
        self.assertEqual((problems.count(a.db), problems.clear(b.db), problems.count(b.db)), (0, 1, 0))
        with self.assertRaises(ValueError):
            shipments.add_package(a.db, counter, sid, {"weight_g": 0})

    def test_a_manager_decides_a_held_conflict_and_a_flagged_step(self):
        a, b, m = self.pc(), self.pc(), self.pc()
        counter, manager = self.users["counter"], self.users["manager"]
        cid = customers.create_customer(a.db, counter, "Conflict Customer")
        sid = shipments.create_shipment(a.db, counter, cid, RECIPIENT, [PACKAGE], [], "KES", year=YEAR)["id"]
        a.sync()
        b.sync()
        shipments.update_fields(a.db, counter, sid, carrier="DHL")
        shipments.update_fields(b.db, counter, sid, carrier="FedEx")                      # both started from an empty carrier
        a.sync()
        b.sync()
        m.sync()
        self.assertEqual(shipments.get_shipment(m.db, sid)["carrier"], "DHL", "the first change stands")
        items = review.list_open(m.db)
        conflict = [i for i in items if i["entity_id"] == sid][0]
        self.assertIn("carrier", conflict["text"])
        self.assertIn("FedEx", conflict["text"])
        with self.assertRaises(NotAllowed):
            review.resolve(b.db, counter, conflict["id"], "accept")                       # a counter cannot decide
        review.resolve(m.db, manager, conflict["id"], "accept", "FedEx is right")
        m.sync()
        a.sync()
        b.sync()
        for pc in (a, b, m):
            self.assertEqual(shipments.get_shipment(pc.db, sid)["carrier"], "FedEx")
        self.assertFalse([i for i in review.list_open(a.db) if i["id"] == conflict["id"]], "decided items disappear from every PC")
        # a flagged step: accepting it makes the status move; keeping the status rejects it
        shipments.add_event(a.db, counter, sid, "RECEIVED")
        shipments.add_event(a.db, counter, sid, "DELIVERED", "customer collected")
        a.sync()
        m.sync()
        flagged = [i for i in review.list_open(m.db) if i["kind"] == "flagged_event"][0]
        self.assertIn("skips the normal order", flagged["text"])
        review.resolve(m.db, manager, flagged["id"], "accept")
        m.sync()
        a.sync()
        self.assertEqual(shipments.get_shipment(a.db, sid)["derived_status"], "DELIVERED")
        with self.assertRaises(ValueError):
            review.resolve(m.db, manager, flagged["id"], "reject")                         # already decided
        self.assertEqual(a.digest(), m.digest())


if __name__ == "__main__":
    unittest.main()
