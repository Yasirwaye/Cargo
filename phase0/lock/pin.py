"""Owner PIN, recovery code, lockout, developer Reset PIN and staff PIN reset. Same rules as Laundry POS, plus staff PINs."""
import hashlib
import hmac
import os
import secrets

from phase0.lock import signed


def _hash(secret: str, salt_hex: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", secret.encode(), bytes.fromhex(salt_hex), 200_000).hex()


def _store(secret: str) -> str:
    salt = os.urandom(16).hex()
    return f"{salt}${_hash(secret, salt)}"


def _matches(secret: str, stored: str) -> bool:
    salt, expected = stored.split("$")
    return hmac.compare_digest(_hash(secret, salt), expected)


def validate_pin(pin: str) -> None:
    if len(pin) != 4 or not (pin.isascii() and pin.isdigit()):
        raise ValueError("The PIN must be exactly 4 digits.")
    if len(set(pin)) == 1 or pin in "01234567890" or pin in "09876543210":
        raise ValueError("That PIN is too easy to guess. Avoid repeated digits and runs such as 1234.")


class Owner:
    """`settings` is any dict-like store; in the app it is the encrypted database."""

    def __init__(self, settings: dict):
        self.s = settings

    def set_pin(self, pin: str) -> str:
        """Returns the recovery code, shown once and never readable again."""
        validate_pin(pin)
        code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(12))
        self.s.update(owner_pin=_store(pin), owner_pin_recovery=_store(code), failures=0, locked_until=0.0)
        return f"{code[:4]}-{code[4:8]}-{code[8:]}"

    def has_pin(self) -> bool:
        return bool(self.s.get("owner_pin"))

    def lockout_remaining(self, now: float) -> int:
        return max(0, int(self.s.get("locked_until", 0.0) - now + 0.999))

    def check_pin(self, pin: str, now: float) -> bool:
        """3 wrong tries lock it for 30 seconds, 5 or more for 5 minutes. The lock survives a restart (it is in the store)."""
        if self.lockout_remaining(now):
            return False
        if self.s.get("owner_pin") and _matches(pin, self.s["owner_pin"]):
            self.s.update(failures=0)
            return True
        failures = self.s.get("failures", 0) + 1
        self.s["failures"] = failures
        if failures >= 3:
            self.s["locked_until"] = now + (300 if failures >= 5 else 30)
        return False

    def check_recovery_code(self, code: str) -> bool:
        stored = self.s.get("owner_pin_recovery")
        return bool(stored) and _matches(code.upper().replace("-", "").replace(" ", ""), stored)

    def apply_reset_message(self, message: str, machine_id: str, public_key_hex: str) -> bool:
        """The owner of the platform pressed Reset PIN. Works once per press, only with their signature, only for this computer."""
        try:
            data = signed.read("LBP1", message, public_key_hex)
            reset_at = float(data["reset_at"])
        except (ValueError, KeyError, TypeError):
            return False
        if data.get("machine_id") != machine_id or reset_at <= self.s.get("reset_done", 0.0):
            return False
        self.s.update(owner_pin="", owner_pin_recovery="", failures=0, locked_until=0.0, reset_done=reset_at)
        return True


class Staff:
    """Each staff member has a PIN. A manager can reset it to a temporary one that must be changed at the next sign-in."""

    def __init__(self, settings: dict):
        self.s = settings

    def add(self, staff_id: str, pin: str) -> None:
        validate_pin(pin)
        self.s[staff_id] = {"pin": _store(pin), "must_change": False}

    def reset(self, staff_id: str) -> str:
        temporary = "".join(secrets.choice("0123456789") for _ in range(4))
        while True:
            try:
                validate_pin(temporary)
                break
            except ValueError:
                temporary = "".join(secrets.choice("0123456789") for _ in range(4))
        self.s[staff_id] = {"pin": _store(temporary), "must_change": True}
        return temporary

    def sign_in(self, staff_id: str, pin: str) -> str:
        """'ok', 'must_change' (right PIN but temporary: must choose a new one first) or 'wrong'."""
        entry = self.s.get(staff_id)
        if not entry or not _matches(pin, entry["pin"]):
            return "wrong"
        return "must_change" if entry["must_change"] else "ok"

    def change(self, staff_id: str, old: str, new: str) -> None:
        if self.sign_in(staff_id, old) == "wrong":
            raise ValueError("The current PIN is wrong.")
        if new == old:
            raise ValueError("Choose a different PIN.")
        validate_pin(new)
        self.s[staff_id] = {"pin": _store(new), "must_change": False}
