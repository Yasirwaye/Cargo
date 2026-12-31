"""The lists staff choose from: carriers, content categories, payment methods, packaging types.

Until a manager edits a list it shows the built-in defaults below. The first edit writes the defaults into the shared table (so they can be hidden),
and from then on the table is the list. Items are hidden, never deleted: an old shipment must still show the carrier it used.
"""
import re
import uuid

from database.queries.permissions import require
from sync import outbox

CARRIERS = ["DHL", "FedEx", "UPS", "Aramex", "DPD"]
PAYMENT_METHODS = {"cash": "Cash", "mpesa": "M-Pesa", "bank_transfer": "Bank transfer", "card": "Card"}
PACKAGING_TYPES = ["Box", "Envelope", "Bag", "Crate", "Pallet", "Other"]
# category -> warning shown to staff (restricted goods need care; this is a reminder, not customs advice)
CONTENT_CATEGORIES = {
    "Clothing and textiles": "", "Documents": "", "Electronics": "Batteries are restricted by most carriers. Check before accepting.",
    "Food and drink": "Perishables and liquids are restricted. Check the carrier's rules.", "Cosmetics and perfume": "Perfume and aerosols are often restricted (flammable).",
    "Medicine": "Medicine usually needs a prescription or permit. Check the destination's rules.", "Books and printed matter": "", "Shoes and bags": "",
    "Household goods": "", "Spare parts": "", "Gifts": "", "Other": "",
}

LISTS = {"carrier": "Carriers", "category": "Content categories", "payment_method": "Payment methods", "packaging_type": "Packaging types"}
_NAMESPACE = uuid.UUID("6c1f0d0e-8f3a-4f56-9a43-0b7d5c1e2a11")
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._&/+()-]{0,39}$")


def defaults(list_name: str) -> list:
    """[(code, name, note)] in display order."""
    if list_name == "carrier":
        return [(c, c, "") for c in CARRIERS]
    if list_name == "category":
        return [(c, c, w) for c, w in CONTENT_CATEGORIES.items()]
    if list_name == "payment_method":
        return [(c, n, "") for c, n in PAYMENT_METHODS.items()]
    if list_name == "packaging_type":
        return [(c, c, "") for c in PACKAGING_TYPES]
    raise ValueError("Unknown list.")


def item_id(tenant_id: str, list_name: str, code: str) -> str:
    """The same item always gets the same id, so two PCs that add 'TNT' at the same time end up with ONE row."""
    return str(uuid.uuid5(_NAMESPACE, f"{tenant_id}/{list_name}/{code}"))


def _rows(db, list_name: str) -> list:
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM reference_items WHERE list_name = ?", (list_name,))]


def items(db, list_name: str, include_hidden: bool = False) -> list:
    """[{'code','name','note','active'}] in the order staff should see them."""
    rows = _rows(db, list_name)
    if not rows:
        found = [{"code": c, "name": n, "note": w, "active": 1, "built_in": True} for c, n, w in defaults(list_name)]
    else:
        found = sorted(({"code": r["code"], "name": r["name"], "note": r["note"], "active": r["active"]} for r in rows),
                       key=lambda r: (r["code"] == "Other", r["code"] != "cash", r["name"].lower()))
    return found if include_hidden else [r for r in found if r["active"]]


def carriers(db) -> list:
    return [i["name"] for i in items(db, "carrier")]


def packaging_types(db) -> list:
    return [i["name"] for i in items(db, "packaging_type")]


def categories(db) -> dict:
    return {i["name"]: i["note"] for i in items(db, "category")}


def payment_methods(db) -> dict:
    return {i["code"]: i["name"] for i in items(db, "payment_method")}


def payment_label(db, code: str) -> str:
    """The name for a payment method, even one that has since been hidden."""
    for i in items(db, "payment_method", include_hidden=True):
        if i["code"] == code:
            return i["name"]
    return code


def _code_for(list_name: str, name: str) -> str:
    if list_name == "payment_method":
        return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40]
    return name


def _write(conn, db, actor_id: str, list_name: str, code: str, name: str, note: str, active: int, only_if_new: bool = False) -> None:
    rid, stamp = item_id(db.get_setting("tenant_id"), list_name, code), outbox.now_iso()
    data = {"list_name": list_name, "code": code, "name": name, "note": note, "active": active}
    if only_if_new:
        data["only_if_new"] = True
        if conn.execute("SELECT 1 FROM reference_items WHERE id = ?", (rid,)).fetchone():
            return
    conn.execute("INSERT INTO reference_items (id, tenant_id, branch_id, list_name, code, name, note, active, updated_by, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
                 "ON CONFLICT (id) DO UPDATE SET name = excluded.name, note = excluded.note, active = excluded.active, updated_by = excluded.updated_by, updated_at = excluded.updated_at",
                 (rid, db.get_setting("tenant_id"), db.get_setting("branch_id"), list_name, code, name, note, active, actor_id, stamp))
    outbox.queue(conn, "reference.upsert", "reference_items", rid, data, actor_id)


def _materialize(conn, db, actor_id: str, list_name: str) -> None:
    if conn.execute("SELECT 1 FROM reference_items WHERE list_name = ? LIMIT 1", (list_name,)).fetchone():
        return
    for code, name, note in defaults(list_name):
        _write(conn, db, actor_id, list_name, code, name, note, 1, only_if_new=True)


def add_item(db, actor_id: str, list_name: str, name: str, note: str = "") -> str:
    name, note = " ".join(name.split()), note.strip()
    if not name:
        raise ValueError("Type a name first.")
    code = _code_for(list_name, name)
    if not _CODE.match(code) or len(name) > 60 or len(note) > 200:
        raise ValueError("That name is too long or has characters that cannot be used.")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "reference.upsert")
        _materialize(conn, db, actor_id, list_name)
        existing = conn.execute("SELECT active FROM reference_items WHERE list_name = ? AND lower(code) = lower(?)", (list_name, code)).fetchone()
        if existing and existing["active"]:
            raise ValueError(f"{name} is already in the list.")
        _write(conn, db, actor_id, list_name, code, name, note, 1)       # a hidden item with this name simply comes back
    return code


def set_active(db, actor_id: str, list_name: str, code: str, active: bool, note: str = None) -> None:
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "reference.upsert")
        _materialize(conn, db, actor_id, list_name)
        row = conn.execute("SELECT * FROM reference_items WHERE list_name = ? AND code = ?", (list_name, code)).fetchone()
        if not row:
            raise ValueError("That item is not in the list.")
        _write(conn, db, actor_id, list_name, code, row["name"], row["note"] if note is None else note.strip(), 1 if active else 0)
