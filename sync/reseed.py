"""Disaster recovery: after the server database was rebuilt from an older backup, a computer can send back every row it holds. The server only adds rows it does not
have (it never changes one that exists), only while the owner has opened the recovery window, and only rows of this company and branch."""
import json

from sync import outbox
from sync.engine import RULES
from sync.http import Api


def status(api: Api) -> dict:
    """{'epoch', 'reseed_open', 'reseed_until'} from the server."""
    return api.request("GET", "/api/v1/recovery")


def queue_all(db, user_id: str) -> int:
    """Queue one `row.restore` change per row held on this computer (parents before children). Returns how many."""
    count = 0
    with db.get_db(write=True) as conn:
        conn.execute("UPDATE attachment_files SET uploaded = 0 WHERE uploaded = 1")          # a restored server has no file bytes: send them all again
        conn.execute("INSERT OR REPLACE INTO sync_state (key, value) SELECT 'server_restore_handled', COALESCE(MAX(value), '') FROM sync_state WHERE key = 'server_restored_at'")
        already = {json.loads(r["payload"])["data"]["row"]["id"] for r in conn.execute("SELECT payload FROM outbox WHERE state = 'pending'") if json.loads(r["payload"])["op"] == "row.restore"}
        for table in RULES["synced_tables"]:
            columns = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
            for row in conn.execute(f"SELECT * FROM {table}").fetchall():
                if row["id"] in already:
                    continue
                outbox.queue(conn, "row.restore", table, row["id"], {"table": table, "row": {c: row[c] for c in columns}}, user_id)
                count += 1
    return count
