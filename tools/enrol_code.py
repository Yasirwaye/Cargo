"""Make a one-time code to register one more computer (for example your Windows laptop) at an existing company's branch.

    python tools/enrol_code.py --server https://labuuh-cargo-test.yasirwaye.workers.dev --company labuuh-test [--branch NBO] [--label "Windows laptop"] [--days 30]

The code is shown ONCE; it works for one computer and expires in 7 days. Type it when the program asks for it the first time.
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta
from pathlib import Path

TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")


def call(server: str, method: str, path: str, body: dict = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {TOKEN.read_text().strip()}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/enrol-tool"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{error.code}: {json.loads(error.read() or b'{}').get('message', '')}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--company", required=True)
    parser.add_argument("--branch", default="NBO")
    parser.add_argument("--label", default="Computer")
    parser.add_argument("--days", type=int, default=30, help="how long this computer's licence runs from today")
    parser.add_argument("--save", action="store_true", help="also write enrol.json into the data folder so the program connects itself the first time (no typing)")
    parser.add_argument("--file", help="write enrol.json to this folder instead (for example the folder that holds Setup.exe)")
    args = parser.parse_args(argv)
    overview = call(args.server, "GET", "overview")
    branch = next((b for b in overview["branches"] if b["tenant_id"] == args.company and b["code"].upper() == args.branch.upper()), None)
    if not branch:
        raise SystemExit(f"No branch {args.branch} in company {args.company}. Companies here: {', '.join(t['id'] for t in overview['tenants'])}")
    answer = call(args.server, "POST", "enrolment-codes", {"tenant_id": args.company, "branch_id": branch["id"], "label": args.label, "licence_expires_at": (date.today() + timedelta(days=args.days)).isoformat()})
    print(f"\nOne-time code for {args.label} at {args.company} ({args.branch}), shown ONCE, valid until {answer['expires_at']}:\n")
    print(f"        {answer['code']}\n")
    print(f"In the program: Server address  {args.server}\n                Code            {answer['code']}   (only these 14 characters, nothing before them)")
    if args.save or args.file:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from sync import provisioning
        folder = Path(args.file) if args.file else Path(os.environ.get("LBC_DATA_DIR") or Path.home() / ".labuuh_cargo")
        path = provisioning.write(folder, args.server, answer["code"], args.label)
        print(f"Saved {path}. Open the program: it connects by itself. The file is removed after it is used.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
