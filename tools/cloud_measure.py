"""Measures the DEPLOYED Worker with fake data in a throw-away company, using Cloudflare's own CPU and wall times, then purges that company.

    python tools/cloud_measure.py https://labuuh-cargo-test.<account>.workers.dev
Needs the owner token in ~/.labuuh_cargo_owner_token and wrangler logged in. Uses invented data only.
"""
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests.helpers import Pc as _Pc  # noqa: E402
import secrets as _secrets  # noqa: E402


def Pc(*args, **kw):  # noqa: N802   real servers keep device ids, so every run uses fresh random ones
    return _Pc(*args, machine_id=f"LBC-PC-{_secrets.token_hex(2).upper()}-{_secrets.token_hex(2).upper()}", **kw)

BASE = sys.argv[1].rstrip("/")
SMOKE = "--smoke" in sys.argv
TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token").read_text().strip()
TENANT = f"measure-{int(time.time())}"
CLOUD = ROOT / "cloud"
LOG = []


def admin(method, path, body=None):
    req = urllib.request.Request(BASE + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/measure"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            raise SystemExit(f"{path}: {e.code} {e.read()[:200]}")
        except urllib.error.URLError:                       # a dropped connection (seen from this network): try again, the calls are safe to repeat
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))


def timed(label, fn):
    start = time.perf_counter()
    try:
        out = fn()
        ok = "ok"
    except Exception as error:  # noqa: BLE001
        out, ok = None, f"FAILED: {error}"
    LOG.append((label, ok, (time.perf_counter() - start) * 1000))
    time.sleep(1.0)       # one request at a time and spaced out, so the live log shows every one of them
    return out


def read_tail(path):
    text, decoder, events, i = path.read_text(), json.JSONDecoder(), [], 0
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        obj, i = decoder.raw_decode(text, i)
        events.append(obj)
    return events


def purge():
    tables = ["attachments", "attachment_files", "invoices", "viewers", "audit_log", "change_log", "delivery_confirmations", "day_closings", "print_jobs", "handovers", "manifest_items", "manifests", "cash_exchanges", "reference_items", "shipment_events", "payments", "shipment_charges", "shipment_packages", "shipments", "customers", "review_items", "users", "enrolment_codes", "number_blocks", "exchange_rates"]
    sql = [f"DELETE FROM licenses WHERE device_id IN (SELECT device_id FROM devices WHERE tenant_id = '{TENANT}');",
           f"DELETE FROM mutations WHERE device_id IN (SELECT device_id FROM devices WHERE tenant_id = '{TENANT}');"]
    sql += [f"DELETE FROM {t} WHERE tenant_id = '{TENANT}';" for t in tables]
    sql += [f"DELETE FROM devices WHERE tenant_id = '{TENANT}';", f"DELETE FROM branches WHERE tenant_id = '{TENANT}';", f"DELETE FROM tenants WHERE id = '{TENANT}';"]
    file = Path("/tmp/purge_measure.sql")
    file.write_text("\n".join(sql))
    out = subprocess.run(["npx", "wrangler", "d1", "execute", "labuuh-cargo-test", "--remote", "--config", "wrangler.deploy.jsonc", "--file", str(file), "-y"], cwd=CLOUD,
                         capture_output=True, text=True, env={**os.environ, "WRANGLER_HIDE_BANNER": "true"})
    print("purge:", "done" if out.returncode == 0 else out.stderr[-300:])


def smoke():
    """A functional check of the DEPLOYED server (rates, dollar payments, two PCs), in a throw-away company that is purged afterwards, even if it fails."""
    try:
        _smoke(Pc, admin)
    finally:
        purge()


