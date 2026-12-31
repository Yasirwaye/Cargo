"""What the app may do, decided from the signed licence, the date and the last date it has seen. Works with no internet."""
from dataclasses import dataclass
from datetime import date

from phase0.lock import signed

DAY = 86400
DUE_SOON_DAYS = 3

ALL = {"view": True, "create": True, "edit": True, "print_existing": True, "export": True}
READ_ONLY = {"view": True, "create": False, "edit": False, "print_existing": True, "export": True}      # lock level A
EXPORT_ONLY = {"view": False, "create": False, "edit": False, "print_existing": False, "export": True}  # lock level B


@dataclass
class State:
    name: str       # ACTIVE, DUE_SOON, GRACE, LOCKED, WRONG_DATE, INVALID
    label: str      # for the header
    message: str    # for the lock screen
    can: dict       # what is allowed
    last_seen: float


def read_licence(token: str, machine_id: str, public_key_hex: str) -> dict:
    data = signed.read("LBC1", token, public_key_hex)
    if data["machine_id"] != machine_id:
        raise ValueError("This licence belongs to a different computer.")
    return data


def evaluate(token: str, machine_id: str, public_key_hex: str, now: float, last_seen: float, today: date) -> State:
    """The clock rule: the app remembers the latest moment it has seen, so winding the clock back cannot unlock it."""
    if now < last_seen - DAY:
        return State("WRONG_DATE", "Check the date", "This computer's date is wrong. Correct it and open the app again.", EXPORT_ONLY, last_seen)
    last_seen = max(now, last_seen)
    try:
        data = read_licence(token, machine_id, public_key_hex)
    except ValueError as error:
        return State("INVALID", "Not valid", str(error), EXPORT_ONLY, last_seen)
    locked_can = READ_ONLY if data["lock_level"] == "A" else EXPORT_ONLY
    if data["status"] == "LOCKED":
        return State("LOCKED", "Locked", "The service for this computer has been locked.", locked_can, last_seen)
    left = (date.fromisoformat(data["expires_at"]) - today).days
    if left < -data["grace_days"]:
        return State("LOCKED", "Payment due", "The monthly payment is due. The service is locked.", locked_can, last_seen)
    if left < 0:
        return State("GRACE", f"Overdue, locks in {data['grace_days'] + left + 1} day(s)", "The monthly payment is overdue.", ALL, last_seen)
    if left <= DUE_SOON_DAYS:
        return State("DUE_SOON", f"Payment due in {left} day(s)", "The monthly payment is due soon.", ALL, last_seen)
    return State("ACTIVE", "", "The licence is active.", ALL, last_seen)
