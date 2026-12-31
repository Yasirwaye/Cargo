"""The upgrade pattern: backup first, one transaction, roll back and restore on failure."""
import shutil
from pathlib import Path

from phase0.encryption import edb

V1_TO_V2 = [
    "ALTER TABLE shipments ADD COLUMN carrier TEXT NOT NULL DEFAULT ''",
    "UPDATE shipments SET carrier = 'DHL' WHERE n % 2 = 0",  # a data rewrite across every row
    "CREATE INDEX idx_shipments_carrier ON shipments(carrier)",
]


def upgrade(path: Path, key: bytes, statements: list, new_version: int, backup_dir: Path) -> Path:
    """Returns the pre-upgrade backup. Raises (after restoring) when a statement fails."""
    conn = edb.connect(path, key, wal=False)
    backup = backup_dir / f"before-upgrade-to-{new_version}.db"
    target = edb.connect(backup, key, wal=False)
    conn.backup(target)
    target.close()
    ok = edb.connect(backup, key, wal=False).execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    if not ok:
        raise RuntimeError("The safety backup is damaged, so the upgrade was not started.")
    conn.isolation_level = None  # explicit transaction control
    try:
        conn.execute("BEGIN IMMEDIATE")
        for statement in statements:
            conn.execute(statement)
        conn.execute(f"PRAGMA user_version = {new_version}")
        conn.execute("COMMIT")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        conn.close()
        raise
    conn.close()
    return backup
