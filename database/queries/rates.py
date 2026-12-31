"""The USD to KES rate: set by a manager, shared with every PC, only ever added to. The newest row is the current rate."""
import uuid
from datetime import datetime, timedelta, timezone

from database.queries import money
from database.queries.permissions import require
from sync import outbox


def business_date() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=3)).strftime("%Y-%m-%d")    # East Africa time


def set_rate(db, actor_id: str, usd_in_kes) -> str:
    rate = money.parse_rate(usd_in_kes)
    if not 1 <= rate <= 10000:
        raise ValueError("That is not a believable USD to KES rate.")
    text, rid, stamp = format(rate.normalize(), "f"), str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "rate.set")
        conn.execute("INSERT INTO exchange_rates (id, tenant_id, branch_id, rate_date, usd_in_kes, set_by, created_at) VALUES (?,?,?,?,?,?,?)",
                     (rid, db.get_setting("tenant_id"), db.get_setting("branch_id"), business_date(), text, actor_id, stamp))
        outbox.queue(conn, "rate.set", "exchange_rates", rid, {"rate_date": business_date(), "usd_in_kes": text}, actor_id)
    return text


def current(db) -> dict:
    """{'rate': '129.5', 'date': '2027-01-01', 'set_by': 'Test Manager', 'is_today': True}, or {} when no rate has been set yet."""
    with db.get_db() as conn:
        row = conn.execute("SELECT r.usd_in_kes, r.rate_date, u.name FROM exchange_rates r LEFT JOIN users u ON u.id = r.set_by ORDER BY r.rate_date DESC, r.created_at DESC, r.rowid DESC LIMIT 1").fetchone()
    if not row:
        return {}
    return {"rate": row["usd_in_kes"], "date": row["rate_date"], "set_by": row["name"] or "", "is_today": row["rate_date"] == business_date()}


def describe(db) -> str:
    c = current(db)
    if not c:
        return "No USD to KES rate has been set yet. A manager sets it in Management."
    return f"USD 1 = KES {c['rate']}, set {'today' if c['is_today'] else 'on ' + c['date'] + ' (NOT today)'} by {c['set_by'] or 'a manager'}"
