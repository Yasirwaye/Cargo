import uuid

from database.queries import money
from database.queries.permissions import NotAllowed, require
from database.queries.shipments import totals
from sync import numbers, outbox
from sync.engine import RULES


def record_payment(db, actor_id: str, shipment_id: str, amount_minor: int, currency: str, method: str = "cash", reference: str = "", *,
                   year: int, usd_in_kes=None, allow_overpayment: bool = False) -> dict:
    """Money received. If the customer pays in the OTHER currency, the exchange rate used is recorded with the payment and the converted amount is stored,
    so it can never change later. Returns the receipt number."""
    money.check_currency(currency)
    if amount_minor <= 0:
        raise ValueError("The amount must be above zero.")
    pid, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "payment.add")
        ship = conn.execute("SELECT currency FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        data = {"shipment_id": shipment_id, "amount_minor": amount_minor, "currency": currency, "method": method, "reference": reference.strip()}
        converted = amount_minor
        if currency != ship["currency"]:
            if usd_in_kes in (None, ""):
                raise ValueError("The customer is paying in a different currency. Enter today's USD to KES rate.")
            rate = money.rate_for(currency, ship["currency"], usd_in_kes)
            converted = money.convert(amount_minor, rate)
            data.update(rate_to_shipment_ccy=rate, amount_in_shipment_ccy_minor=converted)
        balance = totals(conn, shipment_id)["balance_minor"]
        if converted > balance and not allow_overpayment:
            raise ValueError(f"This is more than the balance of {money.format_money(balance, ship['currency'])}.")
        receipt = numbers.format_reference("RCT", db.get_setting("branch_code"), year, numbers.take(conn, "receipt", year))
        data["receipt_no"] = receipt
        conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reference, receipt_no, rate_to_shipment_ccy, "
                     "amount_in_shipment_ccy_minor, received_by, created_at) VALUES (?,?,?,?,'payment',?,?,?,?,?,?,?,?,?)",
                     (pid, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, amount_minor, currency, method, data["reference"], receipt,
                      data.get("rate_to_shipment_ccy"), data.get("amount_in_shipment_ccy_minor"), actor_id, stamp))
        outbox.queue(conn, "payment.add", "payments", pid, data, actor_id)
    return {"id": pid, "receipt_no": receipt, "converted_minor": converted}


def reverse_payment(db, actor_id: str, payment_id: str, reason: str) -> str:
    """Payments are never edited or deleted. A mistake is corrected by a reversal: a new entry, by a manager or accountant, with a reason."""
    if not reason.strip():
        raise ValueError("A reversal needs a reason.")
    rid, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        role = require(conn, actor_id, "payment.add")
        if role not in RULES["reversal_roles"]:
            raise NotAllowed("Only a manager or accountant can reverse a payment.")
        p = conn.execute("SELECT * FROM payments WHERE id = ? AND entry_type = 'payment'", (payment_id,)).fetchone()
        if not p:
            raise ValueError("Unknown payment.")
        if conn.execute("SELECT count(*) FROM payments WHERE reverses_payment_id = ?", (payment_id,)).fetchone()[0]:
            raise ValueError("That payment was already reversed.")
        data = {"shipment_id": p["shipment_id"], "entry_type": "reversal", "amount_minor": p["amount_minor"], "currency": p["currency"], "method": p["method"], "reference": p["reference"],
                "reverses_payment_id": payment_id, "reason": reason.strip(), "rate_to_shipment_ccy": p["rate_to_shipment_ccy"], "amount_in_shipment_ccy_minor": p["amount_in_shipment_ccy_minor"]}
        conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reference, rate_to_shipment_ccy, amount_in_shipment_ccy_minor, "
                     "reverses_payment_id, reason, received_by, created_at) VALUES (?,?,?,?,'reversal',?,?,?,?,?,?,?,?,?,?)",
                     (rid, db.get_setting("tenant_id"), db.get_setting("branch_id"), p["shipment_id"], p["amount_minor"], p["currency"], p["method"], p["reference"], p["rate_to_shipment_ccy"],
                      p["amount_in_shipment_ccy_minor"], payment_id, reason.strip(), actor_id, stamp))
        outbox.queue(conn, "payment.add", "payments", rid, data, actor_id)
    return rid
