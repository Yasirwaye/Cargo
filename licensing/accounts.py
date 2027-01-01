"""Staff sign-in with a personal PIN, checked on this PC (works offline). The PIN verifiers come from the synced users table."""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone

from sync import outbox
from sync.engine import RULES

ROLES = ("owner", "manager", "counter", "warehouse", "accountant")


def _hash(pin: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt_hex), 200_000).hex()


def make_pin_hash(pin: str) -> str:
    salt = os.urandom(16).hex()
    return f"{salt}${_hash(pin, salt)}"


def pin_matches(pin: str, stored: str) -> bool:
    try:
        salt, expected = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(_hash(pin, salt), expected)


def validate_pin(pin: str) -> None:
    if len(pin) != 4 or not (pin.isascii() and pin.isdigit()):
        raise ValueError("The PIN must be exactly 4 digits.")
    if len(set(pin)) == 1 or pin in "01234567890" or pin in "09876543210":
        raise ValueError("That PIN is too easy to guess. Avoid repeated digits and runs such as 1234.")


EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")


def clean_email(email: str) -> str:
    email = (email or "").strip().lower()
    if not EMAIL.match(email) or len(email) > 120:
        raise ValueError("That email address does not look right.")
    return email


def validate_password(password: str) -> None:
    if len(password) < 8:
        raise ValueError("The password must have at least 8 characters.")
    if password.isdigit() or password.isalpha():
        raise ValueError("Use letters and numbers together in the password.")
    if password.lower() in ("password1", "12345678a", "qwerty123", "abcd1234"):
        raise ValueError("That password is too easy to guess.")


def temporary_password() -> str:
    """Eight characters with letters and numbers, no look-alikes (0/O, 1/l). Given to a person once; they must change it at first sign-in."""
    while True:
        word = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(8))
        if any(c.isdigit() for c in word) and any(c.isalpha() for c in word):
            return word


def temporary_pin() -> str:
    while True:
        pin = "".join(secrets.choice("0123456789") for _ in range(4))
        try:
            validate_pin(pin)
            return pin
        except ValueError:
            continue


