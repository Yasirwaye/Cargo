"""The same permission rules the server applies, checked first on the PC so staff get a clear message instead of a refused change."""
from sync.engine import RULES


class NotAllowed(Exception):
    pass


def role_of(conn, user_id: str) -> str:
    row = conn.execute("SELECT role FROM users WHERE id = ? AND status = 'active'", (user_id,)).fetchone()
    if not row:
        raise NotAllowed("This user is not known or has been switched off.")
    return row["role"]


def require(conn, user_id: str, op: str) -> str:
    role = role_of(conn, user_id)
    if role not in RULES["op_roles"][op]:
        raise NotAllowed(f"A {role} is not allowed to do this.")
    return role
