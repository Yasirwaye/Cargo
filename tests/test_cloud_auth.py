"""A PC proves who it is with its own key. Knowing a computer's id is not enough (the Phase 0 finding)."""
import json
import time
import unittest
import urllib.error
import urllib.request

from sync.http import Api, ClockWrong, Offline, Refused, enroll
from sync.identity import Identity
from tests.cloud_fixture import URL, Cloud
from tests.helpers import Pc, device_id


def raw(method, path, body=b"", headers=None):
    request = urllib.request.Request(URL + path, method=method, data=body or None, headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/test", **(headers or {})})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        cls.cloud.company("A1", users={"u-owner": "owner"}, max_devices=50)
        cls.cloud.company("B1", users={"u-b": "owner"}, max_devices=50)
        cls.codes = {"A1": iter(cls.cloud.codes("A1", "NBO", 30)), "B1": iter(cls.cloud.codes("B1", "NBO", 3))}
        cls.cloud.execute(cls.cloud.code_sql("A1", "NBO", "CODE-EXPIRED-1", valid_until="2020-01-01T00:00:00Z"))

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def pc(self, user="u-owner", tenant="A1"):
        pc = Pc(URL, tenant, user=user)
        pc.enroll(next(self.codes[tenant]))
        return pc

    def test_enrolment_registers_the_pc_with_its_public_key_only(self):
        pc = self.pc()
        self.assertEqual((pc.db.get_setting("tenant_id"), pc.db.get_setting("branch_code"), pc.db.get_setting("reference_prefix")), ("A1", "NBO", "LBC"))
        row = self.cloud.query(f"SELECT public_key, status FROM devices WHERE device_id = '{pc.device_id}'")[0]
        self.assertEqual((row["public_key"], row["status"]), (pc.identity.public_hex, "ACTIVE"))
        self.assertNotIn(pc.identity._key.private_bytes_raw().hex(), json.dumps(self.cloud.query("SELECT * FROM devices")), "the private key must never reach the server")
        self.assertEqual(len(self.cloud.query(f"SELECT 1 FROM licenses WHERE device_id = '{pc.device_id}'")), 1)

    def test_a_code_works_once_only(self):
        code = next(self.codes["A1"])
        first = Pc(URL, "A1")
        first.enroll(code)
        second = Pc(URL, "A1")
        with self.assertRaises(Refused) as caught:
            second.enroll(code)
        self.assertEqual(caught.exception.status, 403)

    def test_wrong_expired_and_malformed_codes_are_refused(self):
        for code in ("CODE-NOPE-9999", "CODE-EXPIRED-1", "x", ""):
            with self.assertRaises(Refused):
                Pc(URL, "A1").enroll(code)

    def test_the_branch_device_limit_is_enforced(self):
        self.cloud.company("L1", users={"u": "owner"}, max_devices=1)
        one, two = self.cloud.codes("L1", "NBO", 2)
        Pc(URL, "L1").enroll(one)
        with self.assertRaises(Refused) as caught:
            Pc(URL, "L1").enroll(two)
        self.assertIn("most computers", caught.exception.body["message"])

    def test_signed_request_works_and_unsigned_or_altered_ones_do_not(self):
        pc = self.pc()
        self.assertEqual(pc.api.request("GET", "/api/v1/pull?since=0")["changes"], [])
        self.assertEqual(raw("GET", "/api/v1/pull?since=0")[0], 401)                                 # nothing signed
        headers = pc.identity.headers("POST", "/api/v1/blocks", b'{"year": 2026}')
        self.assertEqual(raw("POST", "/api/v1/blocks", b'{"year": 2026}', headers)[0], 200)
        self.assertEqual(raw("POST", "/api/v1/blocks", b'{"year": 2027}', headers)[0], 401)          # body changed after signing
        headers = pc.identity.headers("GET", "/api/v1/pull?since=0", b"")
        self.assertEqual(raw("GET", "/api/v1/pull?since=5", b"", headers)[0], 401)                   # path changed after signing
        headers = pc.identity.headers("POST", "/api/v1/blocks", b'{"year": 2026}')
        self.assertEqual(raw("POST", "/api/v1/blocks", b'{"year": 2026}', {**headers, "X-Device-Id": self.pc().device_id})[0], 401)   # claiming to be another PC

    def test_another_pcs_key_cannot_act_as_this_one(self):
        victim, attacker = self.pc(), self.pc()
        forged = Identity(attacker.identity._key, victim.device_id)           # the attacker signs with its own key but names the victim
        with self.assertRaises(Refused) as caught:
            Api(URL, forged).request("GET", "/api/v1/pull?since=0")
        self.assertEqual(caught.exception.status, 401)

    def test_an_old_signed_request_cannot_be_replayed_later(self):
        pc = self.pc()
        old = Api(URL, pc.identity, clock=lambda: time.time() - 3600)
        with self.assertRaises(ClockWrong):
            old.request("GET", "/api/v1/pull?since=0")

    def test_a_wrong_pc_clock_is_reported_clearly(self):
        pc = Pc(URL, "A1", clock=lambda: time.time() + 4000)
        pc.enroll(next(self.codes["A1"]))
        with self.assertRaises(ClockWrong):
            pc.api.request("GET", "/api/v1/pull?since=0")

    def test_a_switched_off_pc_is_refused(self):
        pc = self.pc(tenant="B1")
        self.assertEqual(pc.api.request("GET", "/api/v1/pull?since=0")["changes"], [])
        self.cloud.execute(f"UPDATE devices SET status = 'REVOKED' WHERE device_id = '{pc.device_id}';")
        with self.assertRaises(Refused):
            pc.api.request("GET", "/api/v1/pull?since=0")

    def test_the_server_never_accepts_a_private_key_or_a_bad_public_key(self):
        identity = Identity.load_or_create(__import__("tempfile").mkdtemp(), device_id())
        for bad in ("not-hex", "00" * 31, "zz" * 32):
            status, _ = raw("POST", "/api/v1/enroll", json.dumps({"code": "CODE-A1-0030", "device_id": identity.device_id, "public_key": bad}).encode())
            self.assertEqual(status, 400)

    def test_a_reinstalled_computer_can_register_again_with_a_new_code_and_the_old_key_stops_working(self):
        old = self.pc()
        self.assertEqual(old.api.request("GET", "/api/v1/pull?since=0")["changes"], [])
        again = Pc(URL, "A1", machine_id=old.device_id)                        # the same machine, a fresh install, so a new key
        self.assertNotEqual(again.identity.public_hex, old.identity.public_hex)
        again.enroll(next(self.codes["A1"]))
        self.assertEqual(again.api.request("GET", "/api/v1/pull?since=0")["changes"], [])
        with self.assertRaises(Refused):
            old.api.request("GET", "/api/v1/pull?since=0")
        self.assertEqual(len(self.cloud.query(f"SELECT 1 FROM devices WHERE device_id = '{old.device_id}'")), 1, "still one device")
        self.assertEqual(len(self.cloud.query(f"SELECT 1 FROM licenses WHERE device_id = '{old.device_id}'")), 1)

    def test_a_machine_registered_to_another_branch_cannot_be_taken_over_with_a_code_from_elsewhere(self):
        victim = self.pc(tenant="B1")
        thief = Pc(URL, "A1", machine_id=victim.device_id)
        with self.assertRaises(Refused) as caught:
            thief.enroll(next(self.codes["A1"]))
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(victim.api.request("GET", "/api/v1/pull?since=0")["changes"], [], "the real owner of that machine id is untouched")

    def test_the_identity_key_is_stored_wrapped_not_plain(self):
        pc = self.pc()
        stored = (pc.folder / "device.key").read_bytes()
        self.assertNotIn(pc.identity._key.private_bytes_raw(), stored)
        again = Identity.load_or_create(pc.folder, pc.device_id)
        self.assertEqual(again.public_hex, pc.identity.public_hex)


if __name__ == "__main__":
    unittest.main()
