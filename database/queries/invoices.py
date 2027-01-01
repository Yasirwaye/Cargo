"""Invoices. An invoice has a number from the branch's own series (INV-NBO-2027-000001), shows the charges exactly as they were when it was issued, and is never
edited or deleted: a wrong one is VOIDED (with a reason) and a new one issued with a new number. Voiding an invoice changes no money: balances come from charges and payments."""
import json
import uuid

from database.queries import money
from database.queries.permissions import require
from sync import numbers, outbox


def active_for(db, shipment_id: str):
    with db.get_db() as conn:
        row = conn.execute("SELECT * FROM invoices WHERE shipment_id = ? AND status = 'issued' ORDER BY issued_at DESC LIMIT 1", (shipment_id,)).fetchone()
    return dict(row) if row else None


def for_shipment(db, shipment_id: str) -> list:
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT i.*, u.name AS issuer FROM invoices i LEFT JOIN users u ON u.id = i.issued_by WHERE i.shipment_id = ? ORDER BY i.issued_at, i.invoice_no", (shipment_id,))]


def get(db, invoice_id: str) -> dict:
    with db.get_db() as conn:
        row = conn.execute("SELECT i.*, u.name AS issuer, v.name AS voider FROM invoices i LEFT JOIN users u ON u.id = i.issued_by LEFT JOIN users v ON v.id = i.voided_by WHERE i.id = ?", (invoice_id,)).fetchone()
    if not row:
        raise ValueError("Unknown invoice.")
    return dict(row, lines=json.loads(row["lines"]), bill_to=json.loads(row["bill_to"] or "{}"))


def issue(db, actor_id: str, shipment_id: str, *, year: int) -> dict:
    """Issue the invoice for a shipment's charges as they are now. One invoice at a time per shipment."""
    invoice_id, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "invoice.issue")
        ship = conn.execute("SELECT s.*, c.name AS customer_name, c.phone AS customer_phone FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        if ship["derived_status"] == "CANCELLED":
            raise ValueError("A cancelled shipment cannot be invoiced.")
        current = conn.execute("SELECT invoice_no FROM invoices WHERE shipment_id = ? AND status = 'issued'", (shipment_id,)).fetchone()
        if current:
            raise ValueError(f"This shipment already has invoice {current['invoice_no']}. Void it first (with a reason) to issue another.")
        charges = conn.execute("SELECT kind, description, amount_minor FROM shipment_charges WHERE shipment_id = ? ORDER BY created_at, rowid", (shipment_id,)).fetchall()
        lines = [[f"{c['kind'].title()} {c['description']}".strip(), c["amount_minor"]] for c in charges]
        total = sum(line[1] for line in lines)
        if not lines or total <= 0:
            raise ValueError("There is nothing to invoice yet: add the charges first.")
        number = numbers.format_reference("INV", db.get_setting("branch_code"), year, numbers.take(conn, "invoice", year))
        bill_to = {"name": ship["customer_name"] or json.loads(ship["sender_snapshot"] or "{}").get("name", ""), "phone": ship["customer_phone"] or ""}
        conn.execute("INSERT INTO invoices (id, tenant_id, branch_id, shipment_id, invoice_no, currency, total_minor, lines, bill_to, status, issued_by, issued_at) VALUES (?,?,?,?,?,?,?,?,?,'issued',?,?)",
                     (invoice_id, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, number, ship["currency"], total, json.dumps(lines), json.dumps(bill_to), actor_id, stamp))
        outbox.queue(conn, "invoice.issue", "invoices", invoice_id, {"shipment_id": shipment_id, "invoice_no": number, "currency": ship["currency"], "total_minor": total, "lines": lines, "bill_to": bill_to}, actor_id)
    return {"id": invoice_id, "invoice_no": number, "total_minor": total, "currency": ship["currency"]}


def void(db, actor_id: str, invoice_id: str, reason: str) -> None:
    if not reason.strip():
        raise ValueError("Voiding an invoice needs a reason.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "invoice.void")
        inv = conn.execute("SELECT status FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
        if not inv:
            raise ValueError("Unknown invoice.")
        if inv["status"] != "issued":
            raise ValueError("This invoice was already voided.")
        conn.execute("UPDATE invoices SET status = 'voided', voided_by = ?, voided_at = ?, void_reason = ? WHERE id = ?", (actor_id, outbox.now_iso(), reason.strip(), invoice_id))
        outbox.queue(conn, "invoice.void", "invoices", invoice_id, {"reason": reason.strip()}, actor_id)


def describe(invoice: dict) -> str:
    text = f"{invoice['invoice_no']}  {money.format_money(invoice['total_minor'], invoice['currency'])}"
    return text + (f"  VOIDED: {invoice['void_reason']}" if invoice["status"] == "voided" else "")
