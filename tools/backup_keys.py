"""Backs up the server's secret keys into ONE file locked with a passphrase, so it can be kept in email, WhatsApp or on a USB stick.

    python tools/backup_keys.py backup       writes ~/Desktop/labuuh-cargo-keys.lbckeys
    python tools/backup_keys.py check FILE   proves the file opens with the passphrase, without restoring anything
    python tools/backup_keys.py restore FILE puts missing key files back (never replaces one that exists)

Keep the passphrase on paper or in a password manager, never in the same place as the file. Without the licence key every computer would have to be enrolled again.
"""
import base64
import getpass
import json
import os
import sys
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

HOME = Path.home()
KEYS = {"license": HOME / ".labuuh_cargo_license_server.key", "owner": HOME / ".labuuh_cargo_owner_token", "viewer": HOME / ".labuuh_cargo_viewer_secret"}
MAGIC = b"LBCKEYS1\n"


def fernet(passphrase: str, salt: bytes) -> Fernet:
    if len(passphrase.strip()) < 16:
        raise SystemExit("Use a passphrase of at least 16 characters.")
    return Fernet(base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2 ** 17, r=8, p=1).derive(passphrase.strip().encode())))


def backup() -> None:
    missing = [n for n, p in KEYS.items() if not p.exists()]
    if missing:
        raise SystemExit(f"These key files are missing: {', '.join(missing)}")
    passphrase = getpass.getpass("Choose a passphrase (16+ characters): ")
    if passphrase != getpass.getpass("Type it again: "):
        raise SystemExit("The two passphrases are different.")
    salt = os.urandom(16)
    out = HOME / "Desktop" / "labuuh-cargo-keys.lbckeys"
    if out.exists():
        raise SystemExit(f"{out} already exists. Move it first.")
    out.write_bytes(MAGIC + salt + fernet(passphrase, salt).encrypt(json.dumps({n: p.read_text() for n, p in KEYS.items()}).encode()))
    print(f"Saved {out}. Now run:  python tools/backup_keys.py check {out}")


def read(path: str) -> dict:
    data = Path(path).read_bytes()
    if not data.startswith(MAGIC):
        raise SystemExit("This is not a key backup file.")
    try:
        return json.loads(fernet(getpass.getpass("Passphrase: "), data[len(MAGIC):len(MAGIC) + 16]).decrypt(data[len(MAGIC) + 16:]))
    except InvalidToken:
        raise SystemExit("Wrong passphrase, or the file is damaged.") from None


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "backup":
        backup()
    elif command == "check" and len(sys.argv) > 2:
        keys = read(sys.argv[2])
        print("The backup opens correctly and holds:", ", ".join(sorted(keys)))
        print("It matches the files on this computer:", all(KEYS[n].exists() and KEYS[n].read_text() == v for n, v in keys.items()))
    elif command == "restore" and len(sys.argv) > 2:
        for name, text in read(sys.argv[2]).items():
            path = KEYS[name]
            if path.exists():
                print(f"kept the existing {path.name}")
                continue
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(text)
            print(f"restored {path}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
