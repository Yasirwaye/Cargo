"""The PC's side of sync: send waiting changes, fetch the others', keep reference numbers topped up. No screens in here."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from sync import numbers
from sync.http import Api, Offline
from sync.outbox import now_iso, pending_count

RULES = json.loads((Path(__file__).resolve().parents[1] / "cloud" / "rules.json").read_text(encoding="utf-8"))


class ApplyInterrupted(Exception):
    """Used by a test to cut a pull in the middle."""


@dataclass
class SyncReport:
    sent: int = 0
    applied: int = 0
    flagged: int = 0
    held: int = 0
    rejected: list = field(default_factory=list)   # (mutation_id, reason): shown to staff in the Sync section
    pulled: int = 0


class SyncEngine:
    def __init__(self, db, api: Api):
        self.db, self.api = db, api

    # ---- what this PC knows about itself (saved at enrolment) -------------------------------------------------
    def setting(self, key: str) -> str:
        return self.db.get_setting(key)

    def pending(self) -> int:
        with self.db.get_db() as conn:
            return pending_count(conn)

    # ---- reference numbers ------------------------------------------------------------------------------------
    def ensure_numbers(self, year: int, size: int = None, scope: str = "shipment") -> None:
        size = size or RULES["block_size_default"]
        with self.db.get_db() as conn:
            left = numbers.remaining(conn, scope, year)
        if left >= size * 0.4:
            return
        block = self.api.request("POST", "/api/v1/blocks", {"scope": scope, "year": year, "size": size})
        with self.db.get_db(write=True) as conn:
            numbers.add_block(conn, scope, year, block["start"], block["end"])

    # ---- push -------------------------------------------------------------------------------------------------
    def push(self, extra_headers: dict = None) -> SyncReport:
        report = SyncReport()
        while True:
            with self.db.get_db() as conn:
                rows = conn.execute("SELECT mutation_id, payload, attempts FROM outbox WHERE state = 'pending' ORDER BY n LIMIT ?", (RULES["max_mutations_per_push"],)).fetchall()
            if not rows:
                return report
            mutations = [dict(json.loads(r["payload"]), attempt=r["attempts"]) for r in rows]
            reply = self.api.request("POST", "/api/v1/push", {"mutations": mutations}, extra_headers)
            extra_headers = None
            retry = False
            with self.db.get_db(write=True) as conn:
                for result in reply["results"]:
                    status = result["status"]
                    if status == "retry":
                        conn.execute("UPDATE outbox SET attempts = attempts + 1 WHERE mutation_id = ?", (result["mutation_id"],))
                        retry = True
                        continue
                    conn.execute("UPDATE outbox SET state = ?, result = ? WHERE mutation_id = ?",
                                 ("rejected" if status == "rejected" else "done", json.dumps(result), result["mutation_id"]))
                    if status == "rejected":
                        report.rejected.append((result["mutation_id"], result.get("detail", "")))
                    elif not result.get("duplicate"):
                        setattr(report, "applied" if status == "applied" else status, getattr(report, "applied" if status == "applied" else status) + 1)
            report.sent += len(rows)
            if retry:
                raise Offline("The server asked for some changes to be sent again in a moment.")

    # ---- pull -------------------------------------------------------------------------------------------------
    def last_seq(self) -> int:
        with self.db.get_db() as conn:
            row = conn.execute("SELECT value FROM sync_state WHERE key = 'last_seq'").fetchone()
        return int(row["value"]) if row else 0

    def pull(self, interrupt_after: int = None) -> int:
        total = 0
        while True:
            reply = self.api.request("GET", f"/api/v1/pull?since={self.last_seq()}")
            changes = reply["changes"]
            if not changes:
                return total
            with self.db.get_db(write=True) as conn:       # the whole batch and the new position are ONE transaction
                conn.execute("PRAGMA defer_foreign_keys = ON")
                for number, change in enumerate(changes):
                    if interrupt_after is not None and number >= interrupt_after:
                        raise ApplyInterrupted()
                    self._apply(conn, change)
                conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_seq', ?)", (str(changes[-1]["seq"]),))
                conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_pull_at', ?)", (now_iso(),))
            total += len(changes)
            if not reply["more"]:
                return total

    @staticmethod
    def _apply(conn, change: dict) -> None:
        table, row = change["tbl"], change["data"]
        if table not in RULES["synced_tables"]:
            return
        columns = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
        used = [c for c in columns if c in row]
        updates = ", ".join(f"{c} = excluded.{c}" for c in used if c != "id")
        conn.execute(f"INSERT INTO {table} ({', '.join(used)}) VALUES ({', '.join('?' * len(used))}) ON CONFLICT (id) DO UPDATE SET {updates}",
                     [row[c] for c in used])

    # ---- one cycle --------------------------------------------------------------------------------------------
    def sync(self, year: int, **options) -> SyncReport:
        self.ensure_numbers(year)
        report = self.push(options.get("push_headers"))
        report.pulled = self.pull(options.get("interrupt_after"))
        with self.db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (now_iso(),))
        return report
