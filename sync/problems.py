"""Changes the server refused. Staff must be told: a refused change disappears from the screen, so it is listed until someone has read it."""
import json
from datetime import datetime, timedelta, timezone

from sync.outbox import now_iso

OPS = {"customer.upsert": "customer", "shipment.create": "shipment", "shipment.update": "shipment change", "package.upsert": "package", "charge.add": "charge",
       "payment.add": "payment", "event.add": "status step", "user.upsert": "staff account", "user.set_pin": "PIN change", "review.resolve": "review decision", "rate.set": "exchange rate", "user.register": "new account"}


def refused(db, limit: int = 20) -> list:
    with db.get_db() as conn:
        rows = conn.execute("SELECT payload, result, created_at FROM outbox WHERE state = 'rejected' ORDER BY n DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        payload, result = json.loads(r["payload"]), json.loads(r["result"] or "{}")
        data = payload.get("data", {})
        what = OPS.get(payload["op"], payload["op"])
        detail = data.get("ref") or data.get("name") or data.get("amount_minor") or ""
        reason = result.get("detail", "refused")
        if reason.startswith("Unknown operation"):                                   # the server was older than the program when this was sent
            reason = "The server was out of date when this was sent (it has been updated since). Please do it again."
        out.append({"when": r["created_at"], "what": f"{what} {detail}".strip(), "reason": reason})
    return out


def tidy(db) -> int:
    """Refusals that can never be acted on must not nag for ever: ones caused by an out-of-date server ("Unknown operation"; the server has been updated since) and ones
    older than two weeks that somebody had every chance to read. Returns how many were removed."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with db.get_db(write=True) as conn:
        return conn.execute("DELETE FROM outbox WHERE state = 'rejected' AND (result LIKE '%Unknown operation%' OR created_at < ?)", (cutoff,)).rowcount


def count(db) -> int:
    with db.get_db() as conn:
        return conn.execute("SELECT count(*) FROM outbox WHERE state = 'rejected'").fetchone()[0]


def clear(db) -> int:
    with db.get_db(write=True) as conn:
        return conn.execute("DELETE FROM outbox WHERE state = 'rejected'").rowcount
