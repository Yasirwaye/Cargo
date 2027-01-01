"""The six reports. Each one is worked out from the records on this computer and returns a Report that the screen shows and that can be written to CSV.

Money is NEVER added across currencies: every amount is in one currency column or has a Currency column beside it.
Days are East Africa days (midnight to midnight, UTC+3), the same as day closing.
"""
import csv
import json
from dataclasses import dataclass, field
from datetime import date, timedelta

from database.queries import dayclose, money, reference, shipments
from database.queries.permissions import NotAllowed, role_of
from database.queries.rates import business_date
from sync.engine import RULES

CURRENCIES = sorted(RULES["currencies"])


@dataclass
class Report:
    key: str
    title: str
    columns: list                                  # [(name, kind)]: kind is text, int, kg, 'money' (currency is in the row's `currency_col`) or 'money:KES'
    rows: list
    currency_col: int = None
    note: str = ""
    params: dict = field(default_factory=dict)

    def cell(self, row: list, index: int) -> str:
        """The value as people read it on screen."""
        value, kind = row[index], self.columns[index][1]
        if value is None or value == "":
            return ""
        if kind.startswith("money"):
            return f"{value / 100:,.2f}"
        if kind == "kg":
            return f"{value / 1000:,.1f}"
        return str(value)

    def plain(self, row: list, index: int) -> str:
        """The value for a spreadsheet: plain numbers, no thousands separators, amounts in major units."""
        value, kind = row[index], self.columns[index][1]
        if value is None:
            return ""
        if kind.startswith("money"):
            return f"{value / 100:.2f}"
        if kind == "kg":
            return f"{value / 1000:.3f}"
        return str(value)


def _window(start: str, end: str) -> tuple:
    a, _ = dayclose.day_range(start)
    _, b = dayclose.day_range(end)
    if a >= b:
        raise ValueError("The end day cannot be before the start day.")
    return a, b


def _check_day(text: str) -> str:
    try:
        date.fromisoformat(text)
    except ValueError:
        raise ValueError("Write days like 2027-01-31.") from None
    return text


def _name(conn, user_id) -> str:
    return (conn.execute("SELECT name FROM users WHERE id = ?", (user_id,)).fetchone() or [""])[0] or ""


