"""The warehouse floor: what is waiting where, receiving, weighing and packing, holds and problems, delivery confirmation, and who had each parcel when."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

from database.queries import shipments
from database.queries.permissions import require
from sync import outbox
from sync.engine import RULES

TERMINAL = ("DELIVERED", "CANCELLED", "RETURNED", "CLOSED_LOST")
STAGES = [("waiting", "Waiting to be received", ("CREATED",)), ("branch", "At the branch", ("RECEIVED", "PACKED", "MANIFESTED")),
          ("problem", "On hold or with a problem", ("ON_HOLD", "EXCEPTION")), ("carrier", "With the carrier", ("HANDED_TO_CARRIER", "IN_TRANSIT"))]


def _days_since(iso: str) -> int:
    try:
        then = datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return 0
    return max(0, (datetime.now(timezone.utc) - then).days)


def board(db) -> dict:
    """{stage: [shipment rows with 'days' = how long it has been in its current status]}, oldest first."""
    placeholders = ",".join("?" * len(TERMINAL))
    with db.get_db() as conn:
        rows = conn.execute(
            "SELECT s.id, s.ref, s.derived_status AS status, s.carrier, s.tracking_no, s.created_at, json_extract(s.recipient_snapshot, '$.name') AS recipient, "
            "json_extract(s.recipient_snapshot, '$.country') AS country, c.name AS customer, "
            "COALESCE((SELECT MAX(e.occurred_at) FROM shipment_events e WHERE e.shipment_id = s.id AND e.type = s.derived_status AND e.validation_state = 'accepted'), s.created_at) AS since, "
            "(SELECT e.note FROM shipment_events e WHERE e.shipment_id = s.id AND e.type = s.derived_status ORDER BY e.occurred_at DESC LIMIT 1) AS why, "
            "(SELECT count(*) FROM shipment_packages p WHERE p.shipment_id = s.id AND p.voided_at IS NULL) AS packages "
            f"FROM shipments s LEFT JOIN customers c ON c.id = s.customer_id WHERE s.voided_at IS NULL AND s.derived_status NOT IN ({placeholders}) ORDER BY since", TERMINAL).fetchall()
    out = {key: [] for key, _, _ in STAGES}
    warn = RULES["aging_days_warning"]
    for r in rows:
        item = dict(r, days=_days_since(r["since"]))
        item["old"] = item["days"] >= warn
        for key, _, statuses in STAGES:
            if r["status"] in statuses:
                out[key].append(item)
    return out


def receive(db, actor_id: str, shipment_id: str) -> None:
    shipments.add_event(db, actor_id, shipment_id, "RECEIVED")


def pack(db, actor_id: str, shipment_id: str, packages: list, packaging_notes: str = None) -> None:
    """Weigh and pack. `packages`: [{'id', 'weight_g', 'length_mm', 'width_mm', 'height_mm', 'packaging_type'}] with what the warehouse actually measured. Then the shipment is PACKED."""
    for p in packages:
        if int(p["weight_g"]) <= 0:
            raise ValueError("Every package needs its real weight before it is packed.")
    with db.get_db() as conn:
        require(conn, actor_id, "event.add")
        current = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM shipment_packages WHERE shipment_id = ? AND voided_at IS NULL", (shipment_id,))}
        ship = conn.execute("SELECT derived_status, packaging_notes FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
    if not ship:
        raise ValueError("Unknown shipment.")
    if "PACKED" not in shipments.next_statuses(ship["derived_status"]):
        raise ValueError(f"A shipment that is {ship['derived_status']} cannot be packed now. Receive it first.")
    if {p["id"] for p in packages} != set(current):
        raise ValueError("Weigh every package of the shipment.")
    for p in packages:
        changes = {k: int(p[k]) for k in ("weight_g", "length_mm", "width_mm", "height_mm") if int(p[k]) != current[p["id"]][k]}
        if p.get("packaging_type") is not None and p["packaging_type"] != current[p["id"]]["packaging_type"]:
            changes["packaging_type"] = p["packaging_type"]
        if changes:
            shipments.update_package(db, actor_id, p["id"], **changes)
    if packaging_notes is not None and packaging_notes != ship["packaging_notes"]:
        shipments.update_fields(db, actor_id, shipment_id, packaging_notes=packaging_notes)
    shipments.add_event(db, actor_id, shipment_id, "PACKED")


def hold(db, actor_id: str, shipment_id: str, reason: str) -> None:
    shipments.add_event(db, actor_id, shipment_id, "ON_HOLD", reason)


def problem(db, actor_id: str, shipment_id: str, reason: str) -> None:
    shipments.add_event(db, actor_id, shipment_id, "EXCEPTION", reason)


def confirm_delivery(db, actor_id: str, shipment_id: str, receiver_name: str, delivered_on: str, note: str = "") -> str:
    who = receiver_name.strip()
    if not who:
        raise ValueError("Write down who received it.")
    try:
        day = date.fromisoformat(delivered_on)
    except ValueError:
        raise ValueError("The delivery date must look like 2027-01-31.") from None
    if day > (datetime.now(timezone.utc) + timedelta(hours=3)).date():
        raise ValueError("The delivery date cannot be in the future.")
    cid, eid, stamp = str(uuid.uuid4()), str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "delivery.confirm")
        ship = conn.execute("SELECT derived_status FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        if "DELIVERED" not in RULES["transitions"].get(ship["derived_status"], []):
            raise ValueError("Only a shipment that is with the carrier, in transit or has a problem can be confirmed as delivered.")
        tenant, branch = db.get_setting("tenant_id"), db.get_setting("branch_id")
        conn.execute("INSERT INTO shipment_events (id, tenant_id, branch_id, shipment_id, type, validation_state, actor_user_id, device_id, note, occurred_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (eid, tenant, branch, shipment_id, "DELIVERED", "accepted", actor_id, "", f"Received by {who}", stamp, stamp))
        conn.execute("UPDATE shipments SET derived_status = 'DELIVERED' WHERE id = ?", (shipment_id,))
        conn.execute("INSERT INTO delivery_confirmations (id, tenant_id, branch_id, shipment_id, receiver_name, delivered_on, note, recorded_by, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                     (cid, tenant, branch, shipment_id, who, delivered_on, note.strip(), actor_id, stamp))
        outbox.queue(conn, "delivery.confirm", "delivery_confirmations", cid, {"shipment_id": shipment_id, "receiver_name": who, "delivered_on": delivered_on, "note": note.strip(), "event_id": eid}, actor_id)
    return cid


# ---- custody -------------------------------------------------------------------------------------------------------------
def custody(db, shipment_id: str) -> dict:
    """Who had the shipment and each of its packages, and when. {'shipment': [steps], 'packages': {package_id: {'ref', 'steps'}}}; a step is {at, what, who, note}."""
    with db.get_db() as conn:
        ship = conn.execute("SELECT s.*, u.name AS creator FROM shipments s LEFT JOIN users u ON u.id = s.created_by WHERE s.id = ?", (shipment_id,)).fetchone()
        if not ship:
            raise ValueError("Unknown shipment.")
        events = conn.execute("SELECT e.*, u.name AS actor FROM shipment_events e LEFT JOIN users u ON u.id = e.actor_user_id WHERE e.shipment_id = ? ORDER BY e.occurred_at, e.created_at", (shipment_id,)).fetchall()
        packages = conn.execute("SELECT id, package_ref, package_no FROM shipment_packages WHERE shipment_id = ? AND voided_at IS NULL ORDER BY package_no", (shipment_id,)).fetchall()
        items = conn.execute("SELECT i.*, m.manifest_no, u.name AS by_name FROM manifest_items i JOIN manifests m ON m.id = i.manifest_id LEFT JOIN users u ON u.id = i.added_by WHERE i.shipment_id = ?", (shipment_id,)).fetchall()
        handovers = {r["manifest_id"]: dict(r) for r in conn.execute("SELECT h.*, u.name AS by_name FROM handovers h LEFT JOIN users u ON u.id = h.from_user_id")}
        delivery = conn.execute("SELECT * FROM delivery_confirmations WHERE shipment_id = ? ORDER BY created_at", (shipment_id,)).fetchall()
        files = conn.execute("SELECT a.*, u.name AS who FROM attachments a LEFT JOIN users u ON u.id = a.created_by WHERE a.shipment_id = ? ORDER BY a.created_at", (shipment_id,)).fetchall()
    steps = []
    if not any(e["type"] == "CREATED" for e in events):
        steps.append({"at": ship["created_at"], "what": "Registered", "who": ship["creator"] or "", "note": "", "package_id": None, "flagged": False})
    for e in events:
        steps.append({"at": e["occurred_at"], "what": e["type"], "who": e["actor"] or "", "note": e["note"] or "", "package_id": e["package_id"], "flagged": e["validation_state"] == "flagged"})
    for d in delivery:
        steps.append({"at": d["created_at"], "what": "DELIVERY_CONFIRMED", "who": "", "note": f"Received by {d['receiver_name']} on {d['delivered_on']}", "package_id": None, "flagged": False})
    for f in files:
        steps.append({"at": f["created_at"], "what": "PHOTO" if f["kind"] == "delivery_photo" else "FILE", "who": f["who"] or "", "note": f["filename"] + (f" ({f['note']})" if f["note"] else ""), "package_id": None, "flagged": False})
    result = {"shipment": sorted(steps, key=lambda s: s["at"]), "packages": {}}
    for p in packages:
        own = [dict(s) for s in steps if s["package_id"] in (None, p["id"])]
        for i in items:
            if i["package_id"] != p["id"]:
                continue
            own.append({"at": i["added_at"], "what": "ON_MANIFEST", "who": i["by_name"] or "", "note": i["manifest_no"], "package_id": p["id"], "flagged": False})
            if i["removed_at"]:
                own.append({"at": i["removed_at"], "what": "OFF_MANIFEST", "who": "", "note": i["manifest_no"], "package_id": p["id"], "flagged": False})
            h = handovers.get(i["manifest_id"])
            if h and not i["removed_at"]:
                own.append({"at": h["handed_at"], "what": "HANDOVER", "who": h["by_name"] or "", "note": f"{h['to_name']} {h['to_ref']}".strip() + f" ({i['manifest_no']})", "package_id": p["id"], "flagged": False})
        result["packages"][p["id"]] = {"ref": p["package_ref"], "steps": sorted(own, key=lambda s: s["at"])}
    return result
