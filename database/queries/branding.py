"""Company and branch details shown on printed documents. Shared by every computer of the branch."""
from database.queries.permissions import require
from sync import outbox

FIELDS = {"display_name": 80, "address": 200, "phone": 40, "email": 120, "footer_text": 300}


def get(db) -> dict:
    with db.get_db() as conn:
        row = conn.execute("SELECT * FROM branches WHERE id = ?", (db.get_setting("branch_id"),)).fetchone()
    base = {f: (row[f] if row and f in row.keys() else "") or "" for f in FIELDS}
    base["company_name"] = base["display_name"] or db.get_setting("tenant_name") or "Labuuh Cargo"
    base["branch_name"] = (row["name"] if row else "") or db.get_setting("branch_name") or db.get_setting("branch_code") or ""
    return base


def update(db, actor_id: str, **fields) -> None:
    clean = {}
    for key, value in fields.items():
        if key not in FIELDS:
            raise ValueError(f"{key} cannot be changed here.")
        value = " ".join(str(value).split()) if key != "footer_text" else str(value).strip()
        if len(value) > FIELDS[key]:
            raise ValueError(f"That is too long (most {FIELDS[key]} characters).")
        clean[key] = value
    branch_id = db.get_setting("branch_id")
    with db.get_db(write=True) as conn:
        require(conn, actor_id, "branch.update")
        if not conn.execute("SELECT 1 FROM branches WHERE id = ?", (branch_id,)).fetchone():       # a computer that has not received its branch row yet
            conn.execute("INSERT INTO branches (id, tenant_id, branch_id, code, name) VALUES (?,?,?,?,?)",
                         (branch_id, db.get_setting("tenant_id"), branch_id, db.get_setting("branch_code"), db.get_setting("branch_name") or db.get_setting("branch_code")))
        for key, value in clean.items():
            conn.execute(f"UPDATE branches SET {key} = ? WHERE id = ?", (value, branch_id))
        outbox.queue(conn, "branch.update", "branches", branch_id, clean, actor_id)
