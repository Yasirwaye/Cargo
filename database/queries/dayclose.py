"""End-of-day cash count, one per currency. The app shows what the drawer SHOULD hold (worked out from the day's records), the person counts, and a manager approves.
The server works the expected figure out again from its own records and that figure is the one that counts."""
import json
import uuid
from datetime import datetime, timedelta, timezone

from database.queries import money
from database.queries.permissions import NotAllowed, require
from database.queries.rates import business_date
from sync import outbox
from sync.engine import RULES

CURRENCIES = sorted(RULES["currencies"])
PARTS = ("cash_received", "cash_reversed", "change_given", "swap_in", "swap_out")


def day_range(day: str) -> tuple:
    """The business day runs midnight to midnight East Africa time (UTC+3)."""
    start = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc) - timedelta(hours=3)
    fmt = "%Y-%m-%dT%H:%M:%SZ"
    return start.strftime(fmt), (start + timedelta(days=1)).strftime(fmt)


def expected(db, day: str) -> dict:
    """{currency: {cash_received, cash_reversed, change_given, swap_in, swap_out, expected}} in minor units. Only CASH counts: M-Pesa, bank and card are not in the drawer."""
    start, end = day_range(day)
    out = {c: dict.fromkeys(PARTS, 0) for c in CURRENCIES}
    window = "created_at >= ? AND created_at < ?"
    with db.get_db() as conn:
        for cur, kind, total in conn.execute(f"SELECT currency, entry_type, SUM(amount_minor) FROM payments WHERE method = 'cash' AND {window} GROUP BY currency, entry_type", (start, end)):
            out[cur]["cash_received" if kind == "payment" else "cash_reversed"] += total
        for cur, total in conn.execute(f"SELECT to_currency, SUM(to_amount_minor) FROM cash_exchanges WHERE kind = 'change_given' AND {window} GROUP BY to_currency", (start, end)):
            out[cur]["change_given"] += total
        for cur, total in conn.execute(f"SELECT from_currency, SUM(from_amount_minor) FROM cash_exchanges WHERE kind = 'currency_swap' AND {window} GROUP BY from_currency", (start, end)):
            out[cur]["swap_in"] += total
        for cur, total in conn.execute(f"SELECT to_currency, SUM(to_amount_minor) FROM cash_exchanges WHERE kind = 'currency_swap' AND {window} GROUP BY to_currency", (start, end)):
            out[cur]["swap_out"] += total
    for d in out.values():
        d["expected"] = d["cash_received"] - d["cash_reversed"] - d["change_given"] + d["swap_in"] - d["swap_out"]
    return out


def closings(db, day: str = None, limit: int = 60) -> list:
    where, args = ("WHERE c.business_date = ?", (day, limit)) if day else ("", (limit,))
    with db.get_db() as conn:
        rows = conn.execute("SELECT c.*, u.name AS closer, d.name AS decider FROM day_closings c LEFT JOIN users u ON u.id = c.closed_by LEFT JOIN users d ON d.id = c.decided_by "
                            f"{where} ORDER BY c.business_date DESC, c.currency, c.closed_at DESC LIMIT ?", args).fetchall()
    return [dict(r, detail=json.loads(r["detail"] or "{}")) for r in rows]


def pending(db) -> list:
    return [c for c in closings(db) if c["status"] == "pending"]


def close_day(db, actor_id: str, day: str, counts: dict) -> list:
    """`counts`: {currency: {'counted_minor': int, 'note': str}}. Every currency counted is written down separately."""
    if day > business_date():
        raise ValueError("That day has not happened yet.")
    if not counts:
        raise ValueError("Count at least one currency.")
    figures, entries, rows = expected(db, day), [], []
    stamp = outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "day.close")
        for currency, entry in counts.items():
            money.check_currency(currency)
            counted, note = int(entry["counted_minor"]), (entry.get("note") or "").strip()
            if counted < 0:
                raise ValueError("A count cannot be negative.")
            if conn.execute("SELECT 1 FROM day_closings WHERE business_date = ? AND currency = ? AND status != 'rejected'", (day, currency)).fetchone():
                raise ValueError(f"{currency} for {day} is already closed.")
            figure = figures[currency]
            variance = counted - figure["expected"]
            if variance and not note:
                raise ValueError(f"{currency} is {'over' if variance > 0 else 'short'} by {money.format_money(abs(variance), currency)}: say why.")
            rows.append((str(uuid.uuid4()), currency, counted, note, figure, variance))
        for cid, currency, counted, note, figure, variance in rows:
            detail = {k: figure[k] for k in PARTS}
            conn.execute("INSERT INTO day_closings (id, tenant_id, branch_id, business_date, currency, expected_minor, counted_minor, variance_minor, detail, note, status, closed_by, closed_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,'pending',?,?)", (cid, db.get_setting("tenant_id"), db.get_setting("branch_id"), day, currency, figure["expected"], counted, variance,
                                                                       json.dumps(detail), note, actor_id, stamp))
            entries.append({"id": cid, "currency": currency, "counted_minor": counted, "note": note})
        outbox.queue(conn, "day.close", "day_closings", entries[0]["id"], {"business_date": day, "entries": entries}, actor_id)
    return [r[0] for r in rows]


def decide(db, actor_id: str, closing_id: str, approve: bool, note: str = "") -> None:
    with db.get_db(write=True) as conn:
        role = require(conn, actor_id, "day.approve")
        c = conn.execute("SELECT * FROM day_closings WHERE id = ?", (closing_id,)).fetchone()
        if not c:
            raise ValueError("Unknown closing.")
        if c["status"] != "pending":
            raise ValueError("This closing was already decided.")
        if c["closed_by"] == actor_id and role != "owner":
            raise NotAllowed("Someone else must approve a count you made yourself.")
        if not approve and not note.strip():
            raise ValueError("Say why the count is rejected.")
        conn.execute("UPDATE day_closings SET status = ?, decided_by = ?, decided_at = ?, decision_note = ? WHERE id = ?",
                     ("approved" if approve else "rejected", actor_id, outbox.now_iso(), note.strip(), closing_id))
        outbox.queue(conn, "day.approve", "day_closings", closing_id, {"decision": "approve" if approve else "reject", "note": note.strip()}, actor_id)
