"""The outbox: every change is queued here in the SAME transaction that saves the change, so a crash can never separate them."""
import json
import uuid
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def queue(conn, op: str, table: str, row_id: str, data: dict, user_id: str, base: dict = None) -> str:
    mutation_id = str(uuid.uuid4())
    payload = {"mutation_id": mutation_id, "op": op, "table": table, "id": row_id, "data": data, "base": base or {},
               "user_id": user_id, "device_time": now_iso()}
    conn.execute("INSERT INTO outbox (mutation_id, payload) VALUES (?, ?)", (mutation_id, json.dumps(payload)))
    return mutation_id


def pending_count(conn) -> int:
    return conn.execute("SELECT count(*) FROM outbox WHERE state = 'pending'").fetchone()[0]


def oldest_pending_age_seconds(conn):
    row = conn.execute("SELECT created_at FROM outbox WHERE state = 'pending' ORDER BY n LIMIT 1").fetchone()
    if not row:
        return None
    return (datetime.now(timezone.utc) - datetime.strptime(row[0], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)).total_seconds()
