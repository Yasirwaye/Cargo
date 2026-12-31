"""CI builds this into a one-file Windows program and runs it, to prove the encrypted database library, the Windows key protection, the
signing library and the bundled data files (SQL, shared rules) all survive being packaged. Prints one line of JSON."""
import json
import sys
import tempfile
from pathlib import Path

from database import driver, keystore
from database.connection import Database
from database.init_db import init_database
from sync.engine import RULES
from sync.identity import Identity


def main() -> int:
    folder = Path(tempfile.mkdtemp())
    key = keystore.new_key()
    assert keystore.unprotect(keystore.protect(key)) == key, "key protection round trip failed"
    db = Database(folder / "x.db", key)
    init_database(db, folder / "backups")
    db.set_setting("hello", "ZXQ-PLAINTEXT-MARKER")
    assert db.get_setting("hello") == "ZXQ-PLAINTEXT-MARKER"
    raw = db.path.read_bytes()
    assert raw[:16] != b"SQLite format 3\x00" and b"ZXQ-PLAINTEXT-MARKER" not in raw, "the database file is not encrypted"
    backup = db.rolling_backup(folder / "backups", "hourly", keep=3)
    assert Database(backup, key).integrity_ok()
    identity = Identity.load_or_create(folder, "LBC-PC-0000-0001")
    assert set(identity.headers("GET", "/x", b"")) == {"X-Device-Id", "X-Timestamp", "X-Signature"}
    print(json.dumps({"bundle": "ok", "key_protection": keystore.BACKEND, "frozen": bool(getattr(sys, "frozen", False)),
                      "driver": driver.driver.__name__, "rules_loaded": len(RULES["transitions"]), "database_encrypted": True, "backup_verified": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
