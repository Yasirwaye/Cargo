"""Owner dashboard, licence and lock on the PC, staff PINs across PCs, and the read-only phone viewer."""
import json
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path
import tempfile

from licensing import lockstate
from licensing.accounts import Accounts
from licensing.export import export_all
from licensing.service import LicenceService
from tests.cloud_fixture import SIGNING_PUBLIC_HEX, URL, Cloud, admin_call
from tests.helpers import Pc


def get(path, headers=None, method="GET", body=None):
    request = urllib.request.Request(URL + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/test", **(headers or {})})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def onboard(self, tenant, **limits):
        """A company set up the way the owner does it: only through the dashboard's API."""
        self.assertEqual(admin_call("POST", "tenants", {"id": tenant, "name": f"Company {tenant}", **limits})[0], 200)
        status, answer = admin_call("POST", "branches", {"tenant_id": tenant, "code": "NBO", "name": "Nairobi"})
        self.assertEqual(status, 200, answer)
        return answer["branch_id"]

    def user(self, tenant, branch, name, role):
        status, answer = admin_call("POST", "users", {"tenant_id": tenant, "branch_id": branch, "name": name, "role": role})
        self.assertEqual(status, 200, answer)
        return answer["user_id"]

    def pc(self, tenant, branch, user=None, label="Counter", clock=None, today=None):
        code = admin_call("POST", "enrolment-codes", {"tenant_id": tenant, "branch_id": branch, "label": label, "licence_expires_at": (date.today() + timedelta(days=30)).isoformat()})[1]["code"]
        pc = Pc(URL, tenant, user=user)
        pc.enroll(code)
        pc.licence = LicenceService(pc.db, pc.api, pc.device_id, clock=clock or time.time, today=today or date.today)
        pc.accounts = Accounts(pc.db, clock=clock or time.time)
        return pc


class OwnerTests(Base):
    def test_a_company_is_set_up_and_its_first_pc_works_using_only_the_dashboard(self):
        branch = self.onboard("O1")
        owner = self.user("O1", branch, "Amina Owner", "owner")
        pc = self.pc("O1", branch)
        pc.sync()
        self.assertEqual(pc.db.get_setting("licence_public_key"), SIGNING_PUBLIC_HEX, "the PC learns the licence key at enrolment")
        self.assertEqual([u["name"] for u in pc.accounts.users()], ["Amina Owner"])
        self.assertEqual(pc.accounts.sign_in(owner, "anything"), "must_change", "a new account has no PIN: signing in means choosing one")
        self.assertTrue(pc.licence.refresh())
        self.assertEqual(pc.licence.current().name, "ACTIVE")

    def test_the_second_branch_cannot_exist_until_the_owner_raises_the_limit(self):
        self.onboard("O2")
        status, answer = admin_call("POST", "branches", {"tenant_id": "O2", "code": "MQ", "name": "Second branch"})
        self.assertEqual(status, 403)
        self.assertIn("plan allows 1", answer["message"])
        self.assertEqual(admin_call("POST", "tenants/limits", {"tenant_id": "O2", "max_active_branches": 3})[0], 200)
        status, answer = admin_call("POST", "branches", {"tenant_id": "O2", "code": "MQ", "name": "Second branch"})
        self.assertEqual(status, 200)
        self.assertEqual(admin_call("POST", "branches", {"tenant_id": "O2", "code": "MQ", "name": "Again"})[0], 409, "a branch code is unique within the company")
        self.assertEqual(admin_call("POST", "branches", {"tenant_id": "O2", "code": "XX", "name": "Third"})[0], 200)
        self.assertEqual(admin_call("POST", "branches", {"tenant_id": "O2", "code": "YY", "name": "Fourth"})[0], 403, "the limit is 3")
        self.assertEqual(admin_call("POST", "branches", {"tenant_id": "O2", "code": "1", "name": "Bad code"})[0], 400)

    def test_only_the_owner_can_use_the_dashboard_api(self):
        self.assertEqual(admin_call("GET", "overview", token="wrong")[0], 401)
        self.assertEqual(admin_call("GET", "overview", token="")[0], 401)
        self.assertEqual(get("/admin/api/overview")[0], 401)
        status, page = None, urllib.request.urlopen(URL + "/admin").read().decode()
        self.assertIn("Labuuh Cargo owner console", page)
        self.assertNotIn("test-owner-token", page, "the token must never be in the page")

    def test_an_enrolment_code_is_shown_once_and_only_its_hash_is_kept(self):
        branch = self.onboard("O3")
        code = admin_call("POST", "enrolment-codes", {"tenant_id": "O3", "branch_id": branch})[1]["code"]
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        stored = json.dumps(self.cloud.query("SELECT * FROM enrolment_codes"))
        self.assertNotIn(code, stored)

    def test_export_is_complete_and_never_contains_pin_verifiers_and_the_audit_log_records_owner_actions(self):
        branch = self.onboard("O4")
        owner = self.user("O4", branch, "Owner", "owner")
        pc = self.pc("O4", branch, user=owner)
        pc.accounts.set_pin(owner, owner, "7391")
        pc.engine.ensure_numbers(2026)
        pc.create_shipment(pc.create_customer("Exported customer"))
        pc.sync()
        status, data = admin_call("GET", "export?tenant_id=O4")
        self.assertEqual(status, 200)
        self.assertEqual((len(data["customers"]), len(data["shipments"])), (1, 1))
        self.assertNotIn("pin_hash", json.dumps(data["users"]))
        actions = [a["action"] for a in admin_call("GET", "audit?tenant_id=O4")[1]["audit"]]
        self.assertTrue({"tenant.create", "branch.create", "user.create", "enrolment.code"} <= set(actions))


class LicenceTests(Base):
    def test_extend_expire_lock_unlock_and_level_all_reach_the_pc(self):
        branch = self.onboard("L1")
        self.user("L1", branch, "Owner", "owner")
        pc = self.pc("L1", branch)
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "ACTIVE")
        change = lambda **body: admin_call("POST", "license", {"tenant_id": "L1", "device_id": pc.device_id, **body})  # noqa: E731
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        change(expires_at=yesterday)                                      # payment missed
        pc.licence.refresh()
        state = pc.licence.current()
        self.assertEqual((state.name, state.can["create"], state.can["view"], state.can["export"]), ("LOCKED", False, False, True), "level B: export only")
        change(lock_level="A")
        pc.licence.refresh()
        state = pc.licence.current()
        self.assertEqual((state.can["create"], state.can["view"], state.can["export"]), (False, True, True), "level A: read only")
        change(grace_days=3)
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "GRACE")
        change(extend_days=30)                                            # payment received: extends from today
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "ACTIVE")
        change(status="LOCKED")
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "LOCKED")
        change(status="ACTIVE")
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "ACTIVE")

    def test_the_lock_is_decided_on_the_pc_with_no_internet(self):
        branch = self.onboard("L2")
        self.user("L2", branch, "Owner", "owner")
        pc = self.pc("L2", branch)
        pc.licence.refresh()
        in_40_days = lambda: date.today() + timedelta(days=40)  # noqa: E731   the licence is for 30 days
        pc.licence.today = in_40_days
        pc.licence.clock = lambda: time.time() + 40 * 86400
        self.assertEqual(pc.licence.current().name, "LOCKED", "expired by the calendar, no server needed")
        pc.licence.clock = lambda: time.time() - 3 * 86400                 # someone winds the clock back to before the expiry
        pc.licence.today = lambda: date.today() - timedelta(days=3)
        state = pc.licence.current()
        self.assertEqual((state.name, state.can["create"], state.can["export"]), ("WRONG_DATE", False, True))

    def test_an_older_licence_never_replaces_a_newer_one_and_a_forged_one_is_refused(self):
        branch = self.onboard("L3")
        self.user("L3", branch, "Owner", "owner")
        pc = self.pc("L3", branch)
        self.assertTrue(pc.licence.refresh())
        saved = pc.db.get_setting("licence_token")
        pc.db.set_setting("licence_issued_at", time.time() + 1000)         # pretend we already hold a much newer one
        self.assertFalse(pc.licence.refresh())
        self.assertEqual(pc.db.get_setting("licence_token"), saved)
        other = LicenceService(pc.db, pc.api, pc.device_id, public_key_hex="00" * 32)   # the wrong public key: every signature fails
        self.assertEqual(other.current().name, "INVALID")

    def test_a_locked_pc_can_still_export_all_its_data(self):
        branch = self.onboard("L4")
        owner = self.user("L4", branch, "Owner", "owner")
        pc = self.pc("L4", branch, user=owner)
        pc.accounts.set_pin(owner, owner, "7391")
        pc.engine.ensure_numbers(2026)
        sid = pc.create_shipment(pc.create_customer("Amina Hassan"))
        pc.add_payment(sid, 100_000)
        pc.sync()
        admin_call("POST", "license", {"tenant_id": "L4", "device_id": pc.device_id, "expires_at": "2020-01-01"})
        pc.licence.refresh()
        self.assertEqual(pc.licence.current().name, "LOCKED")
        folder = Path(tempfile.mkdtemp())
        counts = export_all(pc.db, folder)
        self.assertEqual((counts["customers"], counts["shipments"], counts["payments"]), (1, 1, 1))
        self.assertIn("Amina Hassan", (folder / "customers.csv").read_text(encoding="utf-8-sig"))
        self.assertNotIn("pin_hash", (folder / "users.csv").read_text(encoding="utf-8-sig"))


