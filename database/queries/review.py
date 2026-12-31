import json

from database.queries.permissions import require
from sync import outbox


def _describe(conn, item) -> str:
    ref = ""
    if item["entity_table"] == "shipments":
        row = conn.execute("SELECT ref FROM shipments WHERE id = ?", (item["entity_id"],)).fetchone()
        ref = f" of shipment {row['ref']}" if row else ""
    elif item["entity_table"] == "shipment_packages":
        row = conn.execute("SELECT package_ref FROM shipment_packages WHERE id = ?", (item["entity_id"],)).fetchone()
        ref = f" of package {row['package_ref']}" if row else ""
    elif item["entity_table"] in ("shipment_events", "payments"):
        row = conn.execute(f"SELECT s.ref FROM {item['entity_table']} x JOIN shipments s ON s.id = x.shipment_id WHERE x.id = ?", (item["entity_id"],)).fetchone()
        ref = f" on shipment {row['ref']}" if row else ""
    if item["kind"] == "field_conflict":
        return (f"Two computers changed the {item['field'].replace('_', ' ')}{ref}. It was '{item['base_value']}'. It is now '{item['current_value']}'. "
                f"The other computer wanted '{item['incoming_value']}'.")
    if item["kind"] == "flagged_event":
        return f"A status step that skips the normal order was recorded{ref}: from {item['current_value']} to {item['incoming_value']}. The status did not move."
    if item["kind"] == "possible_duplicate_payment":
        return f"The same payment may have been entered twice{ref}. Both are recorded. If one is a mistake, reverse it from the shipment."
    return f"{item['kind']}{ref}"


def list_open(db) -> list:
    with db.get_db() as conn:
        return [dict(r, text=_describe(conn, r)) for r in conn.execute("SELECT * FROM review_items WHERE status = 'open' ORDER BY created_at")]


def resolve(db, actor_id: str, item_id: str, decision: str, note: str = "") -> None:
    """decision 'accept' = do what was asked / confirm it really happened; 'reject' = keep things as they are."""
    if decision not in ("accept", "reject"):
        raise ValueError("Choose accept or keep.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "review.resolve")
        item = conn.execute("SELECT * FROM review_items WHERE id = ?", (item_id,)).fetchone()
        if not item or item["status"] != "open":
            raise ValueError("This item is not waiting for a decision.")
        data = {"decision": decision, "note": note, "entity_table": item["entity_table"], "entity_id": item["entity_id"]}
        if item["kind"] == "flagged_event":
            event = conn.execute("SELECT shipment_id FROM shipment_events WHERE id = ?", (item["entity_id"],)).fetchone()
            data["shipment_id"] = event["shipment_id"] if event else None
        conn.execute("UPDATE review_items SET status = ?, resolution_note = ?, resolved_by = ?, resolved_at = ? WHERE id = ?",
                     ("accepted" if decision == "accept" else "rejected", note, actor_id, outbox.now_iso(), item_id))
        outbox.queue(conn, "review.resolve", "review_items", item_id, data, actor_id)
