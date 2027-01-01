"""Give someone a new password from your own computer (when the owner console is not handy).

    python tools/reset_password.py --email owner@labuuh.test [--password "my-new-pass1"] [--keep] [--server URL]

Without --password a random one is made and shown ONCE. The person is asked to choose their own at the next sign-in, unless you add --keep."""
import argparse
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")


def call(server: str, method: str, path: str, body: dict = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {TOKEN.read_text().strip()}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/reset-tool"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{error.code}: {json.loads(error.read() or b'{}').get('message', '')}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", default=os.environ.get("LBC_SERVER", "https://labuuh-cargo-test.yasirwaye.workers.dev"))
    parser.add_argument("--email", required=True)
    parser.add_argument("--password")
    parser.add_argument("--keep", action="store_true", help="do not ask them to change it at the next sign-in")
    args = parser.parse_args(argv)
    from licensing.accounts import make_pin_hash, temporary_password, validate_password
    user = next((u for u in call(args.server, "GET", "overview")["users"] if (u.get("email") or "").lower() == args.email.strip().lower()), None)
    if not user:
        raise SystemExit(f"No account with the email {args.email}.")
    password = args.password or temporary_password()
    validate_password(password)
    call(args.server, "POST", "reset-pin", {"tenant_id": user["tenant_id"], "user_id": user["id"], "pin_hash": make_pin_hash(password), "must_change": bool(not args.keep)})
    print(f"\n{user['name']} ({user['role']})  {args.email}\nNew password (shown once): {password}\n" + ("They will choose their own at the next sign-in." if not args.keep else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
