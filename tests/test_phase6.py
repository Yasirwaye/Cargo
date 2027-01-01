"""Phase 6: the phone viewer (read only, licence and feature aware), viewer accounts made from the app, the completed owner dashboard, signed releases and the minimum version."""
import base64
import hashlib
import hmac
import io
import json
import re
import subprocess
import tempfile
import time
import unittest
import urllib.request
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from database.queries import customers, manifests, operations, payments, shipments
from sync import remote, updater
from sync.cycle import CycleResult, describe
from sync.http import Refused
from tests.cloud_fixture import ROOT, SIGNING_KEY, URL, admin_call
from tests.test_owner_licence_viewer import Base, get
from tools import release as release_tool

YEAR = 2026
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan", "city": "Mogadishu", "country": "Somalia"}
PACKAGE = {"weight_g": 2500, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}
VIEWER_SECRET = "test-viewer-secret-not-for-production"


def login(viewer: str, pin: str):
    status, body = get("/api/v1/view/login", method="POST", body={"viewer_id": viewer, "pin": pin})
    return status, body


def bearer(token: str) -> dict:
    return {"Authorization": "Bearer " + token}


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


class PhoneViewerTests(Base):
    def company(self, tenant):
        branch = self.onboard(tenant)
        owner = self.user(tenant, branch, "Owner", "owner")
        pc = self.pc(tenant, branch, user=owner)
        pc.sync()
        return branch, owner, pc

    def viewer(self, tenant, branch, name="boss", pin="482913"):
        self.assertEqual(admin_call("POST", "viewers", {"tenant_id": tenant, "branch_id": branch, "id": name, "name": name.title(), "pin": pin})[0], 200)
        return bearer(login(name, pin)[1]["token"])

    def test_the_phone_pages_show_status_balances_timeline_custody_and_when_they_were_updated(self):
        branch, owner, pc = self.company("W1")
        cid = customers.create_customer(pc.db, owner, "Ali Mohamed", "0700 111 222")
        made = lambda cur, charge: shipments.create_shipment(pc.db, owner, cid, RECIPIENT, [PACKAGE], [{"kind": "freight", "amount_minor": charge}], cur, year=YEAR, carrier="DHL", tracking_no="T1")["id"]  # noqa: E731
        kes, usd, delivered = made("KES", 100000), made("USD", 20000), made("KES", 50000)
        payments.record_payment(pc.db, owner, kes, 30000, "KES", "mpesa", year=YEAR)
        for sid in (kes, usd, delivered):
            for step in ("RECEIVED", "PACKED"):
                shipments.add_event(pc.db, owner, sid, step)
        man = manifests.create(pc.db, owner, "DHL", year=YEAR)
        manifests.add_shipment(pc.db, owner, man["id"], delivered)
        manifests.seal(pc.db, owner, man["id"])
        manifests.dispatch(pc.db, owner, man["id"], "Courier Joe", "ID 77", packages_counted=1)
        operations.confirm_delivery(pc.db, owner, delivered, "Amina Hassan", date.today().isoformat(), "signed")
        pc.sync()
        auth = self.viewer("W1", branch)
        overview = get("/api/v1/view/overview", auth)[1]
        self.assertEqual({o["currency"]: (o["shipments"], o["owed_minor"]) for o in overview["owed_by_currency"]}, {"KES": (2, 120000), "USD": (1, 20000)}, "owed is per currency and KES and USD are never added")
        self.assertEqual({s["status"]: s["n"] for s in overview["status_counts"]}, {"PACKED": 2, "DELIVERED": 1})
        self.assertEqual(overview["shipments_created"], 3)
        self.assertTrue(overview["as_of"].endswith("Z") and overview["licence"]["locked"] is False)
        self.assertEqual([s["id"] for s in get("/api/v1/view/shipments?status=DELIVERED", auth)[1]["shipments"]], [delivered])
        self.assertEqual(len(get("/api/v1/view/shipments?status=PACKED", auth)[1]["shipments"]), 2)
        balances = get("/api/v1/view/balances", auth)[1]["balances"]
        self.assertEqual(sorted((b["currency"], b["owed_minor"]) for b in balances), [("KES", 50000), ("KES", 70000), ("USD", 20000)])
        self.assertEqual([b["currency"] for b in balances], ["KES", "KES", "USD"], "grouped by currency")
        detail = get(f"/api/v1/view/shipment?id={delivered}", auth)[1]
        self.assertTrue({"MANIFESTED", "HANDED_TO_CARRIER", "DELIVERED"} <= {e["type"] for e in detail["events"]})
        self.assertTrue(all(e["who"] for e in detail["events"] if e["type"] in ("RECEIVED", "PACKED")), "every step says who did it")
        self.assertEqual((detail["manifests"][0]["handed_to_name"], detail["manifests"][0]["packages_counted"], detail["delivery"]["receiver_name"]), ("Courier Joe", 1, "Amina Hassan"))
        self.assertTrue(detail["shipment"]["locked"])
        self.assertEqual(detail["totals"], {"currency": "KES", "billed_minor": 50000, "paid_minor": 0, "balance_minor": 50000})
        self.assertEqual(get(f"/api/v1/view/shipment?id=nonsense", auth)[0], 404)
        self.assertEqual(get("/api/v1/view/refresh", auth)[0], 200)

    def test_every_way_of_writing_is_refused_for_a_viewer_and_nothing_changes(self):
        branch, owner, pc = self.company("W2")
        pc.create_customer("Untouched")
        pc.sync()
        auth = self.viewer("W2", branch)
        before = {t: self.cloud.query(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in ("customers", "viewers", "tenants", "devices", "users", "releases", "enrolment_codes")}
        routes = ["/api/v1/push", "/api/v1/blocks", "/api/v1/enroll", "/api/v1/license", "/api/v1/viewers", "/api/v1/viewers/status", "/api/v1/pull", "/api/v1/devices", "/api/v1/audit",
                  "/api/v1/view/overview", "/api/v1/view/shipments", "/api/v1/view/shipment", "/api/v1/view/balances", "/api/v1/view/today", "/api/v1/view/health", "/api/v1/view/refresh",
                  "/admin/api/tenants", "/admin/api/viewers", "/admin/api/viewers/status", "/admin/api/releases", "/admin/api/releases/minimum", "/admin/api/license/company", "/admin/api/tenants/features",
                  "/admin/api/users", "/admin/api/reset-pin", "/admin/api/backup", "/admin/api/overview", "/admin/api/export"]
        for path in routes:
            for method in ("POST", "PUT", "DELETE", "PATCH"):
                status, _ = get(path, auth, method=method, body={"tenant_id": "W2", "id": "x", "name": "x", "pin": "482913", "token": "x", "version": "9.9.9", "user_id": owner})
                if path.startswith("/api/v1/view/") and path != "/api/v1/view/login":
                    self.assertEqual(status, 405, f"{method} {path}")
                else:
                    self.assertIn(status, (400, 401, 403, 404, 405), f"{method} {path} gave {status}")
            if path.startswith("/admin/") or path in ("/api/v1/license", "/api/v1/pull", "/api/v1/devices", "/api/v1/audit", "/api/v1/viewers"):
                self.assertIn(get(path, auth)[0], (401, 403, 404, 405), f"GET {path}")
        after = {t: self.cloud.query(f"SELECT count(*) AS n FROM {t}")[0]["n"] for t in before}
        self.assertEqual(before, after, "a viewer token changed nothing")

    def test_expired_forged_and_switched_off_tokens_are_refused(self):
        branch, _, _ = self.company("W3")
        self.viewer("W3", branch, "watch")
        def forge(viewer, exp, secret=VIEWER_SECRET, scope="view"):
            body = b64u(json.dumps({"scope": scope, "viewer": viewer, "exp": exp}).encode())
            return f"LBV1.{body}.{b64u(hmac.new(secret.encode(), body.encode(), hashlib.sha256).digest())}"
        self.assertEqual(get("/api/v1/view/overview", bearer(forge("watch", time.time() + 600)))[0], 200, "the forging helper matches the server (so the refusals below are real)")
        self.assertEqual(get("/api/v1/view/overview", bearer(forge("watch", time.time() - 5)))[0], 401)
        self.assertEqual(get("/api/v1/view/overview", bearer(forge("watch", time.time() + 600, secret="guess")))[0], 401)
        self.assertEqual(get("/api/v1/view/overview", bearer(forge("watch", time.time() + 600, scope="admin")))[0], 401)
        self.assertEqual(get("/api/v1/view/overview", bearer(forge("nobody", time.time() + 600)))[0], 401)
        self.assertEqual(get("/api/v1/view/overview")[0], 401)
        good = login("watch", "482913")[1]["token"]
        token_body = json.loads(base64.urlsafe_b64decode(good.split(".")[1] + "=="))
        self.assertLessEqual(token_body["exp"] - time.time(), 900.5, "a viewer token lives at most 15 minutes")

    def test_a_locked_company_shows_on_the_phone_and_in_the_app_and_unlocking_reverses_it(self):
        branch, owner, pc = self.company("W4")
        auth = self.viewer("W4", branch)
        self.assertTrue(pc.licence.refresh())
        self.assertTrue(pc.licence.current().can["create"])
        self.assertEqual(admin_call("POST", "license/company", {"tenant_id": "W4", "status": "LOCKED", "lock_level": "A"})[1], {"computers": 1})
        locked = get("/api/v1/view/overview", auth)
        self.assertEqual((locked[0], locked[1]["licence"]["locked"], locked[1]["licence"]["level"]), (200, True, "A"), "level A: the phone still looks, with a banner")
        self.assertIn("locked", locked[1]["licence"]["message"])
        pc.licence.refresh()
        self.assertEqual((pc.licence.current().name, pc.licence.current().can["create"], pc.licence.current().can["view"]), ("LOCKED", False, True))
        admin_call("POST", "license/company", {"tenant_id": "W4", "lock_level": "B"})
        blocked = get("/api/v1/view/overview", auth)
        self.assertEqual((blocked[0], blocked[1]["locked"]), (403, True), "level B: nothing is shown")
        pc.licence.refresh()
        self.assertFalse(pc.licence.current().can["view"])
        admin_call("POST", "license/company", {"tenant_id": "W4", "status": "ACTIVE", "extend_days": 30})
        self.assertEqual(get("/api/v1/view/overview", auth)[1]["licence"]["locked"], False)
        pc.licence.refresh()
        self.assertTrue(pc.licence.current().can["create"])
        overdue = (date.today() - timedelta(days=5)).isoformat()                      # not locked by hand but not paid: grace runs out
        admin_call("POST", "license/company", {"tenant_id": "W4", "expires_at": overdue, "grace_days": 0, "lock_level": "A"})
        self.assertTrue(get("/api/v1/view/overview", auth)[1]["licence"]["locked"])
        admin_call("POST", "tenants/limits", {"tenant_id": "W4", "max_active_branches": 1})
        self.assertEqual(admin_call("POST", "license/company", {"tenant_id": "nobody", "status": "LOCKED"})[0], 404)

    def test_switching_the_viewer_feature_off_cuts_the_phone_and_switching_reports_off_reaches_the_pc(self):
        branch, owner, pc = self.company("W5")
        auth = self.viewer("W5", branch)
        self.assertEqual(admin_call("POST", "tenants/features", {"tenant_id": "W5", "features": {"viewer": False, "reports": False, "nonsense": False, "viewer2": "yes"}})[1]["features"], {"viewer": False, "reports": False})
        status, body = get("/api/v1/view/overview", auth)
        self.assertEqual((status, body.get("switched_off")), (403, True))
        self.assertEqual(login("boss", "482913")[0], 200, "signing in is still possible, but nothing is shown")
        pc.licence.refresh()
        self.assertEqual(pc.licence.features(), {"viewer": False, "reports": False})
        with self.assertRaises(Refused) as refused:
            remote.create_viewer(pc.api, owner, "Late Viewer", "482913")
        self.assertEqual(refused.exception.status, 403)
        admin_call("POST", "tenants/features", {"tenant_id": "W5", "features": {"viewer": True, "reports": True}})
        self.assertEqual(get("/api/v1/view/overview", auth)[0], 200)

    def test_an_owner_or_manager_makes_viewers_from_the_app_and_nobody_else_can(self):
        branch, owner, pc = self.company("W6")
        manager = self.user("W6", branch, "Manager", "manager")
        counter = self.user("W6", branch, "Counter", "counter")
        pc.sync()
        made = remote.create_viewer(pc.api, manager, "Fatuma Noor", "482913")
        self.assertRegex(made["id"], r"^fatumanoor\d{3}$")
        self.assertEqual(login(made["id"], "482913")[0], 200)
        other = remote.create_viewer(pc.api, owner, "Fatuma Noor", "135790")
        self.assertNotEqual(other["id"], made["id"])
        with self.assertRaises(Refused) as refused:
            remote.create_viewer(pc.api, counter, "Sneaky", "482913")
        self.assertEqual(refused.exception.status, 403)
        for weak in ("123456", "111111", "654321", "12ab56", "4829"):
            with self.assertRaises(Refused) as refused:
                remote.create_viewer(pc.api, owner, "Weak", weak)
            self.assertEqual(refused.exception.status, 400, weak)
        self.assertEqual({v["id"] for v in remote.viewers(pc.api, owner)}, {made["id"], other["id"]})
        with self.assertRaises(Refused):
            remote.viewers(pc.api, counter)
        live = bearer(login(made["id"], "482913")[1]["token"])
        remote.set_viewer_status(pc.api, manager, made["id"], False)
        self.assertEqual(get("/api/v1/view/overview", live)[0], 401, "switched off means cut off at the next request")
        self.assertEqual(login(made["id"], "482913")[0], 401)
        remote.set_viewer_status(pc.api, manager, made["id"], True)
        self.assertEqual(login(made["id"], "482913")[0], 200)
        actions = [a["action"] for a in remote.activity(pc.api, "viewer.")]
        self.assertEqual(sorted(set(actions)), ["viewer.create", "viewer.status"])
        self.assertNotIn("482913", json.dumps(self.cloud.query("SELECT * FROM viewers")), "a viewer PIN is never stored readably")

    def test_the_pages_are_served_safely_and_their_scripts_are_valid(self):
        request = urllib.request.Request(URL + "/view", headers={"User-Agent": "LabuuhCargo/test"})
        with urllib.request.urlopen(request) as reply:
            page, headers = reply.read().decode(), reply.headers
        self.assertIn("default-src 'none'", headers["content-security-policy"])
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertIn("Read-only view", page)
        self.assertEqual(re.findall(r'method:"(\w+)"', page), ["POST"], "the only request the phone page ever sends that is not a read is signing in")
        for source in (ROOT / "cloud" / "src" / "viewer.html", ROOT / "cloud" / "src" / "dashboard.html"):
            for n, script in enumerate(re.findall(r"<script>(.*?)</script>", source.read_text(encoding="utf-8"), re.S)):
                file = Path(tempfile.mkdtemp()) / f"{source.stem}{n}.js"
                file.write_text(script, encoding="utf-8")
                result = subprocess.run(["node", "--check", str(file)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, f"{source.name} script {n}: {result.stderr[:300]}")


class PhonePageTests(unittest.TestCase):
    def test_every_tab_of_the_phone_page_runs_against_canned_answers_and_only_ever_reads(self):
        result = subprocess.run(["node", str(ROOT / "tests" / "js" / "viewer_page_smoke.js"), str(ROOT / "cloud" / "src" / "viewer.html")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertIn("all reads except sign-in", result.stdout)


class OwnerPlatformTests(Base):
    def test_backup_pages_cover_every_table_completely_and_the_pin_reset_log_filters(self):
        branch = self.onboard("X1")
        owner = self.user("X1", branch, "Owner", "owner")
        pc = self.pc("X1", branch, user=owner)
        pc.sync()
        self.assertEqual(admin_call("POST", "reset-pin", {"tenant_id": "X1", "user_id": owner})[0], 200)
        tables = admin_call("GET", "backup")[1]["tables"]
        for needed in ("tenants", "shipments", "users", "change_log", "releases", "platform_settings", "audit_log", "day_closings"):
            self.assertIn(needed, tables)
        self.assertFalse([t for t in tables if t.startswith("_") or t.startswith("sqlite") or t.startswith("d1_")])
        for table in tables:
            rows, after = [], 0
            while True:
                status, page = admin_call("GET", f"backup?table={table}&after={after}")
                self.assertEqual(status, 200, table)
                rows += page["rows"]
                if page["next"] is None:
                    break
                after = page["next"]
            self.assertEqual(len(rows), self.cloud.query(f"SELECT count(*) AS n FROM {table}")[0]["n"], table)
        self.assertEqual(admin_call("GET", "backup?table=users;drop")[0], 400)
        log = admin_call("GET", "audit?tenant_id=X1&action=pin.")[1]["audit"]
        self.assertTrue(log and all(a["action"].startswith("pin.") for a in log))
        self.assertEqual(admin_call("GET", "backup", token="wrong")[0], 401)

    def test_a_company_wide_change_reaches_every_computer_and_the_trial_end_can_be_extended(self):
        branch = self.onboard("X2", max_devices_per_branch=5)
        owner = self.user("X2", branch, "Owner", "owner")
        a, b = self.pc("X2", branch, user=owner), self.pc("X2", branch, user=owner)
        for pc in (a, b):
            pc.sync()
            pc.licence.refresh()
        soon = (date.today() + timedelta(days=2)).isoformat()
        admin_call("POST", "license/company", {"tenant_id": "X2", "expires_at": soon, "grace_days": 3})
        for pc in (a, b):
            pc.licence.refresh()
            self.assertEqual(pc.licence.current().name, "DUE_SOON")
        admin_call("POST", "license/company", {"tenant_id": "X2", "extend_days": 30})
        rows = self.cloud.query("SELECT l.expires_at FROM licenses l JOIN devices d ON d.device_id = l.device_id WHERE d.tenant_id = 'X2'")
        self.assertEqual({r["expires_at"] for r in rows}, {(date.today() + timedelta(days=32)).isoformat()})
        for pc in (a, b):
            pc.licence.refresh()
            self.assertEqual(pc.licence.current().name, "ACTIVE")
        overview = admin_call("GET", "overview")[1]
        self.assertTrue(all("features" in t and "note" in t for t in overview["tenants"]))

    def test_a_signed_release_is_checked_by_the_server_and_again_by_every_pc_and_a_minimum_version_stops_old_programs_sending(self):
        branch = self.onboard("X3")
        owner = self.user("X3", branch, "Owner", "owner")
        pc = self.pc("X3", branch, user=owner)
        pc.sync()
        public = pc.db.get_setting("licence_public_key")
        data = b"pretend installer bytes" * 1000
        sha = hashlib.sha256(data).hexdigest()
        token = release_tool.sign_release(SIGNING_KEY, "0.2.0", "https://example.com/LabuuhCargo-0.2.0-setup.exe", sha, len(data), "0.1.0", "Printing fixes")
        self.assertEqual(admin_call("POST", "releases", {"token": token})[1]["version"], "0.2.0")
        self.assertEqual(admin_call("POST", "releases", {"token": token})[0], 400, "the same version cannot be published twice")
        stranger = release_tool.sign_release(Ed25519PrivateKey.generate(), "0.3.0", "https://example.com/x.exe", sha, 1)
        self.assertEqual(admin_call("POST", "releases", {"token": stranger})[0], 400, "not signed with the owner's key")
        self.assertEqual(admin_call("POST", "releases", {"token": release_tool.sign_release(SIGNING_KEY, "0.3.0", "http://example.com/x.exe", sha, 1)})[0], 400, "the download must be https")
        self.assertEqual(admin_call("POST", "releases", {"token": "LBR1.bad.bad"})[0], 400)
        self.assertEqual(admin_call("POST", "releases", {"token": token}, token="wrong")[0], 401)
        found = updater.check(pc.api, public, "0.1.0")
        self.assertEqual((found["state"], found["latest"], found["release"]["sha256"], found["release"]["notes"]), ("available", "0.2.0", sha, "Printing fixes"))
        self.assertEqual(updater.check(pc.api, public, "0.2.0")["state"], "current")
        wrong_key = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
        self.assertIsNone(updater.check(pc.api, wrong_key, "0.1.0")["release"], "a release not signed by the key this PC trusts is never believed")
        # the download is checked against the signed SHA-256
        class Reply(io.BytesIO):
            headers = {"Content-Length": str(len(data))}
            def __enter__(self): return self
            def __exit__(self, *a): return False
        folder = Path(tempfile.mkdtemp())
        with mock.patch("sync.updater.urllib.request.urlopen", return_value=Reply(data)):
            path = updater.download(found["release"], folder)
        self.assertEqual((path.name, path.read_bytes() == data), ("LabuuhCargo-0.2.0-setup.exe", True))
        with mock.patch("sync.updater.urllib.request.urlopen", return_value=Reply(data + b"tampered")):
            with self.assertRaises(ValueError):
                updater.download(found["release"], folder)
        self.assertFalse((folder / "LabuuhCargo-0.2.0-setup.exe.part").exists())
        self.assertFalse(any(p.name.endswith("setup.exe") and p.read_bytes() != data for p in folder.iterdir()), "a file that does not match is deleted")
        with self.assertRaises(ValueError):
            updater.download({**found["release"], "url": "http://example.com/x.exe"}, folder)
        # the minimum version: an old program may not send changes (its data stays safe); pulling still works; raising then lowering it works at once
        self.assertEqual(admin_call("POST", "releases/minimum", {"version": "9.0.0"})[0], 200)
        self.assertEqual(updater.check(pc.api, public, "0.1.0")["state"], "too_old")
        pc.create_customer("Waits for the update")
        with self.assertRaises(Refused) as refused:
            pc.engine.push()
        self.assertEqual((refused.exception.status, refused.exception.body.get("upgrade_required")), (426, True))
        self.assertEqual(pc.engine.pending(), 1, "the change is still waiting on the computer")
        self.assertEqual(describe(CycleResult(online=True, upgrade_required=True, pending=1))[0], "Update needed, 1 waiting")
        pc.engine.pull()
        self.assertEqual(admin_call("POST", "releases/minimum", {"version": "not a version"})[0], 400)
        admin_call("POST", "releases/minimum", {"version": "0.1.0"})
        self.assertEqual(pc.engine.push().sent, 1)
        self.assertEqual(pc.engine.pending(), 0)
        self.assertEqual(admin_call("GET", "releases")[1]["minimum_version"], "0.1.0")

    def test_the_release_tool_signs_what_the_server_and_the_pc_can_verify(self):
        installer = Path(tempfile.mkdtemp()) / "setup.exe"
        installer.write_bytes(b"installer")
        keyfile = Path(tempfile.mkdtemp()) / "key"
        from cryptography.hazmat.primitives import serialization
        keyfile.write_bytes(base64.b64encode(SIGNING_KEY.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())))
        with mock.patch.object(release_tool, "KEY_FILE", keyfile):
            self.assertEqual(release_tool.main(["sign", str(installer), "--version", "1.0.0", "--url", "https://example.com/setup.exe", "--notes", "First"]), 0)
        token = Path(str(installer) + ".release").read_text().strip()
        self.assertEqual(admin_call("POST", "releases", {"token": token})[1], {"version": "1.0.0", "minimum_version": "1.0.0"})
        keyfile.write_bytes(SIGNING_KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        self.assertEqual(release_tool.load_key(keyfile).public_key().public_bytes_raw(), SIGNING_KEY.public_key().public_bytes_raw(), "both key file formats load")


if __name__ == "__main__":
    unittest.main()