class StaffPinTests(Base):
    def test_pin_life_cycle_across_pcs_and_the_dashboard_reset(self):
        branch = self.onboard("P1")
        owner, manager, counter = (self.user("P1", branch, n, r) for n, r in (("Owner", "owner"), ("Mgr", "manager"), ("Counter", "counter")))
        now = [1_000_000.0]
        a = self.pc("P1", branch, clock=lambda: now[0])
        b = self.pc("P1", branch, clock=lambda: now[0])
        a.sync()
        b.sync()
        # the owner chooses a first PIN on PC A; it reaches PC B
        self.assertEqual(a.accounts.sign_in(owner, ""), "must_change")
        with self.assertRaises(ValueError):
            a.accounts.set_pin(owner, owner, "1234")                       # too easy
        a.accounts.set_pin(owner, owner, "7391")
        a.sync()
        b.sync()
        self.assertEqual(b.accounts.sign_in(owner, "7391"), "ok", "works on the other PC, which may be offline")
        self.assertEqual(b.accounts.sign_in(owner, "0000"), "wrong")        # wrong try 1
        # the lockout ladder
        self.assertEqual(b.accounts.sign_in(owner, "1111"), "wrong")        # wrong try 2
        self.assertEqual(b.accounts.sign_in(owner, "2222"), "wrong")        # wrong try 3: now locked for 30 seconds
        self.assertEqual(b.accounts.sign_in(owner, "7391"), "locked", "even the right PIN is refused during a lockout")
        self.assertEqual(b.accounts.lockout_remaining(owner), 30)
        now[0] += 31
        self.assertEqual(b.accounts.sign_in(owner, "7391"), "ok")
        # a manager gives the counter a temporary PIN; the counter must change it
        manager_pc = self.pc("P1", branch, clock=lambda: now[0])
        manager_pc.sync()
        manager_pc.accounts.set_pin(manager, manager, "8264")
        temporary = manager_pc.accounts.reset_for(manager, counter)
        manager_pc.sync()
        a.sync()
        self.assertEqual(a.accounts.sign_in(counter, temporary), "must_change")
        a.accounts.set_pin(counter, counter, "5827")
        a.sync()
        self.assertEqual(a.accounts.sign_in(counter, "5827"), "ok")
        self.assertEqual(a.accounts.sign_in(counter, temporary), "wrong")
        # a counter cannot reset anyone else's PIN, and a manager cannot reset an owner's
        a.accounts.reset_for(counter, manager)
        report = a.sync()
        self.assertEqual(len(report.rejected), 1)
        manager_pc.accounts.reset_for(manager, owner)
        self.assertEqual(len(manager_pc.sync().rejected), 1)
        # the owner forgets the PIN: Reset PIN on the dashboard reaches every PC
        self.assertEqual(admin_call("POST", "reset-pin", {"tenant_id": "P1", "user_id": owner})[0], 200)
        a.sync()
        b.sync()
        for pc in (a, b):
            self.assertEqual(pc.accounts.sign_in(owner, "7391"), "must_change")
        a.accounts.set_pin(owner, owner, "4826")
        a.sync()
        b.sync()
        self.assertEqual(b.accounts.sign_in(owner, "4826"), "ok")
        stored = self.cloud.query("SELECT * FROM users")
        self.assertFalse(any(value in ("7391", "4826") for row in stored for value in row.values()), "a PIN is never stored readably (only a salted hash: a hash may contain the digits by chance)")

    def test_the_lockout_survives_closing_the_app(self):
        branch = self.onboard("P2")
        owner = self.user("P2", branch, "Owner", "owner")
        now = [5_000_000.0]
        pc = self.pc("P2", branch, clock=lambda: now[0])
        pc.sync()
        pc.accounts.set_pin(owner, owner, "7391")
        for wrong in ("1111", "2222", "3333"):
            pc.accounts.sign_in(owner, wrong)
        reopened = Accounts(pc.db, clock=lambda: now[0])                    # the app is closed and opened again
        self.assertEqual(reopened.sign_in(owner, "7391"), "locked")


