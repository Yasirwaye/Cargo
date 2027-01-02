import json
import uuid

import config
from database.queries import money
from database.queries.permissions import NotAllowed, require
from sync import numbers, outbox
from sync.engine import RULES

CHARGE_KINDS = ("freight", "packaging", "insurance", "discount", "other")
BILLED = "COALESCE((SELECT SUM(amount_minor) FROM shipment_charges WHERE shipment_id = s.id), 0)"
# money in, minus reversals, minus any change that was handed back to the customer
PAID = ("(COALESCE((SELECT SUM(CASE WHEN entry_type = 'payment' THEN COALESCE(amount_in_shipment_ccy_minor, amount_minor) "
        "ELSE -COALESCE(amount_in_shipment_ccy_minor, amount_minor) END) FROM payments WHERE shipment_id = s.id), 0) "
        "- COALESCE((SELECT SUM(applied_in_shipment_ccy_minor) FROM cash_exchanges WHERE shipment_id = s.id AND kind = 'change_given'), 0))")
FROZEN_MESSAGE = "This shipment is locked because it is on a manifest or was handed to the carrier. A manager must unlock it first."


def is_frozen(conn, shipment_id: str) -> bool:
    """On a manifest or handed over: carrier, tracking number, weights and sizes can no longer be changed (until a manager unlocks it)."""
    row = conn.execute("SELECT locked_at, derived_status FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
    return bool(row and (row["locked_at"] or row["derived_status"] == "MANIFESTED"))


def chargeable_weight_g(package: dict) -> int:
    """The carrier bills the larger of the real weight and the volume weight (length x width x height / 5000, in kg)."""
    volume = package.get("length_mm", 0) * package.get("width_mm", 0) * package.get("height_mm", 0) // 5000
    return max(package.get("weight_g", 0), volume)


def _clean_packages(packages: list) -> list:
    if not packages:
        raise ValueError("A shipment needs at least one package.")
    cleaned = []
    for number, p in enumerate(packages, start=1):
        weight = int(p.get("weight_g", 0))
        if weight <= 0:
            raise ValueError(f"Package {number} needs a weight.")
        dims = [int(p.get(k, 0)) for k in ("length_mm", "width_mm", "height_mm")]
        if any(d < 0 for d in dims):
            raise ValueError(f"Package {number} has a negative size.")
        cleaned.append({"weight_g": weight, "length_mm": dims[0], "width_mm": dims[1], "height_mm": dims[2], "description": (p.get("description") or "").strip(),
                        "packaging_type": p.get("packaging_type") or "", "fragile": 1 if p.get("fragile") else 0})
    return cleaned


def _clean_charges(charges: list, currency: str) -> list:
    out = []
    for c in charges or []:
        kind, amount = c["kind"], int(c["amount_minor"])
        if kind not in CHARGE_KINDS:
            raise ValueError("Unknown charge type.")
        if amount == 0 or (kind == "discount") != (amount < 0):
            raise ValueError("A discount is a negative amount and every other charge is positive.")
        out.append({"kind": kind, "amount_minor": amount, "currency": currency, "description": (c.get("description") or "").strip()})
    return out


def check_new(recipient: dict, packages: list, charges: list, currency: str) -> tuple:
    """Everything about a new shipment that can be checked without touching the database. Raises ValueError with a sentence for the screen.
    Returns the cleaned (packages, charges)."""
    money.check_currency(currency)
    if not (recipient.get("name") or "").strip() or not (recipient.get("country") or "").strip():
        raise ValueError("The recipient needs a name and a country.")
    packages, charges = _clean_packages(packages), _clean_charges(charges, currency)
    if sum(c["amount_minor"] for c in charges) < 0:
        raise ValueError("The discount is bigger than the price. The total cannot be below zero.")
    return packages, charges


def create_shipment(db, actor_id: str, customer_id: str, recipient: dict, packages: list, charges: list, currency: str, *, year: int,
                    contents_category: str = "", declared_value_minor: int = 0, notes: str = "", packaging_notes: str = "",
                    carrier: str = "", tracking_no: str = "") -> dict:
    """Saves a whole shipment (packages and charges included) in ONE transaction, with its changes queued for sending."""
    packages, charges = check_new(recipient, packages, charges, currency)
    sid, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "shipment.create")
        customer = conn.execute("SELECT * FROM customers WHERE id = ?", (customer_id,)).fetchone()
        if not customer:
            raise ValueError("Choose the customer who is sending this.")
        number = numbers.take(conn, "shipment", year)
        ref = numbers.format_reference(db.get_setting("reference_prefix"), db.get_setting("branch_code"), year, number)
        sender = json.dumps({"name": customer["name"], "phone": customer["phone"] or "", "residence": customer["residence"]})
        recipient_json = json.dumps({k: (recipient.get(k) or "").strip() for k in ("name", "company", "email", "phone", "address", "apartment", "city", "state", "zip", "country", "residential")})
        common = {"tenant_id": db.get_setting("tenant_id"), "branch_id": db.get_setting("branch_id")}
        data = {"ref": ref, "customer_id": customer_id, "sender_snapshot": sender, "recipient_snapshot": recipient_json, "destination_country": recipient["country"].strip(),
                "contents_category": contents_category, "declared_value_minor": declared_value_minor, "currency": currency, "notes": notes}
        conn.execute("INSERT INTO shipments (id, tenant_id, branch_id, ref, customer_id, sender_snapshot, recipient_snapshot, destination_country, contents_category, declared_value_minor, "
                     "currency, carrier, carrier_service, tracking_no, notes, packaging_notes, derived_status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, common["tenant_id"], common["branch_id"], ref, customer_id, sender, recipient_json, data["destination_country"], contents_category, declared_value_minor,
                      currency, "", "", "", notes, packaging_notes, "CREATED", actor_id, stamp))
        outbox.queue(conn, "shipment.create", "shipments", sid, data, actor_id)
        for index, p in enumerate(packages, start=1):
            pid, pref = str(uuid.uuid4()), numbers.package_reference(ref, index)
            conn.execute("INSERT INTO shipment_packages (id, tenant_id, branch_id, shipment_id, package_no, package_ref, weight_g, length_mm, width_mm, height_mm, description, packaging_type, fragile, created_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, common["tenant_id"], common["branch_id"], sid, index, pref, p["weight_g"], p["length_mm"], p["width_mm"], p["height_mm"],
                                                                p["description"], p["packaging_type"], p["fragile"], stamp))
            outbox.queue(conn, "package.upsert", "shipment_packages", pid, {"shipment_id": sid, "package_no": index, "package_ref": pref, **p}, actor_id)
        for c in charges:
            cid = str(uuid.uuid4())
            conn.execute("INSERT INTO shipment_charges (id, tenant_id, branch_id, shipment_id, kind, description, amount_minor, currency, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (cid, common["tenant_id"], common["branch_id"], sid, c["kind"], c["description"], c["amount_minor"], currency, actor_id, stamp))
            outbox.queue(conn, "charge.add", "shipment_charges", cid, {"shipment_id": sid, **c}, actor_id)
        if carrier or tracking_no:
            base = {"carrier": "", "tracking_no": ""}
            conn.execute("UPDATE shipments SET carrier = ?, tracking_no = ? WHERE id = ?", (carrier, tracking_no, sid))
            outbox.queue(conn, "shipment.update", "shipments", sid, {"carrier": carrier, "tracking_no": tracking_no}, actor_id, base)
    return {"id": sid, "ref": ref}


def add_charge(db, actor_id: str, shipment_id: str, kind: str, amount_minor: int, description: str = "") -> str:
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "charge.add")
        ship = conn.execute("SELECT currency FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        (charge,) = _clean_charges([{"kind": kind, "amount_minor": amount_minor, "description": description}], ship["currency"])
        cid = str(uuid.uuid4())
        conn.execute("INSERT INTO shipment_charges (id, tenant_id, branch_id, shipment_id, kind, description, amount_minor, currency, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (cid, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, charge["kind"], charge["description"], charge["amount_minor"], charge["currency"], actor_id, outbox.now_iso()))
        outbox.queue(conn, "charge.add", "shipment_charges", cid, {"shipment_id": shipment_id, **charge}, actor_id)
    return cid


def add_package(db, actor_id: str, shipment_id: str, spec: dict) -> str:
    """One more package on a shipment that is already saved (the shipment's reference is reused: ...-P03)."""
    (p,) = _clean_packages([spec])
    pid = str(uuid.uuid4())
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "package.upsert")
        ship = conn.execute("SELECT ref, derived_status FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        if is_frozen(conn, shipment_id):
            raise ValueError(FROZEN_MESSAGE)
        number = conn.execute("SELECT COALESCE(MAX(package_no), 0) + 1 FROM shipment_packages WHERE shipment_id = ?", (shipment_id,)).fetchone()[0]
        pref = numbers.package_reference(ship["ref"], number)
        conn.execute("INSERT INTO shipment_packages (id, tenant_id, branch_id, shipment_id, package_no, package_ref, weight_g, length_mm, width_mm, height_mm, description, packaging_type, fragile, created_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (pid, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, number, pref, p["weight_g"], p["length_mm"], p["width_mm"],
                                                            p["height_mm"], p["description"], p["packaging_type"], p["fragile"], outbox.now_iso()))
        outbox.queue(conn, "package.upsert", "shipment_packages", pid, {"shipment_id": shipment_id, "package_no": number, "package_ref": pref, **p}, actor_id)
    return pid


def next_statuses(status: str) -> list:
    """The steps staff may record by hand. MANIFESTED and HANDED_TO_CARRIER only happen through a manifest."""
    return [s for s in RULES["transitions"].get(status, []) if s not in RULES["manual_event_blocked"] and s not in RULES["confirm_only"]]


def add_event(db, actor_id: str, shipment_id: str, event_type: str, note: str = "") -> str:
    """Record that something happened to a shipment. The status moves only if this is an allowed next step; otherwise the event is kept but flagged for a manager."""
    if event_type not in RULES["transitions"]:
        raise ValueError("Unknown status.")
    if event_type in RULES["manual_event_blocked"]:
        raise ValueError("That step is recorded by putting the shipment on a manifest and handing it over.")
    if event_type in RULES["reason_required"] and not note.strip():
        raise ValueError("Write the reason for this step.")
    eid, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "event.add")
        current = conn.execute("SELECT derived_status FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not current:
            raise ValueError("Unknown shipment.")
        allowed = event_type in RULES["transitions"].get(current["derived_status"], [])
        conn.execute("INSERT INTO shipment_events (id, tenant_id, branch_id, shipment_id, type, validation_state, actor_user_id, device_id, note, occurred_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (eid, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, event_type, "accepted" if allowed else "flagged", actor_id, "", note, stamp, stamp))
        if allowed:
            conn.execute("UPDATE shipments SET derived_status = ? WHERE id = ?", (event_type, shipment_id))
        outbox.queue(conn, "event.add", "shipment_events", eid, {"shipment_id": shipment_id, "type": event_type, "note": note}, actor_id)
    return eid


def update_fields(db, actor_id: str, shipment_id: str, **fields) -> None:
    """Descriptive fields (notes) merge freely; carrier, tracking number, currency and the like are held for a manager if two PCs disagree."""
    classes = RULES["field_classes"]["shipments"]
    unknown = set(fields) - set(classes["A"]) - set(classes["B"])
    if unknown:
        raise ValueError(f"These cannot be changed: {', '.join(sorted(unknown))}.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "shipment.update")
        if set(fields) & set(classes["B"]) and is_frozen(conn, shipment_id):
            raise ValueError(FROZEN_MESSAGE)
        base = {f: conn.execute(f"SELECT {f} FROM shipments WHERE id = ?", (shipment_id,)).fetchone()[0] for f in fields if f in classes["B"]}
        for field, value in fields.items():
            conn.execute(f"UPDATE shipments SET {field} = ? WHERE id = ?", (value, shipment_id))
        outbox.queue(conn, "shipment.update", "shipments", shipment_id, fields, actor_id, base)


def update_package(db, actor_id: str, package_id: str, **fields) -> None:
    classes = RULES["field_classes"]["shipment_packages"]
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "package.upsert")
        owner = conn.execute("SELECT shipment_id FROM shipment_packages WHERE id = ?", (package_id,)).fetchone()
        if not owner:
            raise ValueError("Unknown package.")
        if set(fields) & set(classes["B"]) and is_frozen(conn, owner["shipment_id"]):
            raise ValueError(FROZEN_MESSAGE)
        base = {f: conn.execute(f"SELECT {f} FROM shipment_packages WHERE id = ?", (package_id,)).fetchone()[0] for f in fields if f in classes["B"]}
        for field, value in fields.items():
            conn.execute(f"UPDATE shipment_packages SET {field} = ? WHERE id = ?", (value, package_id))
        outbox.queue(conn, "package.upsert", "shipment_packages", package_id, {"shipment_id": owner["shipment_id"], **fields}, actor_id, base)


# ---- reading ---------------------------------------------------------------------------------------------------------
def totals(conn, shipment_id: str) -> dict:
    row = conn.execute(f"SELECT s.currency, {BILLED} AS billed, {PAID} AS paid FROM shipments s WHERE s.id = ?", (shipment_id,)).fetchone()
    return {"currency": row["currency"], "billed_minor": row["billed"], "paid_minor": row["paid"], "balance_minor": row["billed"] - row["paid"]}


def get_shipment(db, shipment_id: str) -> dict:
    with db.get_db() as conn:
        s = conn.execute("SELECT s.*, c.name AS customer_name, c.phone AS customer_phone FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.id = ?", (shipment_id,)).fetchone()
        if not s:
            raise ValueError("Unknown shipment.")
        out = dict(s)
        out["recipient"], out["sender"] = json.loads(s["recipient_snapshot"] or "{}"), json.loads(s["sender_snapshot"] or "{}")
        out["packages"] = [dict(r, chargeable_weight_g=chargeable_weight_g(dict(r))) for r in conn.execute("SELECT * FROM shipment_packages WHERE shipment_id = ? ORDER BY package_no", (shipment_id,))]
        out["charges"] = [dict(r) for r in conn.execute("SELECT * FROM shipment_charges WHERE shipment_id = ? ORDER BY created_at", (shipment_id,))]
        out["payments"] = [dict(r) for r in conn.execute("SELECT p.*, (SELECT count(*) FROM payments r WHERE r.reverses_payment_id = p.id) AS reversed FROM payments p WHERE shipment_id = ? ORDER BY created_at", (shipment_id,))]
        out["exchanges"] = [dict(r) for r in conn.execute("SELECT * FROM cash_exchanges WHERE shipment_id = ? ORDER BY created_at", (shipment_id,))]
        out["frozen"] = is_frozen(conn, shipment_id)
        out["events"] = [dict(r) for r in conn.execute("SELECT e.*, u.name AS actor FROM shipment_events e LEFT JOIN users u ON u.id = e.actor_user_id WHERE shipment_id = ? ORDER BY occurred_at, created_at", (shipment_id,))]
        if not any(e["type"] == "CREATED" for e in out["events"]):       # the server adds the CREATED event; until it arrives we show it from the shipment itself
            out["events"].insert(0, {"type": "CREATED", "validation_state": "accepted", "occurred_at": s["created_at"], "actor": None, "note": ""})
        out["totals"] = totals(conn, shipment_id)
    return out


def list_shipments(db, text: str = "", status: str = None, limit: int = 200) -> list:
    where, args = ["1 = 1"], []
    if text.strip():
        like = f"%{text.strip()}%"
        where.append("(s.ref LIKE ? OR c.name LIKE ? OR c.phone LIKE ? OR s.tracking_no LIKE ? OR s.recipient_snapshot LIKE ?)")
        args += [like] * 5
    if status:
        where.append("s.derived_status = ?")
        args.append(status)
    with db.get_db() as conn:
        rows = conn.execute(f"SELECT s.id, s.ref, s.derived_status AS status, s.currency, s.created_at, s.destination_country, s.carrier, s.tracking_no, "
                            f"json_extract(s.recipient_snapshot, '$.name') AS recipient, c.name AS customer, {BILLED} AS billed, {PAID} AS paid "
                            f"FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE {' AND '.join(where)} ORDER BY s.created_at DESC, s.ref DESC LIMIT ?", (*args, limit)).fetchall()
    return [dict(r, balance=r["billed"] - r["paid"]) for r in rows]


def outstanding(db) -> dict:
    """Shipments that are not fully paid, and the total owed. ALWAYS per currency: KES and USD are never added together. Every such shipment is found, however many there are."""
    with db.get_db() as conn:
        rows = conn.execute(f"SELECT * FROM (SELECT s.id, s.ref, s.derived_status AS status, s.currency, s.created_at, s.destination_country, s.carrier, s.tracking_no, "
                            f"json_extract(s.recipient_snapshot, '$.name') AS recipient, c.name AS customer, {BILLED} AS billed, {PAID} AS paid "
                            f"FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.voided_at IS NULL AND s.derived_status != 'CANCELLED') "
                            f"WHERE billed - paid > 0 ORDER BY created_at DESC").fetchall()
    shipments = [dict(r, balance=r["billed"] - r["paid"]) for r in rows]
    by_currency = {}
    for s in shipments:
        entry = by_currency.setdefault(s["currency"], {"count": 0, "owed_minor": 0})
        entry["count"] += 1
        entry["owed_minor"] += s["balance"]
    return {"shipments": shipments, "by_currency": by_currency}