# ---- 1. daily summary ----------------------------------------------------------------------------------------------------
def daily_summary(db, day: str) -> Report:
    _check_day(day)
    a, b = _window(day, day)
    rows = []
    with db.get_db() as conn:
        one = lambda sql, *args: conn.execute(sql, args).fetchone()[0] or 0  # noqa: E731
        rows.append(["Shipments registered", "", one("SELECT count(*) FROM shipments WHERE created_at >= ? AND created_at < ?", a, b), None])
        rows.append(["Packages registered", "", one("SELECT count(*) FROM shipment_packages WHERE created_at >= ? AND created_at < ?", a, b), None])
        for label, kind in (("Handed to a carrier", "HANDED_TO_CARRIER"), ("Delivered", "DELIVERED"), ("Put on hold", "ON_HOLD"), ("Problems reported", "EXCEPTION")):
            rows.append([label, "", one("SELECT count(*) FROM shipment_events WHERE type = ? AND validation_state = 'accepted' AND occurred_at >= ? AND occurred_at < ?", kind, a, b), None])
        for cur, total, n in conn.execute("SELECT s.currency, SUM(c.amount_minor), count(DISTINCT c.shipment_id) FROM shipment_charges c JOIN shipments s ON s.id = c.shipment_id "
                                          "WHERE c.created_at >= ? AND c.created_at < ? GROUP BY s.currency ORDER BY s.currency", (a, b)):
            rows.append(["Billed (charges added)", cur, n, total])
        for cur, method, entry, total, n in conn.execute("SELECT currency, method, entry_type, SUM(amount_minor), count(*) FROM payments WHERE created_at >= ? AND created_at < ? "
                                                         "GROUP BY currency, method, entry_type ORDER BY currency, method, entry_type", (a, b)):
            rows.append([f"{'Payments received' if entry == 'payment' else 'Payments reversed'}: {reference.payment_label(db, method)}", cur, n, total])
        for cur, total, n in conn.execute("SELECT to_currency, SUM(to_amount_minor), count(*) FROM cash_exchanges WHERE kind = 'change_given' AND created_at >= ? AND created_at < ? GROUP BY to_currency", (a, b)):
            rows.append(["Change given back", cur, n, total])
        for f, t, paid, got, n in conn.execute("SELECT from_currency, to_currency, SUM(to_amount_minor), SUM(from_amount_minor), count(*) FROM cash_exchanges WHERE kind = 'currency_swap' "
                                               "AND created_at >= ? AND created_at < ? GROUP BY from_currency, to_currency", (a, b)):
            rows.append([f"Currency swap: received {f}", f, n, got])
            rows.append([f"Currency swap: paid out {t}", t, n, paid])
        for cur, status, total, n in conn.execute("SELECT currency, status, SUM(total_minor), count(*) FROM invoices WHERE issued_at >= ? AND issued_at < ? GROUP BY currency, status ORDER BY currency, status", (a, b)):
            rows.append([f"Invoices {'issued' if status == 'issued' else 'voided'} (by issue date)", cur, n, total])
        for c in conn.execute("SELECT currency, counted_minor, variance_minor, status FROM day_closings WHERE business_date = ? ORDER BY currency, closed_at", (day,)):
            rows.append([f"Day closing ({c['status']}): cash counted, difference {money.format_money(c['variance_minor'], c['currency'])}", c["currency"], None, c["counted_minor"]])
        rows.append(["Open parcels right now (not delivered or cancelled)", "", one("SELECT count(*) FROM shipments WHERE voided_at IS NULL AND derived_status NOT IN ('DELIVERED','CANCELLED','RETURNED','CLOSED_LOST')"), None])
    return Report("daily_summary", f"Daily summary for {day}", [("Measure", "text"), ("Currency", "text"), ("Count", "int"), ("Amount", "money")], rows, currency_col=1, params={"day": day},
                  note="The last line is a count as at this moment, not as at the end of that day.")


# ---- 2. shipments by status / carrier / destination ------------------------------------------------------------------------------
GROUPS = {"status": ("Status", "s.derived_status"), "carrier": ("Carrier", "CASE WHEN s.carrier = '' THEN '(not booked)' ELSE s.carrier END"),
          "destination": ("Destination", "CASE WHEN s.destination_country = '' THEN '(unknown)' ELSE s.destination_country END")}


def shipments_breakdown(db, start: str, end: str, group_by: str = "status") -> Report:
    if group_by not in GROUPS:
        raise ValueError("Group by status, carrier or destination.")
    a, b = _window(_check_day(start), _check_day(end))
    title, expr = GROUPS[group_by]
    billed = ", ".join(f"COALESCE(SUM(CASE WHEN s.currency = '{c}' THEN (SELECT SUM(amount_minor) FROM shipment_charges WHERE shipment_id = s.id) END), 0)" for c in CURRENCIES)
    with db.get_db() as conn:
        data = conn.execute(f"SELECT {expr} AS g, count(*) AS n, COALESCE(SUM((SELECT count(*) FROM shipment_packages p WHERE p.shipment_id = s.id AND p.voided_at IS NULL)), 0) AS pk, "
                            f"COALESCE(SUM((SELECT SUM(weight_g) FROM shipment_packages p WHERE p.shipment_id = s.id AND p.voided_at IS NULL)), 0) AS w, {billed} "
                            f"FROM shipments s WHERE s.voided_at IS NULL AND s.created_at >= ? AND s.created_at < ? GROUP BY g ORDER BY n DESC, g", (a, b)).fetchall()
    rows = [list(r) for r in data]
    if rows:
        rows.append(["TOTAL", *[sum(r[i] for r in data) for i in range(1, 4 + len(CURRENCIES))]])
    return Report("shipments_breakdown", f"Shipments by {title.lower()}, {start} to {end}",
                  [(title, "text"), ("Shipments", "int"), ("Packages", "int"), ("Weight (kg)", "kg"), *[(f"Billed {c}", f"money:{c}") for c in CURRENCIES]], rows,
                  params={"start": start, "end": end, "group_by": group_by}, note="Shipments registered in the period (cancelled ones included). Billed = all charges added so far, per shipment currency.")