class Accounts:
    LOCKOUT = ((3, 30), (5, 300))      # after 3 wrong tries 30 seconds, after 5 or more 5 minutes (as in Laundry POS)

    def __init__(self, db, clock=time.time):
        self.db, self.clock = db, clock

    def users(self) -> list:
        with self.db.get_db() as conn:
            return [dict(r) for r in conn.execute("SELECT id, name, role, must_change_pin, pin_hash = '' AS no_pin FROM users WHERE status = 'active' ORDER BY name")]

    def offline_expired(self) -> bool:
        """A computer that has not reached the server for `offline_days` (7) will not let anyone sign in until it has: a switched-off person or a changed role must not stay
        valid forever on a computer that never connects. Reading and exporting data is not affected (the licence screen covers that)."""
        days = RULES["offline_days"]
        row = None
        with self.db.get_db() as conn:
            row = conn.execute("SELECT value FROM sync_state WHERE key = 'last_sync_at'").fetchone()
        if not days or not row:
            return False
        try:
            last = datetime.strptime(row["value"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            return False
        return self.clock() - last > days * 86400

    # ---- the lockout survives a restart (it is stored, not remembered) ------------------------------------------
    def _state(self, user_id: str) -> dict:
        return json.loads(self.db.get_setting(f"pin_state:{user_id}", '{"fails": 0, "until": 0}'))

    def lockout_remaining(self, user_id: str) -> int:
        return max(0, int(self._state(user_id)["until"] - self.clock() + 0.999))

    def sign_in(self, user_id: str, pin: str) -> str:
        """'ok', 'must_change' (right PIN but temporary or never set: choose a new one first), 'wrong', 'locked' or 'unknown'."""
        with self.db.get_db() as conn:
            user = conn.execute("SELECT * FROM users WHERE id = ? AND status = 'active'", (user_id,)).fetchone()
        if not user:
            return "unknown"
        if self.offline_expired():
            return "offline_expired"
        if self.lockout_remaining(user_id):
            return "locked"
        state = self._state(user_id)
        if user["pin_hash"] == "":                           # a brand-new or reset account has no PIN yet: signing in means choosing one
            return "must_change"
        if pin_matches(pin, user["pin_hash"]):
            self.db.set_setting(f"pin_state:{user_id}", json.dumps({"fails": 0, "until": 0}))
            return "must_change" if user["must_change_pin"] else "ok"
        fails = state["fails"] + 1
        until = 0
        for threshold, seconds in self.LOCKOUT:
            if fails >= threshold:
                until = self.clock() + seconds
        self.db.set_setting(f"pin_state:{user_id}", json.dumps({"fails": fails, "until": until}))
        return "wrong"

    # ---- changing PINs: the verifier is saved locally and queued for every other PC -------------------------------
    def set_pin(self, actor_id: str, target_id: str, new_pin: str, *, temporary: bool = False) -> None:
        validate_pin(new_pin)
        pin_hash = make_pin_hash(new_pin)
        with self.db.get_db(write=True) as conn:
            conn.execute("UPDATE users SET pin_hash = ?, must_change_pin = ? WHERE id = ?", (pin_hash, int(temporary), target_id))
            outbox.queue(conn, "user.set_pin", "users", target_id, {"pin_hash": pin_hash, "must_change_pin": int(temporary)}, actor_id)
        self.db.set_setting(f"pin_state:{target_id}", json.dumps({"fails": 0, "until": 0}))

    def reset_for(self, manager_id: str, target_id: str) -> str:
        """A manager gives a staff member a temporary PIN, which must be changed at the next sign-in. Returns it to be told to them."""
        pin = temporary_pin()
        self.set_pin(manager_id, target_id, pin, temporary=True)
        return pin


    # ---- email and password ------------------------------------------------------------------------------------
    def find_by_email(self, email: str):
        with self.db.get_db() as conn:
            row = conn.execute("SELECT id, name, role, status, approval, email, pin_hash = '' AS no_pin FROM users WHERE lower(email) = ?", ((email or "").strip().lower(),)).fetchone()
        return dict(row) if row else None

    def sign_in_email(self, email: str, password: str) -> tuple:
        """(result, user or None). Results as sign_in, plus 'pending' (waiting for approval) and 'disabled'. A wrong email and a wrong password look the same."""
        person = self.find_by_email(email)
        if not person:
            return "wrong", None
        if person["approval"] == "pending":
            return "pending", person
        if person["status"] != "active":
            return "disabled", person
        if person["no_pin"]:                                   # nobody has given this person a password yet: a manager must give a temporary one
            return "wrong", person
        return self.sign_in(person["id"], password), person

    def set_password(self, actor_id: str, target_id: str, password: str, *, temporary: bool = False) -> None:
        validate_password(password)
        secret = make_pin_hash(password)
        with self.db.get_db(write=True) as conn:
            conn.execute("UPDATE users SET pin_hash = ?, must_change_pin = ? WHERE id = ?", (secret, int(temporary), target_id))
            outbox.queue(conn, "user.set_pin", "users", target_id, {"pin_hash": secret, "must_change_pin": int(temporary)}, actor_id)
        self.db.set_setting(f"pin_state:{target_id}", json.dumps({"fails": 0, "until": 0}))

    def reset_password_for(self, manager_id: str, target_id: str) -> str:
        password = temporary_password()
        self.set_password(manager_id, target_id, password, temporary=True)
        return password

    def register(self, email: str, role: str, password: str, confirm: str) -> dict:
        """A person makes their own account. The first owner of a company is active at once; everyone else waits until an owner or manager approves (the server decides too).
        Returns {"user_id", "status": 'active'|'pending'}."""
        email = clean_email(email)
        if role not in ROLES:
            raise ValueError("Choose a role.")
        if password != confirm:
            raise ValueError("The two passwords are not the same.")
        validate_password(password)
        name = email.split("@")[0].replace(".", " ").replace("_", " ").title()
        uid = str(uuid.uuid4())
        secret = make_pin_hash(password)
        with self.db.get_db(write=True) as conn:
            if conn.execute("SELECT 1 FROM users WHERE lower(email) = ?", (email,)).fetchone():
                raise ValueError("There is already an account with that email address.")
            first = conn.execute("SELECT count(*) FROM users WHERE role = 'owner' AND status = 'active' AND email <> '' AND pin_hash <> ''").fetchone()[0] == 0
            role = "owner" if first else role
            status, approval = ("active", "approved") if first else ("disabled", "pending")
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, must_change_pin, status, email, approval, created_at) VALUES (?,?,?,?,?,?,0,?,?,?,?)",
                         (uid, self.db.get_setting("tenant_id"), self.db.get_setting("branch_id"), name, role, secret, status, email, approval, outbox.now_iso()))
            outbox.queue(conn, "user.register", "users", uid, {"name": name, "email": email, "role": role, "pin_hash": secret}, None)
        return {"user_id": uid, "status": status}
