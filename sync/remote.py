"""Things the PC asks the server for directly (they live only on the server): the computers of the branch, the activity log, the newest program version."""
import config
from sync.http import Api


def _version_tuple(text: str) -> tuple:
    try:
        return tuple(int(x) for x in text.strip().split("."))
    except ValueError:
        return (0,)


def devices(api: Api) -> list:
    return api.request("GET", "/api/v1/devices")["devices"]


def activity(api: Api, action_prefix: str = "", limit: int = 200) -> list:
    return api.request("GET", f"/api/v1/audit?limit={int(limit)}&action={action_prefix}")["entries"]


def check_for_updates(api: Api, current: str = None) -> dict:
    """{'state': 'current'|'available'|'too_old', 'latest', 'minimum', 'message'}. The installer itself comes from your supplier; this only tells you whether you need it."""
    current = current or config.APP_VERSION
    answer = api.request("GET", "/api/v1/version")
    latest, minimum = answer.get("latest", current), answer.get("minimum", current)
    if _version_tuple(current) < _version_tuple(minimum):
        state, message = "too_old", f"This version ({current}) is too old. Ask your supplier for version {latest} and install it."
    elif _version_tuple(current) < _version_tuple(latest):
        state, message = "available", f"Version {latest} is available (you have {current}). Ask your supplier for the installer."
    else:
        state, message = "current", f"You have the newest version ({current})."
    return {"state": state, "latest": latest, "minimum": minimum, "message": message}
