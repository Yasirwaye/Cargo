"""Staff sign-in with a personal PIN, checked on this PC (works offline). The PIN verifiers come from the synced users table."""
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from datetime import datetime, timezone

from sync import outbox
from sync.engine import RULES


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