# ---- 3. revenue and cash by currency ----------------------------------------------------------------------------------------------
def revenue_and_cash(db, start: str, end: str) -> Report:
    a, b = _window(_check_day(start), _check_day(end))
    rows = []
    with db.get_db() as conn:
        for cur, kind, total in conn.execute("SELECT s.currency, c.kind, SUM(c.amount_minor) FROM shipment_charges c JOIN shipments s ON s.id = c.shipment_id WHERE c.created_at >= ? AND c.created_at < ? "
                                             "GROUP BY s.currency, c.kind ORDER BY s.currency, c.kind", (a, b)):
            rows.append(["Billed", kind.title(), cur, total])
        nets = {}
        for cur, in conn.execute("SELECT DISTINCT s.currency FROM shipment_charges c JOIN shipments s ON s.id = c.shipment_id WHERE c.created_at >= ? AND c.created_at < ?", (a, b)):
            nets[cur] = sum(r[3] for r in rows if r[0] == "Billed" and r[2] == cur)
        for cur in sorted(nets):
            rows.append(["Billed", "NET BILLED", cur, nets[cur]])
        received, reversed_ = {}, {}
        for cur, method, entry, total in conn.execute("SELECT currency, method, entry_type, SUM(amount_minor) FROM payments WHERE created_at >= ? AND created_at < ? GROUP BY currency, method, entry_type ORDER BY currency, method", (a, b)):
            rows.append(["Money received" if entry == "payment" else "Money reversed", reference.payment_label(db, method), cur, total])
            (received if entry == "payment" else reversed_)[cur] = (received if entry == "payment" else reversed_).get(cur, 0) + total
        change = {cur: total for cur, total in conn.execute("SELECT to_currency, SUM(to_amount_minor) FROM cash_exchanges WHERE kind = 'change_given' AND created_at >= ? AND created_at < ? GROUP BY to_currency", (a, b))}
        for cur, total in sorted(change.items()):
            rows.append(["Change given back", "", cur, total])
        for cur in sorted(set(received) | set(reversed_) | set(change)):
            rows.append(["Money kept", "NET RECEIVED (received - reversed - change)", cur, received.get(cur, 0) - reversed_.get(cur, 0) - change.get(cur, 0)])
        for f, t, got, paid in conn.execute("SELECT from_currency, to_currency, SUM(from_amount_minor), SUM(to_amount_minor) FROM cash_exchanges WHERE kind = 'currency_swap' AND created_at >= ? AND created_at < ? GROUP BY from_currency, to_currency", (a, b)):
            rows.append(["Currency swaps", "Received", f, got])
            rows.append(["Currency swaps", "Paid out", t, paid])
    return Report("revenue_and_cash", f"Revenue and cash by currency, {start} to {end}", [("Section", "text"), ("Item", "text"), ("Currency", "text"), ("Amount", "money")], rows, currency_col=2,
                  params={"start": start, "end": end}, note="Billed is in the shipment's currency. Money received is in the currency the customer paid in (not converted). Currencies are never added together.")


# ---- 4. outstanding balances ---------------------------------------------------------------------------------------------------------
def outstanding(db) -> Report:
    found = shipments.outstanding(db)["shipments"]
    today = date.fromisoformat(business_date())
    rows = []
    for s in sorted(found, key=lambda s: (s["currency"], s["created_at"])):
        age = max(0, (today - date.fromisoformat(s["created_at"][:10])).days)
        rows.append([s["ref"], s["customer"] or "", s["status"], s["created_at"][:10], age, s["currency"], s["billed"], s["paid"], s["balance"]])
    for cur in CURRENCIES:
        part = [r for r in rows if r[5] == cur]
        if part:
            rows.append([f"TOTAL {cur}", "", "", "", "", cur, sum(r[6] for r in part), sum(r[7] for r in part), sum(r[8] for r in part)])
    return Report("outstanding", "Outstanding balances", [("Reference", "text"), ("Customer", "text"), ("Status", "text"), ("Registered", "text"), ("Days", "int"), ("Currency", "text"),
                                                             ("Billed", "money"), ("Paid", "money"), ("Owed", "money")], rows, currency_col=5, note="As at now. Cancelled shipments are left out.")