def _smoke(Pc, admin):
    from database.queries import customers, payments, rates, shipments
    admin("POST", "tenants", {"id": TENANT, "name": "smoke", "max_devices_per_branch": 10})
    branch = admin("POST", "branches", {"tenant_id": TENANT, "code": "NBO", "name": "Nairobi"})["branch_id"]
    ids = {r: admin("POST", "users", {"tenant_id": TENANT, "branch_id": branch, "name": r.title(), "role": r})["user_id"] for r in ("manager", "counter")}
    valid = (date.today() + timedelta(days=5)).isoformat()
    pcs = []
    for _ in range(2):
        pc = Pc(BASE, TENANT, year=2027)
        pc.enroll(admin("POST", "enrolment-codes", {"tenant_id": TENANT, "branch_id": branch, "licence_expires_at": valid})["code"])
        pc.sync()
        pcs.append(pc)
    a, b = pcs
    rates.set_rate(a.db, ids["manager"], "129.5")
    cid = customers.create_customer(a.db, ids["counter"], "Smoke Customer", "0700 000 000")
    made = shipments.create_shipment(a.db, ids["counter"], cid, {"name": "R", "country": "Somalia"}, [{"weight_g": 2000}], [{"kind": "freight", "amount_minor": 150000}], "KES", year=2027)
    payments.record_payment(a.db, ids["counter"], made["id"], 500, "USD", "cash", year=2027, usd_in_kes="129.5")
    a.sync()
    b.sync()
    s = shipments.get_shipment(b.db, made["id"])
    checks = {"the second PC received the shipment": s["ref"] == made["ref"], "the dollar payment was converted at the stored rate": s["totals"]["paid_minor"] == 64750,
              "the shared rate reached the second PC": rates.current(b.db).get("rate") == "129.5", "balance is the same on both PCs": shipments.get_shipment(a.db, made["id"])["totals"] == s["totals"],
              "both PCs hold identical data": a.digest() == b.digest(), "nothing refused": a.engine.pending() == 0 and b.engine.pending() == 0}
    # --- editable lists, change given back, a manifest, the handover and the lock ---
    from database.queries import manifests, reference
    reference.add_item(a.db, ids["manager"], "carrier", "Smoke Express")
    package = {"weight_g": 1500, "length_mm": 300, "width_mm": 200, "height_mm": 100, "description": "Books", "fragile": False}
    second = shipments.create_shipment(a.db, ids["counter"], cid, {"name": "R2", "country": "Somalia"}, [package], [{"kind": "freight", "amount_minor": 100000}], "KES", year=2027,
                                       carrier="Smoke Express", tracking_no="SMK-1")
    for step in ("RECEIVED", "PACKED"):
        shipments.add_event(a.db, ids["counter"], second["id"], step)
    change = payments.record_payment(a.db, ids["counter"], second["id"], 150000, "KES", "cash", year=2027, give_change_in="KES")
    manifest = manifests.create(a.db, ids["counter"], "Smoke Express", year=2027)
    manifests.add_shipment(a.db, ids["counter"], manifest["id"], second["id"])
    manifests.seal(a.db, ids["counter"], manifest["id"])
    a.sync()
    b.sync()
    sealed_on_b = shipments.get_shipment(b.db, second["id"])["derived_status"] == "MANIFESTED"
    manifests.dispatch(b.db, ids["counter"], manifest["id"], "Smoke driver", packages_counted=1)
    b.sync()
    a.sync()
    handed = shipments.get_shipment(a.db, second["id"])
    try:
        shipments.update_fields(a.db, ids["manager"], second["id"], tracking_no="SNEAKY")
        refused_locally = False
    except ValueError:
        refused_locally = True
    checks.update({"a carrier added to the list reached the second PC": "Smoke Express" in reference.carriers(b.db),
                   "change was worked out and cleared the balance": change["change_minor"] == 50000 and shipments.get_shipment(b.db, second["id"])["totals"]["balance_minor"] == 0,
                   "the sealed manifest reached the second PC": sealed_on_b,
                   "the handover reached the first PC and locked the shipment": handed["derived_status"] == "HANDED_TO_CARRIER" and bool(handed["locked_at"]),
                   "a locked shipment cannot be edited": refused_locally,
                   "both PCs hold identical data after the manifest": a.digest() == b.digest(), "nothing refused after the manifest": a.engine.pending() == 0 and b.engine.pending() == 0})
    # --- printing: a PDF is written, the print is recorded, the other PC sees it and a reprint needs a reason ---
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from printing import service
    _app = QApplication.instance() or QApplication([])
    who = {"id": ids["counter"], "name": "Smoke Counter"}
    pdf = str(Path(tempfile.mkdtemp()) / "invoice.pdf")
    from database.queries import invoices
    invoice = invoices.issue(a.db, ids["counter"], second["id"], year=2027)["id"]
    printed = service.print_document(a.db, who, "invoice", invoice, pdf_path=pdf)
    a.sync()
    b.sync()
    try:
        service.print_document(b.db, who, "invoice", invoice, pdf_path=pdf)
        needs_reason = False
    except service.NeedReason:
        needs_reason = True
    from database.queries import attachments as attachment_module
    from PySide6.QtGui import QColor, QImage
    tiny = Path(tempfile.mkdtemp()) / "proof.png"
    picture = QImage(120, 80, QImage.Format.Format_RGB32)
    picture.fill(QColor("#336699"))
    picture.save(str(tiny), "PNG")
    attached = attachment_module.add(a.db, ids["counter"], second["id"], tiny, "delivery_photo", "smoke")
    a.sync()
    b.sync()
    a.sync()
    fetched = b.rows("SELECT uploaded FROM attachment_files WHERE id = ?", (attached,))
    checks.update({"a photo was attached, uploaded, and fetched by the other PC": bool(fetched) and fetched[0]["uploaded"] == 1 and attachment_module.data_of(a.db, a.api, attached) == attachment_module.data_of(b.db, b.api, attached),
                   "the invoice reached the other PC": len(invoices.for_shipment(b.db, second["id"])) == 1})
    checks.update({"an invoice PDF was written and recorded as the original": printed["status"] == "sent" and printed["kind"] == "original" and Path(pdf).stat().st_size > 1000,
                   "the other PC sees the print in its history": len(service.history(b.db, "invoice", invoice)) == 1,
                   "a reprint on the other PC needs a reason": needs_reason,
                   "both PCs hold identical data after printing": a.digest() == b.digest()})
    # --- delivery confirmation, custody and the day-closing count ---
    from database.queries import dayclose, operations
    operations.confirm_delivery(a.db, ids["counter"], second["id"], "Smoke Receiver", rates.business_date(), "smoke test")
    closing_day = (date.today() - timedelta(days=40)).isoformat()
    (closing,) = dayclose.close_day(a.db, ids["counter"], closing_day, {"KES": {"counted_minor": 0}})
    a.sync()
    b.sync()
    dayclose.decide(b.db, ids["manager"], closing, True)
    b.sync()
    a.sync()
    trail = operations.custody(b.db, second["id"])
    steps = {s["what"] for p in trail["packages"].values() for s in p["steps"]}
    checks.update({"delivery was confirmed and reached the other PC": shipments.get_shipment(b.db, second["id"])["derived_status"] == "DELIVERED",
                   "the custody timeline shows manifest, handover and delivery": {"ON_MANIFEST", "HANDOVER", "DELIVERY_CONFIRMED"} <= steps,
                   "the day count was approved by a second person": dayclose.closings(a.db, closing_day)[0]["status"] == "approved",
                   "both PCs hold identical data after closing the day": a.digest() == b.digest()})
    # --- management: company details, staff, the computers list, the activity log, the update check, and a report ---
    from database.queries import branding, reports, staff
    from sync import remote
    branding.update(a.db, ids["manager"], phone="+254 700 000 001", footer_text="Smoke footer")
    new_person = staff.add_staff(a.db, ids["manager"], "Smoke Newcomer", "counter")
    a.sync()
    b.sync()
    log = remote.activity(a.api, limit=200)
    open_items = reports.run(a.db, ids["manager"], "outstanding")
    totals = {r[0][6:]: r[8] for r in open_items.rows if r[0].startswith("TOTAL ")}
    raw = shipments.outstanding(a.db)["by_currency"]
    checks.update({"company details reached the other PC": branding.get(b.db)["phone"] == "+254 700 000 001",
                   "a new staff member reached the other PC": any(p["id"] == new_person for p in staff.list_staff(b.db)),
                   "the server lists both computers": len(remote.devices(a.api)) >= 2,
                   "the activity log has the payment and the staff change": {"payment.add", "user.upsert", "branch.update"} <= {e["action"] for e in log},
                   "the activity log never holds a PIN": "pin_hash" not in str(log),
                   "the update check answers": remote.check_for_updates(a.api, "0.1.0")["state"] in ("current", "available"),
                   "the outstanding report equals the balances per currency": totals == {c: v["owed_minor"] for c, v in raw.items()},
                   "both PCs hold identical data after the management changes": a.digest() == b.digest()})
    # --- the phone viewer: made from the app, read only, and the owner's backup pages ---
    def web(path, method="GET", body=None, token=None):
        request = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/measure", **({"Authorization": "Bearer " + token} if token else {})})
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                return reply.status, json.loads(reply.read() or b"{}") if "json" in reply.headers.get("content-type", "") else reply.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, {}
    made = remote.create_viewer(a.api, ids["manager"], "Smoke Phone", "482913")
    signed_in = web("/api/v1/view/login", "POST", {"viewer_id": made["id"], "pin": "482913"})
    phone = signed_in[1].get("token")
    overview = web("/api/v1/view/overview", token=phone)[1]
    raw_owed = {c: v["owed_minor"] for c, v in shipments.outstanding(a.db)["by_currency"].items()}
    page_status, page = web("/view")
    checks.update({"a phone viewer was made from the app and can sign in": signed_in[0] == 200 and bool(phone),
                   "the phone overview shows the same owed totals as the app": {o["currency"]: o["owed_minor"] for o in overview.get("owed_by_currency", [])} == raw_owed,
                   "the phone cannot write": web("/api/v1/view/shipments", "POST", {"x": 1}, phone)[0] == 405 and web("/api/v1/push", "POST", {"mutations": []}, phone)[0] == 401,
                   "the phone page is served": page_status == 200 and "Read-only view" in page,
                   "the owner's backup lists the tables": "releases" in admin("GET", "backup")["tables"]})
    for name, ok in checks.items():
        print(("PASS  " if ok else "FAIL  ") + name)
    if not all(checks.values()):
        raise SystemExit(1)


