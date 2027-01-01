"""The licence on this PC: fetch it, check its signature, and decide what the app may do. The decision works with no internet."""
import json
import logging
import time
from datetime import date

from licensing import lockstate
from sync.http import ClockWrong, Locked, Offline, Refused

logger = logging.getLogger("labuuh.licence")


class LicenceService:
    def __init__(self, db, api, machine_id: str, public_key_hex: str = "", *, clock=time.time, today=date.today):
        self.db, self.api, self.machine_id, self.clock, self.today = db, api, machine_id, clock, today
        self._public_key = public_key_hex
        self.last_problem = ""     # why the last refresh failed: "offline", "clock", "locked", "refused" or "invalid"; "" when it worked

    @property
    def public_key(self) -> str:
        return self._public_key or self.db.get_setting("licence_public_key")

    def current(self) -> lockstate.State:
        """What the app may do right now. Remembers the latest moment it has seen, so winding the clock back cannot unlock it."""
        token = self.db.get_setting("licence_token")
        last_seen = float(self.db.get_setting("licence_last_seen", "0"))
        if not token:
            return lockstate.State("NO_LICENCE", "Not activated", "Connect to the internet once to activate this computer.", lockstate.EXPORT_ONLY, last_seen)
        state = lockstate.evaluate(token, self.machine_id, self.public_key, self.clock(), last_seen, self.today())
        if state.last_seen != last_seen:
            self.db.set_setting("licence_last_seen", state.last_seen)
        return state

    def features(self) -> dict:
        """The company's feature switches from the last licence (everything is on when nothing was said)."""
        try:
            return json.loads(self.db.get_setting("features", "{}") or "{}")
        except ValueError:
            return {}

    def details(self) -> dict:
        """What the signed licence says, for the Subscription page: {} when there is no valid licence on this computer."""
        token = self.db.get_setting("licence_token")
        if not token:
            return {}
        try:
            data = lockstate.read_licence(token, self.machine_id, self.public_key)
        except ValueError:
            return {}
        left = (date.fromisoformat(data["expires_at"]) - self.today()).days
        return {"status": data["status"], "paid_until": data["expires_at"], "days_left": left, "grace_days": data["grace_days"], "lock_level": data["lock_level"], "features": data.get("features") or {}}

    def refresh(self) -> bool:
        """Ask the server for the licence. True if a valid newer one was saved. Offline is not an error: the saved licence keeps working."""
        self.last_problem = ""
        try:
            token = self.api.request("GET", "/api/v1/license")["token"]
        except Offline:
            self.last_problem = "offline"
            return False
        except ClockWrong:
            self.last_problem = "clock"
            return False
        except Locked:
            self.last_problem = "locked"
            return False
        except Refused as error:
            logger.warning("Licence request refused: %s", error)
            self.last_problem = "refused"
            return False
        try:
            data = lockstate.read_licence(token, self.machine_id, self.public_key)
        except ValueError as error:
            logger.warning("Licence from the server was refused: %s", error)
            self.last_problem = "invalid"
            return False
        if data["issued_at"] < float(self.db.get_setting("licence_issued_at", "0")):
            return False                                    # an older licence must never replace a newer one
        self.db.set_setting("features", json.dumps(data.get("features") or {}))      # the company's switches travel inside the signed licence
        self.db.set_setting("licence_token", token)
        self.db.set_setting("licence_issued_at", data["issued_at"])
        self.db.set_setting("licence_last_seen", max(self.clock(), float(self.db.get_setting("licence_last_seen", "0"))))
        return True
