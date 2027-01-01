"""Put realistic sample data on the TEST server so the desktop app and the phone page have something to show.

    python tools/seed_test_server.py [--server https://labuuh-cargo-test.yasirwaye.workers.dev] [--company labuuh-test] [--branch NBO]

It makes (if missing) the company and branch, six staff who can sign in with an email and a password, one phone viewer, about 40 shipments in every state
(registered, received, packed, on a manifest, with a carrier, delivered, on hold), payments in KES and USD, customers and an exchange rate.
The passwords are made up fresh and shown ONCE at the end. Run it on a test company only: the sample people and shipments are fake.
It uses your owner token file (never shown) and one temporary computer slot, which it switches off again when it is done.
"""
import argparse
import json
import os
import secrets
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")
PEOPLE = (("owner", "Amina Owner", "owner"), ("manager", "Hassan Manager", "manager"), ("counter", "Faith Counter", "counter"), ("counter", "Omar Counter", "counter2"),
          ("warehouse", "Joseph Warehouse", "warehouse"), ("accountant", "Grace Accountant", "accountant"))


def call(server: str, method: str, path: str, body: dict = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {TOKEN.read_text().strip()}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/seed-tool"})
    try:
        with urllib.request.urlopen(request, timeout=90) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{path}: {error.code} {json.loads(error.read() or b'{}').get('message', '')}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", default=os.environ.get("LBC_SERVER", "https://labuuh-cargo-test.yasirwaye.workers.dev"))
    parser.add_argument("--company", default="labuuh-test")
    parser.add_argument("--branch", default="NBO")
    args = parser.parse_args(argv)
    from app_context import AppContext
    from database.queries import rates
    from licensing.accounts import make_pin_hash
    from sync.cycle import run_cycle
    from tools.demo import seed_training

    server = args.server
    overview = call(server, "GET", "overview")
    if not any(t["id"] == args.company for t in overview["tenants"]):
        call(server, "POST", "tenants", {"id": args.company, "name": "Labuuh Cargo (test)", "max_devices_per_branch": 10})
        overview = call(server, "GET", "overview")
    branch = next((b for b in overview["branches"] if b["tenant_id"] == args.company and b["code"].upper() == args.branch.upper()), None)
    if not branch:
        call(server, "POST", "branches", {"tenant_id": args.company, "code": args.branch, "name": "Nairobi"})
        overview = call(server, "GET", "overview")
        branch = next(b for b in overview["branches"] if b["tenant_id"] == args.company and b["code"].upper() == args.branch.upper())
    existing = {u["email"]: u for u in overview["users"] if u["tenant_id"] == args.company and u.get("email")}
    logins, staff = [], {}
    for role, name, handle in PEOPLE:
        email = f"{handle}@labuuh.test"
        if email in existing:
            staff.setdefault(role, existing[email]["id"])
            continue
        password = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz") for _ in range(5)) + "".join(secrets.choice("23456789") for _ in range(3))
        made = call(server, "POST", "users", {"tenant_id": args.company, "branch_id": branch["id"], "name": name, "role": role, "email": email, "pin_hash": make_pin_hash(password), "must_change_pin": 0})
        staff.setdefault(role, made["user_id"])
        logins.append((email, role, password))
    if not logins and len(staff) == len({r for r, _, _ in PEOPLE}):
        print("The sample staff already exist; adding the shipments again would double them. Nothing to do.")
        return 0
    expires = (date.today() + timedelta(days=60)).isoformat()
    code = call(server, "POST", "enrolment-codes", {"tenant_id": args.company, "branch_id": branch["id"], "label": "Seed loader", "licence_expires_at": expires})["code"]
    folder = Path(tempfile.mkdtemp(prefix="lbc_seed_"))
    machine = "LBC-PC-5EED-" + secrets.token_hex(2).upper()
    print("Loading sample shipments (a minute or two)...")
    ctx = AppContext(folder, machine_id=machine)
    ctx.enroll(server, code)
    run_cycle(ctx)
    rates.set_rate(ctx.db, staff["manager"], "129.5")
    seed_training(folder, staff, machine)
    run_cycle(ctx)
    run_cycle(ctx)
    call(server, "POST", "devices/revoke", {"tenant_id": args.company, "device_id": ctx.identity.device_id})        # the loader's slot is given back
    viewer_pin = "".join(secrets.choice("0123456789") for _ in range(6))
    try:
        call(server, "POST", "viewers", {"tenant_id": args.company, "branch_id": branch["id"], "id": "phone", "name": "Phone viewer", "pin": viewer_pin})
    except SystemExit:
        viewer_pin = "(already exists: keep your old PIN)"
    print("\nDone. Sample data is on the server.\n\nSign in to the app with (passwords shown ONCE):")
    for email, role, password in logins:
        print(f"  {email:<28} {password:<12} {role}")
    print(f"\nPhones: open {server.rstrip('/')}/view   viewer name: phone   PIN: {viewer_pin}")
    print(f"\nOn this Mac: python tools/enrol_code.py --server {server} --company {args.company} --branch {args.branch} --label \"My Mac\" --save   then   python app.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
