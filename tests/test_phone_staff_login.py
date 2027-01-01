"""Staff sign in on the phone page with the same email and password as the program (the password is hashed on the phone; the server sees only the result)."""
import hashlib
import unittest

from licensing.accounts import make_pin_hash
from tests.cloud_fixture import Cloud, admin_call
from tests.test_owner_licence_viewer import get


def proof(password: str, salt_hex: str, rounds: int = 200000) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), rounds).hex()


class PhoneStaffLoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cloud = Cloud()
        cls.cloud.start()
        admin_call("POST", "tenants", {"id": "PH", "name": "Phone Cargo", "max_devices_per_branch": 5})
        cls.branch = admin_call("POST", "branches", {"tenant_id": "PH", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        for handle, role, password in (("counter", "counter", "counter1234"), ("manager", "manager", "manager1234"), ("leaver", "counter", "leaver12345")):
            admin_call("POST", "users", {"tenant_id": "PH", "branch_id": cls.branch, "name": handle.title(), "role": role, "email": f"{handle}@example.test",
                                         "pin_hash": make_pin_hash(password), "must_change_pin": 0})
        admin_call("POST", "users", {"tenant_id": "PH", "branch_id": cls.branch, "name": "NoPassword", "role": "counter", "email": "nopass@example.test"})

    @classmethod
    def tearDownClass(cls):
        cls.cloud.stop()

    def login(self, email, password):
        salt = get("/api/v1/view/salt", method="POST", body={"email": email})[1]["salt"]
        return get("/api/v1/view/login", method="POST", body={"email": email, "proof": proof(password, salt)})

    def test_the_same_email_and_password_work_on_the_phone(self):
        status, body = self.login("Counter@Example.test", "counter1234")
        self.assertEqual(status, 200, body)
        auth = {"Authorization": "Bearer " + body["token"]}
        self.assertEqual(get("/api/v1/view/overview", auth)[0], 200)
        self.assertEqual(get("/api/v1/view/refresh", auth)[0], 200)
        self.assertEqual(get("/api/v1/view/overview", {"Authorization": "Bearer nonsense"})[0], 401)

    def test_it_is_still_read_only_and_a_wrong_password_looks_like_a_wrong_email(self):
        auth = {"Authorization": "Bearer " + self.login("manager@example.test", "manager1234")[1]["token"]}
        self.assertEqual(get("/api/v1/view/overview", auth, method="POST", body={})[0], 405)
        wrong_password, wrong_email = self.login("manager@example.test", "nope-nope-1"), self.login("nobody@example.test", "manager1234")
        self.assertEqual((wrong_password[0], wrong_email[0]), (401, 401))
        self.assertEqual(wrong_password[1]["message"], wrong_email[1]["message"])
        self.assertEqual(self.login("nopass@example.test", "anything1")[0], 401, "someone without a password cannot sign in")

    def test_unknown_emails_get_a_steady_fake_salt_and_five_wrong_tries_lock_for_a_while(self):
        first = get("/api/v1/view/salt", method="POST", body={"email": "ghost@example.test"})[1]["salt"]
        self.assertEqual(first, get("/api/v1/view/salt", method="POST", body={"email": "ghost@example.test"})[1]["salt"])
        for _ in range(5):
            self.assertEqual(self.login("counter@example.test", "wrongpass1")[0], 401)
        self.assertEqual(self.login("counter@example.test", "counter1234")[0], 429, "locked even with the right password")

    def test_a_person_switched_off_is_cut_off(self):
        uid = next(u["id"] for u in admin_call("GET", "overview")[1]["users"] if u["email"] == "leaver@example.test")
        auth = {"Authorization": "Bearer " + self.login("leaver@example.test", "leaver12345")[1]["token"]}
        self.assertEqual(get("/api/v1/view/overview", auth)[0], 200)
        self.cloud.query(f"UPDATE users SET status = 'disabled' WHERE id = '{uid}'")
        self.assertEqual(get("/api/v1/view/overview", auth)[0], 401)


if __name__ == "__main__":
    unittest.main()
