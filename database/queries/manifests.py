"""Manifests: the list of parcels handed to ONE carrier in one go, and the lock that follows the handover.

A manifest goes draft -> sealed -> dispatched (handed over). Putting a shipment on a manifest is the only way to reach the statuses MANIFESTED and
HANDED_TO_CARRIER, and the handover locks the shipment's carrier, tracking number, weights and sizes until a manager unlocks it (with a reason).
The server re-checks everything below, so two PCs cannot put the same parcel on two manifests.
"""
import uuid

from database.queries.permissions import require
from sync import numbers, outbox
from sync.engine import RULES


def _manifest(conn, manifest_id: str):
    row = conn.execute("SELECT * FROM manifests WHERE id = ?", (manifest_id,)).fetchone()
    if not row:
        raise ValueError("Unknown manifest.")
    return row


def _active_items(conn, manifest_id: str) -> list:
    return [dict(r) for r in conn.execute("SELECT * FROM manifest_items WHERE manifest_id = ? AND removed_at IS NULL", (manifest_id,))]


def _shipment_ids(items: list) -> list:
    return sorted({i["shipment_id"] for i in items})


def _step(conn, db, actor_id: str, shipment_id: str, event_type: str, event_id: str, note: str, lock_stamp: str = None) -> None:
    stamp = outbox.now_iso()
    conn.execute("INSERT INTO shipment_events (id, tenant_id, branch_id, shipment_id, type, validation_state, actor_user_id, device_id, note, occurred_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (event_id, db.get_setting("tenant_id"), db.get_setting("branch_id"), shipment_id, event_type, "accepted", actor_id, "", note, stamp, stamp))
    conn.execute("UPDATE shipments SET derived_status = ?, locked_at = COALESCE(?, locked_at) WHERE id = ?", (event_type, lock_stamp, shipment_id))


def create(db, actor_id: str, carrier: str, notes: str = "", *, year: int) -> dict:
    carrier = carrier.strip()
    if not carrier:
        raise ValueError("Choose the carrier this manifest is for.")
    mid, stamp = str(uuid.uuid4()), outbox.now_iso()
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.create")
        number = numbers.format_reference("MAN", db.get_setting("branch_code"), year, numbers.take(conn, "manifest", year))
        conn.execute("INSERT INTO manifests (id, tenant_id, branch_id, manifest_no, carrier, notes, status, created_by, created_at) VALUES (?,?,?,?,?,?,'draft',?,?)",
                     (mid, db.get_setting("tenant_id"), db.get_setting("branch_id"), number, carrier, notes.strip(), actor_id, stamp))
        outbox.queue(conn, "manifest.create", "manifests", mid, {"manifest_no": number, "carrier": carrier, "notes": notes.strip()}, actor_id)
    return {"id": mid, "manifest_no": number}


def add_shipment(db, actor_id: str, manifest_id: str, shipment_id: str) -> None:
    """The whole shipment goes on (every package), never part of it."""
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.add")
        man = _manifest(conn, manifest_id)
        if man["status"] != "draft":
            raise ValueError("Parcels can only be added to a draft manifest.")
        ship = conn.execute("SELECT * FROM shipments WHERE id = ?", (shipment_id,)).fetchone()
        if not ship or ship["voided_at"]:
            raise ValueError("Unknown shipment.")
        if ship["derived_status"] != "PACKED":
            raise ValueError("Only a packed shipment can go on a manifest. Mark it Packed first.")
        if not ship["carrier"] or not ship["tracking_no"]:
            raise ValueError("Set the carrier and tracking number before putting this on a manifest.")
        if ship["carrier"].lower() != man["carrier"].lower():
            raise ValueError(f"This shipment is with {ship['carrier']}, but the manifest is for {man['carrier']}.")
        packages = [r["id"] for r in conn.execute("SELECT id FROM shipment_packages WHERE shipment_id = ? AND voided_at IS NULL ORDER BY package_no", (shipment_id,))]
        if not packages:
            raise ValueError("This shipment has no packages.")
        if conn.execute("SELECT count(*) FROM manifest_items WHERE shipment_id = ? AND removed_at IS NULL", (shipment_id,)).fetchone()[0]:
            raise ValueError("This shipment is already on a manifest.")
        on_here = set(_shipment_ids(_active_items(conn, manifest_id)))
        if shipment_id not in on_here and len(on_here) >= RULES["manifest_max_shipments"]:
            raise ValueError(f"A manifest holds at most {RULES['manifest_max_shipments']} shipments.")
        stamp, items = outbox.now_iso(), []
        for package_id in packages:
            earlier = conn.execute("SELECT id FROM manifest_items WHERE manifest_id = ? AND package_id = ?", (manifest_id, package_id)).fetchone()
            item_id = earlier["id"] if earlier else str(uuid.uuid4())
            if earlier:
                conn.execute("UPDATE manifest_items SET removed_at = NULL, added_at = ?, added_by = ? WHERE id = ?", (stamp, actor_id, item_id))
            else:
                conn.execute("INSERT INTO manifest_items (id, tenant_id, branch_id, manifest_id, shipment_id, package_id, added_by, added_at) VALUES (?,?,?,?,?,?,?,?)",
                             (item_id, db.get_setting("tenant_id"), db.get_setting("branch_id"), manifest_id, shipment_id, package_id, actor_id, stamp))
            items.append({"id": item_id, "package_id": package_id})
        outbox.queue(conn, "manifest.add", "manifest_items", items[0]["id"], {"manifest_id": manifest_id, "shipment_id": shipment_id, "items": items}, actor_id)


def remove_shipment(db, actor_id: str, manifest_id: str, shipment_id: str) -> None:
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.remove")
        if _manifest(conn, manifest_id)["status"] != "draft":
            raise ValueError("Parcels can only be taken off a draft manifest. A manager can re-open a sealed one.")
        conn.execute("UPDATE manifest_items SET removed_at = ? WHERE manifest_id = ? AND shipment_id = ? AND removed_at IS NULL", (outbox.now_iso(), manifest_id, shipment_id))
        outbox.queue(conn, "manifest.remove", "manifest_items", manifest_id, {"manifest_id": manifest_id, "shipment_id": shipment_id}, actor_id)


def seal(db, actor_id: str, manifest_id: str) -> None:
    """Sealing says: these parcels are packed, listed and ready. Every shipment on it becomes MANIFESTED and its details freeze."""
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.seal")
        man = _manifest(conn, manifest_id)
        if man["status"] != "draft":
            raise ValueError("Only a draft manifest can be sealed.")
        items = _active_items(conn, manifest_id)
        if not items:
            raise ValueError("Add at least one shipment first.")
        events = {}
        for sid in _shipment_ids(items):
            ship = conn.execute("SELECT ref, derived_status, carrier, tracking_no FROM shipments WHERE id = ?", (sid,)).fetchone()
            if ship["derived_status"] != "PACKED" or not ship["carrier"] or not ship["tracking_no"]:
                raise ValueError(f"{ship['ref']} is no longer packed, or has lost its carrier or tracking number.")
            have = {i["package_id"] for i in items if i["shipment_id"] == sid}
            need = {r["id"] for r in conn.execute("SELECT id FROM shipment_packages WHERE shipment_id = ? AND voided_at IS NULL", (sid,))}
            if have != need:
                raise ValueError(f"{ship['ref']} has packages that are not on this manifest. Take it off and add it again.")
            events[sid] = str(uuid.uuid4())
            _step(conn, db, actor_id, sid, "MANIFESTED", events[sid], f"Sealed on {man['manifest_no']}")
        conn.execute("UPDATE manifests SET status = 'sealed', sealed_by = ?, sealed_at = ? WHERE id = ?", (actor_id, outbox.now_iso(), manifest_id))
        outbox.queue(conn, "manifest.seal", "manifests", manifest_id, {"shipment_ids": _shipment_ids(items), "event_ids": events}, actor_id)


def dispatch(db, actor_id: str, manifest_id: str, handed_to_name: str, handed_to_ref: str = "", packages_counted: int = None) -> None:
    """The handover. The person counts the parcels physically and types the number: it must match the manifest. Afterwards the shipments are locked."""
    who = handed_to_name.strip()
    if not who:
        raise ValueError("Write down who took the parcels.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.dispatch")
        man = _manifest(conn, manifest_id)
        if man["status"] != "sealed":
            raise ValueError("Only a sealed manifest can be handed over.")
        items = _active_items(conn, manifest_id)
        if packages_counted != len(items):
            raise ValueError(f"The count does not match: {len(items)} parcels are on this manifest. Count again.")
        stamp, events, handover = outbox.now_iso(), {}, str(uuid.uuid4())
        for sid in _shipment_ids(items):
            events[sid] = str(uuid.uuid4())
            _step(conn, db, actor_id, sid, "HANDED_TO_CARRIER", events[sid], f"Handed over on {man['manifest_no']} to {who}", lock_stamp=stamp)
        conn.execute("UPDATE manifests SET status = 'dispatched', dispatched_by = ?, dispatched_at = ?, handed_to_name = ?, handed_to_ref = ?, packages_counted = ? WHERE id = ?",
                     (actor_id, stamp, who, handed_to_ref.strip(), len(items), manifest_id))
        conn.execute("INSERT INTO handovers (id, tenant_id, branch_id, manifest_id, kind, from_user_id, to_name, to_ref, package_count, handed_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (handover, db.get_setting("tenant_id"), db.get_setting("branch_id"), manifest_id, "to_carrier", actor_id, who, handed_to_ref.strip(), len(items), stamp, stamp))
        outbox.queue(conn, "manifest.dispatch", "manifests", manifest_id, {"shipment_ids": _shipment_ids(items), "event_ids": events, "handover_id": handover, "handed_to_name": who,
                                                                          "handed_to_ref": handed_to_ref.strip(), "packages_counted": len(items)}, actor_id)


def cancel(db, actor_id: str, manifest_id: str) -> None:
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.cancel")
        if _manifest(conn, manifest_id)["status"] != "draft":
            raise ValueError("Only a draft manifest can be cancelled.")
        conn.execute("UPDATE manifest_items SET removed_at = ? WHERE manifest_id = ? AND removed_at IS NULL", (outbox.now_iso(), manifest_id))
        conn.execute("UPDATE manifests SET status = 'cancelled' WHERE id = ?", (manifest_id,))
        outbox.queue(conn, "manifest.cancel", "manifests", manifest_id, {}, actor_id)


def reopen(db, actor_id: str, manifest_id: str) -> None:
    """A manager can take back a SEALED manifest (a shipment was missing, the carrier changed). Handed-over manifests are final."""
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "manifest.reopen")
        man = _manifest(conn, manifest_id)
        if man["status"] != "sealed":
            raise ValueError("Only a sealed manifest can be re-opened. Once the parcels are handed over it is final.")
        items, events = _active_items(conn, manifest_id), {}
        for sid in _shipment_ids(items):
            events[sid] = str(uuid.uuid4())
            _step(conn, db, actor_id, sid, "PACKED", events[sid], f"{man['manifest_no']} was re-opened")
        conn.execute("UPDATE manifests SET status = 'draft', sealed_by = NULL, sealed_at = NULL WHERE id = ?", (manifest_id,))
        outbox.queue(conn, "manifest.reopen", "manifests", manifest_id, {"shipment_ids": _shipment_ids(items), "event_ids": events}, actor_id)


def set_lock(db, actor_id: str, shipment_id: str, locked: bool, reason: str = "") -> None:
    """A manager unlocks a handed-over shipment to correct something (always with a reason), and can lock it again."""
    if not locked and not reason.strip():
        raise ValueError("Unlocking needs a reason.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "shipment.lock")
        if not conn.execute("SELECT 1 FROM shipments WHERE id = ?", (shipment_id,)).fetchone():
            raise ValueError("Unknown shipment.")
        conn.execute("UPDATE shipments SET locked_at = ? WHERE id = ?", (outbox.now_iso() if locked else None, shipment_id))
        outbox.queue(conn, "shipment.lock", "shipments", shipment_id, {"locked": locked, "reason": reason.strip()}, actor_id)


# ---- reading ---------------------------------------------------------------------------------------------------------
def list_manifests(db, status: str = None, limit: int = 100) -> list:
    where, args = ("WHERE m.status = ?", (status, limit)) if status else ("", (limit,))
    with db.get_db() as conn:
        rows = conn.execute(f"SELECT m.*, (SELECT count(*) FROM manifest_items i WHERE i.manifest_id = m.id AND i.removed_at IS NULL) AS packages, "
                            f"(SELECT count(DISTINCT shipment_id) FROM manifest_items i WHERE i.manifest_id = m.id AND i.removed_at IS NULL) AS shipments "
                            f"FROM manifests m {where} ORDER BY m.created_at DESC, m.manifest_no DESC LIMIT ?", args).fetchall()
    return [dict(r) for r in rows]


def get_manifest(db, manifest_id: str) -> dict:
    with db.get_db() as conn:
        man = dict(_manifest(conn, manifest_id))
        man["shipments"] = [dict(r) for r in conn.execute(
            "SELECT s.id, s.ref, s.tracking_no, s.derived_status AS status, json_extract(s.recipient_snapshot, '$.name') AS recipient, s.destination_country, "
            "count(i.id) AS packages, SUM(p.weight_g) AS weight_g FROM manifest_items i JOIN shipments s ON s.id = i.shipment_id JOIN shipment_packages p ON p.id = i.package_id "
            "WHERE i.manifest_id = ? AND i.removed_at IS NULL GROUP BY s.id ORDER BY s.ref", (manifest_id,))]
        man["packages"] = sum(s["packages"] for s in man["shipments"])
        man["handover"] = next((dict(r) for r in conn.execute("SELECT h.*, u.name AS by_name FROM handovers h LEFT JOIN users u ON u.id = h.from_user_id WHERE manifest_id = ?", (manifest_id,))), None)
    return man


def ready_for(db, carrier: str) -> list:
    """Shipments that are packed, have this carrier and a tracking number, and are not on a manifest yet."""
    with db.get_db() as conn:
        rows = conn.execute("SELECT s.id, s.ref, s.tracking_no, json_extract(s.recipient_snapshot, '$.name') AS recipient, s.destination_country, "
                            "(SELECT count(*) FROM shipment_packages p WHERE p.shipment_id = s.id AND p.voided_at IS NULL) AS packages "
                            "FROM shipments s WHERE s.derived_status = 'PACKED' AND s.voided_at IS NULL AND lower(s.carrier) = lower(?) AND s.tracking_no != '' "
                            "AND NOT EXISTS (SELECT 1 FROM manifest_items i WHERE i.shipment_id = s.id AND i.removed_at IS NULL) ORDER BY s.created_at", (carrier,)).fetchall()
    return [dict(r) for r in rows]


def packed_but_not_ready(db) -> list:
    """Packed shipments that cannot go on a manifest yet, with the reason, so the warehouse knows what is missing."""
    with db.get_db() as conn:
        rows = conn.execute("SELECT s.ref, s.carrier, s.tracking_no FROM shipments s WHERE s.derived_status = 'PACKED' AND s.voided_at IS NULL AND (s.carrier = '' OR s.tracking_no = '') ORDER BY s.created_at").fetchall()
    return [{"ref": r["ref"], "missing": "carrier" if not r["carrier"] else "tracking number"} for r in rows]
