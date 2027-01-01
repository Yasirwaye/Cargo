"""'Keep me signed in on this computer': the last person who asked for it is signed in again when the program opens, for 12 hours after their last activity.
Signing out, switching the person off, or the time running out ends it. The PIN is never stored."""
import json
import time

HOURS = 12


def remember(db, user_id: str, clock=time.time) -> None:
    db.set_setting("remember_user", json.dumps({"user_id": user_id, "at": clock()}))


def forget(db) -> None:
    db.set_setting("remember_user", "")


def touch(db, clock=time.time) -> None:
    raw = db.get_setting("remember_user")
    if raw:
        try:
            data = json.loads(raw)
        except ValueError:
            return
        data["at"] = clock()
        db.set_setting("remember_user", json.dumps(data))


def remembered(db, accounts, clock=time.time):
    """The user dict to sign in automatically, or None."""
    raw = db.get_setting("remember_user")
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if clock() - float(data.get("at", 0)) > HOURS * 3600:
        return None
    person = next((u for u in accounts.users() if u["id"] == data.get("user_id")), None)
    if not person or person["no_pin"] or person["must_change_pin"] or accounts.offline_expired():        # the 7-day offline rule still applies
        return None
    return person
