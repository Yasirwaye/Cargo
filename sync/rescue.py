"""The lifeline for a PC that is about to die with changes it has not sent: save them to a file (encrypted with a passphrase),
carry the file to a replacement PC, load it there. The server recognises every change by its id, so nothing is doubled."""
import base64
import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from sync import outbox

MAGIC = b"LBCRESCUE1\n"


def _fernet(passphrase: str, salt: bytes) -> Fernet:
    if len(passphrase.strip()) < 8:
        raise ValueError("Use a passphrase of at least 8 characters.")
    return Fernet(base64.urlsafe_b64encode(Scrypt(salt=salt, length=32, n=2 ** 15, r=8, p=1).derive(passphrase.strip().encode())))


def export_unsynced(db, path, passphrase: str, device_id: str = "") -> int:
    with db.get_db() as conn:
        rows = conn.execute("SELECT payload FROM outbox WHERE state = 'pending' ORDER BY n").fetchall()
    content = json.dumps({"tenant_id": db.get_setting("tenant_id"), "device_id": device_id, "exported_at": outbox.now_iso(),
                          "mutations": [json.loads(r["payload"]) for r in rows]}).encode()
    salt = os.urandom(16)
    Path(path).write_bytes(MAGIC + salt + _fernet(passphrase, salt).encrypt(content))
    return len(rows)


def import_unsynced(db, path, passphrase: str) -> int:
    """Returns how many changes were added to this PC's outbox (changes it already has are skipped)."""
    data = Path(path).read_bytes()
    if not data.startswith(MAGIC):
        raise ValueError("This is not a Labuuh Cargo rescue file.")
    salt = data[len(MAGIC):len(MAGIC) + 16]
    try:
        content = json.loads(_fernet(passphrase, salt).decrypt(data[len(MAGIC) + 16:]))
    except InvalidToken:
        raise ValueError("Wrong passphrase, or the file is damaged.") from None
    if content["tenant_id"] != db.get_setting("tenant_id"):
        raise ValueError("This file belongs to a different company.")
    added = 0
    with db.get_db(write=True) as conn:
        for payload in content["mutations"]:
            added += conn.execute("INSERT OR IGNORE INTO outbox (mutation_id, payload) VALUES (?, ?)", (payload["mutation_id"], json.dumps(payload))).rowcount
    return added
