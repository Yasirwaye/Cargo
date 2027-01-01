"""Security checklist (Phase 7.1): licence forgery, branch and company isolation, input limits, secrets in the repository, and script-injection into the pages."""
import base64
import json
import re
import subprocess
import time
import unittest
import urllib.request
from datetime import date, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from licensing import lockstate
from tests.cloud_fixture import ROOT, SIGNING_KEY, SIGNING_PUBLIC_HEX, URL, admin_call
from tests.test_owner_licence_viewer import Base, get

TODAY = date.today()


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def licence(key, machine="LBC-PC-0000-0001", **over) -> str:
    body = {"machine_id": machine, "status": "ACTIVE", "expires_at": (TODAY + timedelta(days=30)).isoformat(), "grace_days": 3, "lock_level": "B", "issued_at": time.time(), **over}
    encoded = b64u(json.dumps(body).encode())
    return f"LBC1.{encoded}.{b64u(key.sign(encoded.encode()))}"


class LicenceForgeryTests(unittest.TestCase):
    machine = "LBC-PC-0000-0001"

    def state(self, token, machine=None, last_seen=0.0):
        return lockstate.evaluate(token, machine or self.machine, SIGNING_PUBLIC_HEX, time.time(), last_seen, TODAY)

    def test_only_a_licence_signed_by_the_owners_key_for_this_computer_is_believed(self):
        self.assertEqual(self.state(licence(SIGNING_KEY)).name, "ACTIVE")
        self.assertEqual(self.state(licence(Ed25519PrivateKey.generate())).name, "INVALID", "signed with someone else's key")
        real = licence(SIGNING_KEY, status="LOCKED")
        head, body, signature = real.split(".")
        changed = json.loads(base64.urlsafe_b64decode(body + "=="))
        changed["status"] = "ACTIVE"
        changed["expires_at"] = "2099-01-01"
        self.assertEqual(self.state(f"{head}.{b64u(json.dumps(changed).encode())}.{signature}").name, "INVALID", "editing the dates or the status breaks the signature")
        self.assertEqual(self.state(licence(SIGNING_KEY), machine="LBC-PC-0000-0002").name, "INVALID", "a licence for another computer does not work here")
        for junk in ("", "LBC1", "LBC1..", "LBC1.x.y", "LBC2." + real.split(".", 1)[1], real + "x", "not a token"):
            self.assertEqual(self.state(junk).name, "INVALID", junk)
        self.assertEqual(self.state(licence(SIGNING_KEY, expires_at=(TODAY - timedelta(days=10)).isoformat(), grace_days=3)).name, "LOCKED")

    def test_winding_the_clock_back_does_not_unlock(self):
        token = licence(SIGNING_KEY, expires_at=(TODAY - timedelta(days=10)).isoformat(), grace_days=0)
        self.assertEqual(lockstate.evaluate(token, self.machine, SIGNING_PUBLIC_HEX, time.time(), 0.0, TODAY).name, "LOCKED")
        earlier = TODAY - timedelta(days=60)                                   # someone sets the date back two months to look "paid"
        state = lockstate.evaluate(token, self.machine, SIGNING_PUBLIC_HEX, time.time() - 60 * 86400, time.time(), earlier)
        self.assertIn(state.name, ("WRONG_DATE", "LOCKED"))
        self.assertFalse(state.can["create"])


