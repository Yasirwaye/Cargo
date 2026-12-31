import uuid

from database.queries.permissions import require
from database.queries.phone import normalize_phone
from sync import outbox


def create_customer(db, actor_id: str, name: str, phone: str = "", email: str = "", residence: str = "", notes: str = "") -> str:
    name = (name or "").strip()
    if not name:
        raise ValueError("A customer needs a name.")
    cid, stamp = str(uuid.uuid4()), outbox.now_iso()
    normalized = normalize_phone(phone, db.get_setting("phone_country_code", "254"))
    data = {"name": name, "phone": phone.strip() or None, "phone_normalized": normalized or None, "email": email.strip() or None, "residence": residence.strip(), "notes": notes.strip()}
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "customer.upsert")
        conn.execute("INSERT INTO customers (id, tenant_id, branch_id, name, phone, phone_normalized, email, residence, notes, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (cid, db.get_setting("tenant_id"), db.get_setting("branch_id"), name, data["phone"], data["phone_normalized"], data["email"], data["residence"], data["notes"], actor_id, stamp, stamp))
        outbox.queue(conn, "customer.upsert", "customers", cid, data, actor_id)
    return cid


def update_customer(db, actor_id: str, customer_id: str, **fields) -> None:
    allowed = {"name", "phone", "email", "residence", "notes"}
    if set(fields) - allowed:
        raise ValueError("That field cannot be changed.")
    if "name" in fields and not fields["name"].strip():
        raise ValueError("A customer needs a name.")
    if "phone" in fields:
        fields["phone_normalized"] = normalize_phone(fields["phone"], db.get_setting("phone_country_code", "254")) or None
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "customer.upsert")
        for field, value in fields.items():
            conn.execute(f"UPDATE customers SET {field} = ? WHERE id = ?", (value, customer_id))
        conn.execute("UPDATE customers SET updated_at = ? WHERE id = ?", (outbox.now_iso(), customer_id))
        outbox.queue(conn, "customer.upsert", "customers", customer_id, fields, actor_id)


def find_by_phone(db, phone: str) -> list:
    """Customers with the same number however it was typed: shown as a warning before a duplicate is created."""
    normalized = normalize_phone(phone, db.get_setting("phone_country_code", "254"))
    if not normalized:
        return []
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name, phone FROM customers WHERE phone_normalized = ? ORDER BY name", (normalized,))]


def search(db, text: str = "", limit: int = 50) -> list:
    like = f"%{text.strip()}%"
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT id, name, phone, residence FROM customers WHERE name LIKE ? OR phone LIKE ? OR phone_normalized LIKE ? ORDER BY name LIMIT ?", (like, like, like, limit))]
