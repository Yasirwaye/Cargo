"""Things the PC asks the server for directly (they live only on the server): the computers of the branch, the activity log, the newest program version."""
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


def check_for_updates(api: Api, current: str = None, public_key_hex: str = "") -> dict:
    """{'state': 'current'|'available'|'too_old', 'latest', 'minimum', 'message', 'release'}: see sync.updater (the release is only present if its signature is valid)."""
    from sync import updater
    return updater.check(api, public_key_hex, current)


# ---- phone viewer accounts (made by an owner or manager; the server checks the role) ----------------------------------------------------------
def viewers(api: Api, user_id: str) -> list:
    return api.request("GET", f"/api/v1/viewers?user_id={user_id}")["viewers"]


def create_viewer(api: Api, user_id: str, name: str, pin: str) -> dict:
    return api.request("POST", "/api/v1/viewers", {"user_id": user_id, "name": name, "pin": pin})


def set_viewer_status(api: Api, user_id: str, viewer_id: str, active: bool) -> None:
    api.request("POST", "/api/v1/viewers/status", {"user_id": user_id, "id": viewer_id, "status": "ACTIVE" if active else "DISABLED"})
