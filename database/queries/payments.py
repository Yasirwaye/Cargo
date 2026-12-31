import uuid
from decimal import Decimal

from database.queries import money
from database.queries.permissions import NotAllowed, require
from database.queries.shipments import totals
from sync import numbers, outbox
from sync.engine import RULES


def record_payment(db, actor_id: str, shipment_id: str, amount_minor: int, currency: str, method: str = "cash", reference: str = "", *,
                   year: int, usd_in_kes=None, allow_overpayment: bool = False, give_change_in: str = None) -> dict:
    """Money received. If the customer pays in the OTHER currency, the exchange rate used is recorded with the payment and the converted amount is stored,
    so it can never change later. If the customer hands over more than is owed and `give_change_in` names a currency, the extra is handed back and the
    change is written down as its own record. Returns the receipt number."""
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
        change = None
        if converted > balance and give_change_in:
            if balance <= 0:
                raise ValueError("Nothing is owed on this shipment, so there is nothing to give change against.")
            money.check_currency(give_change_in)
            excess = converted - balance                       # in the shipment's currency
            change_rate = None
            if give_change_in == ship["currency"]:
                handed_back = excess
            else:
                if usd_in_kes in (None, ""):
                    raise ValueError("The change is in a different currency. Enter today's USD to KES rate.")
                change_rate = money.rate_for(ship["currency"], give_change_in, usd_in_kes)
                handed_back = money.convert(excess, change_rate)
            if handed_back <= 0:
                raise ValueError("The change is too small to hand back.")
            change = {"id": str(uuid.uuid4()), "excess": excess, "to_currency": give_change_in, "to_amount_minor": handed_back, "rate": change_rate or (data.get("rate_to_shipment_ccy") if give_change_in == ship["currency"] else None)}
        elif converted > balance and not allow_overpayment:
            raise ValueError(f"This is more than the balance of {money.format_money(balance, ship['currency'])}.")
        receipt = numbers.format_reference("RCT", db.get_setting("branch_code"), year, numbers.take(conn, "receipt", year))
        data["receipt_no"] = receipt
        conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reference, receipt_no, rate_to_shipment_ccy, "
                     "amount_in_shipment_ccy_minor, received_by, created_at) VALUES (?,?,?,?,'payment',?,?,?,?,?,?,?,?,?)",
                     (pid, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, amount_minor, currency, method, data["reference"], receipt,
                      data.get("rate_to_shipment_ccy"), data.get("amount_in_shipment_ccy_minor"), actor_id, stamp))
        outbox.queue(conn, "payment.add", "payments", pid, data, actor_id)
        if change:
            exchange = {"kind": "change_given", "payment_id": pid, "shipment_id": shipment_id, "from_currency": currency, "from_amount_minor": amount_minor,
                        "to_currency": change["to_currency"], "to_amount_minor": change["to_amount_minor"], "rate": change["rate"],
                        "applied_in_shipment_ccy_minor": change["excess"], "note": ""}
            _store_exchange(conn, db, change["id"], exchange, actor_id, stamp)
    return {"id": pid, "receipt_no": receipt, "converted_minor": converted,
            "change_minor": change["to_amount_minor"] if change else 0, "change_currency": change["to_currency"] if change else None}


def _store_exchange(conn, db, xid: str, e: dict, actor_id: str, stamp: str) -> None:
    conn.execute("INSERT INTO cash_exchanges (id, tenant_id, branch_id, kind, payment_id, shipment_id, from_currency, from_amount_minor, to_currency, to_amount_minor, rate, "
                 "applied_in_shipment_ccy_minor, note, performed_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (xid, db.get_setting("tenant_id"), db.get_setting("branch_id"), e["kind"], e.get("payment_id"), e.get("shipment_id"), e["from_currency"], e["from_amount_minor"],
                  e["to_currency"], e["to_amount_minor"], e.get("rate"), e.get("applied_in_shipment_ccy_minor"), e.get("note", ""), actor_id, stamp))
    outbox.queue(conn, "cash.exchange", "cash_exchanges", xid, e, actor_id)


def record_swap(db, actor_id: str, received_currency: str, received_minor: int, paid_currency: str, paid_minor: int, note: str = "") -> str:
    """Cash swapped between the two currencies outside any shipment (for example the till needs shillings and a customer wants dollars).
    The rate is worked out from the two amounts. Only a manager or accountant records it."""
    money.check_currency(received_currency)
    money.check_currency(paid_currency)
    if received_currency == paid_currency:
        raise ValueError("A swap needs two different currencies.")
    if received_minor <= 0 or paid_minor <= 0:
        raise ValueError("Both amounts must be above zero.")
    usd, kes = (received_minor, paid_minor) if received_currency == "USD" else (paid_minor, received_minor)
    rate = format((Decimal(kes) / Decimal(usd)).quantize(Decimal("0.00000001")).normalize(), "f")
    if not 1 <= Decimal(rate) <= 10000:
        raise ValueError("Those amounts do not make a believable rate. Check them.")
    with db.get_db(write=True) as conn:
        role = require(conn, actor_id, "cash.exchange")
        if role not in RULES["swap_roles"]:
            raise NotAllowed("Only a manager or accountant can record a currency swap.")
        xid = str(uuid.uuid4())
        _store_exchange(conn, db, xid, {"kind": "currency_swap", "from_currency": received_currency, "from_amount_minor": received_minor, "to_currency": paid_currency,
                                        "to_amount_minor": paid_minor, "rate": rate, "note": note.strip()}, actor_id, outbox.now_iso())
    return xid


def list_exchanges(db, limit: int = 100) -> list:
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT x.*, u.name AS who, s.ref AS shipment_ref FROM cash_exchanges x LEFT JOIN users u ON u.id = x.performed_by "
                                              "LEFT JOIN shipments s ON s.id = x.shipment_id ORDER BY x.created_at DESC, x.rowid DESC LIMIT ?", (limit,))]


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
        if conn.execute("SELECT count(*) FROM cash_exchanges WHERE payment_id = ?", (payment_id,)).fetchone()[0]:
            raise ValueError("Change was given back on that payment, so it cannot be reversed here. Ask your supplier to correct it.")
        data = {"shipment_id": p["shipment_id"], "entry_type": "reversal", "amount_minor": p["amount_minor"], "currency": p["currency"], "method": p["method"], "reference": p["reference"],
                "reverses_payment_id": payment_id, "reason": reason.strip(), "rate_to_shipment_ccy": p["rate_to_shipment_ccy"], "amount_in_shipment_ccy_minor": p["amount_in_shipment_ccy_minor"]}
        conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reference, rate_to_shipment_ccy, amount_in_shipment_ccy_minor, "
                     "reverses_payment_id, reason, received_by, created_at) VALUES (?,?,?,?,'reversal',?,?,?,?,?,?,?,?,?,?)",
                     (rid, db.get_setting("tenant_id"), db.get_setting("branch_id"), p["shipment_id"], p["amount_minor"], p["currency"], p["method"], p["reference"], p["rate_to_shipment_ccy"],
                      p["amount_in_shipment_ccy_minor"], payment_id, reason.strip(), actor_id, stamp))
        outbox.queue(conn, "payment.add", "payments", rid, data, actor_id)
    return rid
