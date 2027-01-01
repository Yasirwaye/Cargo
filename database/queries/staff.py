"""Staff accounts: add people, change their role, switch them off and on. The same safety rules as the server: only an owner makes or changes an owner,
nobody changes their own role or switches themselves off, and there is always at least one active owner. Staff are switched off, never deleted."""
import uuid

from database.queries.permissions import NotAllowed, require
from sync import outbox

ROLES = ("owner", "manager", "counter", "warehouse", "accountant")


def _actor_role(conn, actor_id: str) -> str:
    return require(conn, actor_id, "user.upsert")


def list_staff(db) -> list:
    with db.get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name, role, status, email, approval, pin_hash = '' AS no_pin FROM users ORDER BY approval = 'pending' DESC, status, name")]


def _active_owners(conn) -> int:
    return conn.execute("SELECT count(*) FROM users WHERE role = 'owner' AND status = 'active'").fetchone()[0]


def add_staff(db, actor_id: str, name: str, role: str, email: str = "") -> str:
    from licensing.accounts import clean_email
    email = clean_email(email) if (email or "").strip() else ""
    name = " ".join(name.split())
    if not name:
        raise ValueError("Type the person's name.")
    if role not in ROLES:
        raise ValueError("Choose a role.")
    uid = str(uuid.uuid4())
    with db.get_db(write=True) as conn:
        actor = _actor_role(conn, actor_id)
        if role == "owner" and actor != "owner":
            raise NotAllowed("Only an owner can make another owner.")
        if conn.execute("SELECT 1 FROM users WHERE lower(name) = lower(?) AND status = 'active'", (name,)).fetchone():
            raise ValueError(f"There is already someone called {name}. Add a surname or initial.")
        if email and conn.execute("SELECT 1 FROM users WHERE lower(email) = ?", (email,)).fetchone():
            raise ValueError("There is already an account with that email address.")
        conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, pin_hash, must_change_pin, status, email, created_at) VALUES (?,?,?,?,?,'',1,'active',?,?)",
                     (uid, db.get_setting("tenant_id"), db.get_setting("branch_id"), name, role, email, outbox.now_iso()))
        outbox.queue(conn, "user.upsert", "users", uid, {"name": name, "role": role, "status": "active", "must_change_pin": 1, "email": email}, actor_id)
    return uid


def _target(conn, actor_id: str, target_id: str) -> tuple:
    actor = _actor_role(conn, actor_id)
    row = conn.execute("SELECT * FROM users WHERE id = ?", (target_id,)).fetchone()
    if not row:
        raise ValueError("Unknown person.")
    if actor_id == target_id:
        raise NotAllowed("You cannot change your own role or switch yourself off. Ask another manager.")
    if row["role"] == "owner" and actor != "owner":
        raise NotAllowed("Only an owner can change an owner.")
    return actor, row


def set_role(db, actor_id: str, target_id: str, role: str) -> None:
    if role not in ROLES:
        raise ValueError("Choose a role.")
    with db.get_db(write=True) as conn:
        actor, row = _target(conn, actor_id, target_id)
        if role == "owner" and actor != "owner":
            raise NotAllowed("Only an owner can make an owner.")
        if row["role"] == "owner" and role != "owner" and row["status"] == "active" and _active_owners(conn) <= 1:
            raise ValueError("There must always be one active owner.")
        if role == row["role"]:
            return
        conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, target_id))
        outbox.queue(conn, "user.upsert", "users", target_id, {"role": role}, actor_id)


def set_active(db, actor_id: str, target_id: str, active: bool) -> None:
    with db.get_db(write=True) as conn:
        _, row = _target(conn, actor_id, target_id)
        if not active and row["role"] == "owner" and row["status"] == "active" and _active_owners(conn) <= 1:
            raise ValueError("There must always be one active owner.")
        status = "active" if active else "disabled"
        if status == row["status"]:
            return
        conn.execute("UPDATE users SET status = ? WHERE id = ?", (status, target_id))
        outbox.queue(conn, "user.upsert", "users", target_id, {"status": status}, actor_id)


def decide_pending(db, actor_id: str, target_id: str, approve: bool) -> None:
    """Switch on (or turn down) a person who made their own account. Only an owner may switch on an owner or a manager."""
    with db.get_db(write=True) as conn:
        actor, row = _target(conn, actor_id, target_id)
        if row["approval"] != "pending":
            raise ValueError("That account is not waiting for approval.")
        if approve and row["role"] in ("owner", "manager") and actor != "owner":
            raise NotAllowed("Only an owner can approve someone who asked to be an owner or a manager. Change their role to the one they should have (in the Role box), then press Approve, or ask an owner.")
        changes = {"status": "active", "approval": "approved"} if approve else {"status": "disabled", "approval": "approved"}
        conn.execute("UPDATE users SET status = ?, approval = ? WHERE id = ?", (changes["status"], changes["approval"], target_id))
        outbox.queue(conn, "user.upsert", "users", target_id, changes, actor_id)