class IsolationTests(Base):
    @staticmethod
    def settle(pc, rounds=6):
        """Sync until nothing is waiting: an id the server cannot save is retried a few times and then refused."""
        for _ in range(rounds):
            try:
                pc.sync()
            except Exception:  # noqa: BLE001  (Offline: "some changes will be sent again in a moment")
                pass
            if not pc.engine.pending():
                return

    def setUp(self):
        self.tenant = f"I{int(time.time() * 1000) % 100000000}"
        status, _ = admin_call("POST", "tenants", {"id": self.tenant, "name": "Two branches", "max_active_branches": 2, "max_devices_per_branch": 4})
        self.assertEqual(status, 200)
        self.branch_a = admin_call("POST", "branches", {"tenant_id": self.tenant, "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        self.branch_b = admin_call("POST", "branches", {"tenant_id": self.tenant, "code": "MQ", "name": "Muqdisho"})[1]["branch_id"]
        self.owner_a = self.user(self.tenant, self.branch_a, "Owner A", "owner")
        self.owner_b = self.user(self.tenant, self.branch_b, "Owner B", "owner")
        self.a = self.pc(self.tenant, self.branch_a, user=self.owner_a)
        self.b = self.pc(self.tenant, self.branch_b, user=self.owner_b)
        for pc in (self.a, self.b):
            pc.sync()
        self.secret_customer = self.a.create_customer("Only branch A may see this")
        self.ship_a = self.a.create_shipment(self.secret_customer)
        self.a.add_package(self.ship_a, 1000)
        self.a.add_charge(self.ship_a, "freight", 50000)
        self.a.sync()

    def test_a_computer_of_another_branch_of_the_same_company_sees_nothing_of_this_branch(self):
        self.b.sync()
        self.assertEqual(self.b.count("shipments"), 0)
        self.assertNotIn("Only branch A may see this", json.dumps(self.b.rows("SELECT * FROM customers")))
        self.assertEqual(self.b.api.request("GET", f"/api/v1/row?table=shipments&id={self.ship_a}")["row"], None)
        self.assertEqual(self.b.api.request("GET", f"/api/v1/row?table=customers&id={self.secret_customer}")["row"], None)

    def test_it_cannot_change_them_either(self):
        attempts = [("shipment.update", "shipments", self.ship_a, {"carrier": "Hijack"}),
                    ("charge.add", "shipment_charges", "a0000000-0000-4000-8000-000000000001", {"shipment_id": self.ship_a, "kind": "freight", "amount_minor": 1, "currency": "KES"}),
                    ("payment.add", "payments", "a0000000-0000-4000-8000-000000000002", {"shipment_id": self.ship_a, "amount_minor": 100, "currency": "KES", "method": "cash"}),
                    ("event.add", "shipment_events", "a0000000-0000-4000-8000-000000000003", {"shipment_id": self.ship_a, "type": "RECEIVED", "note": ""}),
                    ("customer.upsert", "customers", self.secret_customer, {"name": "Renamed by the other branch"}),
                    ("delivery.confirm", "delivery_confirmations", "a0000000-0000-4000-8000-000000000004", {"shipment_id": self.ship_a, "receiver_name": "X", "delivered_on": date.today().isoformat(), "event_id": "a0000000-0000-4000-8000-000000000005"}),
                    ("shipment.lock", "shipments", self.ship_a, {"locked": True})]
        for op, table, row_id, data in attempts:
            self.b.raw_mutation(op, table, row_id, data, user=self.owner_b)
        self.settle(self.b)
        self.assertEqual(self.b.rows("SELECT count(*) AS n FROM outbox WHERE state = 'rejected'")[0]["n"], len(attempts))
        row = self.cloud.query(f"SELECT carrier, derived_status, row_rev FROM shipments WHERE id = '{self.ship_a}'")[0]
        self.assertEqual((row["carrier"], row["derived_status"]), ("", "CREATED"))
        self.assertEqual(self.cloud.query(f"SELECT name FROM customers WHERE id = '{self.secret_customer}'"), [{"name": "Only branch A may see this"}])
        self.assertEqual(self.cloud.query(f"SELECT count(*) AS n FROM payments WHERE shipment_id = '{self.ship_a}'")[0]["n"], 0)

    def test_a_person_of_one_branch_cannot_act_through_a_computer_of_another(self):
        self.b.raw_mutation("customer.upsert", "customers", "b0000000-0000-4000-8000-000000000001", {"name": "Created by A's owner on B's computer"}, user=self.owner_a)
        self.settle(self.b)
        rejected = self.b.rows("SELECT json_extract(result, '$.detail') AS why FROM outbox WHERE state = 'rejected'")
        self.assertTrue(rejected and "another branch" in rejected[0]["why"], rejected)

    def test_a_company_cannot_reach_another_company_at_all(self):
        other = "Z" + self.tenant[1:]
        admin_call("POST", "tenants", {"id": other, "name": "Someone else"})
        branch = admin_call("POST", "branches", {"tenant_id": other, "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        owner = self.user(other, branch, "Other owner", "owner")
        stranger = self.pc(other, branch, user=owner)
        stranger.sync()
        self.assertEqual(stranger.count("customers"), 0)
        stranger.raw_mutation("shipment.update", "shipments", self.ship_a, {"carrier": "Hijack"}, user=owner)
        stranger.raw_mutation("customer.upsert", "customers", self.secret_customer, {"name": "Taken over"}, user=owner)
        self.settle(stranger)
        self.assertEqual(stranger.rows("SELECT count(*) AS n FROM outbox WHERE state = 'rejected'")[0]["n"], 2)
        self.assertEqual(stranger.api.request("GET", f"/api/v1/row?table=shipments&id={self.ship_a}")["row"], None)
        self.assertEqual(admin_call("GET", "overview", token="a-guess-of-the-owner-token")[0], 401)


class InputLimitTests(Base):
    def setUp(self):
        self.tenant = f"N{int(time.time() * 1000) % 100000000}"
        self.branch = self.onboard(self.tenant)
        self.owner = self.user(self.tenant, self.branch, "Owner", "owner")
        self.pc = self.pc if False else Base.pc(self, self.tenant, self.branch, user=self.owner)
        self.pc.sync()

    def test_giant_and_broken_requests_get_a_clear_refusal_not_a_crash(self):
        from sync.http import Refused
        with self.assertRaises(Refused) as big:
            self.pc.api.request("POST", "/api/v1/push", {"mutations": [], "padding": "x" * 1_500_000})
        self.assertEqual(big.exception.status, 413)
        garbage = b'{"mutations": [oops'                                           # a properly signed request whose body is broken
        signed = urllib.request.Request(URL + "/api/v1/push", method="POST", data=garbage, headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/test",
                                        **self.pc.api.identity.headers("POST", "/api/v1/push", garbage, time.time())})
        try:
            urllib.request.urlopen(signed)
            broken = 200
        except urllib.error.HTTPError as error:
            broken = error.code
        self.assertEqual(broken, 400, "broken JSON is a clean 400, not a server crash")
        request = urllib.request.Request(URL + "/api/v1/view/login", method="POST", data=b"{not json", headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/test"})
        try:
            urllib.request.urlopen(request)
            status = 200
        except urllib.error.HTTPError as error:
            status = error.code
        self.assertEqual(status, 400)
        self.assertEqual(get("/api/v1/push", method="POST", body={"mutations": []})[0], 401)

    def test_over_long_text_is_refused_and_nothing_is_stored(self):
        self.pc.raw_mutation("customer.upsert", "customers", "c0000000-0000-4000-8000-000000000001", {"name": "N" * 6000}, user=self.owner)
        self.pc.raw_mutation("customer.upsert", "customers", "c0000000-0000-4000-8000-000000000002", {"name": "Fine", "notes": "y" * 5001}, user=self.owner)
        self.pc.raw_mutation("customer.upsert", "customers", "c0000000-0000-4000-8000-000000000003", {"name": "Normal length name"}, user=self.owner)
        report = self.pc.sync()
        self.assertEqual(len(report.rejected), 2)
        self.assertEqual([r["name"] for r in self.cloud.query(f"SELECT name FROM customers WHERE tenant_id = '{self.tenant}'")], ["Normal length name"])

    def test_a_quote_or_a_script_in_a_name_is_stored_as_plain_text_and_never_run(self):
        evil = "<script>alert(1)</script>'; DROP TABLE customers;--"
        self.pc.raw_mutation("customer.upsert", "customers", "c0000000-0000-4000-8000-000000000009", {"name": evil}, user=self.owner)
        self.pc.sync()
        self.assertEqual(self.cloud.query(f"SELECT name FROM customers WHERE tenant_id = '{self.tenant}'")[0]["name"], evil)
        self.assertEqual(self.cloud.query("SELECT count(*) AS n FROM customers")[0]["n"] >= 1, True, "the table is still there")


class RepositoryTests(unittest.TestCase):
    def tracked(self):
        return subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split()

    def test_no_keys_tokens_or_deploy_settings_are_in_the_repository(self):
        files = self.tracked()
        self.assertTrue(files, "git is available")
        bad_names = [f for f in files if re.search(r"(\.key|\.pem|\.lbckeys|owner_token|viewer_secret|wrangler\.deploy\.jsonc|\.env)$", f)]
        self.assertEqual(bad_names, [])
        patterns = [re.compile(p) for p in (r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"ADMIN_TOKEN_HASH\s*[:=]\s*['\"][0-9a-f]{40,}", r"(VIEWER_SECRET|LICENSE_KEY)\s*[:=]\s*['\"][A-Za-z0-9+/=_-]{20,}['\"]")]
        hits = []
        for name in files:
            if name.endswith((".ttf", ".png", ".ico", ".pdf", ".jsonl")) or "/_work/" in name or name.startswith(("node_modules/", ".venv/")):
                continue
            try:
                text = (ROOT / name).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for pattern in patterns:
                for found in pattern.finditer(text):
                    if "test" not in found.group(0).lower() and "not-for-production" not in found.group(0):       # the tests' own throw-away constants are named as such
                        hits.append((name, pattern.pattern[:30]))
        self.assertEqual(hits, [], "a secret-looking value is committed")
        ignore = (ROOT / ".gitignore").read_text()
        for needed in ("wrangler.deploy.jsonc", "*.key", ".env"):
            self.assertIn(needed, ignore)

    def test_the_pages_never_build_html_from_data(self):
        for name in ("viewer.html", "dashboard.html"):
            text = (ROOT / "cloud" / "src" / name).read_text(encoding="utf-8")
            for forbidden in ("innerHTML", "outerHTML", "document.write", "eval(", "insertAdjacentHTML", "new Function"):
                self.assertNotIn(forbidden, text, f"{name} uses {forbidden}")


if __name__ == "__main__":
    unittest.main()
