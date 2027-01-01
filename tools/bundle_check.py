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
    from database.init_db import latest_version
    with db.get_db() as conn:                    # the database upgrades must be inside the program, or a new installation would miss whole features
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert version == latest_version() >= 4, f"database version {version}, expected {latest_version()} (are database/upgrades bundled?)"
    assert {"exchange_rates", "manifests", "reference_items", "print_jobs"} <= tables, "tables from the upgrades are missing"
    db.set_setting("hello", "ZXQ-PLAINTEXT-MARKER")
    assert db.get_setting("hello") == "ZXQ-PLAINTEXT-MARKER"
    raw = db.path.read_bytes()
    assert raw[:16] != b"SQLite format 3\x00" and b"ZXQ-PLAINTEXT-MARKER" not in raw, "the database file is not encrypted"
    backup = db.rolling_backup(folder / "backups", "hourly", keep=3)
    assert Database(backup, key).integrity_ok()
    identity = Identity.load_or_create(folder, "LBC-PC-0000-0001")
    assert set(identity.headers("GET", "/x", b"")) == {"X-Device-Id", "X-Timestamp", "X-Signature"}
    print(json.dumps({"bundle": "ok", "key_protection": keystore.BACKEND, "frozen": bool(getattr(sys, "frozen", False)),
                      "driver": driver.driver.__name__, "rules_loaded": len(RULES["transitions"]), "database_encrypted": True, "backup_verified": True, "schema_version": version}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