# ---- 5. cash reconciliation -----------------------------------------------------------------------------------------------------------
def cash_reconciliation(db, start: str, end: str) -> Report:
    first, last = date.fromisoformat(_check_day(start)), date.fromisoformat(_check_day(end))
    if last < first:
        raise ValueError("The end day cannot be before the start day.")
    if (last - first).days > 92:
        raise ValueError("Choose at most 93 days at a time.")
    rows, day = [], first
    closed = {(c["business_date"], c["currency"]): c for c in reversed(dayclose.closings(db, limit=2000)) if c["status"] != "rejected"}
    while day <= last:
        text = day.isoformat()
        figures = dayclose.expected(db, text)
        for cur in CURRENCIES:
            c = closed.get((text, cur))
            expected = c["expected_minor"] if c else figures[cur]["expected"]
            if c:
                rows.append([text, cur, expected, c["counted_minor"], c["variance_minor"], c["status"].title(), c["closer"] or "", c["decider"] or "", c["note"]])
            elif expected or any(figures[cur][k] for k in dayclose.PARTS):
                rows.append([text, cur, expected, None, None, "NOT CLOSED", "", "", ""])
        day += timedelta(days=1)
    return Report("cash_reconciliation", f"Cash reconciliation, {start} to {end}", [("Day", "text"), ("Currency", "text"), ("Expected", "money"), ("Counted", "money"), ("Difference", "money"),
                                                                                      ("Status", "text"), ("Counted by", "text"), ("Decided by", "text"), ("Note", "text")], rows, currency_col=1,
                  params={"start": start, "end": end}, note="Only cash counts. A day with cash movement and no closing shows NOT CLOSED.")


# ---- 6. staff activity ------------------------------------------------------------------------------------------------------------------
def staff_activity(db, start: str, end: str) -> Report:
    a, b = _window(_check_day(start), _check_day(end))
    rows = []
    with db.get_db() as conn:
        for u in conn.execute("SELECT id, name, role, status FROM users ORDER BY name").fetchall():
            n = lambda sql: conn.execute(sql, (u["id"], a, b)).fetchone()[0] or 0  # noqa: E731
            got = {c: conn.execute("SELECT COALESCE(SUM(amount_minor), 0) FROM payments WHERE received_by = ? AND entry_type = 'payment' AND currency = ? AND created_at >= ? AND created_at < ?", (u["id"], c, a, b)).fetchone()[0] for c in CURRENCIES}
            row = [u["name"] + ("" if u["status"] == "active" else " (switched off)"), u["role"],
                   n("SELECT count(*) FROM shipments WHERE created_by = ? AND created_at >= ? AND created_at < ?"),
                   n("SELECT count(*) FROM payments WHERE received_by = ? AND entry_type = 'payment' AND created_at >= ? AND created_at < ?"),
                   n("SELECT count(*) FROM payments WHERE received_by = ? AND entry_type = 'reversal' AND created_at >= ? AND created_at < ?"),
                   n("SELECT count(*) FROM shipment_events WHERE actor_user_id = ? AND created_at >= ? AND created_at < ?"),
                   n("SELECT count(*) FROM print_jobs WHERE printed_by = ? AND created_at >= ? AND created_at < ?"),
                   n("SELECT count(*) FROM day_closings WHERE closed_by = ? AND closed_at >= ? AND closed_at < ?"), *[got[c] for c in CURRENCIES]]
            if any(row[2:8]) or any(got.values()):
                rows.append(row)
    return Report("staff_activity", f"Staff activity, {start} to {end}", [("Staff", "text"), ("Role", "text"), ("Shipments registered", "int"), ("Payments taken", "int"), ("Reversals", "int"),
                                                                           ("Steps recorded", "int"), ("Documents printed", "int"), ("Day counts", "int"), *[(f"Received {c}", f"money:{c}") for c in CURRENCIES]],
                  rows, params={"start": start, "end": end}, note="Steps recorded include receiving, packing, holds, manifests and deliveries.")


