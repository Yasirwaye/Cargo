"""Sign and publish a program release. Run on YOUR computer (the signing key never leaves it).

    python tools/release.py sign INSTALLER.exe --version 0.2.0 --url https://github.com/.../LabuuhCargo-0.2.0-setup.exe [--minimum 0.1.0] [--notes "What changed"]
        -> prints the SHA-256 and writes INSTALLER.exe.release (the signed description, one line of text)
    python tools/release.py publish INSTALLER.exe.release --server https://your-worker.example.workers.dev
        -> sends it to the server (uses your owner token file); the server checks the signature before keeping it
    python tools/release.py minimum 0.2.0 --server https://...      computers older than this stop sending changes until they are updated
    python tools/release.py list --server https://...

The installer file itself is uploaded somewhere public (for example a GitHub release); the signed description holds its address and SHA-256, so a changed file or a
changed address is refused by every computer.
"""
import argparse
import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization

HOME = Path.home()
KEY_FILE = HOME / ".labuuh_cargo_license_server.key"
TOKEN_FILE = Path(os.environ.get("LBC_OWNER_TOKEN_FILE") or HOME / ".labuuh_cargo_owner_token")      # point LBC_OWNER_TOKEN_FILE at another file to talk to another server


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def load_key(path: Path = None):
    """The same signing key that signs licences (PEM text, or base64 of the DER bytes)."""
    raw = Path(path or KEY_FILE).read_bytes().strip()
    if b"BEGIN" in raw:
        return serialization.load_pem_private_key(raw, password=None)
    return serialization.load_der_private_key(base64.b64decode(raw), password=None)


def sign_release(key, version: str, url: str, sha256: str, size: int, minimum: str = None, notes: str = "") -> str:
    body = {"version": version, "minimum_version": minimum or version, "url": url, "sha256": sha256, "size": size, "notes": notes,
            "signed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    encoded = b64u(json.dumps(body, separators=(",", ":")).encode())
    return f"LBR1.{encoded}.{b64u(key.sign(encoded.encode()))}"


def call(server: str, method: str, path: str, body: dict = None) -> dict:
    request = urllib.request.Request(server.rstrip("/") + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {TOKEN_FILE.read_text().strip()}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/release-tool"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            return json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        raise SystemExit(f"{error.code}: {json.loads(error.read() or b'{}').get('message', '')}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sign")
    s.add_argument("installer")
    s.add_argument("--version", required=True)
    s.add_argument("--url", required=True)
    s.add_argument("--minimum")
    s.add_argument("--notes", default="")
    p = sub.add_parser("publish")
    p.add_argument("release_file")
    p.add_argument("--server", required=True)
    m = sub.add_parser("minimum")
    m.add_argument("version")
    m.add_argument("--server", required=True)
    listing = sub.add_parser("list")
    listing.add_argument("--server", required=True)
    args = parser.parse_args(argv)
    if args.command == "sign":
        installer = Path(args.installer)
        data = installer.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        token = sign_release(load_key(), args.version, args.url, sha, len(data), args.minimum, args.notes)
        Path(str(installer) + ".release").write_text(token + "\n")
        print(f"SHA-256 {sha}\nWrote {installer}.release")
    elif args.command == "publish":
        print(call(args.server, "POST", "releases", {"token": Path(args.release_file).read_text().strip()}))
    elif args.command == "minimum":
        print(call(args.server, "POST", "releases/minimum", {"version": args.version}))
    else:
        print(json.dumps(call(args.server, "GET", "releases"), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
