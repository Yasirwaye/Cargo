import hashlib
import itertools
import json
import tempfile
import uuid
from pathlib import Path

from database import keystore
from database.connection import Database
from database.init_db import init_database
from sync import numbers, outbox
from sync.engine import RULES, SyncEngine
from sync.enrolment import save_enrolment
from sync.http import Api, enroll
from sync.identity import Identity

_counter = itertools.count(1)


def make_db(folder: Path = None, name: str = "cargo.db", key: bytes = None) -> Database:
    folder = Path(folder or tempfile.mkdtemp(prefix="lbc_"))
    db = Database(folder / name, key or keystore.new_key())
    init_database(db, folder / "backups")
    return db


def device_id() -> str:
    n = next(_counter)
    return f"LBC-PC-{n // 65536:04X}-{n % 65536:04X}"


class Pc:
    """A stand-in for one PC: its own encrypted database, its own signing key, and the local-write pattern the app will use
    (save the row and queue the change in ONE transaction)."""

    def __init__(self, cloud_url: str, tenant: str, branch_code: str = "NBO", user: str = None, folder: Path = None, clock=None, year: int = 2026, machine_id: str = None):
        self.folder = Path(folder or tempfile.mkdtemp(prefix="pc_"))
        self.tenant, self.branch_code, self.user, self.year = tenant, branch_code, user, year
        self.device_id = machine_id or device_id()
        self.identity = Identity.load_or_create(self.folder, self.device_id)
        self.db = make_db(self.folder)
        self.url = cloud_url
        self.api = Api(cloud_url, self.identity, **({"clock": clock} if clock else {}))
        self.engine = SyncEngine(self.db, self.api)

    # ---- joining the company ------------------------------------------------------------------------------------
    def enroll(self, code: str) -> dict:
        answer = enroll(self.url, self.identity, code, "test PC")
        save_enrolment(self.db, answer)
        self.branch_id = answer["branch"]["id"]
        return answer

    # ---- local writes -------------------------------------------------------------------------------------------
    def _row(self, conn, table: str, row: dict) -> None:
        conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))

    def _common(self):
        return {"tenant_id": self.db.get_setting("tenant_id"), "branch_id": self.db.get_setting("branch_id")}

    def create_customer(self, name: str, phone: str = None, user: str = None) -> str:
        cid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            self._row(conn, "customers", {"id": cid, **self._common(), "name": name, "phone": phone, "created_by": user or self.user, "created_at": stamp, "updated_at": stamp})
            outbox.queue(conn, "customer.upsert", "customers", cid, {"name": name, "phone": phone}, user or self.user)
        return cid

    def update_customer(self, cid: str, user: str = None, **fields) -> None:
        with self.db.get_db(write=True) as conn:
            for field, value in fields.items():
                conn.execute(f"UPDATE customers SET {field} = ? WHERE id = ?", (value, cid))
            outbox.queue(conn, "customer.upsert", "customers", cid, fields, user or self.user)

    def create_shipment(self, customer_id: str, currency: str = "KES", user: str = None, **extra) -> str:
        sid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            ref = numbers.format_reference(self.db.get_setting("reference_prefix"), self.db.get_setting("branch_code"), self.year, numbers.take(conn, "shipment", self.year))
            data = {"ref": ref, "customer_id": customer_id, "currency": currency, **extra}
            self._row(conn, "shipments", {"id": sid, **self._common(), "ref": ref, "customer_id": customer_id, "currency": currency, "created_by": user or self.user, "created_at": stamp,
                                          **{k: v for k, v in extra.items()}})
            outbox.queue(conn, "shipment.create", "shipments", sid, data, user or self.user)
        return sid

    def update_shipment(self, sid: str, user: str = None, **fields) -> None:
        with self.db.get_db(write=True) as conn:
            base = {}
            for field, value in fields.items():
                if field in RULES["field_classes"]["shipments"]["B"]:   # remember what the editor saw, so the server can detect a clash
                    base[field] = conn.execute(f"SELECT {field} FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
                conn.execute(f"UPDATE shipments SET {field} = ? WHERE id = ?", (value, sid))
            outbox.queue(conn, "shipment.update", "shipments", sid, fields, user or self.user, base)

    def add_package(self, sid: str, weight_g: int = 1000, user: str = None, **extra) -> str:
        pid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            ship_ref = conn.execute("SELECT ref FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
            no = conn.execute("SELECT COALESCE(MAX(package_no), 0) + 1 FROM shipment_packages WHERE shipment_id = ?", (sid,)).fetchone()[0]
            data = {"shipment_id": sid, "package_no": no, "package_ref": numbers.package_reference(ship_ref, no), "weight_g": weight_g, **extra}
            self._row(conn, "shipment_packages", {"id": pid, **self._common(), **data, "created_at": stamp})
            outbox.queue(conn, "package.upsert", "shipment_packages", pid, data, user or self.user)
        return pid

    def update_package(self, pid: str, user: str = None, **fields) -> None:
        with self.db.get_db(write=True) as conn:
            base = {f: conn.execute(f"SELECT {f} FROM shipment_packages WHERE id = ?", (pid,)).fetchone()[0]
                    for f in fields if f in RULES["field_classes"]["shipment_packages"]["B"]}
            for field, value in fields.items():
                conn.execute(f"UPDATE shipment_packages SET {field} = ? WHERE id = ?", (value, pid))
            owner = conn.execute("SELECT shipment_id FROM shipment_packages WHERE id = ?", (pid,)).fetchone()[0]
            outbox.queue(conn, "package.upsert", "shipment_packages", pid, {"shipment_id": owner, **fields}, user or self.user, base)

    def add_charge(self, sid: str, kind: str, amount_minor: int, currency: str = "KES", user: str = None) -> str:
        cid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            data = {"shipment_id": sid, "kind": kind, "amount_minor": amount_minor, "currency": currency}
            self._row(conn, "shipment_charges", {"id": cid, **self._common(), **data, "created_at": stamp})
            outbox.queue(conn, "charge.add", "shipment_charges", cid, data, user or self.user)
        return cid

    def add_payment(self, sid: str, amount_minor: int, currency: str = "KES", method: str = "cash", user: str = None, **extra) -> str:
        pid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            data = {"shipment_id": sid, "amount_minor": amount_minor, "currency": currency, "method": method, **extra}
            self._row(conn, "payments", {"id": pid, **self._common(), **data, "created_at": stamp})
            outbox.queue(conn, "payment.add", "payments", pid, data, user or self.user)
        return pid

    def add_event(self, sid: str, event_type: str, user: str = None, note: str = "a reason") -> str:
        eid, stamp = str(uuid.uuid4()), outbox.now_iso()
        with self.db.get_db(write=True) as conn:
            current = conn.execute("SELECT derived_status FROM shipments WHERE id = ?", (sid,)).fetchone()[0]
            allowed = event_type in RULES["transitions"].get(current, [])
            self._row(conn, "shipment_events", {"id": eid, **self._common(), "shipment_id": sid, "type": event_type, "validation_state": "accepted" if allowed else "flagged",
                                                "actor_user_id": user or self.user, "note": note, "occurred_at": stamp, "created_at": stamp})
            if allowed:
                conn.execute("UPDATE shipments SET derived_status = ? WHERE id = ?", (event_type, sid))
            outbox.queue(conn, "event.add", "shipment_events", eid, {"shipment_id": sid, "type": event_type, "note": note}, user or self.user)
        return eid

    def raw_mutation(self, op: str, table: str, row_id: str, data: dict, user: str = None, base: dict = None) -> str:
        """Queue a change without any local row, for tests of what the server refuses."""
        with self.db.get_db(write=True) as conn:
            return outbox.queue(conn, op, table, row_id, data, user or self.user, base)

    # ---- sync and inspection ------------------------------------------------------------------------------------
    def sync(self, **options):
        return self.engine.sync(self.year, **options)

    def count(self, table: str) -> int:
        with self.db.get_db() as conn:
            return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]

    def rows(self, sql: str, args=()) -> list:
        with self.db.get_db() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def digest(self) -> str:
        """A fingerprint of everything a PC holds that is shared, to compare two PCs."""
        h = hashlib.sha256()
        with self.db.get_db() as conn:
            for table in RULES["synced_tables"]:
                h.update(table.encode())
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY id"):
                    h.update(json.dumps(list(row), default=str).encode())
        return h.hexdigest()
