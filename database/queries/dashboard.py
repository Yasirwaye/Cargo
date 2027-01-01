"""The numbers on the Home page, all worked out from this computer's own copy of the data. Money is always per currency."""
from datetime import date, timedelta

from database.queries import dayclose, operations, rates, review, shipments
from sync import problems
from sync.engine import RULES


def _window(db, day: str) -> tuple:
    return dayclose.day_range(day)


def summary(db) -> dict:
    today = rates.business_date()
    start, end = _window(db, today)
    with db.get_db() as conn:
        registered = conn.execute("SELECT count(*) FROM shipments WHERE voided_at IS NULL AND created_at >= ? AND created_at < ?", (start, end)).fetchone()[0]
        last7 = []
        for back in range(6, -1, -1):
            day = (date.fromisoformat(today) - timedelta(days=back)).isoformat()
            a, b = _window(db, day)
            last7.append((day, conn.execute("SELECT count(*) FROM shipments WHERE voided_at IS NULL AND created_at >= ? AND created_at < ?", (a, b)).fetchone()[0]))
        received = {cur: total for cur, total in conn.execute("SELECT currency, SUM(CASE WHEN entry_type = 'payment' THEN amount_minor ELSE -amount_minor END) FROM payments WHERE created_at >= ? AND created_at < ? GROUP BY currency ORDER BY currency", (start, end))}
        delivered_today = conn.execute("SELECT count(*) FROM shipment_events WHERE type = 'DELIVERED' AND validation_state = 'accepted' AND occurred_at >= ? AND occurred_at < ?", (start, end)).fetchone()[0]
    waiting_counts, review_open = len(dayclose.pending(db)), len(review.list_open(db))
    board = operations.board(db)
    counts = {key: len(items) for key, items in board.items()}
    ageing = sum(1 for items in board.values() for s in items if s["old"])
    owed = shipments.outstanding(db)
    attention = []
    if counts["waiting"]:
        attention.append(("Parcels waiting to be received", counts["waiting"], "operations", "clock"))
    if counts["problem"]:
        attention.append(("Parcels on hold or with a problem", counts["problem"], "operations", "alert"))
    if ageing:
        attention.append((f"Parcels in the same step for {RULES['aging_days_warning']}+ days", ageing, "operations", "alert"))
    if waiting_counts:
        attention.append(("Day cash counts waiting for approval", waiting_counts, "day_close", "cash"))
    if review_open:
        attention.append(("Items waiting for a manager's decision", review_open, "review", "flag"))
    from database.queries import staff
    waiting_people = sum(1 for p in staff.list_staff(db) if p["approval"] == "pending")
    if waiting_people:
        attention.append(("New accounts waiting for your approval", waiting_people, "staff", "check"))
    refused = len(problems.refused(db))
    if refused:
        attention.append(("Changes the server refused (read why)", refused, "management", "alert"))
    return {"today": today, "registered_today": registered, "last7": last7, "received_today": received, "delivered_today": delivered_today, "counts": counts, "ageing": ageing,
            "owed": owed["by_currency"], "owed_shipments": len(owed["shipments"]), "attention": attention, "recent": shipments.list_shipments(db, limit=8)}
