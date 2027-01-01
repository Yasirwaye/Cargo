"""How fast is the app with a lot of data? Builds a database with N shipments (default 10,000: several years of a busy branch) and times what staff do all day.

    python tools/perf.py            10,000 shipments
    python tools/perf.py 50000

Nothing here touches your real data: it makes a temporary database and deletes it.
"""
import json
import os
import sys
import tempfile
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from database import keystore  # noqa: E402
from database.connection import Database  # noqa: E402
from database.init_db import init_database  # noqa: E402

TENANT, BRANCH = "T", "B"


def build(n: int):
    folder = Path(tempfile.mkdtemp(prefix="lbc_perf_"))
    db = Database(folder / "perf.db", keystore.new_key())
    init_database(db, folder / "backups")
    for key, value in (("tenant_id", TENANT), ("branch_id", BRANCH), ("branch_code", "NBO"), ("reference_prefix", "LBC"), ("tenant_name", "Perf Cargo"), ("branch_name", "Nairobi")):
        db.set_setting(key, value)
    users = {r: str(uuid.uuid4()) for r in ("owner", "manager", "counter", "warehouse", "accountant")}
    now = datetime.now(timezone.utc)
    statuses = ["CREATED", "RECEIVED", "PACKED", "MANIFESTED", "HANDED_TO_CARRIER", "IN_TRANSIT", "DELIVERED", "DELIVERED", "DELIVERED", "CANCELLED"]
    t0 = time.perf_counter()
    with db.get_db(write=True) as conn:
        for role, uid in users.items():
            conn.execute("INSERT INTO users (id, tenant_id, branch_id, name, role, created_at) VALUES (?,?,?,?,?,'x')", (uid, TENANT, BRANCH, role.title(), role))
        customers = []
        for i in range(max(50, n // 4)):
            customers.append(str(uuid.uuid4()))
            conn.execute("INSERT INTO customers (id, tenant_id, branch_id, name, phone, phone_normalized, created_by, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                         (customers[-1], TENANT, BRANCH, f"Customer {i}", f"0700{i:06d}", f"254700{i:06d}", users["counter"], "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"))
        for i in range(n):
            sid, stamp = str(uuid.uuid4()), (now - timedelta(minutes=i * 5)).strftime("%Y-%m-%dT%H:%M:%SZ")
            currency, status = ("USD" if i % 7 == 0 else "KES"), statuses[i % len(statuses)]
            recipient = json.dumps({"name": f"Recipient {i}", "phone": "+252610000", "city": "Mogadishu", "country": "Somalia"})
            conn.execute("INSERT INTO shipments (id, tenant_id, branch_id, ref, customer_id, sender_snapshot, recipient_snapshot, destination_country, contents_category, declared_value_minor, currency, carrier, "
                         "carrier_service, tracking_no, notes, packaging_notes, derived_status, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (sid, TENANT, BRANCH, f"LBC-NBO-2027-{i + 1:06d}", customers[i % len(customers)], "{}", recipient, "Somalia", "Clothing", 0, currency, "DHL", "", f"TRK{i}", "", "", status, users["counter"], stamp))
            for p in range(1 + i % 3):
                conn.execute("INSERT INTO shipment_packages (id, tenant_id, branch_id, shipment_id, package_no, package_ref, weight_g, length_mm, width_mm, height_mm, description, packaging_type, fragile, created_at) "
                             "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (str(uuid.uuid4()), TENANT, BRANCH, sid, p + 1, f"LBC-NBO-2027-{i + 1:06d}-P{p + 1:02d}", 2500, 400, 300, 250, "Clothes", "Box", 0, stamp))
            conn.execute("INSERT INTO shipment_charges (id, tenant_id, branch_id, shipment_id, kind, description, amount_minor, currency, created_by, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (str(uuid.uuid4()), TENANT, BRANCH, sid, "freight", "", 150000, currency, users["counter"], stamp))
            if i % 3:                                             # two thirds are paid
                conn.execute("INSERT INTO payments (id, tenant_id, branch_id, shipment_id, entry_type, amount_minor, currency, method, reference, receipt_no, received_by, created_at) VALUES (?,?,?,?,'payment',?,?,?,?,?,?,?)",
                             (str(uuid.uuid4()), TENANT, BRANCH, sid, 150000, currency, "cash" if i % 2 else "mpesa", "", f"RCT-NBO-2027-{i + 1:06d}", users["counter"], stamp))
            for kind in ("CREATED", status) if status != "CREATED" else ("CREATED",):
                conn.execute("INSERT INTO shipment_events (id, tenant_id, branch_id, shipment_id, type, validation_state, actor_user_id, device_id, note, occurred_at, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                             (str(uuid.uuid4()), TENANT, BRANCH, sid, kind, "accepted", users["warehouse"], "", "", stamp, stamp))
    return db, users, time.perf_counter() - t0


def timed(results: list, label: str, fn, limit: float):
    start = time.perf_counter()
    value = fn()
    took = time.perf_counter() - start
    results.append((label, took, limit))
    return value


def measure(n: int = 10000) -> list:
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])  # noqa: F841
    from database.queries import customers, dayclose, operations, rates, reports, shipments
    from printing import render, samples
    db, users, _ = build(n)
    r = []
    timed(r, "Shipments list (newest 200)", lambda: shipments.list_shipments(db), 1.5)
    timed(r, "Search by customer name", lambda: shipments.list_shipments(db, "Customer 77"), 2.5)
    timed(r, "Search by reference", lambda: shipments.list_shipments(db, f"LBC-NBO-2027-{n // 2:06d}"), 2.5)
    timed(r, "Search by tracking number", lambda: shipments.list_shipments(db, f"TRK{n // 3}"), 2.5)
    first = shipments.list_shipments(db, limit=1)[0]["id"]
    timed(r, "Open one shipment", lambda: shipments.get_shipment(db, first), 0.3)
    timed(r, "Balances (everyone who owes, all of them)", lambda: shipments.outstanding(db), 3.0)
    timed(r, "Operations board", lambda: operations.board(db), 3.0)
    timed(r, "Customer search", lambda: customers.search(db, "Customer 12", 8), 0.5)
    today = rates.business_date()
    timed(r, "Report: daily summary", lambda: reports.daily_summary(db, today), 2.0)
    timed(r, "Report: shipments by status (all year)", lambda: reports.shipments_breakdown(db, "2026-01-01", today, "status"), 3.0)
    timed(r, "Report: revenue and cash (all year)", lambda: reports.revenue_and_cash(db, "2026-01-01", today), 3.0)
    timed(r, "Report: outstanding balances", lambda: reports.outstanding(db), 3.0)
    timed(r, "Report: staff activity (all year)", lambda: reports.staff_activity(db, "2026-01-01", today), 3.0)
    timed(r, "Day closing figures", lambda: dayclose.expected(db, today), 1.0)
    timed(r, "Backup of the whole database", lambda: db.backup_to(Path(tempfile.mkdtemp()) / "b.db"), 10.0)
    snapshot = samples.label(3)
    timed(r, "Draw 30 labels to a PDF", lambda: render.to_pdf(Path(tempfile.mkdtemp()) / "l.pdf", snapshot, copies=10), 5.0)
    timed(r, "Draw a 40-shipment manifest PDF", lambda: render.to_pdf(Path(tempfile.mkdtemp()) / "m.pdf", samples.manifest(40)), 5.0)
    return r


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
    print(f"Building a database with {n:,} shipments...")
    results = measure(n)
    width = max(len(label) for label, _, _ in results)
    slow = 0
    for label, took, limit in results:
        flag = "" if took <= limit else "   <-- SLOWER THAN " + str(limit) + " s"
        slow += bool(flag)
        print(f"  {label:<{width}}  {took * 1000:8.0f} ms{flag}")
    print("All fast enough." if not slow else f"{slow} measurement(s) slower than the target.")
    return 1 if slow else 0


if __name__ == "__main__":
    sys.exit(main())