class ViewerTests(Base):
    def test_the_phone_viewer_reads_per_currency_and_can_never_write(self):
        branch = self.onboard("V1")
        owner = self.user("V1", branch, "Owner", "owner")
        pc = self.pc("V1", branch, user=owner)
        pc.accounts.set_pin(owner, owner, "7391")
        pc.engine.ensure_numbers(2026)
        kes = pc.create_shipment(pc.create_customer("Amina Hassan", "0700111222"), currency="KES")
        usd = pc.create_shipment(pc.create_customer("John Otieno"), currency="USD")
        pc.add_charge(kes, "freight", 150_000)
        pc.add_charge(kes, "discount", -10_000)
        pc.add_payment(kes, 100_000, "KES", "mpesa")
        pc.add_payment(kes, 500, "USD", "cash", rate_to_shipment_ccy="129.5", amount_in_shipment_ccy_minor=64_750)
        pc.add_charge(usd, "freight", 20_000, "USD")
        pc.add_payment(usd, 5_000, "USD")
        pc.sync()
        self.assertEqual(admin_call("POST", "viewers", {"tenant_id": "V1", "branch_id": branch, "id": "boss", "name": "Boss", "pin": "482913"})[0], 200)
        self.assertEqual(get("/api/v1/view/login", method="POST", body={"viewer_id": "boss", "pin": "000000"})[0], 401)
        token = get("/api/v1/view/login", method="POST", body={"viewer_id": "boss", "pin": "482913"})[1]["token"]
        auth = {"Authorization": "Bearer " + token}
        status, found = get("/api/v1/view/shipments?q=Amina", auth)
        self.assertEqual((status, [s["customer"] for s in found["shipments"]]), (200, ["Amina Hassan"]))
        detail = get(f"/api/v1/view/shipment?id={kes}", auth)[1]
        self.assertEqual(detail["totals"], {"currency": "KES", "billed_minor": 140_000, "paid_minor": 164_750, "balance_minor": -24_750})
        self.assertEqual([e["type"] for e in detail["events"]], ["CREATED"])
        today = get("/api/v1/view/today", auth)[1]
        self.assertEqual(today["shipments_created"], 2)
        by = {(r["currency"], r["method"]): r["total_minor"] for r in today["payments_by_currency"]}
        self.assertEqual(by, {("KES", "mpesa"): 100_000, ("USD", "cash"): 5_500}, "KES and USD are never added together")
        self.assertEqual(len(get("/api/v1/view/health", auth)[1]["devices"]), 1)
        # every way to write is refused, with the viewer's token and with a real PC's id
        for method, path in (("POST", "/api/v1/view/shipments"), ("PUT", "/api/v1/view/shipments"), ("DELETE", "/api/v1/view/shipment"), ("PATCH", "/api/v1/view/today")):
            self.assertEqual(get(path, auth, method=method, body={"x": 1})[0], 405, f"{method} {path}")
        for path in ("/api/v1/push", "/api/v1/blocks"):
            self.assertEqual(get(path, {**auth, "X-Device-Id": pc.device_id}, method="POST", body={"mutations": []})[0], 401, path)
        self.assertEqual(admin_call("GET", "overview", token=token)[0], 401, "a viewer token is not an owner token")
        self.assertEqual(len(self.cloud.query("SELECT * FROM customers WHERE tenant_id = 'V1'")), 2, "nothing was written")
        # five wrong PINs lock the viewer; switching it off cuts a live session at once
        for _ in range(5):
            get("/api/v1/view/login", method="POST", body={"viewer_id": "boss", "pin": "999999"})
        self.assertEqual(get("/api/v1/view/login", method="POST", body={"viewer_id": "boss", "pin": "482913"})[0], 429)
        admin_call("POST", "viewers", {"tenant_id": "V1", "branch_id": branch, "id": "second", "name": "Second", "pin": "135790"})
        second = {"Authorization": "Bearer " + get("/api/v1/view/login", method="POST", body={"viewer_id": "second", "pin": "135790"})[1]["token"]}
        self.assertEqual(get("/api/v1/view/today", second)[0], 200)
        admin_call("POST", "viewers/status", {"tenant_id": "V1", "id": "second", "status": "DISABLED"})
        self.assertEqual(get("/api/v1/view/today", second)[0], 401)

    def test_a_viewer_sees_only_its_own_branch(self):
        self.onboard("V2", max_active_branches=2)
        branch_a = admin_call("GET", "overview")[1]["branches"]
        a_id = [b["id"] for b in branch_a if b["tenant_id"] == "V2"][0]
        b_id = admin_call("POST", "branches", {"tenant_id": "V2", "code": "MQ", "name": "Second"})[1]["branch_id"]
        owner = self.user("V2", a_id, "Owner", "owner")
        pc = self.pc("V2", a_id, user=owner)
        pc.accounts.set_pin(owner, owner, "7391")
        pc.engine.ensure_numbers(2026)
        pc.create_shipment(pc.create_customer("Only in Nairobi"))
        pc.sync()
        admin_call("POST", "viewers", {"tenant_id": "V2", "branch_id": b_id, "id": "other", "name": "Other", "pin": "246810"})
        token = get("/api/v1/view/login", method="POST", body={"viewer_id": "other", "pin": "246810"})[1]["token"]
        self.assertEqual(get("/api/v1/view/shipments?q=", {"Authorization": "Bearer " + token})[1]["shipments"], [])


