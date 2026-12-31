"""Phase 0 prototype of the computer's side of sync: encrypted local database, outbox, push and pull."""
import hashlib
import json
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from phase0.encryption import edb

RULES = json.loads((Path(__file__).resolve().parents[1] / "cloud" / "rules.json").read_text())

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (id TEXT PRIMARY KEY, name TEXT, phone TEXT, residence TEXT, row_rev INTEGER);
CREATE TABLE IF NOT EXISTS shipments (id TEXT PRIMARY KEY, ref TEXT, customer_id TEXT, weight_g INTEGER, notes TEXT,
    packaging_notes TEXT, carrier TEXT, tracking_no TEXT, price_minor INTEGER, currency TEXT, derived_status TEXT, row_rev INTEGER);
CREATE TABLE IF NOT EXISTS payments (id TEXT PRIMARY KEY, shipment_id TEXT, entry_type TEXT, amount_minor INTEGER, currency TEXT,
    method TEXT, reverses_payment_id TEXT);
CREATE TABLE IF NOT EXISTS shipment_events (id TEXT PRIMARY KEY, shipment_id TEXT, type TEXT, validation_state TEXT, actor TEXT);
CREATE TABLE IF NOT EXISTS outbox (n INTEGER PRIMARY KEY AUTOINCREMENT, mutation_id TEXT UNIQUE, payload TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending', result TEXT);
CREATE TABLE IF NOT EXISTS sync_state (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS blocks (id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, year INTEGER, next INTEGER, last INTEGER);
"""
TABLE_COLUMNS = {
    "customers": ["id", "name", "phone", "residence", "row_rev"],
    "shipments": ["id", "ref", "customer_id", "weight_g", "notes", "packaging_notes", "carrier", "tracking_no", "price_minor",
                  "currency", "derived_status", "row_rev"],
    "payments": ["id", "shipment_id", "entry_type", "amount_minor", "currency", "method", "reverses_payment_id"],
    "shipment_events": ["id", "shipment_id", "type", "validation_state", "actor"],
}


class Offline(Exception):
    pass


class ApplyInterrupted(Exception):
    """Used by a test to cut the pull in the middle."""


class Computer:
    def __init__(self, folder: Path, key: bytes, machine_id: str, base_url: str, branch_code: str = "NBO", year: int = 2026):
        self.machine_id, self.base_url, self.branch_code, self.year = machine_id, base_url.rstrip("/"), branch_code, year
        self.conn = edb.connect(folder / f"{machine_id}.db", key)
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---- local writes: the change and its outbox row are ONE transaction -------------------------------------
    def _queue(self, op: str, table: str, row_id: str, data: dict, base: dict = None) -> str:
        mutation_id = str(uuid.uuid4())
        payload = {"mutation_id": mutation_id, "op": op, "table": table, "id": row_id, "data": data, "base": base or {}}
        self.conn.execute("INSERT INTO outbox (mutation_id, payload) VALUES (?, ?)", (mutation_id, json.dumps(payload)))
        return mutation_id

    def create_customer(self, name: str, phone: str = None) -> str:
        cid = str(uuid.uuid4())
        with self.conn:
            self.conn.execute("INSERT INTO customers VALUES (?, ?, ?, '', 1)", (cid, name, phone))
            self._queue("customer.upsert", "customers", cid, {"name": name, "phone": phone})
        return cid

    def update_customer(self, cid: str, **fields) -> None:
        with self.conn:
            for field, value in fields.items():
                self.conn.execute(f"UPDATE customers SET {field} = ? WHERE id = ?", (value, cid))
            self._queue("customer.upsert", "customers", cid, fields)

    def next_reference(self) -> str:
        row = self.conn.execute("SELECT id, next, last FROM blocks WHERE scope='shipment' AND year=? AND next <= last ORDER BY id LIMIT 1",
                                (self.year,)).fetchone()
        if not row:
            raise RuntimeError("No reference numbers left on this computer. Connect to the internet to get more.")
        self.conn.execute("UPDATE blocks SET next = next + 1 WHERE id = ?", (row[0],))
        return f"LBC-{self.branch_code}-{self.year}-{row[1]:06d}"

    def numbers_left(self) -> int:
        return self.conn.execute("SELECT COALESCE(SUM(last - next + 1), 0) FROM blocks WHERE scope='shipment' AND year=?", (self.year,)).fetchone()[0]

    def create_shipment(self, customer_id: str, weight_g: int = 1000, notes: str = "", currency: str = "KES", price_minor: int = 0) -> str:
        sid = str(uuid.uuid4())
        with self.conn:
            ref = self.next_reference()
            self.conn.execute("INSERT INTO shipments VALUES (?, ?, ?, ?, ?, '', '', '', ?, ?, 'CREATED', 1)",
                              (sid, ref, customer_id, weight_g, notes, price_minor, currency))
            self._queue("shipment.create", "shipments", sid, {"ref": ref, "customer_id": customer_id, "weight_g": weight_g,
                                                              "notes": notes, "currency": currency, "price_minor": price_minor})
        return sid

    def update_shipment(self, sid: str, **fields) -> None:
        classes = RULES["field_classes"]["shipments"]
        with self.conn:
            base = {}
            for field, value in fields.items():
                if field in classes["B"]:  # remember what the editor saw, so the server can detect a conflict
                    base[field] = self.conn.execute(f"SELECT {field} FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
                self.conn.execute(f"UPDATE shipments SET {field} = ? WHERE id = ?", (value, sid))
            self._queue("shipment.update", "shipments", sid, fields, base)

    def add_payment(self, sid: str, amount_minor: int, currency: str = "KES", method: str = "cash", **extra) -> str:
        pid = str(uuid.uuid4())
        with self.conn:
            self.conn.execute("INSERT INTO payments VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (pid, sid, extra.get("entry_type", "payment"), amount_minor, currency, method, extra.get("reverses_payment_id")))
            self._queue("payment.add", "payments", pid, {"shipment_id": sid, "amount_minor": amount_minor, "currency": currency,
                                                         "method": method, **extra})
        return pid

    def add_event(self, sid: str, event_type: str, actor: str = "test") -> str:
        eid = str(uuid.uuid4())
        with self.conn:
            current = self.conn.execute("SELECT derived_status FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
            allowed = event_type in RULES["transitions"].get(current, [])
            self.conn.execute("INSERT INTO shipment_events VALUES (?, ?, ?, ?, ?)", (eid, sid, event_type, "accepted" if allowed else "flagged", actor))
            if allowed:
                self.conn.execute("UPDATE shipments SET derived_status = ? WHERE id = ?", (event_type, sid))
            self._queue("event.add", "shipment_events", eid, {"shipment_id": sid, "type": event_type, "actor": actor})
        return eid

    # ---- talking to the server --------------------------------------------------------------------------------
    def _call(self, method: str, path: str, body: dict = None, headers: dict = None, timeout: float = 10):
        request = urllib.request.Request(self.base_url + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"X-Machine-Id": self.machine_id, "Content-Type": "application/json",
                                                  "User-Agent": "LabuuhCargo/0.0-proto", **(headers or {})})  # Cloudflare refuses Python's own name (error 1010)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as reply:
                return json.loads(reply.read())
        except urllib.error.HTTPError as error:
            raise Offline(f"server answered {error.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
            raise Offline(str(error)) from None

    def ensure_numbers(self, size: int = 300) -> None:
        if self.numbers_left() >= size * 0.4:
            return
        block = self._call("POST", "/api/v1/blocks", {"scope": "shipment", "year": self.year, "size": size})
        with self.conn:
            self.conn.execute("INSERT INTO blocks (scope, year, next, last) VALUES ('shipment', ?, ?, ?)", (self.year, block["start"], block["end"]))

    def pending(self) -> int:
        return self.conn.execute("SELECT count(*) FROM outbox WHERE state = 'pending'").fetchone()[0]

    def push(self, drop_answer_once: bool = False) -> int:
        """Send waiting changes in order. Returns how many were acknowledged. Raises Offline when the server cannot be reached."""
        sent = 0
        while True:
            rows = self.conn.execute("SELECT mutation_id, payload FROM outbox WHERE state = 'pending' ORDER BY n LIMIT ?",
                                     (RULES["max_mutations_per_push"],)).fetchall()
            if not rows:
                return sent
            headers = {"X-Test-Drop-After-Commit": "1"} if drop_answer_once else {}
            drop_answer_once = False
            reply = self._call("POST", "/api/v1/push", {"mutations": [json.loads(p) for _, p in rows]}, headers)
            retry = False
            with self.conn:
                for result in reply["results"]:
                    if result["status"] == "retry":   # the server could not save this one just now: it stays waiting
                        retry = True
                        continue
                    self.conn.execute("UPDATE outbox SET state = ?, result = ? WHERE mutation_id = ?",
                                      ("done", json.dumps(result), result["mutation_id"]))
            sent += len(rows)
            if retry:
                raise Offline("the server asked for some changes to be sent again later")

    def pull(self, interrupt_after: int = None) -> int:
        applied = 0
        while True:
            since = int(self.conn.execute("SELECT value FROM sync_state WHERE key = 'last_seq'").fetchone()[0]) \
                if self.conn.execute("SELECT 1 FROM sync_state WHERE key = 'last_seq'").fetchone() else 0
            reply = self._call("GET", f"/api/v1/pull?since={since}")
            if not reply["changes"]:
                return applied
            try:
                with self.conn:  # the whole batch and the new position are one transaction
                    for number, change in enumerate(reply["changes"]):
                        if interrupt_after is not None and number >= interrupt_after:
                            raise ApplyInterrupted()
                        columns = TABLE_COLUMNS[change["tbl"]]
                        row = change["data"]
                        self.conn.execute(f"INSERT OR REPLACE INTO {change['tbl']} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                                          [row.get(c) for c in columns])
                    self.conn.execute("INSERT OR REPLACE INTO sync_state VALUES ('last_seq', ?)", (str(reply["changes"][-1]["seq"]),))
            except ApplyInterrupted:
                raise
            applied += len(reply["changes"])
            if not reply["more"]:
                return applied

    def sync(self, **options) -> None:
        self.ensure_numbers()
        self.push(options.get("drop_answer_once", False))
        self.pull(options.get("interrupt_after"))

    def digest(self) -> str:
        """A fingerprint of everything a computer holds, to compare two computers."""
        h = hashlib.sha256()
        for table, columns in TABLE_COLUMNS.items():
            h.update(table.encode())
            for row in self.conn.execute(f"SELECT {', '.join(columns)} FROM {table} ORDER BY id"):
                h.update(json.dumps(list(row), default=str).encode())
        return h.hexdigest()

    def count(self, table: str) -> int:
        return self.conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
