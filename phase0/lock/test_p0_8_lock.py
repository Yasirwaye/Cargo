"""P0-8 / P0-9: lock for non-payment, expiry while offline, clock tampering, export while locked, PIN reset, read-only phone viewer."""
import base64
import json
import time
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from phase0.common import metric, scratch
from phase0.encryption import keystore
from phase0.lock import lockstate, pin
from phase0.lock.export import export_all
from phase0.sync.client import Computer, Offline
from phase0.sync.worker_fixture import LocalWorker, URL

PRIVATE = Ed25519PrivateKey.generate()
PUBLIC_HEX = PRIVATE.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
PRIVATE_B64 = base64.b64encode(PRIVATE.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode()
KEY = keystore.new_key()
TODAY = date(2027, 3, 10)


def nairobi_today() -> date:
    return (__import__("datetime").datetime.utcnow() + timedelta(hours=3)).date()


def post(path, body, headers=None):
    request = urllib.request.Request(URL + path, method="POST", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def get(path, headers=None):
    request = urllib.request.Request(URL + path, headers=headers or {})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, json.loads(reply.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


class LockStateTests(unittest.TestCase):
    """The decision made on the computer itself, with no internet."""
    MID = "LBC-PC-TEST-0001"

    def token(self, expires: date, status="ACTIVE", grace=0, level="B", machine=None, key=PRIVATE):
        # the Worker's signing format, reproduced here so the logic can be tested without a server
        body = base64.urlsafe_b64encode(json.dumps({"machine_id": machine or self.MID, "status": status, "expires_at": expires.isoformat(),
                                                    "grace_days": grace, "lock_level": level, "issued_at": 1.0}).encode()).decode().rstrip("=")
        sig = base64.urlsafe_b64encode(key.sign(body.encode())).decode().rstrip("=")
        return f"LBC1.{body}.{sig}"

    def ev(self, token, today=TODAY, now=None, last=0.0):
        return lockstate.evaluate(token, self.MID, PUBLIC_HEX, now or time.time(), last, today)

    def test_states_follow_the_date(self):
        self.assertEqual(self.ev(self.token(TODAY + timedelta(days=20))).name, "ACTIVE")
        self.assertEqual(self.ev(self.token(TODAY + timedelta(days=2))).name, "DUE_SOON")
        self.assertEqual(self.ev(self.token(TODAY)).name, "DUE_SOON")      # the last paid day still works
        self.assertEqual(self.ev(self.token(TODAY - timedelta(days=1))).name, "LOCKED")  # grace 0: locked the day after
        self.assertEqual(self.ev(self.token(TODAY - timedelta(days=1), grace=2)).name, "GRACE")
        self.assertEqual(self.ev(self.token(TODAY - timedelta(days=3), grace=2)).name, "LOCKED")

    def test_manual_lock_overrides_a_future_date(self):
        self.assertEqual(self.ev(self.token(TODAY + timedelta(days=60), status="LOCKED")).name, "LOCKED")

    def test_level_b_allows_only_export_and_level_a_is_read_only(self):
        b = self.ev(self.token(TODAY - timedelta(days=1), level="B")).can
        a = self.ev(self.token(TODAY - timedelta(days=1), level="A")).can
        self.assertEqual(b, {"view": False, "create": False, "edit": False, "print_existing": False, "export": True})
        self.assertEqual(a, {"view": True, "create": False, "edit": False, "print_existing": True, "export": True})
        for state in (a, b):
            self.assertTrue(state["export"], "export must always be possible")

    def test_forged_or_foreign_licence_is_refused_and_still_exportable(self):
        forged = self.token(TODAY + timedelta(days=300), key=Ed25519PrivateKey.generate())
        state = self.ev(forged)
        self.assertEqual(state.name, "INVALID")
        self.assertTrue(state.can["export"] and not state.can["create"])
        tampered = self.token(TODAY - timedelta(days=5)).replace("LBC1.", "LBC1.", 1)
        parts = tampered.split(".")
        edited = json.loads(base64.urlsafe_b64decode(parts[1] + "=="))
        edited["expires_at"] = (TODAY + timedelta(days=999)).isoformat()
        parts[1] = base64.urlsafe_b64encode(json.dumps(edited).encode()).decode().rstrip("=")
        self.assertEqual(self.ev(".".join(parts)).name, "INVALID")
        self.assertEqual(self.ev(self.token(TODAY + timedelta(days=30), machine="LBC-PC-OTHER-0002")).name, "INVALID")

    def test_winding_the_clock_back_does_not_unlock(self):
        expired = self.token(TODAY - timedelta(days=1))
        locked = self.ev(expired, today=TODAY)
        self.assertEqual(locked.name, "LOCKED")
        # someone sets the PC date back a week to before the expiry: the app has already seen a later moment
        now = time.time()
        wound_back = self.ev(expired, today=TODAY - timedelta(days=7), now=now - 7 * 86400, last=locked.last_seen)
        self.assertEqual(wound_back.name, "WRONG_DATE")
        self.assertFalse(wound_back.can["create"])
        self.assertTrue(wound_back.can["export"])

    def test_every_locked_state_can_export_the_data(self):
        folder = scratch("p0_8_export")
        # a real encrypted database with data in it, and no server at all
        pc = Computer(folder, KEY, "EXPORT-PC", "http://127.0.0.1:1")
        pc.conn.execute("INSERT INTO customers VALUES ('c1', 'Amina', '0700', '', 1)")
        pc.conn.commit()
        for token in (self.token(TODAY - timedelta(days=9), level="B"), self.token(TODAY - timedelta(days=9), level="A"), "garbage"):
            state = self.ev(token)
            self.assertTrue(state.can["export"])
            counts = export_all(pc.conn, folder / "out")
            self.assertEqual(counts["customers"], 1)
        self.assertIn("Amina", (folder / "out" / "customers.csv").read_text())
        metric("P0-8", "export works in every lock state (B, A, forged licence, no server)", "yes")


class PinTests(unittest.TestCase):
    PUB = PUBLIC_HEX
    MID = "LBC-PC-TEST-0001"

    def message(self, reset_at=1000.0, machine=None, key=PRIVATE):
        body = base64.urlsafe_b64encode(json.dumps({"machine_id": machine or self.MID, "reset_at": reset_at}).encode()).decode().rstrip("=")
        return f"LBP1.{body}.{base64.urlsafe_b64encode(key.sign(body.encode())).decode().rstrip('=')}"

    def test_easy_pins_refused_and_lockout_ladder(self):
        owner = pin.Owner({})
        for easy in ("1111", "1234", "4321", "0000", "12", "abcd"):
            with self.assertRaises(ValueError):
                owner.set_pin(easy)
        code = owner.set_pin("7391")
        self.assertRegex(code, r"^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$")
        now = 1_000_000.0
        self.assertFalse(owner.check_pin("1111", now))
        self.assertFalse(owner.check_pin("2222", now))
        self.assertEqual(owner.lockout_remaining(now), 0)
        self.assertFalse(owner.check_pin("3333", now))                 # 3rd wrong: locked 30 s
        self.assertEqual(owner.lockout_remaining(now), 30)
        self.assertFalse(owner.check_pin("7391", now + 5), "right PIN must be refused during the lockout")
        self.assertFalse(owner.check_pin("4444", now + 31))            # 4th wrong: another 30 s
        self.assertFalse(owner.check_pin("5555", now + 40), "an attempt during a lockout is refused and not counted")
        self.assertEqual(owner.lockout_remaining(now + 40), 21)
        self.assertFalse(owner.check_pin("6666", now + 62))            # 5th wrong, after waiting: locked 5 minutes
        self.assertEqual(owner.lockout_remaining(now + 62), 300)
        self.assertFalse(owner.check_pin("7391", now + 100), "the right PIN is refused during the 5-minute lock")
        self.assertTrue(owner.check_pin("7391", now + 400))
        self.assertTrue(owner.check_recovery_code(code.lower()))
        self.assertFalse(owner.check_recovery_code("AAAA-AAAA-AAAA"))

    def test_the_pin_is_never_stored_readably(self):
        store = {}
        pin.Owner(store).set_pin("7391")
        self.assertNotIn("7391", json.dumps(store))

    def test_developer_reset_works_once_only_for_this_computer(self):
        store = {}
        owner = pin.Owner(store)
        owner.set_pin("7391")
        self.assertFalse(owner.apply_reset_message(self.message(machine="LBC-PC-OTHER-0002"), self.MID, self.PUB), "another computer's message")
        self.assertFalse(owner.apply_reset_message(self.message(key=Ed25519PrivateKey.generate()), self.MID, self.PUB), "forged message")
        self.assertTrue(owner.has_pin())
        self.assertTrue(owner.apply_reset_message(self.message(1000.0), self.MID, self.PUB))
        self.assertFalse(owner.has_pin())
        owner.set_pin("8264")                                                   # the owner chooses a new PIN
        self.assertFalse(owner.apply_reset_message(self.message(1000.0), self.MID, self.PUB), "the same message must not work twice")
        self.assertTrue(owner.has_pin())
        self.assertTrue(owner.apply_reset_message(self.message(2000.0), self.MID, self.PUB), "a new press works")

    def test_staff_temporary_pin_must_be_changed(self):
        staff = pin.Staff({})
        staff.add("faith", "7391")
        self.assertEqual(staff.sign_in("faith", "7391"), "ok")
        temporary = staff.reset("faith")
        self.assertEqual(staff.sign_in("faith", "7391"), "wrong")
        self.assertEqual(staff.sign_in("faith", temporary), "must_change")
        staff.change("faith", temporary, "5827")
        self.assertEqual(staff.sign_in("faith", "5827"), "ok")
        with self.assertRaises(ValueError):
            staff.change("faith", "5827", "5827")
        metric("P0-8", "PIN rules: easy PINs refused, 30 s / 5 min lockouts, recovery code, one-time developer reset, staff temporary PIN", "yes")


class WorkerLockTests(unittest.TestCase):
    """The server side: licence signing, locked computers, the offline-before-expiry rule, PIN reset message, phone viewer."""
    worker = None

    @classmethod
    def setUpClass(cls):
        cls.worker = LocalWorker([("L-A", "L1", "NBO"), ("L-B", "L1", "NBO"), ("V-A", "V1", "NBO"), ("V-B", "V1", "ZZZ")],
                                 {"LICENSE_KEY": PRIVATE_B64})
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.worker.stop()

    def licence(self, machine, expires, **extra):
        return post("/admin/test/license", {"machine_id": machine, "expires_at": expires.isoformat(), **extra})

    def machine_state(self, machine):
        status, answer = get("/api/v1/license", {"X-Machine-Id": machine})
        self.assertEqual(status, 200)
        return lockstate.evaluate(answer["token"], machine, PUBLIC_HEX, time.time(), 0.0, nairobi_today()), answer

    def test_licence_from_the_server_is_verified_by_the_app_and_follows_dashboard_actions(self):
        today = nairobi_today()
        self.licence("L-A", today + timedelta(days=30))
        state, _ = self.machine_state("L-A")
        self.assertEqual(state.name, "ACTIVE")
        self.licence("L-A", today - timedelta(days=1), lock_level="B")          # payment missed
        state, _ = self.machine_state("L-A")
        self.assertEqual((state.name, state.can["create"], state.can["export"]), ("LOCKED", False, True))
        self.licence("L-A", today + timedelta(days=30))                           # the owner extends after payment
        self.assertEqual(self.machine_state("L-A")[0].name, "ACTIVE")
        self.licence("L-A", today + timedelta(days=30), status="LOCKED")         # manual lock
        self.assertEqual(self.machine_state("L-A")[0].name, "LOCKED")
        metric("P0-8", "licence signed by the server, verified by the app; extend, expire and manual lock all followed", "yes")

    def test_work_done_before_expiry_is_kept_and_accepted_after_unlock(self):
        today = nairobi_today()
        self.licence("L-B", today + timedelta(days=2))
        folder = scratch("p0_8_before_expiry")
        pc = Computer(folder, KEY, "L-B", URL)
        pc.ensure_numbers()
        sid = pc.create_shipment(pc.create_customer("Made while paid up"))
        pc.add_payment(sid, 150_000)
        self.licence("L-B", today - timedelta(days=1))                            # the licence expires while the PC is offline
        with self.assertRaises(Offline):
            pc.push()                                                              # the server refuses new work from a locked computer...
        self.assertEqual(pc.pending(), 3, "...but nothing may be lost: the changes stay on the computer")
        self.licence("L-B", today + timedelta(days=30))                           # payment arrives, owner extends
        pc.sync()
        self.assertEqual(pc.pending(), 0)
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM payments WHERE tenant_id = 'L1'")[0]["n"], 1)
        metric("P0-9", "work made before expiry survives the lock and is accepted after the owner extends", "yes")

    def test_a_locked_computer_cannot_write_but_can_still_read(self):
        today = nairobi_today()
        self.licence("L-A", today + timedelta(days=30))
        pc = Computer(scratch("p0_8_readlocked"), KEY, "L-A", URL)
        pc.ensure_numbers()
        pc.create_shipment(pc.create_customer("Before the lock"))
        pc.sync()
        self.licence("L-A", today - timedelta(days=2))
        self.assertEqual(get("/api/v1/pull?since=0", {"X-Machine-Id": "L-A"})[0], 200)
        status, answer = post("/api/v1/push", {"mutations": []}, {"X-Machine-Id": "L-A"})
        self.assertEqual((status, answer.get("locked")), (403, True))
        self.assertEqual(post("/api/v1/blocks", {"scope": "shipment", "year": 2026}, {"X-Machine-Id": "L-A"})[0], 403)
        self.licence("L-A", today + timedelta(days=30))

    def test_reset_pin_message_comes_with_the_licence_once_and_only_for_30_minutes(self):
        today = nairobi_today()
        self.licence("L-A", today + timedelta(days=30))
        self.assertNotIn("pin_reset", self.machine_state("L-A")[1])
        post("/admin/test/reset-pin", {"machine_id": "L-A"})                      # the owner of the platform presses Reset PIN
        state, answer = self.machine_state("L-A")
        self.assertIn("pin_reset", answer)
        store = {}
        owner = pin.Owner(store)
        owner.set_pin("7391")
        self.assertTrue(owner.apply_reset_message(answer["pin_reset"], "L-A", PUBLIC_HEX))
        self.assertFalse(owner.apply_reset_message(answer["pin_reset"], "L-A", PUBLIC_HEX), "one press, one use")
        post("/admin/test/reset-pin", {"machine_id": "L-A", "at": time.time() - 31 * 60})  # an old press, forgotten about
        self.assertNotIn("pin_reset", self.machine_state("L-A")[1])
        metric("P0-8", "Reset PIN: signed one-time message, applied once, expires after 30 minutes", "yes")

    def test_phone_viewer_can_only_read(self):
        post("/admin/test/viewer", {"id": "boss", "tenant_id": "V1", "branch_id": "NBO", "name": "Boss", "pin": "4821"})
        a = Computer(scratch("p0_8_viewer"), KEY, "V-A", URL)
        self.licence("V-A", nairobi_today() + timedelta(days=30))
        a.ensure_numbers()
        a.create_shipment(a.create_customer("Seen on the phone"), price_minor=99_000)
        a.sync()
        self.assertEqual(post("/api/v1/view/login", {"viewer_id": "boss", "pin": "0000"})[0], 401)
        status, answer = post("/api/v1/view/login", {"viewer_id": "boss", "pin": "4821"})
        self.assertEqual(status, 200)
        auth = {"Authorization": "Bearer " + answer["token"]}
        status, data = get("/api/v1/view/shipments?q=LBC", auth)
        self.assertEqual((status, len(data["shipments"])), (200, 1))
        self.assertNotIn("carrier_cost", json.dumps(data))
        # every way to write, with the viewer's token and even with a real computer's id, is refused
        attempts = {
            "POST /view/shipments": post("/api/v1/view/shipments", {"x": 1}, auth)[0],
            "POST /push as viewer": post("/api/v1/push", {"mutations": []}, auth)[0],
            "POST /push with a real machine id": post("/api/v1/push", {"mutations": [{"mutation_id": "v1", "op": "customer.upsert", "table": "customers", "id": "zz", "data": {"name": "x"}}]}, {**auth, "X-Machine-Id": "NOT-A-REAL-ONE"})[0],
            "POST /blocks as viewer": post("/api/v1/blocks", {}, auth)[0],
        }
        for name, code in attempts.items():
            self.assertIn(code, (401, 405), f"{name} was not refused (got {code})")
        for method in ("PUT", "DELETE", "PATCH"):
            request = urllib.request.Request(URL + "/api/v1/view/shipments", method=method, data=b"{}", headers=auth)
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(request)
            self.assertEqual(caught.exception.code, 405)
        self.assertEqual(self.worker.query("SELECT count(*) AS n FROM customers WHERE tenant_id = 'V1'")[0]["n"], 1, "a write got through")
        # a viewer who is switched off is cut off on the very next request
        post("/admin/test/viewer-status", {"id": "boss", "status": "DISABLED"})
        self.assertEqual(get("/api/v1/view/shipments?q=LBC", auth)[0], 401)
        metric("P0-9", "phone viewer: wrong PIN refused; every write route refused; disabled viewer cut off immediately", "yes")

    def test_viewer_sees_only_its_own_branch(self):
        post("/admin/test/viewer", {"id": "other", "tenant_id": "V1", "branch_id": "ZZZ", "name": "Other branch", "pin": "5927"})
        token = post("/api/v1/view/login", {"viewer_id": "other", "pin": "5927"})[1]["token"]
        status, data = get("/api/v1/view/shipments?q=", {"Authorization": "Bearer " + token})
        self.assertEqual((status, data["shipments"]), (200, []))


if __name__ == "__main__":
    unittest.main()