if __name__ == "__main__":
    unittest.main()


class RescueTests(Base):
    def test_unsent_work_of_a_dying_pc_reaches_the_server_exactly_once_via_a_replacement_pc(self):
        from sync import rescue
        branch = self.onboard("R1")
        owner = self.user("R1", branch, "Owner", "owner")
        old = self.pc("R1", branch, user=owner)
        old.sync()
        old.engine.ensure_numbers(2026)
        sid = old.create_shipment(old.create_customer("Amina Hassan"))
        old.add_package(sid, 2500)
        old.add_payment(sid, 150_000)
        self.assertEqual(old.engine.pending(), 4)
        path = Path(tempfile.mkdtemp()) / "unsent.lbcrescue"
        self.assertEqual(rescue.export_unsynced(old.db, path, "correct horse battery"), 4)
        self.assertNotIn(b"Amina", path.read_bytes(), "the file must not hold readable customer data")
        admin_call("POST", "devices/revoke", {"tenant_id": "R1", "device_id": old.device_id})          # the dead PC is switched off
        new = self.pc("R1", branch, user=owner)
        new.sync()
        for bad, expect in (("wrong passphrase!", "Wrong passphrase"), ("short", "at least 8")):
            with self.assertRaises(ValueError) as caught:
                rescue.import_unsynced(new.db, path, bad)
            self.assertIn(expect, str(caught.exception))
        self.assertEqual(rescue.import_unsynced(new.db, path, "correct horse battery"), 4)
        self.assertEqual(rescue.import_unsynced(new.db, path, "correct horse battery"), 0, "loading twice adds nothing")
        report = new.sync()
        self.assertEqual(report.rejected, [], "the replacement PC may use the numbers of the switched-off one")
        self.assertEqual([self.cloud.query(f"SELECT count(*) AS n FROM {t} WHERE tenant_id = 'R1'")[0]["n"] for t in ("customers", "shipments", "shipment_packages", "payments")], [1, 1, 1, 1])
        self.assertEqual(new.count("shipments"), 1, "and the replacement PC now holds the shipment")

    def test_a_rescue_file_from_another_company_is_refused(self):
        from sync import rescue
        a_branch, b_branch = self.onboard("R2"), self.onboard("R3")
        a, b = self.pc("R2", a_branch), self.pc("R3", b_branch)
        a.sync()
        b.sync()
        path = Path(tempfile.mkdtemp()) / "x.lbcrescue"
        rescue.export_unsynced(a.db, path, "passphrase-123")
        with self.assertRaises(ValueError) as caught:
            rescue.import_unsynced(b.db, path, "passphrase-123")
        self.assertIn("different company", str(caught.exception))
        (path.parent / "junk").write_bytes(b"not a rescue file")
        with self.assertRaises(ValueError):
            rescue.import_unsynced(b.db, path.parent / "junk", "passphrase-123")
