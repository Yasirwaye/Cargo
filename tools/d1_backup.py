"""A logical backup of the WHOLE server database into one JSON file on your computer (every company, every table, every row).

    python tools/d1_backup.py https://your-worker.example.workers.dev [output.json]

It reads the database through the owner dashboard's backup pages (your owner token file is used), 200 rows at a time. The file holds real company data including PIN
verifiers: keep it private (an encrypted disk, or a zip with a password). The same button exists on the owner dashboard.
"""
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

TOKEN = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or Path.home() / ".labuuh_cargo_owner_token")


def get(server: str, path: str, token: str = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, headers={"Authorization": f"Bearer {token or TOKEN.read_text().strip()}", "User-Agent": "LabuuhCargo/backup-tool"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.loads(reply.read())


def backup(server: str, token: str = None) -> dict:
    out = {"taken_at": datetime.now().isoformat(timespec="seconds"), "server": server, "tables": {}}
    for table in get(server, "backup", token)["tables"]:
        rows, after = [], 0
        while True:
            page = get(server, f"backup?table={table}&after={after}", token)
            rows += page["rows"]
            if page["next"] is None:
                break
            after = page["next"]
        out["tables"][table] = rows
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    data = backup(sys.argv[1])
    target = Path(sys.argv[2] if len(sys.argv) > 2 else f"labuuh-cargo-d1-backup-{datetime.now():%Y%m%d-%H%M%S}.json")
    target.write_text(json.dumps(data))
    print(f"Saved {target} ({sum(len(r) for r in data['tables'].values())} rows in {len(data['tables'])} tables)")
