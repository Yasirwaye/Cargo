"""One encrypted local database. An instance per computer (tests run several in one process, so nothing here is global)."""
import logging
import re
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from database import driver

logger = logging.getLogger("labuuh.database")


class Database:
    def __init__(self, path, key: bytes):
        self.path, self.key = Path(path), key
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self):
        return driver.connect(self.path, self.key)

    @contextmanager
    def get_db(self, write: bool = False):
        """Commit on success, roll back on error, always close.

        write=True takes the write lock first, so that values read inside the block (a next number, a balance)
        cannot change before they are used.
        """
        conn = self.connect()
        try:
            conn.isolation_level = None  # we control the transaction ourselves
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    # ---- settings -------------------------------------------------------------------------------------------
    def get_setting(self, key: str, default: str = "") -> str:
        with self.get_db() as conn:
            row = conn.execute("SELECT value FROM app_config WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value) -> None:
        with self.get_db(write=True) as conn:
            conn.execute("INSERT OR REPLACE INTO app_config (key, value) VALUES (?, ?)", (key, str(value)))

    # ---- health ---------------------------------------------------------------------------------------------
    def integrity_ok(self) -> bool:
        """False for a damaged file, a wrong key, or a file with no tables (an empty file opens as a new empty database)."""
        try:
            conn = self.connect()
            try:
                ok = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
                has_tables = conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0] > 0
                return ok and has_tables
            finally:
                conn.close()
        except driver.DatabaseError:
            return False

    # ---- backups --------------------------------------------------------------------------------------------
    def backup_to(self, destination) -> Path:
        """A consistent encrypted copy made while the app keeps working. Raises if the copy does not verify."""
        destination = Path(destination)
        if destination.resolve() == self.path.resolve():
            raise ValueError("Choose a different file: this is the live database.")
        destination.parent.mkdir(parents=True, exist_ok=True)
        temp = destination.with_suffix(".tmp")
        temp.unlink(missing_ok=True)
        source, target = self.connect(), driver.connect(temp, self.key)
        try:
            source.backup(target)
            target.execute("PRAGMA journal_mode = DELETE")  # leave one self-contained file
        finally:
            target.close()
            source.close()
        if not Database(temp, self.key).integrity_ok():
            temp.unlink(missing_ok=True)
            raise RuntimeError("The backup did not verify, so it was thrown away.")
        for suffix in ("-wal", "-shm"):
            Path(str(temp) + suffix).unlink(missing_ok=True)
        temp.replace(destination)
        return destination

    def rolling_backup(self, folder, kind: str, keep: int, stamp: str = None) -> Path:
        """kind 'hourly', 'daily', 'before-upgrade', ... Keeps only the newest `keep` of that kind."""
        folder = Path(folder)
        stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
        path = self.backup_to(folder / f"{kind}-{stamp}.db")
        for old in sorted(folder.glob(f"{kind}-*.db"))[:-keep]:
            old.unlink()
        return path

    def restore_from(self, backup, safety_folder) -> Path:
        """Replace the live database with a backup. A safety copy of what is there now is taken first. Returns the safety copy."""
        backup = Path(backup)
        if not Database(backup, self.key).integrity_ok():
            raise ValueError("This file is damaged, has the wrong key, or is not a Labuuh Cargo backup.")
        safety = None
        if self.path.exists() and self.integrity_ok():
            safety = self.backup_to(Path(safety_folder) / f"before-restore-{datetime.now():%Y%m%d-%H%M%S-%f}.db")
        for suffix in ("", "-wal", "-shm"):
            Path(str(self.path) + suffix).unlink(missing_ok=True)
        source, target = driver.connect(backup, self.key), driver.connect(self.path, self.key)
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        return safety


def split_statements(sql: str) -> list:
    """Split a SQL file into single statements (so an upgrade can run inside one transaction)."""
    import sqlite3
    statements, buffer = [], ""
    for line in sql.splitlines(keepends=True):
        if not buffer and (not line.strip() or line.strip().startswith("--")):
            continue
        buffer += line
        if sqlite3.complete_statement(buffer):
            statements.append(buffer.strip())
            buffer = ""
    if buffer.strip():
        statements.append(buffer.strip())
    return statements