def main():
    if SMOKE:
        return smoke()
    tail_file = Path("/tmp/measure_tail.jsonl")
    with open(tail_file, "w") as out:
        tail = subprocess.Popen(["npx", "wrangler", "tail", "labuuh-cargo-test", "--config", "wrangler.deploy.jsonc", "--format", "json"], cwd=CLOUD, stdout=out, stderr=subprocess.DEVNULL,
                                env={**os.environ, "WRANGLER_HIDE_BANNER": "true"})
        time.sleep(12)
        try:
            admin("POST", "tenants", {"id": TENANT, "name": "measure", "max_devices_per_branch": 10})
            branch = admin("POST", "branches", {"tenant_id": TENANT, "code": "NBO", "name": "Nairobi"})["branch_id"]
            owner = admin("POST", "users", {"tenant_id": TENANT, "branch_id": branch, "name": "Owner", "role": "owner"})["user_id"]
            code = admin("POST", "enrolment-codes", {"tenant_id": TENANT, "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=5)).isoformat()})["code"]
            time.sleep(2)
            LOG.clear()
            a = Pc(BASE, TENANT, user=owner)
            a.enroll(code)
            b = Pc(BASE, TENANT, user=owner)
            b.enroll(admin("POST", "enrolment-codes", {"tenant_id": TENANT, "branch_id": branch, "licence_expires_at": (date.today() + timedelta(days=5)).isoformat()})["code"])
            LOG.clear()
            timed("blocks (shipment)", lambda: a.engine.ensure_numbers(2026))
            timed("blocks (receipt)", lambda: a.engine.ensure_numbers(2026, scope="receipt"))
            sids = []
            for _ in range(25):
                sids.append(a.create_shipment(a.create_customer("Measured customer"), currency="KES"))
            timed("push 50: 25 customers + 25 shipments", a.engine.push)
            for sid in sids:
                a.add_package(sid, 1000)
                a.add_package(sid, 2000)
            timed("push 50: 50 packages", a.engine.push)
            for sid in sids:
                a.add_charge(sid, "freight", 150000)
                a.add_charge(sid, "packaging", 5000)
            timed("push 50: 50 charges", a.engine.push)
            for sid in sids:
                a.add_payment(sid, 1000 + len(sid))
                a.add_payment(sid, 700, "KES", "mpesa")
            timed("push 50: 50 payments", a.engine.push)
            for sid in sids:
                a.add_event(sid, "RECEIVED")
                a.add_event(sid, "PACKED")
            timed("push 50: 50 status events", a.engine.push)
            for sid in sids:
                a.update_shipment(sid, carrier="DHL", tracking_no="123")
            timed("push 25: 25 carrier updates", a.engine.push)
            timed("pull 200 (first page, a second PC)", lambda: b.engine.pull(interrupt_after=None))
            timed("licence", lambda: a.api.request("GET", "/api/v1/license"))
            timed("row", lambda: a.api.request("GET", f"/api/v1/row?table=shipments&id={sids[0]}"))
            timed("push 1: one new customer", lambda: (a.create_customer("One more"), a.engine.push()))
            server = admin("GET", f"export?tenant_id={TENANT}")
            counts = {k: len(v) for k, v in server.items() if k in ("customers", "shipments", "shipment_packages", "shipment_charges", "payments", "shipment_events")}
            print("rows stored on the server:", counts)
        finally:
            time.sleep(10)
            tail.terminate()
            tail.wait(timeout=10)
    events = [e for e in read_tail(tail_file) if "request" in e.get("event", {})]
    events = [e for e in sorted(events, key=lambda e: e["eventTimestamp"]) if "/api/v1/" in e["event"]["request"]["url"] and "enroll" not in e["event"]["request"]["url"]]
    print(f"\nrequests sent {len(LOG)}, requests seen by Cloudflare's log {len(events)}")
    print(f"{'what':42} {'result':8} {'client ms':>10} {'CPU ms':>8} {'wall ms':>8}  outcome")
    pairs = list(zip(LOG, events)) if len(LOG) == len(events) else []
    if not pairs:
        print("(the counts differ: showing them separately)")
        for label, ok, ms in LOG:
            print(f"  {label:42} {ok[:8]:8} {ms:10.0f}")
        for e in events:
            print(f"  {e['event']['request']['method']} {e['event']['request']['url'].split('workers.dev')[1][:40]:42} cpu {e['cpuTime']} ms  wall {e['wallTime']} ms  {e['outcome']}")
    for (label, ok, ms), e in pairs:
        print(f"{label:42} {ok[:8]:8} {ms:10.0f} {e['cpuTime']:8} {e['wallTime']:8}  {e['outcome']}")
    worst = max((e["cpuTime"] for e in events), default=0)
    print(f"\nWORST CPU of any request: {worst} ms   (the free plan allows 10 ms)")
    purge()


if __name__ == "__main__":
    main()
