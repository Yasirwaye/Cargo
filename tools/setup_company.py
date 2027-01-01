"""Set up a new company on the server from one file: the company, its branch, its staff, a trial licence, and one-time enrolment codes for its computers.

    python tools/setup_company.py docs/nairobi-setup.example.json --server https://labuuh-cargo-test.yasirwaye.workers.dev --dry-run
    python tools/setup_company.py my-company.json --server https://...                 (for real; uses your owner token file)

The enrolment codes are shown ONCE at the end (the server keeps only their hash): write them down for the installers. Running it twice for the same company is refused.
Lists (carriers, categories, payment methods) and the daily exchange rate are entered in the app by a manager, see docs/INSTALLATION-GUIDE.md.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

ROLES = ("owner", "manager", "counter", "warehouse", "accountant")
TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")


def check(config: dict) -> list:
    problems = []
    company = config.get("company", {})
    if not company.get("id") or not company.get("name"):
        problems.append("company.id and company.name are needed")
    if not config.get("branch", {}).get("code") or not config.get("branch", {}).get("name"):
        problems.append("branch.code and branch.name are needed")
    staff = config.get("staff", [])
    if staff and not any(s.get("role") == "owner" for s in staff):
        problems.append("at least one staff member must be the owner")
    names = [s.get("name", "").strip().lower() for s in staff]
    if len(set(names)) != len(names) or "" in names:
        problems.append("every staff member needs a different name")
    problems += [f"{s.get('name')}: role must be one of {', '.join(ROLES)}" for s in staff if s.get("role") not in ROLES]
    if not 1 <= int(config.get("computers", 1)) <= 8:
        problems.append("computers must be between 1 and 8")
    return problems


def call(server: str, method: str, path: str, body: dict = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {TOKEN.read_text().strip()}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/setup-tool"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{path}: {error.code} {json.loads(error.read() or b'{}').get('message', '')}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("config")
    parser.add_argument("--server", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    problems = check(config)
    if problems:
        print("The file has problems:\n  " + "\n  ".join(problems))
        return 1
    company, branch, staff = config["company"], config["branch"], config.get("staff", [])
    days, computers = int(config.get("trial_days", 90)), int(config.get("computers", 2))
    ends = (date.today() + timedelta(days=days)).isoformat()
    print(f"Company {company['name']} ({company['id']}), branch {branch['code']} {branch['name']}, {len(staff)} staff, {computers} computer(s), trial until {ends}")
    for s in staff:
        print(f"  {s['role']:<10} {s['name']}")
    if args.dry_run:
        print("Dry run: nothing was sent.")
        return 0
    call(args.server, "POST", "tenants", {"id": company["id"], "name": company["name"], "reference_prefix": company.get("reference_prefix", "LBC"),
                                          "max_active_branches": 1, "max_devices_per_branch": int(config.get("max_computers_per_branch", max(computers + 2, 4)))})
    branch_id = call(args.server, "POST", "branches", {"tenant_id": company["id"], "code": branch["code"], "name": branch["name"]})["branch_id"]
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from licensing.accounts import make_pin_hash, temporary_password
    given = []
    for s in staff:
        body = {"tenant_id": company["id"], "branch_id": branch_id, "name": s["name"], "role": s["role"]}
        if s.get("email"):                                           # with an email the person can sign in: a temporary password is made, shown ONCE, and must be changed at first sign-in
            password = temporary_password()
            body.update(email=s["email"], pin_hash=make_pin_hash(password))
            given.append((s["email"], password))
        call(args.server, "POST", "users", body)
    codes = [call(args.server, "POST", "enrolment-codes", {"tenant_id": company["id"], "branch_id": branch_id, "label": f"Computer {n}", "licence_expires_at": ends})["code"] for n in range(1, computers + 1)]
    print("\nDone. One-time enrolment codes (shown ONCE; each is used by one computer, valid 7 days):")
    for n, code in enumerate(codes, 1):
        print(f"  Computer {n}: {code}")
    if given:
        print("\nTemporary passwords (shown ONCE; each person must change theirs at first sign-in):")
        for email, password in given:
            print(f"  {email:<36} {password}")
    print("\nNo staff listed? The first person to press 'Create an account' on the login page becomes the owner. Next: docs/INSTALLATION-GUIDE.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
