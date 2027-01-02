"""The PC's side of sync: send waiting changes, fetch the others', keep reference numbers topped up. No screens in here."""
import json
from dataclasses import dataclass, field
from pathlib import Path

from sync import numbers
from sync.http import Api, Offline, Refused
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

    # ---- attachment bytes: sent before the records that mention them, fetched after -------------------------------------
    def upload_files(self) -> int:
        """Send every attachment file the server does not have yet. A file the server refuses for good is marked (-1) so it cannot block syncing; its record is then refused with a reason."""
        import base64
        with self.db.get_db() as conn:
            waiting = [r["id"] for r in conn.execute("SELECT id FROM attachment_files WHERE uploaded = 0")]
        sent = 0
        for file_id in waiting:
            with self.db.get_db() as conn:
                row = conn.execute("SELECT data, sha256 FROM attachment_files WHERE id = ?", (file_id,)).fetchone()
            try:
                self.api.request("POST", "/api/v1/files", {"id": file_id, "data_b64": base64.b64encode(bytes(row["data"])).decode(), "sha256": row["sha256"]})
                state = 1
            except Refused as error:
                if error.status in (400, 413, 409, 507):
                    state = -1
                else:
                    raise
            with self.db.get_db(write=True) as conn:
                conn.execute("UPDATE attachment_files SET uploaded = ? WHERE id = ?", (state, file_id))
            sent += state == 1
        return sent

    def fetch_files(self, limit: int = 4) -> int:
        """Download a few attachment files that other computers added and this one does not hold yet (so they are here when someone needs them, even offline)."""
        with self.db.get_db() as conn:
            missing = [r["id"] for r in conn.execute("SELECT a.id FROM attachments a WHERE NOT EXISTS (SELECT 1 FROM attachment_files f WHERE f.id = a.id) ORDER BY a.created_at DESC LIMIT ?", (limit,))]
        from database.queries import attachments
        got = 0
        for file_id in missing:
            try:
                attachments.data_of(self.db, self.api, file_id)
                got += 1
            except Refused:
                continue
        return got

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
            by_id = {m["mutation_id"]: m for m in mutations}
            with self.db.get_db(write=True) as conn:
                for result in reply["results"]:
                    status = result["status"]
                    if status == "retry":
                        conn.execute("UPDATE outbox SET attempts = attempts + 1 WHERE mutation_id = ?", (result["mutation_id"],))
                        retry = True
                        continue
                    if status in ("rejected", "held", "flagged") and by_id[result["mutation_id"]]["op"] != "row.restore":          # what this PC assumed happened did not: fetch the server's version
                        sent = by_id[result["mutation_id"]]
                        conn.execute("INSERT OR IGNORE INTO reconcile_queue (tbl, row_id) VALUES (?, ?)", (sent["table"], sent["id"]))
                        if sent["table"] != "shipments" and sent["data"].get("shipment_id"):
                            conn.execute("INSERT OR IGNORE INTO reconcile_queue (tbl, row_id) VALUES ('shipments', ?)", (sent["data"]["shipment_id"],))
                        if sent["op"].startswith("manifest."):
                            self._queue_manifest_rows(conn, sent)
                    if by_id[result["mutation_id"]]["op"] == "day.close":      # the server works the expected cash out again: take its figures, and the rows of a refused count back out
                        for entry in by_id[result["mutation_id"]]["data"].get("entries", []):
                            conn.execute("INSERT OR IGNORE INTO reconcile_queue (tbl, row_id) VALUES ('day_closings', ?)", (entry["id"],))
                    conn.execute("UPDATE outbox SET state = ?, result = ? WHERE mutation_id = ?",
                                 ("rejected" if status == "rejected" else "done", json.dumps(result), result["mutation_id"]))
                    if status == "rejected":
                        report.rejected.append((result["mutation_id"], result.get("detail", "")))
                    elif not result.get("duplicate"):
                        setattr(report, "applied" if status == "applied" else status, getattr(report, "applied" if status == "applied" else status) + 1)
            report.sent += len(rows)
            if retry:
                raise Offline("The server asked for some changes to be sent again in a moment.")

    @staticmethod
    def _queue_manifest_rows(conn, sent: dict) -> None:
        """A refused manifest step changed several rows on this PC (the manifest, its items, the shipments and their events): fetch the server's version of all of them."""
        data = sent["data"]
        queue = lambda table, row_id: conn.execute("INSERT OR IGNORE INTO reconcile_queue (tbl, row_id) VALUES (?, ?)", (table, row_id))
        manifest_id = data.get("manifest_id") or (sent["id"] if sent["table"] == "manifests" else None)
        if manifest_id:
            queue("manifests", manifest_id)
            for r in conn.execute("SELECT id FROM manifest_items WHERE manifest_id = ?", (manifest_id,)).fetchall():
                queue("manifest_items", r["id"])
        for item in data.get("items", []):
            queue("manifest_items", item["id"])
        for shipment_id in list(data.get("shipment_ids", [])) + ([data["shipment_id"]] if data.get("shipment_id") else []):
            queue("shipments", shipment_id)
        for event_id in (data.get("event_ids") or {}).values():
            queue("shipment_events", event_id)
        if data.get("handover_id"):
            queue("handovers", data["handover_id"])

    # ---- reconcile: the server's version of rows whose change was refused, held or flagged ----------------------
    def reconcile(self) -> int:
        """Only runs when nothing is waiting to be sent, so a row is never replaced while a newer change of ours is still on its way."""
        with self.db.get_db() as conn:
            if conn.execute("SELECT count(*) FROM outbox WHERE state = 'pending'").fetchone()[0]:
                return 0
            targets = [(r["tbl"], r["row_id"]) for r in conn.execute("SELECT tbl, row_id FROM reconcile_queue")]
        if not targets:
            return 0
        fetched = []
        for table, row_id in targets:
            try:
                fetched.append((table, row_id, self.api.request("GET", f"/api/v1/row?table={table}&id={row_id}")["row"]))
            except Refused:                                           # a table the server does not recognise cannot be reconciled: drop it rather than stop syncing
                with self.db.get_db(write=True) as conn:
                    conn.execute("DELETE FROM reconcile_queue WHERE tbl = ? AND row_id = ?", (table, row_id))
        with self.db.get_db(write=True) as conn:
            conn.execute("PRAGMA defer_foreign_keys = ON")           # a refused shipment and its refused packages go together
            for table, row_id, row in fetched:
                if row is None:
                    conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
                else:
                    self._apply(conn, {"tbl": table, "data": row})
            conn.executemany("DELETE FROM reconcile_queue WHERE tbl = ? AND row_id = ?", targets)
        return len(targets)

    # ---- pull -------------------------------------------------------------------------------------------------
    def last_seq(self) -> int:
        with self.db.get_db() as conn:
            row = conn.execute("SELECT value FROM sync_state WHERE key = 'last_seq'").fetchone()
        return int(row["value"]) if row else 0

    def pull(self, interrupt_after: int = None) -> int:
        total = 0
        while True:
            reply = self.api.request("GET", f"/api/v1/pull?since={self.last_seq()}")
            if self._epoch_changed(reply.get("epoch")):           # the server was rebuilt from a backup: fetch everything again (it is safe to apply twice)
                continue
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

    def _epoch_changed(self, epoch) -> bool:
        if epoch is None:
            return False
        with self.db.get_db() as conn:
            known = conn.execute("SELECT value FROM sync_state WHERE key = 'epoch'").fetchone()
        if known and known["value"] == epoch:
            return False
        with self.db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('epoch', ?)", (epoch,))
            if known:                                               # (the very first time is just learning the label)
                conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_seq', '0')")
                conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('server_restored_at', ?)", (now_iso(),))
        return bool(known)

    @staticmethod
    def _apply(conn, change: dict) -> None:
        table, row = change["tbl"], change["data"]
        if table not in RULES["synced_tables"]:
            return
        columns = [r["name"] for r in conn.execute(f"PRAGMA table_info({table})")]
        used = [c for c in columns if c in row]
        updates = ", ".join(f"{c} = excluded.{c}" for c in used if c != "id")
        conn.execute(f"INSERT INTO {table} ({', '.join(used)}) VALUES ({', '.join('?' * len(used))}) ON CONFLICT (id) DO UPDATE SET {updates}",
                     [json.dumps(row[c]) if isinstance(row[c], (dict, list)) else row[c] for c in used])      # a structured value is stored as its JSON text: one odd row must never stop syncing

    # ---- one cycle --------------------------------------------------------------------------------------------
    def sync(self, year: int, **options) -> SyncReport:
        for scope in ("shipment", "receipt", "manifest", "invoice"):
            self.ensure_numbers(year, scope=scope)
        self.upload_files()
        report = self.push(options.get("push_headers"))
        self.reconcile()
        report.pulled = self.pull(options.get("interrupt_after"))
        try:
            self.fetch_files()
        except Offline:
            pass
        with self.db.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO sync_state (key, value) VALUES ('last_sync_at', ?)", (now_iso(),))
        return report
