"""Many PCs, random work, a flaky network. Afterwards: identical data everywhere, nothing lost, nothing doubled, nothing silently dropped."""
import json
import random
import unittest
from datetime import date, timedelta

from sync.engine import RULES, ApplyInterrupted
from sync.http import Offline
from tests.cloud_fixture import URL, Cloud, admin_call
from tests.helpers import Pc

ROLES = ["counter", "counter", "manager", "warehouse", "accountant"]
ALLOWED_REJECTIONS = ("role may not", "already reversed", "Only a manager or accountant")


def make_flaky(pc, rng, p_before=0.15, p_after=0.15):
    real = pc.api.request

    def request(method, path, body=None, extra_headers=None):
        if rng.random() < p_before:
            raise Offline("simulated: no connection")
        answer = real(method, path, body, extra_headers)
        if method == "POST" and rng.random() < p_after:
            raise Offline("simulated: the server saved it but the answer was lost")
        return answer
    pc.api.request = request
    return real


class Simulation(unittest.TestCase):
    def setUp(self):
        self.cloud = Cloud()
        self.cloud.start()

    def tearDown(self):
        self.cloud.stop()

    def test_seed_7(self):
        self.run_simulation(7, rounds=10)

    def test_seed_11_longer(self):
        self.run_simulation(11, rounds=16)

    def test_seed_23_with_a_very_bad_network(self):
        self.run_simulation(23, rounds=12, p_before=0.35, p_after=0.3)

    def run_simulation(self, seed, rounds, p_before=0.15, p_after=0.15):
        rng = random.Random(seed)
        admin_call("POST", "tenants", {"id": "SIM", "name": "Simulation", "max_devices_per_branch": max(10, len(ROLES) + 2)})
        branch = admin_call("POST", "branches", {"tenant_id": "SIM", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        user_ids = [admin_call("POST", "users", {"tenant_id": "SIM", "branch_id": branch, "name": f"{r} {i}", "role": r})[1]["user_id"] for i, r in enumerate(ROLES)]
        pcs, reals = [], []
        for user_id, role in zip(user_ids, ROLES):
            pc = Pc(URL, "SIM", user=user_id)
            pc.enroll(admin_call("POST", "enrolment-codes", {"tenant_id": "SIM", "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"])
            pc.role = role
            pc.engine.ensure_numbers(2026)
            pc.sync()
            pcs.append(pc)
            reals.append(make_flaky(pc, rng, p_before, p_after))
        invalid_on_purpose = set()
        counts = {"ops": 0, "syncs_failed": 0, "interrupted_pulls": 0}

        def shipments(pc):
            return pc.rows("SELECT id, currency, derived_status FROM shipments")

        def work(pc):
            r, shipments_known = pc.role, shipments(pc)
            choice = rng.random()
            counts["ops"] += 1
            if r in ("counter", "manager") and (choice < 0.25 or not shipments_known):
                customers = pc.rows("SELECT id FROM customers")
                cid = rng.choice(customers)["id"] if customers and rng.random() < 0.5 else pc.create_customer(f"Customer {rng.randint(1, 9999)}", f"07{rng.randint(10000000, 99999999)}")
                sid = pc.create_shipment(cid, currency=rng.choice(["KES", "USD"]))
                for _ in range(rng.randint(1, 3)):
                    pc.add_package(sid, rng.randint(200, 20000))
                currency = pc.rows("SELECT currency FROM shipments WHERE id = ?", (sid,))[0]["currency"]
                pc.add_charge(sid, "freight", rng.randint(1000, 90000), currency)
                if rng.random() < 0.5:
                    pc.add_payment(sid, rng.randint(500, 50000), currency, rng.choice(["cash", "mpesa"]))
            elif shipments_known and choice < 0.45:
                s = rng.choice(shipments_known)
                if r in ("counter", "manager", "warehouse"):
                    field = rng.choice(["carrier", "notes", "tracking_no"])
                    pc.update_shipment(s["id"], **{field: rng.choice(["DHL", "FedEx", "UPS", "Aramex", f"note {rng.randint(1, 99)}"])})
            elif shipments_known and choice < 0.6:
                pkgs = pc.rows("SELECT id FROM shipment_packages")
                if pkgs and r in ("counter", "manager", "warehouse"):
                    pc.update_package(rng.choice(pkgs)["id"], weight_g=rng.randint(200, 20000))
            elif shipments_known and choice < 0.8:
                if r in ("counter", "manager", "warehouse"):
                    s = rng.choice(shipments_known)
                    by_hand = [t for t in RULES["transitions"] if t not in RULES["manual_event_blocked"]]      # a manifest, not a person, makes these steps
                    options = [t for t in RULES["transitions"].get(s["derived_status"]) or [] if t in by_hand]
                    pc.add_event(s["id"], rng.choice(options) if options and rng.random() < 0.85 else rng.choice(by_hand))
            elif shipments_known and choice < 0.92:
                if r in ("counter", "manager", "accountant"):
                    s = rng.choice(shipments_known)
                    pc.add_payment(s["id"], rng.randint(500, 40000), s["currency"], rng.choice(["cash", "mpesa"]))
            elif r in ("manager", "accountant"):                                   # reversals
                paid = pc.rows("SELECT id, shipment_id, amount_minor, currency FROM payments WHERE entry_type = 'payment'")
                if paid:
                    p = rng.choice(paid)
                    pc.add_payment(p["shipment_id"], p["amount_minor"], p["currency"], entry_type="reversal", reverses_payment_id=p["id"], reason="simulated mistake")
            else:                                                                  # on purpose: something this role may not do
                if shipments_known and r in ("warehouse", "accountant"):
                    invalid_on_purpose.add(pc.raw_mutation("customer.upsert", "customers", f"{rng.getrandbits(128):032x}"[:8] + "-0000-4000-8000-000000000000", {"name": "not allowed"}))

        for round_number in range(rounds):
            for pc in rng.sample(pcs, len(pcs)):
                for _ in range(rng.randint(1, 5)):
                    work(pc)
            for pc in rng.sample(pcs, len(pcs)):
                if rng.random() < 0.65:                                           # the others stay offline this round
                    try:
                        pc.sync(**({"interrupt_after": rng.randint(1, 5)} if rng.random() < 0.15 else {}))
                    except ApplyInterrupted:
                        counts["interrupted_pulls"] += 1
                    except Offline:
                        counts["syncs_failed"] += 1

        for pc, real in zip(pcs, reals):                                           # the network heals
            pc.api.request = real
        for _ in range(8):
            for pc in pcs:
                pc.sync()
            if all(pc.engine.pending() == 0 for pc in pcs) and len({pc.digest() for pc in pcs}) == 1:
                break

        # ---- the checks ----------------------------------------------------------------------------------------
        self.assertEqual([pc.engine.pending() for pc in pcs], [0] * len(pcs), "something was left unsent")
        self.assertEqual(len({pc.digest() for pc in pcs}), 1, "the PCs do not hold the same data")
        outbox = [r for pc in pcs for r in pc.rows("SELECT mutation_id, payload, state, result FROM outbox")]
        rejected = [json.loads(r["result"]) for r in outbox if r["state"] == "rejected"]
        for item in rejected:
            self.assertTrue(any(a in item["detail"] for a in ALLOWED_REJECTIONS), f"an unexpected rejection: {item}")
        self.assertGreaterEqual(len([r for r in outbox if r["mutation_id"] in invalid_on_purpose and r["state"] == "rejected"]), len(invalid_on_purpose), "every forbidden change must be refused")
        def server(sql):
            return self.cloud.query(sql)[0]["n"]
        applied = lambda op: [json.loads(r["payload"]) for r in outbox if json.loads(r["payload"])["op"] == op and r["state"] == "done"]  # noqa: E731
        self.assertEqual(len(applied("shipment.create")), server("SELECT count(*) AS n FROM shipments WHERE tenant_id = 'SIM'"), "shipments lost or doubled")
        self.assertEqual(len(applied("payment.add")), server("SELECT count(*) AS n FROM payments WHERE tenant_id = 'SIM'"), "payments lost or doubled")
        self.assertEqual(len(applied("charge.add")), server("SELECT count(*) AS n FROM shipment_charges WHERE tenant_id = 'SIM'"))
        self.assertEqual(len([m for m in applied("package.upsert") if "package_no" in m["data"]]), server("SELECT count(*) AS n FROM shipment_packages WHERE tenant_id = 'SIM'"))
        self.assertEqual(len(applied("event.add")) + len(applied("shipment.create")), server("SELECT count(*) AS n FROM shipment_events WHERE tenant_id = 'SIM'"), "events lost or doubled (each shipment also has its CREATED event)")
        self.assertEqual(server("SELECT count(*) AS n FROM (SELECT ref FROM shipments WHERE tenant_id = 'SIM' GROUP BY ref HAVING count(*) > 1)"), 0, "duplicate references")
        flagged_or_held = len([r for r in outbox if r["state"] == "done" and json.loads(r["result"])["status"] in ("held", "flagged") and not json.loads(r["result"]).get("duplicate")])
        self.assertGreaterEqual(server("SELECT count(*) AS n FROM review_items WHERE tenant_id = 'SIM'"), 1 if flagged_or_held else 0)
        # a shipment's status is always the last step that was accepted, never an invalid jump
        wrong = self.cloud.query("""SELECT s.ref FROM shipments s WHERE s.tenant_id = 'SIM' AND s.derived_status !=
            COALESCE((SELECT type FROM shipment_events e WHERE e.shipment_id = s.id AND e.validation_state = 'accepted' ORDER BY e.rowid DESC LIMIT 1), 'CREATED')""")
        self.assertEqual(wrong, [], "a status does not match its accepted events")
        # no payment was reversed twice
        self.assertEqual(server("SELECT count(*) AS n FROM (SELECT reverses_payment_id FROM payments WHERE reverses_payment_id IS NOT NULL GROUP BY reverses_payment_id HAVING count(*) > 1)"), 0)
        print(f"\n  [simulation] {counts['ops']} random actions, {counts['syncs_failed']} failed syncs, {counts['interrupted_pulls']} cut pulls, "
              f"{len(rejected)} refused changes ({len(invalid_on_purpose)} on purpose), {flagged_or_held} flagged or held for review, "
              f"{server('SELECT count(*) AS n FROM shipments WHERE tenant_id = ' + chr(39) + 'SIM' + chr(39))} shipments, "
              f"{server('SELECT count(*) AS n FROM payments WHERE tenant_id = ' + chr(39) + 'SIM' + chr(39))} payments")


if __name__ == "__main__":
    unittest.main()