# ---- 7. invoices -------------------------------------------------------------------------------------------------------------------------
def invoices_report(db, start: str, end: str) -> Report:
    a, b = _window(_check_day(start), _check_day(end))
    rows = []
    with db.get_db() as conn:
        for i in conn.execute("SELECT i.*, s.ref, u.name AS issuer, v.name AS voider FROM invoices i JOIN shipments s ON s.id = i.shipment_id LEFT JOIN users u ON u.id = i.issued_by LEFT JOIN users v ON v.id = i.voided_by "
                              "WHERE i.issued_at >= ? AND i.issued_at < ? ORDER BY i.currency, i.invoice_no", (a, b)):
            bill_to = json.loads(i["bill_to"] or "{}").get("name", "")
            rows.append([i["invoice_no"], i["issued_at"][:10], i["ref"], bill_to, i["currency"], i["total_minor"], "Issued" if i["status"] == "issued" else "VOIDED", i["issuer"] or "", i["void_reason"] if i["status"] == "voided" else ""])
    for cur in CURRENCIES:
        part = [r for r in rows if r[4] == cur and r[6] == "Issued"]
        if part:
            rows.append([f"TOTAL ISSUED {cur}", "", "", "", cur, sum(r[5] for r in part), f"{len(part)} invoice(s)", "", ""])
    return Report("invoices", f"Invoices, {start} to {end}", [("Invoice", "text"), ("Date", "text"), ("Shipment", "text"), ("Billed to", "text"), ("Currency", "text"), ("Total", "money"),
                                                             ("Status", "text"), ("Issued by", "text"), ("Void reason", "text")], rows, currency_col=4, params={"start": start, "end": end},
                  note="Voided invoices stay in the list and are not counted in the totals. The number series is never reused.")


# ---- running and exporting ------------------------------------------------------------------------------------------------------------------
REPORTS = {"daily_summary": "Daily summary", "shipments_breakdown": "Shipments by status, carrier or destination", "revenue_and_cash": "Revenue and cash by currency",
           "outstanding": "Outstanding balances", "cash_reconciliation": "Cash reconciliation", "staff_activity": "Staff activity", "invoices": "Invoices (issued and voided)"}


def allowed(role: str) -> list:
    return [k for k in REPORTS if role in RULES["report_roles"].get(k, RULES["report_roles"]["default"])]


def run(db, user_id: str, key: str, **params) -> Report:
    with db.get_db() as conn:
        role = role_of(conn, user_id)
    if key not in allowed(role):
        raise NotAllowed(f"A {role} may not open this report.")
    today = business_date()
    if key == "daily_summary":
        return daily_summary(db, params.get("day") or today)
    if key == "shipments_breakdown":
        return shipments_breakdown(db, params.get("start") or today, params.get("end") or today, params.get("group_by", "status"))
    if key == "revenue_and_cash":
        return revenue_and_cash(db, params.get("start") or today, params.get("end") or today)
    if key == "outstanding":
        return outstanding(db)
    if key == "cash_reconciliation":
        return cash_reconciliation(db, params.get("start") or today, params.get("end") or today)
    if key == "invoices":
        return invoices_report(db, params.get("start") or today, params.get("end") or today)
    return staff_activity(db, params.get("start") or today, params.get("end") or today)


def to_csv(report: Report, path) -> int:
    """Writes the report as a spreadsheet file (UTF-8 with a byte-order mark so Excel reads it right). Amounts are in major units (1500.00)."""
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow([name for name, _ in report.columns])
        for row in report.rows:
            writer.writerow([report.plain(row, i) for i in range(len(report.columns))])
    return len(report.rows)
